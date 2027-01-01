"""Read the actual collection matrix and show the next gated action; no inference."""
from __future__ import annotations

import argparse
from datetime import datetime
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from calendar_study.protocol import LOCAL, read, save
from tools.confirmation import load_package

MODELS = ("qwen3.5-2b", "qwen3.5-4b")
CONDITIONS = ("direct", "control")


def collection_state(blueprint, receipts, locks):
    """Finished failures count as collected. Duplicate/unsettled slots block launches."""
    blocks, problems = [], []
    missing = []
    conditions = blueprint.get("display_conditions", CONDITIONS)
    launcher = blueprint.get("launcher", "tools\\confirmation.py")
    confirmation = {model: {"finished": 0, "planned": sum(r['model'] == model for r in blueprint['schedule'])} for model in MODELS}
    for condition in conditions:
        spec = blueprint["conditions"][condition]
        dev_tasks = [t["id"] for t in spec["snapshot"]["tasks"] if t["split"] == "dev"]
        for model in MODELS:
            count, reviewed = 0, 0
            for task in dev_tasks:
                matches = [r for r in receipts if (r.get("study_id"), r.get("model"), r.get("task"), r.get("repeat")) == (spec["study_id"], model, task, 1)]
                if not matches:
                    missing.append((condition, model))
                elif len(matches) != 1 or matches[0].get("status") != "finished":
                    problems.append({"condition": condition, "model": model, "task": task,
                                     "runs": [r["_run"] for r in matches]})
                else:
                    count += 1
                    reviewed += matches[0].get("_review_complete") is True
            blocks.append({"condition": condition, "model": model, "finished": count,
                           "planned": len(dev_tasks), "reviewed": reviewed})
    for row in blueprint["schedule"]:
        study_id = blueprint["conditions"][row["condition"]]["study_id"]
        matches = [r for r in receipts if (r.get("study_id"), r.get("model"), r.get("task"), r.get("repeat")) == (study_id, row["model"], row["task"], 1)]
        if matches and (len(matches) != 1 or matches[0].get("status") != "finished"):
            problems.append({"condition": row["condition"], "model": row["model"], "task": row["task"],
                             "runs": [r["_run"] for r in matches]})
        elif matches:
            confirmation[row["model"]]["finished"] += 1
    command = None
    if problems:
        stage, action = "inspect_recorded_work", "An unfinished or duplicate attempt needs inspection. Do not start another block."
    elif missing:
        condition, model = min(missing, key=lambda pair: (MODELS.index(pair[1]), list(conditions).index(pair[0])))
        stage, action = "collect_confirmation_dev", "Collect the remaining integration dev block."
        command = f'.\\.venv\\Scripts\\python.exe {launcher} dev --id {blueprint["registration"]["id"]} --condition {condition} --model {model}'
    elif not all(locks.get(c, False) for c in conditions):
        stage, action = "review_dev_and_freeze", "Review all conditions and freeze each one before confirmation."
    elif any(r["finished"] < r["planned"] for r in confirmation.values()):
        model = next(m for m in MODELS if confirmation[m]["finished"] < confirmation[m]["planned"])
        stage, action = "collect_confirmation", "Collect the paired confirmation block."
        command = f'.\\.venv\\Scripts\\python.exe {launcher} run --id {blueprint["registration"]["id"]} --model {model}'
    else:
        stage, action = "analyze_confirmation", "Review confirmation outcomes, compare gains/regressions and prepare the report."
    return {"stage": stage, "dev": blocks, "condition_locks_valid": locks,
            "confirmation": confirmation, "problems": problems, "next_action": action,
            "next_command": command, "model_requests": 0}


def inspect(identifier=None):
    active = LOCAL / 'confirmation/active-experiment.json'
    selection = read(active) if identifier is None and active.exists() else {}
    identifier = identifier or selection.get('id', 'calendar-confirm-tools-v1')
    if identifier.startswith('calendar-confirm-four-hypotheses-') or selection.get('kind') == 'interventions':
        from tools.interventions import load_package as load_interventions
        _, blueprint = load_interventions(identifier)
    elif identifier == 'calendar-confirm-schema-v1' or selection.get('kind') == 'factorial':
        from tools.factorial import load_package as load_factorial
        _, blueprint = load_factorial(identifier)
    else:
        _, blueprint = load_package(identifier)
    amendment = LOCAL / 'confirmation' / identifier / 'validator-amendment-v1/registration.json'
    if amendment.exists():
        from copy import deepcopy
        from tools.continue_interventions import load_amendment
        repaired = load_amendment()
        if repaired.get('offline_controls_passed') is not True:
            raise RuntimeError('Registered verifier repair lacks offline controls')
        blueprint = deepcopy(blueprint)
        blueprint['launcher'] = 'tools\\continue_interventions.py'
    scripted_user = LOCAL / 'confirmation' / identifier / 'scripted-user-v1/registration.json'
    if scripted_user.exists():
        from copy import deepcopy
        from tools.run_unattended import load_registration
        load_registration()
        blueprint = deepcopy(blueprint)
        blueprint['launcher'] = 'tools\\run_unattended.py'
    gateway_extension = LOCAL / 'confirmation' / identifier / 'gateway-init-v1/registration.json'
    if gateway_extension.exists():
        from copy import deepcopy
        from tools.run_resilient import load_registration as load_gateway_extension
        load_gateway_extension()
        blueprint = deepcopy(blueprint)
        blueprint['launcher'] = 'tools\\run_resilient.py'
    receipts = []
    for path in (LOCAL / "runs").glob("*/receipt.json"):
        r = read(path)
        grade = read(path.parent / "grade.json") if (path.parent / "grade.json").exists() else {}
        receipts.append({**r, "_run": str(path.parent), "_review_complete": grade.get("semantic_review") == "complete"})
    locks = {}
    for condition in blueprint.get('display_conditions', CONDITIONS):
        spec = blueprint["conditions"][condition]
        path = Path(spec["project"]) / ".local/confirmation.protocol.lock.json"
        locks[condition] = path.exists() and read(path).get("protocol") == spec["snapshot"]
    result = collection_state(blueprint, receipts, locks)
    baseline = [r for r in receipts if r.get("study_id") == "calendar-v2.1" and r.get("split") == "test"]
    result.update({"updated_at": datetime.now().astimezone().isoformat(), "study_id": "calendar-v2.1",
                   "confirmation_id": identifier, "baseline_finished": sum(r.get("status") == "finished" for r in baseline),
                   "baseline_planned": 240, "note": "Collected is not correct; reviewed model failures still count as collected."})
    analysis = ROOT / 'results/comparison-v1/manifest-final.json'
    if result['stage'] == 'analyze_confirmation' and analysis.exists():
        completed = read(analysis)
        artifacts = completed.get('artifacts_sha256', {})
        current = bool(artifacts) and all(
            (ROOT / name).is_file() and hashlib.sha256((ROOT / name).read_bytes()).hexdigest() == digest
            for name, digest in artifacts.items())
        if (completed.get('confirmation_id') == identifier and
                completed.get('status') == 'complete' and current):
            result.update(stage='analysis_complete', analysis_version=completed['version'],
                          analysis_manifest='results/comparison-v1/manifest-final.json',
                          next_action='Analysis is complete. Read docs/RESULTS.md.',
                          next_command=None)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="Print structured status")
    parser.add_argument("--id", help="Inspect a specific registered experiment instead of the active one")
    parser.add_argument("--write", action="store_true", help="Refresh private calendar/status.json")
    args = parser.parse_args(argv)
    result = inspect(args.id)
    if args.write:
        save(LOCAL / "status.json", result)
    if args.json:
        print(json.dumps(result, indent=2))
        return
    print(f"Baseline collected: {result['baseline_finished']}/{result['baseline_planned']}")
    for block in result["dev"]:
        print(f"Dev {block['condition']:7} {block['model']}: {block['finished']}/{block['planned']} collected; {block['reviewed']} reviewed")
    print("Frozen: " + ", ".join(f"{c}={v}" for c, v in result["condition_locks_valid"].items()))
    for model, row in result["confirmation"].items():
        print(f"Confirmation {model}: {row['finished']}/{row['planned']}")
    print("Next: " + result["next_action"])
    if result["problems"]:
        print(json.dumps(result["problems"], indent=2))
    if result["next_command"]:
        print(result["next_command"])


if __name__ == "__main__":
    main()
