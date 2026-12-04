"""Run one predeclared 12-case held-out pass through the existing common launcher.

The content/protocol lock is checked before any model action. This script
coordinates complete independent tasks, not the model's tools or decisions.
"""
import argparse
from datetime import datetime
import json
from pathlib import Path
import subprocess
import sys
import uuid

from run_pilot import read_local_settings, read_model_catalog, select_model, project_path, ROOT
from test_protocol import suite_catalog, require_test_lock


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model")
    parser.add_argument("--check-config", action="store_true")
    args = parser.parse_args()
    catalog = read_model_catalog()
    local = read_local_settings()
    model_id, _ = select_model(local, catalog, args.model)
    task_runs = project_path(local["runs_dir"])
    suite = suite_catalog()
    if args.check_config:
        print(json.dumps({"model": model_id, "case_order": suite["case_order"],
                          "freeze_required": True, "model_requests_sent": 0}, indent=2))
        return 0
    lock = require_test_lock()
    history = ROOT / ".cache/test-suites"
    # One planned primary pass; another attempt must be explicitly accounted for.
    previous = []
    if history.exists():
        previous = [p for p in history.glob("*/suite-run.json")
                    if json.loads(p.read_text()).get("model_id") == model_id]
    if previous:
        raise RuntimeError("A suite attempt already exists for this model. Review it before planning any recovery; failed attempts are not silently replaced.")
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]
    run = history / (model_id + "-" + stamp)
    run.mkdir(parents=True)
    report = {"suite_id": suite["suite_id"], "model_id": model_id, "status": "running",
              "generation_profile_id": lock["generation_profile_id"], "case_order": suite["case_order"],
              "started_at": datetime.now().astimezone().isoformat(), "cases": []}
    def save():
        (run / "suite-run.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    save()
    for case_id in suite["case_order"]:
        require_test_lock()
        command = [sys.executable, str(ROOT / "scripts/run_pilot.py"),
                   "--scenario", case_id, "--model", model_id]
        print(f"Test case {len(report['cases']) + 1}/12: {case_id} / {model_id}", flush=True)
        before = set(task_runs.glob(case_id + "-" + model_id + "-*")) if task_runs.exists() else set()
        try:
            result = subprocess.run(command, cwd=ROOT)
            code = result.returncode
        except KeyboardInterrupt:
            report["status"] = "interrupted"
            save()
            raise
        after = set(task_runs.glob(case_id + "-" + model_id + "-*")) if task_runs.exists() else set()
        created = sorted(after - before)
        complete_record = len(created) == 1 and (created[0] / "run-summary.json").is_file()
        report["cases"].append({"case_id": case_id, "launcher_exit_code": code,
                                "run_directory": str(created[0]) if len(created) == 1 else None,
                                "complete_run_record": complete_record})
        save()
        if code not in (0, 1) or not complete_record:
            report["status"] = "stopped_for_protocol_or_evidence_problem"
            save()
            return code if code not in (0, 1) else 2
    report.update(status="completed_pending_independent_review",
                  finished_at=datetime.now().astimezone().isoformat())
    save()
    print("All planned attempts saved. Exit codes alone are not final task scores. Review raw logs and semantic answers.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
