"""Content/version lock and development readiness gate for the held-out suite.

No model is loaded or queried by this module. Readiness is established only from
reviewed, user-operated development runs under the exact current protocol.
"""
import hashlib
import json
from pathlib import Path
import sys
import tomllib

ROOT = Path(__file__).resolve().parents[1]
SUITE_DIR = ROOT / "scenarios/test"
LOCK = SUITE_DIR / "protocol.lock.json"
PROTOCOL_FILES = (
    "config/generation.toml", "config/models.toml",
    "scripts/run_pilot.py", "scripts/scenario_protocol.py", "scripts/runtime_capture.py",
    "scripts/test_protocol.py", "scripts/run_test_suite.py", "scripts/freeze_test_suite.py",
    "checkers/check_test_scenario.py", "checkers/check_file_scenario.py",
    "checkers/check_read_status.py", "checkers/snapshot.py",
)


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def digest(path):
    # All covered artifacts are UTF-8 text. Git's Windows newline conversion
    # must not silently turn a reproducible clone into a different task set.
    data = path.read_bytes()
    data.decode("utf-8")
    return hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest()


def suite_catalog():
    suite = read_json(SUITE_DIR / "suite.json")
    ids = suite["case_order"]
    if len(ids) != 12 or len(set(ids)) != 12 or set(ids) != {c["id"] for c in suite["cases"]}:
        raise ValueError("The fixed authored suite must contain twelve unique cases")
    if len({c["family"] for c in suite["cases"]}) != 12:
        raise ValueError("The suite must retain twelve declared task families")
    for case_id in ids:
        case = (SUITE_DIR / case_id).resolve()
        if not case.is_relative_to(SUITE_DIR.resolve()) or not (case / "initial").is_dir():
            raise ValueError("Invalid held-out case path")
        if read_json(case / "case.json")["split"] != "test":
            raise ValueError("Invalid split label")
    return suite


def snapshot_protocol():
    suite = suite_catalog()
    paths = [ROOT / name for name in PROTOCOL_FILES] + [SUITE_DIR / "suite.json"]
    for case_id in suite["case_order"]:
        paths += [p for p in (SUITE_DIR / case_id).rglob("*") if p.is_file()]
    return {p.relative_to(ROOT).as_posix(): digest(p) for p in sorted(paths)}


def require_test_lock():
    if not LOCK.is_file():
        raise RuntimeError("Held-out evaluation is locked: validate and review both 16k dev controls, then run Freeze test protocol. No test task started.")
    lock = read_json(LOCK)
    if lock.get("status") != "frozen":
        raise RuntimeError("The test protocol has not been frozen")
    current = snapshot_protocol()
    if current != lock.get("files"):
        changed = sorted(name for name in current.keys() | lock.get("files", {}).keys()
                         if current.get(name) != lock.get("files", {}).get(name))
        raise RuntimeError("Frozen task/protocol content changed: " + ", ".join(changed))
    return lock


def context_readiness():
    """Find one fully reviewed complex dev control per model at current settings."""
    sys.path.insert(0, str(ROOT / "checkers"))
    from check_file_scenario import check_case
    generation = tomllib.loads((ROOT / "config/generation.toml").read_text())
    models = tomllib.loads((ROOT / "config/models.toml").read_text())["models"]
    gates, evidence = {}, []
    for model_id in models:
        candidates = sorted((ROOT / ".cache/runs").glob("select_run_01-" + model_id + "-*"), reverse=True)
        for run in candidates:
            try:
                meta = read_json(run / "metadata.json")
                summary = read_json(run / "run-summary.json")
                review = read_json(run / "review.json")
                observed = review.get("observation", review)
                if meta["generation_profile_requested"] != generation or type(observed.get("task_pass")) is not bool:
                    continue
                if any(summary[k] != 0 for k in ("harness_exit_code", "export_exit_code")) or summary["checker_exit_code"] not in (0, 1):
                    continue
                fresh = check_case("select_run_01", run / "fixture", run / "session.jsonl", run / "events.jsonl")
                # This is an infrastructure/context gate, not a demand that the
                # smaller model solve the task. Preserve genuine model mistakes.
                needed = ("call_result_linkage_complete", "events_match_export",
                          "terminal_execution_succeeded", "final_answer_present")
                if fresh["evidence_errors"] or not all(fresh["trace_checks"].get(k) is True for k in needed):
                    continue
                if meta["model_file_sha256"] != models[model_id]["gguf_sha256"]:
                    continue
                requests = [read_json(p) for p in (run / "requests").glob("*.json")]
                if not requests or not all(q["request"]["body"]["model"] == model_id
                        and q["request"]["body"].get("reasoning_effort") == "none"
                        and q["request"]["url"] == meta["base_url"].rstrip("/") + "/chat/completions"
                        for q in requests):
                    continue
                for filename in ("server-before.json", "server-after.json"):
                    loaded = [(m, i) for m in read_json(run / filename)["response"]["models"]
                              if m["type"] == "llm" for i in m.get("loaded_instances", [])]
                    if not (len(loaded) == 1 and loaded[0][0]["key"] == model_id
                            and loaded[0][1]["config"]["context_length"] == generation["limits"]["context_length"]
                            and loaded[0][1]["config"]["parallel"] == 1):
                        raise ValueError("Wrong loaded control context")
                memory = read_json(run / "memory-summary.json")
                if memory["sample_count"] < 1 or memory["errors"]:
                    continue
                gates[model_id] = {"model_id": model_id, "context_length": generation["limits"]["context_length"],
                                  "metadata_sha256": digest(run / "metadata.json"),
                                  "review_sha256": digest(run / "review.json"),
                                  "tool_trace_and_completion_verified": True, "independent_review_completed": True,
                                  "dev_task_pass": observed["task_pass"]}
                evidence.append({"gpu": memory["gpus"][0]["uuid"], "engine": meta["runtime_engine_selection_reported"],
                                 "app": meta["server_app_reported"], "pin": meta["hermes_revision"]})
                break
            except (OSError, ValueError, KeyError, TypeError):
                continue
    comparable = len(evidence) == len(models) and all(e == evidence[0] for e in evidence)
    return {"ready": len(gates) == len(models) and comparable, "profile_id": generation["profile_id"],
            "context_length_requested": generation["limits"]["context_length"], "gates": gates,
            "missing_models": sorted(set(models) - set(gates)), "same_recorded_platform": comparable,
            "instruction": "Run Context control 2B and 4B, then review their logs/answers. Existing 8k results are retained; they cannot satisfy this new gate."}
