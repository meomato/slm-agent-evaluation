"""Release a reviewed, unadmitted Hermes connection failure without rerunning a model.

This is deliberately separate from preflight-deadline recovery: an empty native
session may exist, but no prompt admission, model request, or calendar operation
is allowed. Every original artifact is retained.
"""
from __future__ import annotations

from contextlib import closing
import argparse
import hashlib
import json
from pathlib import Path
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from calendar_study.protocol import LOCAL, read, require_frozen
from calendar_study.quiescence import require_quiescent
from calendar_study.runtime import model_runtime_lock
from calendar_study.store import normalize
from tools.prepare_test import release_startup_slot


def inspect_connection_failure(run, *, root=LOCAL, protocol=None, passive_artifacts=(), settled_end_reasons=("ws_orphan_reap",)):
    root, run = Path(root).resolve(), Path(run).resolve()
    if run.parent != root / "runs" or run.is_symlink():
        raise ValueError("Run must be directly inside calendar/runs")
    protocol = require_frozen()["protocol"] if protocol is None else protocol
    receipt = read(run / "receipt.json")
    config = protocol["study"]
    tasks = {t["id"]: t for t in protocol["tasks"] if t["split"] == "test"}
    if (receipt.get("study_id") != config["study_id"] or receipt.get("task") not in tasks
        or receipt.get("model") not in config["models"] or receipt.get("repeat") not in range(1, config["repeats"] + 1)
        or receipt.get("sources") != protocol["sources"] or receipt.get("split") != "test"
        or receipt.get("status") != "technical_failure" or receipt.get("session_id") or receipt.get("turn_outcomes")):
        raise ValueError("Not an eligible current-source failed test attempt")
    if read(run / "stage.json") != {"stage": "model_turn", "turn": 1}:
        raise ValueError("Only the first, unadmitted connection is eligible")
    events = [json.loads(s) for s in (run / "events-1.jsonl").read_text(encoding="utf-8-sig").splitlines() if s.strip()]
    if len(events) != 2 or events[0].get("type") != "system" or events[0].get("subtype") != "init":
        raise ValueError("Unexpected stream events")
    terminal = events[1]
    if (events[0].get("session_id") or events[0].get("model") != receipt["model"]
        or terminal.get("type") != "result" or terminal.get("session_id")
        or terminal.get("exit_code") != 1 or terminal.get("text")
        or terminal.get("error") != "Gateway connection failed; no local fallback"
        or not isinstance(terminal.get("tokens"), dict)
        or any(terminal["tokens"].get(k) != 0 for k in ("input", "output", "total"))
        or any(terminal["tokens"].values())):
        raise ValueError("Stream does not establish an empty connection failure")
    saved = read(run / "terminal-1.json")
    if saved != {"process_exit_code": 1, "event": terminal}:
        raise ValueError("Terminal artifacts disagree")
    allowed = {"receipt.json", "task.json", "stage.json", "audit.json", "calendar.sqlite", "final-state.json",
               "gateway-readiness-command.json", "gateway-readiness.stdout", "gateway-readiness.stderr", "gateway-readiness.json",
               "hermes-config.yaml", "profile-provisioning.json", "profile-publication.json", "profile.tar.gz",
               "server-before.json", "setup.log", "recovery-decision.json", "prompt-1.txt", "command-1.json",
               "events-1.jsonl", "stderr-1.log", "terminal-1.json", "timing-1.json", "turn-outcome-1.json",
               "answer-1.txt", "memory-samples.jsonl", "memory-summary.json"}
    # Versioned callers may allow already-validated passive protocol records and
    # an explicitly recorded native session.close. Default CLI behavior is unchanged.
    allowed.update(passive_artifacts)
    if any(p.relative_to(run).as_posix() not in allowed for p in run.rglob("*") if p.is_file()):
        raise ValueError("Unexpected artifacts: possible execution or follow-up")
    if (run / "answer-1.txt").read_bytes() or read(run / "audit.json") != []:
        raise ValueError("Answer or calendar operations exist")
    task = read(run / "task.json")
    if task != tasks[receipt["task"]]:
        raise ValueError("Task differs from frozen definition")
    with closing(sqlite3.connect((run / "calendar.sqlite").as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        state = [normalize(row) for row in db.execute("select * from events order by id")]
        if db.execute("select count(*) from audit").fetchone()[0]:
            raise ValueError("Calendar operations exist")
    if state != sorted(task["initial"], key=lambda e: e["id"]) or read(run / "final-state.json") != state:
        raise ValueError("Calendar changed")
    profile = Path(receipt["profile_home"]).resolve()
    if list(profile.rglob("request_dump_*.json")) or list((profile / "sessions").rglob("*.json*")):
        raise ValueError("Native model requests or session exports exist")
    with closing(sqlite3.connect((profile / "state.db").as_uri() + "?mode=ro", uri=True)) as db:
        counts = {t: db.execute('select count(*) from "' + t + '"').fetchone()[0]
                  for t in ("sessions", "messages", "session_model_usage", "session_admissions", "session_turn_leases")}
        if counts != {"sessions": 1, "messages": 0, "session_model_usage": 0, "session_admissions": 0, "session_turn_leases": 0}:
            raise ValueError("Native admission or execution evidence exists: " + str(counts))
        db.row_factory = sqlite3.Row
        session = dict(db.execute("select * from sessions").fetchone())
        if (session.get("end_reason") not in settled_end_reasons or not session.get("ended_at")
            or any(session.get(k) != 0 for k in ("message_count", "tool_call_count", "api_call_count", "input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens"))):
            raise ValueError("Native session is not a settled empty orphan")
    return {"identity": [receipt[k] for k in ("study_id", "task", "model", "repeat")],
            "native_counts": counts, "empty_orphan_session": session["id"], "calendar_audit_count": 0,
            "receipt_sha256": hashlib.sha256((run / "receipt.json").read_bytes()).hexdigest(),
            "scope": "Connection/session initialization failed before prompt admission; empty session retained, no model outcome replaced"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--gateway-check", required=True, type=Path, help="Successful post-maintenance readiness report directory")
    args = parser.parse_args()
    frozen = require_frozen()
    with model_runtime_lock(ROOT / ".cache/model-runtime.lock"):
        require_quiescent()
        from calendar_study.runner import binaries
        _, home, _, _ = binaries()
        profile = Path(read(args.run / "receipt.json")["profile_home"]).resolve()
        if profile.parent != (home / "profiles").resolve() or not profile.name.startswith("calendar-"):
            raise ValueError("Profile outside project installation")
        readiness = read(args.gateway_check / "gateway-readiness.json")
        from calendar_study.exposure import CALENDAR_NAMES
        revision = frozen["protocol"]["study"]["hermes_revision"]
        gateway = readiness.get("gateway", {})
        if (readiness.get("ready") is not True or readiness.get("model_requests") != 0
            or set(readiness.get("calendar_operations", [])) != CALENDAR_NAMES
            or gateway.get("state") != "ready" or gateway.get("client_code_sha") != revision
            or gateway.get("endpoint", {}).get("code_sha") != revision):
            raise ValueError("Successful no-inference gateway check required")
        check = inspect_connection_failure(args.run, protocol=frozen["protocol"])
        record = release_startup_slot(args.run, check, args.gateway_check)
        require_frozen()
    print(json.dumps({"released": record["original_receipt"], "model_requests": 0}, indent=2))


if __name__ == "__main__":
    main()
