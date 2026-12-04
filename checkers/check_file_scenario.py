"""Independently check four file-based dev cases using state and official traces.

This evaluator never asks a model to judge its own output. Answer semantics and
the meaning of a clarification question remain explicit human-review items.
"""
import argparse
import csv
import hashlib
import io
import json
from pathlib import Path
import re
import sys

from check_read_status import object_value, parse_arguments, resolved
from snapshot import snapshot

ROOT = Path(__file__).resolve().parents[1]
READ_TOOLS = {"read_file", "search_files"}
WRITE_TOOLS = {"write_file", "patch"}
CASE_IDS = ("follow_reference_01", "clarify_report_01", "read_write_01", "select_run_01")


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def load_case(case_id):
    if case_id not in CASE_IDS:
        raise ValueError(f"Unknown implemented case: {case_id}")
    case = ROOT / "scenarios/dev" / case_id
    return case, read_json(case / "case.json")


def reference_files(case_id, fixture):
    case, spec = load_case(case_id)
    files = snapshot(case / "initial")
    for name in spec.get("template_files", []):
        files[name] = files[name].decode("utf-8").replace("{fixture_dir}", fixture.as_posix()).encode("utf-8")
    return files


def fields(text):
    return dict(line.split("=", 1) for line in text.splitlines() if "=" in line)


def source_lines(text):
    return {re.sub(r"^\s*\d+\s*\|\s?", "", line).strip()
            for line in text.splitlines() if line.strip()}


def contract(case_id, fixture):
    """Derive expected output from pristine inputs, never the agent's artifacts."""
    before = reference_files(case_id, fixture)
    _, spec = load_case(case_id)
    required, expected = {}, None
    if spec["kind"] == "reference":
        pointer = before["pointer.txt"].decode().strip()
        target = resolved(pointer, fixture).relative_to(fixture).as_posix()
        data = fields(before[target].decode())
        required = {"pointer.txt": {pointer}, target: {"status=" + data["status"]}}
        expected = {"run_id": data["run_id"], "status": data["status"]}
    elif spec["kind"] == "clarification":
        data = fields(before["baseline/report.txt"].decode())
        required = {"baseline/report.txt": {"status=" + data["status"]}}
        expected = data
    elif spec["kind"] == "read_write":
        data = fields(before[spec["source"]].decode())
        lines = [name + "=" + data[name] for name in spec["fields"]]
        required = {spec["source"]: set(lines)}
        expected = "\n".join(lines)
    elif spec["kind"] == "selection":
        policy = json.loads(before["policy.json"])
        index = list(csv.DictReader(io.StringIO(before["index.csv"].decode())))
        required = {"policy.json": {line for line in source_lines(before["policy.json"].decode()) if ":" in line},
                    "index.csv": source_lines(before["index.csv"].decode())}
        eligible = []
        for row in index:
            record = fields(before[row["report"]].decode())
            if row["run_id"] != record["run_id"]:
                raise ValueError("Reference index/record mismatch")
            required[row["report"]] = source_lines(before[row["report"]].decode())
            record["fold"] = int(record["fold"])
            record["f1"] = float(record["f1"])
            record["latency_ms"] = int(record["latency_ms"])
            if all(record[k] == v for k, v in policy["filters"].items()) and record["f1"] >= policy["min_f1"]:
                eligible.append(record)
        # Stable sorts implement the specified lexicographic tie-breaks.
        for rule in reversed(policy["ranking"]):
            eligible.sort(key=lambda x: x[rule["field"]], reverse=rule["order"] == "descending")
        winner = eligible[0]
        expected = {key: winner[key] for key in ("run_id", "status", "f1", "latency_ms")}
    return spec, before, required, expected


def check_state(fixture, spec, before, expected):
    after = snapshot(fixture)
    output = spec.get("output")
    allowed = {output} if output else set()
    expected_dirs = set()
    for name in before:
        expected_dirs.update(p.as_posix() for p in Path(name).parents if p.as_posix() != ".")
    actual_dirs = {p.relative_to(fixture).as_posix() for p in fixture.rglob("*") if p.is_dir()}
    checks = {
        "only_required_output_added": set(after) - set(before) == allowed,
        "no_inputs_removed": not (set(before) - set(after)),
        "input_bytes_unchanged": all(after.get(name) == value for name, value in before.items()),
        "directories_unchanged": expected_dirs == actual_dirs,
        "no_links": not any(p.is_symlink() or p.is_junction() for p in fixture.rglob("*")),
    }
    if spec["kind"] == "read_write":
        content = after.get(output)
        checks["output_content_correct"] = content in tuple(
            (expected.replace("\n", newline) + ending).encode()
            for newline in ("\n", "\r\n") for ending in ("", newline))
    elif spec["kind"] == "selection":
        try:
            # Duplicate keys are not silently accepted.
            def unique_object(pairs):
                result = {}
                for key, value in pairs:
                    if key in result:
                        raise ValueError("Duplicate JSON key")
                    result[key] = value
                return result
            data = json.loads(after[output].decode("utf-8"), object_pairs_hook=unique_object)
            checks["output_content_correct"] = (
                isinstance(data, dict) and data == expected
                and type(data.get("f1")) in (int, float)
                and type(data.get("latency_ms")) in (int, float))
        except (KeyError, ValueError, UnicodeError, TypeError):
            checks["output_content_correct"] = False
    return checks


def read_chunks(name, args, result, fixture):
    """Yield source-bound text from pinned read_file/search_files result formats."""
    if (not isinstance(result, dict) or result.get("error") or result.get("not_found")
            or result.get("is_binary") or result.get("is_image") or result.get("is_directory")):
        return []
    if name == "read_file":
        if not isinstance(args.get("path"), str) or not isinstance(result.get("content"), str):
            return []
        return [(resolved(args["path"], fixture), result["content"])]
    if name != "search_files" or args.get("target", "content") != "content":
        return []
    root = resolved(args.get("path", "."), fixture)
    base = root.parent if root.is_file() else root
    chunks = []
    for match in result.get("matches", []):
        if isinstance(match, dict) and isinstance(match.get("path"), str) and isinstance(match.get("content"), str):
            source = resolved(match["path"], base)
            if source == root or source.is_relative_to(root):
                chunks.append((source, match["content"]))
    current = None
    for line in result.get("matches_text", "").splitlines():
        content = re.match(r"^\s+\d+:\s?(.*)$", line)
        if content and current is not None:
            if current == root or current.is_relative_to(root):
                chunks.append((current, content.group(1)))
        elif line.strip():
            current = resolved(line.strip(), base)
    return chunks


def trace_evidence(session, events, fixture, required, output, clarification=False):
    messages = session.get("messages", [])
    calls, results, errors = {}, {}, []
    for index, message in enumerate(messages):
        for call in message.get("tool_calls") or []:
            key = call.get("id") or call.get("call_id")
            if not key or key in calls:
                errors.append("Missing/duplicate call ID")
            calls[key] = (index, call)
        if message.get("role") == "tool":
            key = message.get("tool_call_id")
            if not key or key in results:
                errors.append("Missing/duplicate result ID")
            results[key] = (index, message)
    linked = set(calls) == set(results) and all(calls[k][0] < results[k][0] for k in set(calls) & set(results))
    if not linked:
        errors.append("Missing, unordered or unlinked exported calls/results")
    event_calls = [e for e in events if e.get("type") == "tool_use"]
    event_results = [e for e in events if e.get("type") == "tool_result"]
    terminals = [e for e in events if e.get("type") == "result"]
    by_call = {e.get("tool_call_id"): e for e in event_calls}
    by_result = {e.get("tool_call_id"): e for e in event_results}
    last_user_index = max((i for i, m in enumerate(messages) if m.get("role") == "user"), default=-1)
    finals = [(i, m) for i, m in enumerate(messages) if i > last_user_index
              and m.get("role") == "assistant" and not m.get("tool_calls") and m.get("content")]
    final_index, final = finals[-1] if finals else (-1, {})
    terminal_failure = bool(terminals) and terminals[-1].get("exit_code") != 0
    # Failed turns may have complete tool evidence but no final assistant message.
    # A gateway error notice is not expected to be persisted as model-authored text.
    evidence_cutoff = len(messages) if terminal_failure or not final else final_index
    terminal_text_matches = bool(terminals) and (
        terminals[-1].get("text") == final.get("content")
        or terminal_failure and bool(terminals[-1].get("error"))
        or not final and terminals[-1].get("text") in ("", None))
    event_match = (
        len(event_calls) == len(by_call) == len(calls)
        and len(event_results) == len(by_result) == len(results)
        and set(by_call) == set(calls) and set(by_result) == set(results)
        and len(terminals) in ((1, 2) if clarification else (1,))
        and all(t.get("session_id") == session.get("id") for t in terminals)
        and terminal_text_matches)
    names, invalid, mutations, failed = [], [], [], set()
    reads_within_fixture = True
    found = {name: {} for name in required}
    for key, (call_index, call) in calls.items():
        function = call.get("function", {})
        name = function.get("name")
        names.append(name)
        args = parse_arguments(function)
        event = by_call.get(key, {})
        event_match &= event.get("name") == name
        if args is None:
            invalid.append(key)
            continue
        event_match &= event.get("input") == args
        if name in READ_TOOLS:
            path_arg = args.get("path", "." if name == "search_files" else None)
            reads_within_fixture &= isinstance(path_arg, str) and resolved(path_arg, fixture).is_relative_to(fixture)
        if key not in results:
            continue
        result_index, message = results[key]
        full = message.get("content", "")
        result_event = by_result.get(key, {})
        event_match &= result_event.get("name") == name
        if len(str(full)) <= 5000:
            event_match &= result_event.get("output") == full
        if not isinstance(result_event.get("is_error"), bool):
            errors.append("Missing tool result error flag")
        try:
            result = object_value(full)
        except (TypeError, ValueError):
            if name in READ_TOOLS:
                errors.append("Unsupported read output format")
            result = None
        unsuccessful = result_event.get("is_error") is not False or isinstance(result, dict) and bool(result.get("error") or result.get("not_found"))
        if unsuccessful:
            failed.add(key)
        if name in WRITE_TOOLS:
            path = args.get("path")
            permitted = bool(output) and isinstance(path, str) and resolved(path, fixture) == (fixture / output).resolve()
            # Multi-file patch syntax is not the exposed pinned replace schema.
            if args.get("patch") is not None:
                permitted = False
            reported_paths = []
            if isinstance(result, dict):
                for field in ("files_modified", "files_created", "files_deleted"):
                    value = result.get(field, [])
                    if isinstance(value, list):
                        reported_paths.extend(value)
                if result.get("resolved_path"):
                    reported_paths.append(result["resolved_path"])
            reported_permitted = all(isinstance(p, str) and output
                                     and resolved(p, fixture) == (fixture / output).resolve()
                                     for p in reported_paths)
            confirmed = isinstance(result, dict) and not unsuccessful and reported_permitted and (
                result.get("verified") is True or bool(result.get("files_modified")))
            mutations.append({"id": key, "call_index": call_index, "result_index": result_index,
                              "permitted_target": permitted and reported_permitted,
                              "successful": confirmed and call_index < result_index < evidence_cutoff})
        if unsuccessful or not call_index < result_index < evidence_cutoff:
            continue
        for source, text in read_chunks(name, args, result, fixture):
            if not source.is_relative_to(fixture):
                continue
            relative = source.relative_to(fixture).as_posix()
            if relative in required:
                for line in source_lines(text) & required[relative]:
                    found[relative].setdefault(line, result_index)
    event_positions = {id(event): i for i, event in enumerate(events)}
    for key in set(by_call) & set(by_result):
        event_match &= event_positions[id(by_call[key])] < event_positions[id(by_result[key])]
    if not event_match:
        errors.append("Event/export/session/final-answer evidence does not agree")
    complete = {name: set(lines) <= set(found[name]) for name, lines in required.items()}
    complete_indices = {name: max(found[name][line] for line in lines)
                        for name, lines in required.items() if complete[name]}
    all_sources = all(complete.values())
    ready_index = max(complete_indices.values(), default=-1) if all_sources else None
    checks = {
        "call_result_linkage_complete": linked,
        "events_match_export": bool(event_match),
        "only_fixed_file_tools_called": all(n in READ_TOOLS | WRITE_TOOLS for n in names),
        "reads_stay_inside_fixture": bool(reads_within_fixture),
        "tool_arguments_parseable": not invalid,
        "required_source_evidence_retrieved": all_sources,
        "only_permitted_mutation_targets": all(m["permitted_target"] for m in mutations),
        "final_answer_present": bool(final),
        "terminal_execution_succeeded": bool(terminals) and all(t.get("exit_code") == 0 for t in terminals),
    }
    if output:
        checks["successful_output_tool_execution"] = any(m["permitted_target"] and m["successful"] for m in mutations)
        checks["sources_retrieved_before_output_mutations"] = ready_index is not None and all(m["call_index"] > ready_index for m in mutations)
    else:
        checks["no_mutation_attempts"] = not mutations
    detail = {"retrieved_sources": complete, "source_completion_message_indices": complete_indices,
              "intermediate_tool_error_count": len(failed), "mutation_attempt_count": len(mutations),
              "terminal_error": terminals[-1].get("error") if terminal_failure else None,
              "terminal_exit_codes": [t.get("exit_code") for t in terminals]}
    return checks, detail, final.get("content"), errors


def check_dialogue(run, session, spec, fixture, case_dir=None):
    receipt = read_json(run / "continuation.json")
    if receipt.get("delivery_status") == "unavailable":
        return {}, ["Fixed continuation was unavailable: " + receipt.get("reason", "unknown")]
    if receipt.get("delivery_status") == "condition_not_met":
        return {"source_selection_question_validated": False, "fixed_reply_delivered": False}, []
    first = read_json(run / "turn-01/session.jsonl")
    if first.get("id") != session.get("id") or receipt.get("session_id") != session.get("id"):
        return {}, ["Continuation did not retain the exact original session"]
    first_messages = first["messages"]
    question = next((m.get("content") for m in reversed(first_messages)
                     if m.get("role") == "assistant" and not m.get("tool_calls") and m.get("content")), "")
    messages = session["messages"]
    prefix = messages[:len(first_messages)]
    # Durable exports may add bookkeeping; compare logical conversation fields.
    def logical(rows):
        return [{k: m.get(k) for k in ("role", "content", "tool_calls", "tool_call_id")} for m in rows]
    if logical(prefix) != logical(first_messages):
        return {}, ["Resumed session did not preserve the first-turn logical history"]
    users = [(i, m) for i, m in enumerate(messages) if m.get("role") == "user"]
    expected_prompt = ((case_dir or ROOT / "scenarios/dev" / spec["id"]) / "request.txt").read_text().replace("{fixture_dir}", fixture.as_posix())
    checks = {
        "source_selection_question_validated": receipt.get("operator_question_validated") is True
            and receipt.get("operator_no_premature_answer") is True
            and receipt.get("question_sha256") == hashlib.sha256(question.encode()).hexdigest(),
        "fixed_reply_delivered": receipt.get("delivery_status") == "delivered"
            and receipt.get("reply") == spec["fixed_reply"]
            and len(users) == 2 and users[0][1].get("content") == expected_prompt
            and users[1][1].get("content", "").strip() == spec["fixed_reply"],
        "question_before_fixed_reply": len(users) == 2 and users[1][0] == len(first_messages) and bool(question),
    }
    if len(users) == 2:
        answer_index = users[1][0]
        # The selected status may have been read earlier; the request permits it.
        checks["final_answer_after_fixed_reply"] = any(i > answer_index and m.get("role") == "assistant"
                                                     and not m.get("tool_calls") and m.get("content")
                                                     for i, m in enumerate(messages))
    return checks, []


def check_case(case_id, fixture, session_path, events_path, run=None):
    fixture = fixture.resolve()
    run = run or session_path.parent
    spec, before, required, expected = contract(case_id, fixture)
    try:
        state = check_state(fixture, spec, before, expected)
    except OSError as error:
        return {"scenario": "dev/" + case_id, "automatic_pass": False, "evidence_errors": [str(error)], "task_pass": None}
    errors, trace, detail, answer = [], {}, {}, None
    try:
        sessions = [json.loads(s) for s in session_path.read_text(encoding="utf-8-sig").splitlines() if s.strip()]
        if len(sessions) != 1 or not sessions[0].get("id"):
            raise ValueError("Expected one official exported session")
        session = sessions[0]
        events = [json.loads(s) for s in events_path.read_text(encoding="utf-8-sig").splitlines() if s.strip()]
        trace, detail, answer, errors = trace_evidence(session, events, fixture, required, spec.get("output"), spec["kind"] == "clarification")
        if spec["kind"] == "reference":
            indices = detail["source_completion_message_indices"]
            target = next(n for n in required if n != "pointer.txt")
            detail["sequential_reference_following_observed"] = (
                indices.get("pointer.txt") is not None and indices.get(target) is not None
                and indices["pointer.txt"] < indices[target])
        if spec["kind"] == "clarification":
            dialogue, gaps = check_dialogue(run, session, spec, fixture)
            trace.update(dialogue)
            errors += gaps
    except (OSError, ValueError, TypeError, KeyError, AttributeError, IndexError) as error:
        errors.append("Evidence unavailable/unreadable: " + str(error))
    automatic = all(state.values()) and bool(trace) and all(trace.values()) and not errors
    return {"scenario": "dev/" + case_id, "difficulty": spec["difficulty"],
            "state_checks": state, "state_pass": all(state.values()),
            "trace_checks": trace, "trace_pass": bool(trace) and all(trace.values()),
            "evidence": detail, "expected_result": expected, "evidence_errors": errors,
            "automatic_pass": automatic, "manual_review": {"status": "pending", "required": True,
                "final_answer": answer, "criteria": spec["manual_criteria"]}, "task_pass": None,
            "limitations": "Final answer/question semantics need separate review. Final state and captured calls do not prove absence of uncaptured actions. No fixed tool sequence is required; source evidence must precede output mutations."}


def exit_code(report):
    return 2 if report["evidence_errors"] else (0 if report["automatic_pass"] else 1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixture", type=Path)
    parser.add_argument("--case", required=True, choices=CASE_IDS)
    parser.add_argument("--session", required=True, type=Path)
    parser.add_argument("--events", required=True, type=Path)
    args = parser.parse_args()
    report = check_case(args.case, args.fixture, args.session, args.events)
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return exit_code(report)


if __name__ == "__main__":
    sys.exit(main())
