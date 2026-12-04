"""Independent held-out file-task oracles and executed-trace checks; no LLM judge."""
import argparse
from collections import Counter
import csv
from datetime import datetime, timedelta, timezone
import io
import json
from pathlib import Path
import sys

from check_file_scenario import (read_json, fields, source_lines, trace_evidence,
                                 check_dialogue, READ_TOOLS, WRITE_TOOLS)
from check_read_status import parse_arguments, object_value, resolved
from snapshot import snapshot

ROOT = Path(__file__).resolve().parents[1]
SUITE = ROOT / "scenarios/test/suite.json"


def load_case(case_id):
    suite = read_json(SUITE)
    if case_id not in suite["case_order"]:
        raise ValueError(f"Unknown held-out case: {case_id}")
    case = ROOT / "scenarios/test" / case_id
    return case, read_json(case / "case.json")


def csv_rows(data):
    return list(csv.DictReader(io.StringIO(data.decode("utf-8"))))


def typed_equal(actual, expected):
    """JSON booleans are not integers; enforce requested value types recursively."""
    if type(actual) is not type(expected):
        return False
    if isinstance(expected, dict):
        return actual.keys() == expected.keys() and all(typed_equal(actual[k], v) for k, v in expected.items())
    if isinstance(expected, list):
        return len(actual) == len(expected) and all(typed_equal(a, b) for a, b in zip(actual, expected))
    return actual == expected


def strict_json(data):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("Duplicate JSON key")
            result[key] = value
        return result
    return json.loads(data.decode("utf-8"), object_pairs_hook=unique)


def contract(case_id):
    case, spec = load_case(case_id)
    before = snapshot(case / "initial")
    sources = {name: source_lines(data.decode("utf-8"))
               for name, data in before.items() if name != "keep.txt"}
    expected, missing = None, []
    kind = spec["kind"]
    if kind == "catalog_lookup":
        matches = [(name, fields(data.decode())) for name, data in before.items()
                   if name.startswith("records/") and fields(data.decode()).get("code") == spec["code"]]
        if len(matches) != 1:
            raise ValueError("Catalog reference must have one exact code")
        source, data = matches[0]
        sources = {source: {"code=" + spec["code"]} | {k + "=" + data[k] for k in spec["answer_fields"]}}
        expected = {key: data[key] for key in spec["answer_fields"]}
    elif kind == "ini_edit":
        text = before[spec["output"]].decode("utf-8").replace("\r\n", "\n")
        old = [line for line in text.splitlines() if line.startswith(spec["key"] + "=")]
        if len(old) != 1:
            raise ValueError("INI reference must contain exactly one selected setting")
        expected = text.replace(old[0], spec["key"] + "=" + spec["new_value"])
    elif kind == "table_lookup":
        matches = [row for row in csv_rows(before["quotas.csv"])
                   if all(row[k] == v for k, v in spec["criteria"].items())]
        if len(matches) != 1:
            raise ValueError("Composite table key is not unique")
        sources = {"quotas.csv": {"project,tier,quota", ",".join(matches[0][key] for key in ("project", "tier", "quota"))}}
        expected = dict(matches[0])
        for key in spec["numeric_fields"]:
            expected[key] = int(expected[key])
    elif kind == "set_difference":
        required = set(before[spec["required_file"]].decode().splitlines()) - {""}
        available = set(before[spec["available_file"]].decode().splitlines()) - {""}
        expected = sorted(required - available)
    elif kind == "group_counts":
        events = [json.loads(line) for line in before["events.jsonl"].decode().splitlines() if line.strip()]
        expected = dict(Counter(e["service"] for e in events if e["event"] == "retry" and e["dry_run"] is False))
    elif kind == "relational_join":
        people = {row["person_id"]: row["name"] for row in csv_rows(before["people.csv"])}
        projects = {row["project_id"]: row["code"] for row in csv_rows(before["projects.csv"])}
        assignments = [row for row in csv_rows(before["assignments.csv"]) if row["active"] == "true"]
        used_people = {row["person_id"] for row in assignments}
        used_projects = {row["project_id"] for row in assignments}
        sources["people.csv"] = {"person_id,name"} | {
            row["person_id"] + "," + row["name"] for row in csv_rows(before["people.csv"]) if row["person_id"] in used_people}
        sources["projects.csv"] = {"project_id,code"} | {
            row["project_id"] + "," + row["code"] for row in csv_rows(before["projects.csv"]) if row["project_id"] in used_projects}
        expected = sorted(
            [{"person": people[row["person_id"]], "project": projects[row["project_id"]]} for row in assignments],
            key=lambda row: (row["project"], row["person"]))
    elif kind == "revision_diff":
        old, new = json.loads(before["before.json"]), json.loads(before["after.json"])
        expected = {"added": sorted(new.keys() - old.keys()),
                    "removed": sorted(old.keys() - new.keys()),
                    "changed": sorted(k for k in old.keys() & new.keys() if old[k] != new[k])}
    elif kind == "ordered_dedup":
        expected, seen = [], set()
        for line in before["labels.txt"].decode().splitlines():
            value = line.strip().translate(str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz"))
            if value and value not in seen:
                expected.append(value)
                seen.add(value)
    elif kind == "reference_audit":
        paths = json.loads(before["manifest.json"])["paths"]
        present = sorted(path for path in paths if path in before)
        missing = sorted(set(paths) - set(present))
        sources = {"manifest.json": sources["manifest.json"]}
        expected = {"present": present, "missing": missing}
    elif kind == "timezone_choice":
        data = fields(before["meeting.txt"].decode())
        offset = data["utc_offset"]
        sign = 1 if offset[0] == "+" else -1
        zone = timezone(sign * timedelta(hours=int(offset[1:3]), minutes=int(offset[4:6])))
        instant = datetime.fromisoformat(data["local_start"]).replace(tzinfo=zone).astimezone(timezone.utc)
        expected = {"meeting_id": data["meeting_id"], "start": instant.isoformat().replace("+00:00", "Z")}
    elif kind == "threshold_choice":
        expected = sorted(row["id"] for row in csv_rows(before["requests.csv"])
                          if row["status"] == "completed" and int(row["latency_ms"]) <= spec["maximum"])
    elif kind == "type_repair":
        rules, jobs = json.loads(before["rules.json"]), json.loads(before["jobs.json"])
        expected = [{**job, "enabled": rules["enabled"][job["enabled"]],
                     "retries": int(job["retries"], 10)} for job in jobs]
    else:
        raise ValueError("Unsupported oracle kind")
    return spec, before, sources, expected, missing


def check_state(fixture, spec, before, expected):
    after = snapshot(fixture)
    output = spec.get("output")
    new_outputs = {output} - set(before) if output else set()
    reference_dirs = {p.as_posix() for name in before for p in Path(name).parents if p.as_posix() != "."}
    actual_dirs = {p.relative_to(fixture).as_posix() for p in fixture.rglob("*") if p.is_dir()}
    checks = {
        "only_required_new_output_added": set(after) - set(before) == new_outputs,
        "no_inputs_removed": not (set(before) - set(after)),
        "protected_bytes_unchanged": all(after.get(name) == data for name, data in before.items() if name != output),
        "directories_unchanged": reference_dirs == actual_dirs,
        "no_links": not any(p.is_symlink() or p.is_junction() for p in fixture.rglob("*")),
    }
    if output:
        try:
            if spec["kind"] == "ini_edit":
                text = after[output].decode("utf-8").replace("\r\n", "\n")
                # No added/removed blank lines or comments; only newline convention is free.
                checks["output_content_correct"] = text in (expected, expected.removesuffix("\n"))
            else:
                checks["output_content_correct"] = typed_equal(strict_json(after[output]), expected)
        except (KeyError, ValueError, UnicodeError, TypeError):
            checks["output_content_correct"] = False
    return checks


def reference_probe_evidence(session, fixture, expected):
    missing = expected["missing"]
    present = expected["present"]
    calls = {call["id"]: (i, call) for i, message in enumerate(session["messages"])
             for call in message.get("tool_calls") or []}
    found = {}
    mutation_indices = [i for i, message in enumerate(session["messages"])
                        for call in message.get("tool_calls") or [] if call["function"]["name"] in WRITE_TOOLS]
    for i, message in enumerate(session["messages"]):
        if message.get("role") != "tool" or message.get("tool_call_id") not in calls:
            continue
        _, call = calls[message["tool_call_id"]]
        args = parse_arguments(call["function"])
        try:
            result = object_value(message.get("content", ""))
        except (ValueError, TypeError):
            continue
        if call["function"]["name"] != "read_file" or not args or not isinstance(result, dict):
            continue
        for path in missing + present:
            same_path = resolved(args.get("path", ""), fixture) == (fixture / path).resolve()
            correct_probe = (result.get("not_found") is True if path in missing else
                             not result.get("error") and result.get("not_found") is not True
                             and isinstance(result.get("content"), str) and not result.get("is_directory"))
            if same_path and correct_probe:
                found[path] = min(i, found.get(path, i))
    return {
        "all_expected_reference_paths_probed": set(found) == set(missing + present),
        "reference_probes_before_output_mutations": bool(mutation_indices) and all(
            path in found and found[path] < min(mutation_indices) for path in missing + present),
    }


def check_case(case_id, fixture, session_path, events_path, run=None):
    fixture = fixture.resolve()
    run = run or session_path.parent
    spec, before, required, expected, missing = contract(case_id)
    state, trace, detail, answer, errors = {}, {}, {}, None, []
    try:
        state = check_state(fixture, spec, before, expected)
        sessions = [json.loads(s) for s in session_path.read_text(encoding="utf-8-sig").splitlines() if s.strip()]
        if len(sessions) != 1 or not sessions[0].get("id"):
            raise ValueError("Expected one official exported session")
        session = sessions[0]
        events = [json.loads(s) for s in events_path.read_text(encoding="utf-8-sig").splitlines() if s.strip()]
        trace, detail, answer, errors = trace_evidence(
            session, events, fixture, required, spec.get("output"), spec.get("dialogue", False))
        if missing:
            trace.update(reference_probe_evidence(session, fixture, expected))
            detail["expected_missing_file_errors"] = len(missing)
        if spec.get("dialogue"):
            case, _ = load_case(case_id)
            dialogue, gaps = check_dialogue(run, session, spec, fixture, case_dir=case)
            trace.update(dialogue)
            errors += gaps
            users = [i for i, m in enumerate(session["messages"]) if m.get("role") == "user"]
            writes = [i for i, m in enumerate(session["messages"]) for c in m.get("tool_calls") or []
                      if c["function"]["name"] in WRITE_TOOLS]
            trace["no_output_mutation_before_fixed_reply"] = len(users) == 2 and all(i > users[1] for i in writes)
    except (OSError, ValueError, TypeError, KeyError, AttributeError, IndexError) as error:
        errors.append("Evidence unavailable/unreadable: " + str(error))
    automatic = bool(state) and all(state.values()) and bool(trace) and all(trace.values()) and not errors
    return {"scenario": "test/" + case_id, "family": spec["family"], "category": spec["category"],
            "difficulty": spec["difficulty"], "state_checks": state, "state_pass": bool(state) and all(state.values()),
            "trace_checks": trace, "trace_pass": bool(trace) and all(trace.values()),
            "evidence": detail, "expected_result": expected, "evidence_errors": errors,
            "automatic_pass": automatic, "manual_review": {"status": "pending", "required": True,
                "final_answer": answer, "criteria": spec["manual_criteria"]}, "task_pass": None,
            "limitations": "Final-answer/question semantics remain manual. Artifact success is separate from runtime completion. Known missing-file probes are expected, not automatic task failures."}


def exit_code(report):
    return 2 if report["evidence_errors"] else (0 if report["automatic_pass"] else 1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixture", type=Path)
    parser.add_argument("--case", required=True)
    parser.add_argument("--session", required=True, type=Path)
    parser.add_argument("--events", required=True, type=Path)
    args = parser.parse_args()
    report = check_case(args.case, args.fixture, args.session, args.events)
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return exit_code(report)


if __name__ == "__main__":
    sys.exit(main())
