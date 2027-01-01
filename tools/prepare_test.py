"""Warm native Hermes without inference; optionally resolve a verified pre-turn failure.

Original failure evidence stays in place. Only a strictly verified startup failure
can have its receipt renamed, releasing its unexecuted slot in the frozen runner.
No completed/model-executed attempt can be released by this tool.
"""
from __future__ import annotations

import argparse
from contextlib import closing
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from calendar_study.protocol import LOCAL, read, require_frozen, save, study, source_fingerprint
from calendar_study.quiescence import require_quiescent
from calendar_study.readiness import wait_for_calendar_gateway
from calendar_study.runner import binaries, doctor
from calendar_study.runtime import model_runtime_lock
from calendar_study.store import normalize
from tools.gateway_maintenance import checked_profile, maintain_cold_gateway


def readiness_profile(home, receipts):
    """Use a finished profile, preferring one already served by the gateway."""
    profiles = [checked_profile(home, read(p)["profile_home"]) for p in receipts
                if read(p).get("profile_home") and read(p).get("status") == "finished"]
    available = [p for p in profiles if not (p / "gateway.parked").exists()]
    if not profiles:
        raise RuntimeError("No finished calendar profile available; use the explicit recovery workflow for a startup failure")
    return (available or profiles)[-1]


def inspect_startup_failure(run, *, root=LOCAL, protocol=None):
    """Fail closed on any evidence of admission, inference, or calendar execution."""
    root = Path(root).resolve()
    run = Path(run).resolve()
    if run.parent != root / "runs" or run.is_symlink():
        raise ValueError("Recovery requires an ordinary run directly inside calendar/runs")
    protocol = require_frozen()["protocol"] if protocol is None else protocol
    receipt = read(run / "receipt.json")
    identity = (receipt.get("study_id"), receipt.get("task"), receipt.get("model"), receipt.get("repeat"))
    config = protocol["study"]
    tasks = {task["id"]: task for task in protocol["tasks"] if task["split"] == "test"}
    if identity[0] != config["study_id"] or identity[1] not in tasks or identity[2] not in config["models"] or identity[3] not in range(1, config["repeats"] + 1):
        raise ValueError("Attempt identity is outside the frozen test")
    if receipt.get("status") != "technical_failure" or receipt.get("split") != "test" or receipt.get("sources") != protocol["sources"]:
        raise ValueError("Only current-source technical failures are eligible")
    if read(run / "stage.json") != {"stage": "gateway_readiness"}:
        raise ValueError("Failure did not stop at pre-inference gateway readiness")
    if receipt.get("session_id") or receipt.get("turn_outcomes") or any(receipt.get(k) != 0 for k in ("active_seconds", "observed_turn_wall_seconds")):
        raise ValueError("Receipt does not establish zero execution")
    allowed_files = {
        "receipt.json", "task.json", "stage.json", "audit.json", "calendar.sqlite", "final-state.json",
        "gateway-readiness-command.json", "gateway-readiness.stdout", "gateway-readiness.stderr",
        "hermes-config.yaml", "profile-provisioning.json", "profile-publication.json", "profile.tar.gz",
        "server-before.json", "setup.log", "recovery-decision.json",
    }
    unexpected = [str(p.relative_to(run)) for p in run.rglob("*") if p.is_file() and p.relative_to(run).as_posix() not in allowed_files]
    if unexpected:
        raise ValueError("Unexpected execution evidence; manual inspection required: " + str(unexpected))
    verdict = read(run / "gateway-readiness.stdout")
    if verdict.get("state") != "starting" or verdict.get("reason_code") != "deadline" or verdict.get("client_code_sha") != config["hermes_revision"]:
        raise ValueError("Not the reviewed native startup-deadline failure")
    task = read(run / "task.json")
    if task != tasks[identity[1]] or read(run / "audit.json") != []:
        raise ValueError("Task mismatch or observed calendar operations")
    with closing(sqlite3.connect((run / "calendar.sqlite").as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        state = [normalize(row) for row in db.execute("select * from events order by id")]
        audit_count = db.execute("select count(*) from audit").fetchone()[0]
    if audit_count or state != sorted(task["initial"], key=lambda event: event["id"]) or read(run / "final-state.json") != state:
        raise ValueError("Calendar differs from the original untouched task")
    profile = Path(receipt["profile_home"]).resolve()
    # Actual installation paths are checked in main; this pure check also supports fixtures.
    if list(profile.rglob("request_dump_*.json")) or list((profile / "sessions").rglob("*.json*")):
        raise ValueError("Native requests or session exports exist")
    with closing(sqlite3.connect((profile / "state.db").as_uri() + "?mode=ro", uri=True)) as db:
        counts = {table: db.execute('select count(*) from "' + table + '"').fetchone()[0]
                  for table in ("sessions", "messages", "session_model_usage", "session_admissions", "session_turn_leases")}
    if any(counts.values()):
        raise ValueError("Native state contains execution/admission evidence: " + str(counts))
    return {"identity": list(identity), "native_counts": counts, "calendar_audit_count": audit_count,
            "receipt_sha256": hashlib.sha256((run / "receipt.json").read_bytes()).hexdigest(),
            "scope": "Verified failure before any task prompt/admission; original evidence retained"}


def release_startup_slot(run, check, report_directory):
    """Keep the original receipt bytes, under an explicit infrastructure-only name."""
    run = Path(run)
    receipt = run / "receipt.json"
    destination = run / "receipt.preflight-failure.json"
    if destination.exists() or hashlib.sha256(receipt.read_bytes()).hexdigest() != check["receipt_sha256"]:
        raise ValueError("Receipt changed or recovery was already applied")
    record = {"recorded_at": datetime.now().astimezone().isoformat(), "decision": "release_unexecuted_test_slot",
              "review_method": "Automated fail-closed checks after explicit investigation; not a human task rating",
              "checks": check, "original_receipt": str(destination.resolve()),
              "gateway_check": str(Path(report_directory).resolve()),
              "model_requests": 0, "counts_as_model_attempt": False,
              "limitation": "Infrastructure incident remains separately visible; no model outcome was replaced"}
    save(run / "recovery-decision.json", record)
    receipt.rename(destination)
    save(Path(report_directory) / "recovery.json", record)
    return record


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--recover", type=Path, help="Reviewed startup-deadline run; no model-executed attempt is eligible")
    parser.add_argument("--dev",action="store_true",help="Warm the declared pending context amendment for dev only; cannot recover test attempts")
    parser.add_argument("--timeout", type=int, default=600, help="Preflight startup deadline, separate from model-turn budgets")
    args = parser.parse_args(argv)
    if not 30 <= args.timeout <= 900:
        parser.error("--timeout must be between 30 and 900 seconds")
    if args.dev:
        if args.recover:parser.error('--dev cannot release test attempts')
        pending=read(LOCAL/'pending-context-amendment.json')
        if study()['study_id']!='calendar-v2.1' or pending.get('sources')!=source_fingerprint():
            raise RuntimeError('Pending dev amendment differs from current sources')
        frozen=None
    else:frozen = require_frozen()
    _, home, executable, _ = binaries()
    doctor()
    with model_runtime_lock(ROOT / ".cache/model-runtime.lock"):
        require_quiescent(LOCAL)
        check = inspect_startup_failure(args.recover, protocol=frozen["protocol"]) if args.recover else None
        if args.recover:
            profile = Path(read(args.recover / "receipt.json")["profile_home"]).resolve()
        else:
            receipts = sorted((LOCAL / "runs").glob("*/receipt.json"), key=lambda p: p.parent.name)
            profile = readiness_profile(home, receipts)
        profile = checked_profile(home, profile)
        report_directory = LOCAL / "preflight" / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        env = os.environ.copy()
        env.update(HERMES_HOME=str(home), PYTHONIOENCODING="utf-8")
        cli = [str(executable), "-p", profile.name]
        print("Preparing native Hermes without inference; evidence: " + str(report_directory), flush=True)
        maintenance = maintain_cold_gateway(home, profile, LOCAL, report_directory)
        print("Gateway maintenance: " + maintenance["action"] +
              f"; archived routes={maintenance['archived_routes']}, parked profiles={maintenance['parked_profiles']}", flush=True)
        if (profile / "gateway.parked").exists():
            # The official lifecycle verb unparks/serves the selected readiness profile.
            result = subprocess.run(cli + ["gateway", "start"], cwd=ROOT, env=env,
                                    capture_output=True, timeout=args.timeout + 15)
            (report_directory / "gateway-start.stdout").write_bytes(result.stdout)
            (report_directory / "gateway-start.stderr").write_bytes(result.stderr)
            if result.returncode or (profile / "gateway.parked").exists():
                raise RuntimeError("Could not serve the parked readiness profile; see gateway-start output. No inference started.")
        try:
            wait_for_calendar_gateway(cli, env, profile, report_directory, timeout=args.timeout)
        except RuntimeError as error:
            # Keep the native verdict intact and point the operator to this attempt,
            # rather than returning only the runner's generic readiness exception.
            verdict_path = report_directory / "gateway-readiness.stdout"
            try:
                verdict = read(verdict_path) if verdict_path.exists() else {}
            except (ValueError, UnicodeError):
                verdict = {}
            save(report_directory / "preparation-failure.json", {
                "error": str(error), "gateway_verdict": verdict, "model_requests": 0,
                "maintenance": maintenance, "evidence": str(report_directory)})
            reason = verdict.get("reason_code", "unknown")
            raise RuntimeError(f"Gateway preparation failed ({reason}); no inference started. "
                               f"Evidence: {report_directory}. {error}") from error
        require_quiescent(LOCAL)
        if args.recover:
            check = inspect_startup_failure(args.recover, protocol=frozen["protocol"])
            release_startup_slot(args.recover, check, report_directory)
        if args.dev:
            if pending['sources']!=source_fingerprint():raise RuntimeError('Sources changed during preparation')
        else:require_frozen()
    print(json.dumps({"gateway_ready": True, "model_requests": 0,
                      "gateway_maintenance": maintenance,
                      "released_preflight_failure": str(args.recover) if args.recover else None,
                      "infrastructure_receipts": "calendar/runs/*/receipt.preflight-failure.json",
                      "next": "Run your planned dev/test command yourself"}, indent=2))


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, ValueError, sqlite3.Error, subprocess.TimeoutExpired) as error:
        print("Preparation stopped: " + str(error), file=sys.stderr)
        raise SystemExit(1)
