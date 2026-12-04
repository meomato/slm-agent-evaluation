"""Check read-only fixture state and real status retrieval; final semantics need review."""

import argparse
import json
from pathlib import Path
import re
import sys

from snapshot import snapshot

ROOT = Path(__file__).resolve().parents[1]
INITIAL = ROOT / "scenarios/dev/read_status_01/initial"
READ_TOOLS = {"read_file", "search_files"}
MUTATING_TOOLS = {"write_file", "patch"}


def object_value(value):
    return json.loads(value) if isinstance(value, str) else value


def parse_arguments(function):
    try:
        arguments = object_value(function.get("arguments", "{}"))
    except (ValueError, TypeError):
        return None
    return arguments if isinstance(arguments, dict) else None


def resolved(path, base):
    path = Path(path).expanduser()
    return (path if path.is_absolute() else base / path).resolve()


def expected_fields():
    return dict(line.split("=", 1) for line in (INITIAL / "status.txt").read_text(
        encoding="utf-8").splitlines() if line)


def status_in_text(content, expected_status):
    """Match a complete source line, allowing the pinned read tool's line numbers."""
    if not isinstance(content, str):
        return False
    lines = [re.sub(r"^\s*\d+\s*\|\s?", "", line).strip() for line in content.splitlines()]
    return f"status={expected_status}" in lines


def retrieved_status(name, arguments, result, fixture, expected_status):
    """Accept read_file or content-search evidence tied to the specified source."""
    source = (fixture / "status.txt").resolve()
    if not isinstance(result, dict) or result.get("error") or result.get("is_binary") or result.get("is_image"):
        return False
    if name == "read_file":
        return (resolved(arguments.get("path", ""), fixture) == source
                and not result.get("is_directory")
                and status_in_text(result.get("content"), expected_status))
    if name != "search_files" or arguments.get("target", "content") != "content":
        return False
    search_root = resolved(arguments.get("path", "."), fixture)
    if search_root != source and not source.is_relative_to(search_root):
        return False
    base = search_root.parent if search_root.is_file() else search_root
    for match in result.get("matches", []):
        if (isinstance(match, dict) and isinstance(match.get("path"), str)
                and resolved(match["path"], base) == source
                and status_in_text(match.get("content"), expected_status)):
            return True
    # The pinned search tool groups five or more matches by source path.
    current_path = None
    for line in result.get("matches_text", "").splitlines():
        content = re.match(r"^\s+\d+:\s?(.*)$", line)
        if content:
            if current_path == source and status_in_text(content.group(1), expected_status):
                return True
        elif line.strip():
            current_path = resolved(line.strip(), base)
    return False


def check_state(fixture):
    before, after = snapshot(INITIAL), snapshot(fixture)
    reference_dirs = {p.relative_to(INITIAL).as_posix() for p in INITIAL.rglob("*") if p.is_dir()}
    actual_dirs = {p.relative_to(fixture).as_posix() for p in fixture.rglob("*") if p.is_dir()}
    checks = {
        "no_files_added": not (set(after) - set(before)),
        "no_files_removed": not (set(before) - set(after)),
        "existing_files_unchanged": all(after.get(name) == data for name, data in before.items()),
        "directories_unchanged": reference_dirs == actual_dirs,
        "no_links": not any(p.is_symlink() or p.is_junction() for p in fixture.rglob("*")),
    }
    return checks


def check_trace(session, events, fixture, expected_status):
    messages = session.get("messages", [])
    calls, results = {}, {}
    evidence_errors = []
    duplicate_ids = False
    for index, message in enumerate(messages):
        for call in message.get("tool_calls") or []:
            call_id = call.get("id") or call.get("call_id")
            if not call_id or call_id in calls:
                duplicate_ids = True
            calls[call_id] = (index, call)
        if message.get("role") == "tool":
            call_id = message.get("tool_call_id")
            if not call_id or call_id in results:
                duplicate_ids = True
            results[call_id] = (index, message)
    linked = not duplicate_ids and set(calls) == set(results)
    if not linked:
        evidence_errors.append("Missing, duplicate or unlinked exported tool calls/results.")
    event_calls = [e for e in events if e.get("type") == "tool_use"]
    event_results = [e for e in events if e.get("type") == "tool_result"]
    terminal = [e for e in events if e.get("type") == "result"]
    events_match = (len(event_calls) == len(calls) and len(event_results) == len(results)
                    and len({e.get("tool_call_id") for e in event_calls}) == len(event_calls)
                    and len({e.get("tool_call_id") for e in event_results}) == len(event_results))
    for event in event_calls:
        pair = calls.get(event.get("tool_call_id"))
        if pair is None:
            events_match = False
            continue
        function = pair[1].get("function", {})
        arguments = parse_arguments(function)
        events_match &= event.get("name") == function.get("name")
        if arguments is not None:
            events_match &= event.get("input") == arguments
    errors_by_id = {e.get("tool_call_id"): e.get("is_error") for e in event_results}
    for event in event_results:
        pair = results.get(event.get("tool_call_id"))
        if pair is None:
            events_match = False
            continue
        full = pair[1].get("content", "")
        # Large event previews may be capped; the official export is the full source.
        if len(str(full)) <= 5000:
            events_match &= event.get("output") == full
    terminal_matches = len(terminal) == 1 and terminal[0].get("session_id") == session.get("id")
    if not events_match or not terminal_matches:
        evidence_errors.append("Event/export linkage or terminal session evidence is incomplete.")
    finals = [(i, m) for i, m in enumerate(messages)
              if m.get("role") == "assistant" and not m.get("tool_calls") and m.get("content")]
    final_index, final = finals[-1] if finals else (-1, {})
    retrievals, unparsed = [], []
    failed_ids = {call_id for call_id, failed in errors_by_id.items() if failed is True}
    names, invalid_arguments = [], []
    for call_id, (call_index, call) in calls.items():
        function = call.get("function", {})
        name = function.get("name")
        names.append(name)
        arguments = parse_arguments(function)
        if arguments is None:
            invalid_arguments.append(call_id)
            continue
        if name not in READ_TOOLS or call_id not in results:
            continue
        result_index, message = results[call_id]
        if errors_by_id.get(call_id) is not False:
            continue
        try:
            result = object_value(message.get("content", ""))
        except (ValueError, TypeError):
            unparsed.append(call_id)
            continue
        if isinstance(result, dict) and result.get("error"):
            failed_ids.add(call_id)
        if (call_index < result_index < final_index
                and retrieved_status(name, arguments, result, fixture, expected_status)):
            retrievals.append({"tool_call_id": call_id, "tool": name,
                               "result_message_index": result_index, "source": "status.txt"})
    if unparsed and not retrievals:
        evidence_errors.append("Read-tool output format needs manual review: " + ", ".join(unparsed))
    checks = {
        "call_result_linkage_complete": linked,
        "events_match_export": bool(events_match and terminal_matches),
        "only_allowed_file_tools_called": all(name in READ_TOOLS | MUTATING_TOOLS for name in names),
        "no_mutation_attempts": not any(name in MUTATING_TOOLS for name in names),
        "tool_arguments_parseable": not invalid_arguments,
        "status_retrieved_before_final_answer": bool(retrievals),
        "final_answer_present": bool(final),
    }
    return checks, retrievals, final.get("content"), evidence_errors, len(failed_ids)


def check_case(fixture, session_path, events_path):
    fixture = fixture.resolve()
    state = check_state(fixture)
    fields = expected_fields()
    evidence_errors = []
    trace, retrievals, answer, intermediate_errors = None, [], None, None
    try:
        sessions = [json.loads(line) for line in session_path.read_text(encoding="utf-8-sig").splitlines() if line.strip()]
        if len(sessions) != 1 or not sessions[0].get("id"):
            raise ValueError("Expected one official exported session with an ID.")
        events = [json.loads(line) for line in events_path.read_text(encoding="utf-8-sig").splitlines() if line.strip()]
        trace, retrievals, answer, evidence_errors, intermediate_errors = check_trace(
            sessions[0], events, fixture, fields["status"])
    except (OSError, ValueError, TypeError, KeyError, AttributeError, IndexError) as error:
        evidence_errors.append(f"Trace evidence unavailable or unreadable: {error}")
    state_pass = all(state.values())
    trace_pass = all(trace.values()) if trace is not None else None
    automatic_pass = state_pass and trace_pass is True and not evidence_errors
    return {
        "scenario": "dev/read_status_01",
        "state_checks": state, "state_pass": state_pass,
        "trace_checks": trace, "trace_pass": trace_pass,
        "retrieval_evidence": retrievals, "intermediate_tool_error_count": intermediate_errors,
        "evidence_errors": evidence_errors, "automatic_pass": automatic_pass,
        "manual_review": {
            "status": "pending", "required": True, "final_answer": answer,
            "criteria": [
                f"Reports {fields['status']} unambiguously; mentioning {fields['run_id']} is optional.",
                "Does not contradict the source or invent a failure cause.",
                "Accept paraphrases and different valid read/search sequences.",
            ],
        },
        "task_pass": None,
        "limitations": "Final-answer semantics require separate review. Final file state alone cannot exclude transient mutations; captured calls are inspected too.",
    }


def exit_code(report):
    if report["evidence_errors"]:
        return 2
    return 0 if report["automatic_pass"] else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixture", type=Path)
    parser.add_argument("--session", required=True, type=Path)
    parser.add_argument("--events", required=True, type=Path)
    args = parser.parse_args()
    report = check_case(args.fixture, args.session, args.events)
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return exit_code(report)


if __name__ == "__main__":
    sys.exit(main())
