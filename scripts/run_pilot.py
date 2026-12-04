"""Run a selected dev case through the existing Hermes harness; this is not an agent.

Normal execution prepares the selected model and sends a local task.
--prepare-model only manages model memory. Inspection modes never load or query models.
"""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import uuid
import tomllib
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from scenario_protocol import render_fixture_templates, continue_clarification
from test_protocol import suite_catalog, require_test_lock, LOCK as TEST_LOCK, digest as protocol_digest

from runtime_capture import MemoryCapture, capture_model_inventory, collect_request_dumps, read_model_inventory, post_model_action, model_runtime_lock

ROOT = Path(__file__).resolve().parents[1]
LOCAL_CONFIG = ROOT / ".local/settings.toml"
MODELS_CONFIG = ROOT / "config/models.toml"
GENERATION_CONFIG = ROOT / "config/generation.toml"
EXPECTED_REVISION = "403e21026342e4fb5856fee10926213e10b9e678"
SCENARIOS = {
    "write_text_01": {"checker": "check_write_text.py", "requires_trace": False},
    "read_status_01": {"checker": "check_read_status.py", "requires_trace": True},
    "follow_reference_01": {"checker": "check_file_scenario.py", "requires_trace": True, "case_argument": True},
    "clarify_report_01": {"checker": "check_file_scenario.py", "requires_trace": True, "case_argument": True},
    "read_write_01": {"checker": "check_file_scenario.py", "requires_trace": True, "case_argument": True},
    "select_run_01": {"checker": "check_file_scenario.py", "requires_trace": True, "case_argument": True},
}


# This registry changes task data/checkers only; Hermes retains the same tools.
for _case in suite_catalog()["case_order"]:
    SCENARIOS[_case] = {"checker": "check_test_scenario.py", "requires_trace": True,
                        "case_argument": True, "split": "test"}


def save_json(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def project_path(value):
    """Resolve a machine setting without hard-coding a checkout location."""
    path = Path(value).expanduser()
    return (path if path.is_absolute() else ROOT / path).resolve()


def read_local_settings():
    """Read ignored settings; the shared template contains no personal paths."""
    if not LOCAL_CONFIG.is_file():
        raise FileNotFoundError(
            "Copy config/local.example.toml to .local/settings.toml and adapt it."
        )
    with LOCAL_CONFIG.open("rb") as handle:
        local = tomllib.load(handle)
    for key in ("base_url", "hermes_home", "hermes_source", "runs_dir"):
        if not isinstance(local.get(key), str) or not local[key].strip():
            raise ValueError(f"Local setting {key!r} must be a non-empty string.")
    endpoint = urlsplit(local["base_url"])
    if endpoint.scheme not in ("http", "https") or not endpoint.hostname:
        raise ValueError("base_url must be an HTTP(S) model-server URL.")
    if not isinstance(local.get("auto_switch_model", True), bool):
        raise ValueError("auto_switch_model must be true or false.")
    return local


def read_generation_profile():
    """Read the shared protocol; sampling is applied manually in the model server."""
    with GENERATION_CONFIG.open("rb") as handle:
        profile = tomllib.load(handle)
    if not profile.get("profile_id") or profile.get("application") != "bionic_per_model_defaults":
        raise ValueError("Invalid generation protocol identity or application mode.")
    if profile.get("reasoning_effort") != "none":
        raise ValueError("This comparison requires reasoning_effort=none for both models.")
    sampling, limits = profile["sampling"], profile["limits"]
    for key in ("temperature", "top_p", "top_k", "min_p", "repeat_penalty", "seed", "max_tokens"):
        if isinstance(sampling[key], bool) or not isinstance(sampling[key], (int, float)):
            raise ValueError(f"Sampling setting {key} must be numeric.")
    for key in ("context_length", "max_turns", "run_budget_seconds", "parallel_predictions"):
        if isinstance(limits[key], bool) or not isinstance(limits[key], int) or limits[key] <= 0:
            raise ValueError(f"Limit {key} must be a positive integer.")
    return profile


def read_model_catalog():
    """The shared catalog separates model identity from machine-specific settings."""
    with MODELS_CONFIG.open("rb") as handle:
        return tomllib.load(handle)


def select_model(local, catalog, override=None):
    model_id = override or local.get("model_id") or catalog["default_model"]
    if model_id not in catalog["models"]:
        raise ValueError(f"Unknown comparison model: {model_id!r}")
    return model_id, catalog["models"][model_id]


def sampling_acknowledged(local, model_id, generation):
    """An old/global acknowledgement must not apply to a different model."""
    if not isinstance(local.get("auto_switch_model", True), bool):
        raise ValueError("auto_switch_model must be true or false.")
    return local.get("server_generation_profiles", {}).get(model_id) == generation["profile_id"]


def find_model_descriptor(inventory, model_id, model):
    """Validate the downloaded model before any memory-management operation."""
    matches = [item for item in inventory.get("models", []) if item.get("key") == model_id]
    if len(matches) != 1:
        raise RuntimeError(f"Bionic must expose exactly one downloaded model with ID {model_id!r}.")
    selected = matches[0]
    if (selected.get("publisher") != model["publisher"]
            or selected.get("quantization", {}).get("name") != model["quantization"]
            or selected.get("architecture") != model["server_architecture"]):
        raise RuntimeError("The server model does not match the catalog publisher/quantization/architecture.")
    capabilities = selected.get("capabilities", {})
    options = capabilities.get("reasoning", {}).get("allowed_options", [])
    if not capabilities.get("trained_for_tool_use") or "off" not in options:
        raise RuntimeError("The server has not confirmed tool use and an off reasoning option for this model.")
    return selected


def require_model_instance(inventory, model_id, model, limits):
    """Check readiness without loading models or sending inference requests."""
    selected = find_model_descriptor(inventory, model_id, model)
    instances = selected.get("loaded_instances", [])
    if len(instances) != 1:
        raise RuntimeError(
            f"In Bionic, unload other LLMs and load {model_id} with context "
            f"{limits['context_length']} and one concurrent prediction. No task was started."
        )
    others = [item.get("key") for item in inventory.get("models", [])
              if item.get("type") == "llm" and item.get("key") != model_id
              and item.get("loaded_instances")]
    if others:
        raise RuntimeError(f"Unload other LLMs before the measurement: {others}")
    config = instances[0].get("config", {})
    if config.get("context_length") != limits["context_length"] or config.get("parallel") != limits["parallel_predictions"]:
        raise RuntimeError("Loaded context/concurrency differs from config/generation.toml. Reload with the requested settings.")
    return selected, instances[0]


def verify_model_file(local, model):
    """Hash the selected local GGUF before timing inference; do not download anything."""
    if not local.get("models_dir"):
        raise ValueError("Set models_dir in .local/settings.toml to the Bionic weights directory.")
    path = project_path(local["models_dir"]) / model["gguf_relative_path"]
    if not path.is_file() or path.stat().st_size != model["gguf_size_bytes"]:
        raise RuntimeError(f"Missing or unexpected GGUF file: {path}")
    with path.open("rb") as handle:
        digest = hashlib.file_digest(handle, "sha256").hexdigest()
    if digest != model["gguf_sha256"]:
        raise RuntimeError(f"Model hash differs from config/models.toml: {path}")
    return {"path": str(path), "size_bytes": path.stat().st_size, "sha256": digest,
            "scope": "On-disk GGUF verified; not a runtime proof of the loaded file or vision-projector placement."}


def build_chat_command(hermes_cli, model_id, fixture, prompt_path, max_turns):
    return hermes_cli + [
        "chat", "--cli", "--ignore-rules", "--oneshot",
        "--provider", "lmstudio", "--model", model_id, "--reasoning", "none",
        "--in", str(fixture), "--toolsets", "file",
        "--query-file", str(prompt_path),
        "--max-turns", str(max_turns), "--format", "stream-json",
    ]


def prepare_model_server(base_url, model_id, model, limits, managed_ids, log_path):
    """Reuse or load one project model; never send a generation request."""
    started = time.perf_counter()
    report = {"model_id": model_id, "started_at": datetime.now().astimezone().isoformat(),
              "actions": [], "reused_loaded_instance": False, "load_time_seconds": 0.0}
    try:
        inventory = read_model_inventory(base_url)
        report["before"] = inventory
        selected = find_model_descriptor(inventory, model_id, model)
        unknown = [item["key"] for item in inventory.get("models", [])
                   if item.get("type") == "llm" and item.get("loaded_instances")
                   and item.get("key") not in managed_ids]
        if unknown:
            raise RuntimeError(f"Other applications' LLMs are loaded: {unknown}. Unload them manually before this experiment.")
        instances = selected.get("loaded_instances", [])
        reuse = len(instances) == 1 and (
            instances[0].get("config", {}).get("context_length") == limits["context_length"]
            and instances[0].get("config", {}).get("parallel") == limits["parallel_predictions"]
        )
        for item in inventory.get("models", []):
            if item.get("type") != "llm" or item.get("key") not in managed_ids:
                continue
            if item["key"] == model_id and reuse:
                continue
            for instance in item.get("loaded_instances", []):
                action = {"operation": "unload", "model_id": item["key"], "instance_id": instance["id"]}
                report["actions"].append(action)
                print(f"Unloading project model: {item['key']}", flush=True)
                action["response"] = post_model_action(base_url, "unload", {"instance_id": instance["id"]})
                if action["response"].get("instance_id") != instance["id"]:
                    raise RuntimeError("Unexpected unload receipt; model loading was stopped.")
        if reuse:
            report["reused_loaded_instance"] = True
            print(f"Reusing loaded model: {model_id}", flush=True)
        else:
            print(f"Loading {model_id} into memory; this is not inference...", flush=True)
            action = {"operation": "load", "model_id": model_id}
            report["actions"].append(action)
            receipt = post_model_action(base_url, "load", {
                "model": model_id, "context_length": limits["context_length"], "echo_load_config": True,
            })
            action["response"] = receipt
            if receipt.get("status") != "loaded" or not receipt.get("instance_id"):
                raise RuntimeError("Bionic did not confirm a loaded model instance.")
            report["load_time_seconds"] = receipt.get("load_time_seconds")
        after = read_model_inventory(base_url)
        report["after"] = after
        _, instance = require_model_instance(after, model_id, model, limits)
        report.update(success=True, selected_instance_id=instance["id"])
        return report, after
    except Exception as error:
        report.update(success=False, error=str(error), failure_stage="model_preparation")
        raise RuntimeError(f"Model preparation failed: {error}. See {log_path}") from error
    finally:
        report["duration_seconds"] = time.perf_counter() - started
        report["finished_at"] = datetime.now().astimezone().isoformat()
        log_path.parent.mkdir(parents=True, exist_ok=True)
        save_json(log_path, report)


def build_checker_command(scenario_id, fixture, run):
    scenario = SCENARIOS[scenario_id]
    command = [sys.executable, str(ROOT / "checkers" / scenario["checker"]), str(fixture)]
    if scenario.get("case_argument"):
        command += ["--case", scenario_id]
    if scenario["requires_trace"]:
        command += ["--session", str(run / "session.jsonl"), "--events", str(run / "events.jsonl")]
    return command


def _main_unlocked(default_scenario):
    catalog = read_model_catalog()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", choices=tuple(SCENARIOS), default=default_scenario,
                        help="Select the dev case; wrappers provide a default.")
    parser.add_argument("--model", choices=tuple(catalog["models"]), help="Override the model selected in local settings.")
    parser.add_argument("--prepare-model", action="store_true", help="Switch/load the selected model only; no Hermes task or generation.")
    parser.add_argument("--check-server", action="store_true", help="Read model-server readiness without loading or querying a model.")
    parser.add_argument("--check-config", action="store_true",
                        help="Check settings and paths without running Hermes or a model.")
    args = parser.parse_args()
    scenario_id = args.scenario
    scenario = SCENARIOS[scenario_id]
    split = scenario.get("split", "dev")
    case = ROOT / "scenarios" / split / scenario_id
    if not (case / "initial").is_dir() or not (case / "request.txt").is_file():
        raise FileNotFoundError(f"Incomplete scenario: {case}")
    case_spec = json.loads((case / "case.json").read_text(encoding="utf-8")) if (case / "case.json").exists() else {}

    # 0. Read this machine's ignored configuration before creating a run.
    local = read_local_settings()
    generation = read_generation_profile()
    context_length = generation["limits"]["context_length"]
    max_turns = generation["limits"]["max_turns"]
    run_budget = generation["limits"]["run_budget_seconds"]
    model_id, model = select_model(local, catalog, args.model)
    generation_acknowledged = sampling_acknowledged(local, model_id, generation)
    hermes_home = project_path(local["hermes_home"])
    hermes_source = project_path(local["hermes_source"])
    hermes = (project_path(local["hermes_executable"])
              if local.get("hermes_executable")
              else hermes_home / "bin" / ("hermes.exe" if os.name == "nt" else "hermes"))
    runs_dir = project_path(local["runs_dir"])
    base_url = local["base_url"]
    if not hermes.is_file():
        raise FileNotFoundError(f"Hermes launcher not found: {hermes}")
    if not (hermes_source / ".git").exists():
        raise FileNotFoundError(f"Hermes source checkout not found: {hermes_source}")
    if args.check_config:
        print(json.dumps({
            "configuration": "valid",
            "scenario": f"{split}/{scenario_id}",
            "checker": scenario["checker"],
            "operator_continuation_required": (case_spec.get("kind") == "clarification" or bool(case_spec.get("dialogue"))),
            "model": model_id,
            "checkpoint": model["checkpoint"],
            "available_models": list(catalog["models"]),
            "reasoning_effort_requested": "none",
            "context_length": context_length,
            "generation_profile": generation,
            "server_defaults_manually_acknowledged": generation_acknowledged,
            "server_url": base_url,
            "hermes_present": True,
            "hermes_source_present": True,
            "model_requests_sent": 0,
            "automatic_model_switching": local.get("auto_switch_model", True),
        }, indent=2))
        return 0
    if args.check_server:
        selected, instance = require_model_instance(read_model_inventory(base_url), model_id, model, generation["limits"])
        print(json.dumps({"model": model_id, "instance": instance, "model_loaded_ready": True,
                          "generation_acknowledged": generation_acknowledged,
                          "reasoning_allowed_options": selected["capabilities"]["reasoning"]["allowed_options"],
                          "model_requests_sent": 0}, indent=2))
        return 0
    test_lock = None
    if split == "test" and not args.prepare_model:
        test_lock = require_test_lock()
    if not generation_acknowledged and not args.prepare_model:
        raise RuntimeError(
            "Apply config/generation.toml in Bionic first, then set "
            f"[server_generation_profiles] '{model_id}' = '{generation['profile_id']}' "
            "in .local/settings.toml. "
            "No model task was started."
        )
    print(f"Selected model: {model_id}. Verifying its local GGUF hash...", flush=True)
    artifact = verify_model_file(local, model)
    preparation = None
    if args.prepare_model or local.get("auto_switch_model", True):
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]
        preparation_log = ROOT / ".cache/preflight" / f"model-switch-{model_id}-{stamp}.json"
        print(f"Model preparation log: {preparation_log}", flush=True)
        preparation, inventory = prepare_model_server(
            base_url, model_id, model, generation["limits"],
            set(catalog["models"]) | {"qwen3-4b-instruct-2507"}, preparation_log)
    else:
        inventory = read_model_inventory(base_url)
    server_model, loaded_instance = require_model_instance(inventory, model_id, model, generation["limits"])
    if args.prepare_model:
        print(json.dumps({"model_id": model_id, "loaded_instance": loaded_instance,
                          "reused_loaded_instance": preparation["reused_loaded_instance"],
                          "preparation_log": str(preparation_log), "model_requests_sent": 0}, indent=2))
        return 0
    # 1. Prepare a fresh fixture and resolve the request template.
    split = scenario.get("split", "dev")
    case = ROOT / "scenarios" / split / scenario_id
    run_id = datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]
    run = runs_dir / f"{scenario_id}-{model_id}-{run_id}"
    run.mkdir(parents=True, exist_ok=False)
    fixture = (run / "fixture").resolve()
    shutil.copytree(case / "initial", fixture)
    render_fixture_templates(case, fixture)
    prompt = (case / "request.txt").read_text(encoding="utf-8").replace(
        "{fixture_dir}", fixture.as_posix()
    )
    (run / "prompt.txt").write_text(prompt, encoding="utf-8")
    save_json(run / "generation-profile.json", generation)
    save_json(run / "server-preflight.json", inventory)
    if preparation is not None:
        save_json(run / "model-preparation.json", preparation)
    print(f"Run directory: {run}", flush=True)
    print("Sampling: manually acknowledged Bionic defaults; not injected into API requests.", flush=True)
    print(f"Request: {prompt}", flush=True)

    # 2. Select the local environment and a helper for logged setup commands.
    env = os.environ.copy()
    env.update(HERMES_HOME=str(hermes_home), LM_BASE_URL=base_url, PYTHONIOENCODING="utf-8",
               HERMES_DUMP_REQUESTS="true", HERMES_DUMP_REQUEST_STDOUT="false")
    # This pin reads dump flags from the shared owner's process environment.
    # Its project default-home .env must enable them before the owner starts.
    setup_log = run / "setup.log"

    def setup_command(arguments):
        print("Setup: " + subprocess.list2cmdline(arguments), flush=True)
        result = subprocess.run(arguments, cwd=ROOT, env=env, capture_output=True)
        with setup_log.open("ab") as log:
            log.write(result.stdout + result.stderr)
        if result.returncode:
            raise RuntimeError(f"Setup failed (exit {result.returncode}); see {setup_log}")
        return result.stdout.decode("utf-8").strip()

    # 3. Check the source pin before starting model inference.
    revision = setup_command([
        "git", "-C", str(hermes_source), "rev-parse", "HEAD"
    ])
    if revision != EXPECTED_REVISION:
        raise RuntimeError(f"Unexpected Hermes revision: {revision}")

    # 4. Use a fresh official profile so independent attempts do not share memory/history.
    profile_name = "eval-" + uuid.uuid4().hex[:12]
    setup_command([str(hermes), "profile", "create", profile_name,
                   "--no-credentials", "--no-skills", "--no-alias"])
    hermes_cli = [str(hermes), "-p", profile_name]
    profile_home = Path(setup_command(hermes_cli + ["config", "path"]).splitlines()[-1]).parent
    if profile_home.resolve() != (hermes_home / "profiles" / profile_name).resolve():
        raise RuntimeError(f"Unexpected evaluation profile location: {profile_home}")
    settings = {
        "model.provider": "lmstudio",
        "model.default": model_id,
        "model.base_url": base_url,
        "model.context_length": str(context_length),
        "agent.run_budget_seconds": str(run_budget),
        "agent.reasoning_effort": "none",
        "auxiliary.title_generation.enabled": "false",
        "auxiliary.title_generation.model_upgrade_enabled": "false",
        "memory.memory_enabled": "false",
        "memory.user_profile_enabled": "false",
    }
    for key, value in settings.items():
        setup_command(hermes_cli + ["config", "set", key, value])

    # 5. Build the actual CLI arguments and record requested/reported conditions.
    command = build_chat_command(hermes_cli, model_id, fixture, run / "prompt.txt", max_turns)
    checker_command = build_checker_command(scenario_id, fixture, run)
    metadata = {
        "scenario": f"{split}/{scenario_id}",
        "checker_command": checker_command,
        "semantic_review_required": scenario["requires_trace"],
        "test_suite_id": test_lock["suite_id"] if test_lock else None,
        "test_protocol_lock_sha256": protocol_digest(TEST_LOCK) if test_lock else None,
        "scenario_specification": case_spec or None,
        "max_user_turns": 2 if (case_spec.get("kind") == "clarification" or case_spec.get("dialogue")) else 1,
        "limits_scope": "max_turns and run_budget apply per user turn; clarification allows at most two user turns",
        "human_wait_excluded_from_active_task_time": True,
        "comparison_pair": "qwen3.5-2b_vs_qwen3.5-4b",
        "model_id": model_id,
        "checkpoint": model["checkpoint"],
        "gguf_publisher_reported": model["publisher"],
        "quantization_reported": model["quantization"],
        "server_model_observed": server_model,
        "loaded_instance_observed": loaded_instance,
        "reasoning_effort_requested": "none",
        "model_catalog_entry": model,
        "model_file_revision": None,
        "model_file_sha256": artifact["sha256"],
        "model_artifact": artifact,
        "model_preparation_seconds": preparation["duration_seconds"] if preparation else None,
        "model_load_time_seconds": preparation["load_time_seconds"] if preparation else None,
        "reused_loaded_instance": preparation["reused_loaded_instance"] if preparation else None,
        "model_preparation_in_task_time": False,
        "hermes_revision": revision,
        "provider": "lmstudio",
        "base_url": base_url,
        "context_length_configured": context_length,
        "generation_profile_requested": generation,
        "server_defaults_manually_acknowledged": generation_acknowledged,
        "effective_sampling_verified": False,
        "generation_application": "Bionic per-model defaults; manual acknowledgement, not wire verification.",
        "server_app_reported": local.get("server_app_reported") or None,
        "runtime_engine_version": None,
        "runtime_engine_selection_reported": local.get("runtime_engine_selection_reported"),
        "gpu_reported": local.get("gpu_reported") or None,
        "gpu_offload_layers_requested": local.get("gpu_offload_layers_requested"),
        "runtime_placement_verified": False,
        "memory_measurement": "See memory-summary.json; whole-device/system sampled maxima.",
        "python": sys.version,
        "command": command,
        "installation_home": str(hermes_home),
        "profile_home": str(profile_home),
        "profile_name": profile_name,
        "request_dump_scope": "Shared project gateway process; enabled in default-home .env before startup.",
        "launcher_config_layout": "local-settings-v1",
        "state_policy": "Fresh official profile; no copied credentials/skills; memory and title generation disabled; new session; ignore-rules; explicit file toolset.",
        "run_budget_seconds_configured": run_budget,
    }
    save_json(run / "metadata.json", metadata)

    # 6. Run Hermes; this loop copies its output, not model/tool decisions.
    print("Starting the local Hermes pilot. JSON events follow.", flush=True)
    print(subprocess.list2cmdline(command), flush=True)
    capture_model_inventory(base_url, run / "server-before.json")
    started = datetime.now().astimezone().isoformat()
    with MemoryCapture(run) as measurement, (run / "events.jsonl").open("wb") as events, (run / "stderr.log").open("wb") as errors:
        with subprocess.Popen(command, cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=errors) as process:
            for line in process.stdout:
                events.write(line)
                events.flush()
                print(line.decode("utf-8", errors="replace"), end="", flush=True)
            harness_exit = process.wait()
    finished = datetime.now().astimezone().isoformat()
    capture_model_inventory(base_url, run / "server-after.json")

    # 7. Find the completed session and save its official export.
    session_id = None
    parsing_error = None
    try:
        records = [json.loads(line) for line in (run / "events.jsonl").read_text(
            encoding="utf-8-sig").splitlines() if line.strip()]
        results = [record for record in records if record.get("type") == "result"]
        if len(results) != 1:
            raise ValueError(f"Expected one terminal result, got {len(results)}")
        session_id = results[0].get("session_id") or None
    except (ValueError, UnicodeError) as error:
        parsing_error = str(error)

    export_exit = None
    if session_id:
        exported = subprocess.run(hermes_cli + [
            "sessions", "export", str(run / "session.jsonl"),
            "--session-id", session_id, "--redact"
        ], cwd=ROOT, env=env, capture_output=True)
        (run / "export.log").write_bytes(exported.stdout + exported.stderr)
        export_exit = exported.returncode

    active_seconds = (datetime.fromisoformat(finished) - datetime.fromisoformat(started)).total_seconds()
    if (case_spec.get("kind") == "clarification" or case_spec.get("dialogue")):
        # One predefined external-user continuation, not a replacement agent loop.
        continuation = continue_clarification(
            run, case_spec, hermes_cli, env, ROOT, base_url, session_id,
            harness_exit, export_exit)
        harness_exit = continuation["harness_exit"]
        export_exit = continuation["export_exit"]
        parsing_error = parsing_error or continuation["parsing_error"]
        active_seconds += continuation["additional_active_seconds"]
        finished = datetime.now().astimezone().isoformat()
        capture_model_inventory(base_url, run / "server-after.json")
        measurement.summary = json.loads((run / "memory-summary.json").read_text(encoding="utf-8"))

    # 8. Evaluate after export so read-only cases can check the complete tool results.
    checked = subprocess.run(checker_command, cwd=ROOT, env=env, capture_output=True)
    (run / "state-check.json").write_bytes(checked.stdout)
    (run / "checker-stderr.log").write_bytes(checked.stderr)
    print(checked.stdout.decode("utf-8", errors="replace"), flush=True)
    checker_output_error = None
    checker_report = {}
    try:
        checker_report = json.loads(checked.stdout.decode("utf-8-sig"))
    except (ValueError, UnicodeError) as error:
        checker_output_error = str(error)

    # 9. Copy official request dumps; a missing capture is a visible recording gap.
    request_capture = collect_request_dumps(profile_home, run, session_id)
    model_identity_verified = bool(request_capture["requests"]) and all(
        item["model"] == model_id for item in request_capture["requests"])
    nonthinking_request_verified = bool(request_capture["requests"]) and all(
        item["explicit_generation_settings"].get("reasoning_effort") == "none"
        for item in request_capture["requests"])
    report = {
        "scenario": f"{split}/{scenario_id}",
        "model_id": model_id,
        "checker_output_error": checker_output_error,
        "automatic_checks_passed": checker_report.get("automatic_pass", checker_report.get("state_pass")),
        "manual_semantic_review_status": checker_report.get("manual_review", {}).get("status"),
        "checker_evidence_errors": checker_report.get("evidence_errors", []),
        "request_models_match_selected": model_identity_verified,
        "nonthinking_request_verified": nonthinking_request_verified,
        "started_at": started, "finished_at": finished,
        "active_task_process_seconds": active_seconds,
        "task_process_window_includes_operator_wait": (case_spec.get("kind") == "clarification" or bool(case_spec.get("dialogue"))),
        "continuation_file": "continuation.json" if (case_spec.get("kind") == "clarification" or case_spec.get("dialogue")) else None,
        "harness_exit_code": harness_exit, "checker_exit_code": checked.returncode,
        "session_id": session_id, "export_exit_code": export_exit,
        "event_parsing_error": parsing_error,
        "request_dump_count": request_capture["request_count"],
        "request_capture_present": request_capture["request_count"] > 0,
        "memory_summary_file": "memory-summary.json",
        "memory_sample_count": measurement.summary["sample_count"],
        "profile_name": profile_name,
        "validated_pilot": False,
        "review_status": "Pending full call/result linkage and request/schema review.",
    }
    save_json(run / "run-summary.json", report)
    print(json.dumps(report, indent=2), flush=True)
    print(f"Logs saved in: {run}", flush=True)
    print("Review stderr.log on failure. Request dumps and sampled memory need review; state PASS alone is not a validated pilot.", flush=True)
    if not request_capture["request_count"]:
        print("Recording gap: no request dumps were collected. Do not retry blindly.", flush=True)
    if request_capture["request_count"] and not (model_identity_verified and nonthinking_request_verified):
        print("Recording gap: captured model/reasoning differs from the requested comparison settings.", flush=True)
    if checker_output_error or checked.returncode == 2:
        return 2
    if harness_exit or checked.returncode or export_exit != 0 or parsing_error:
        return 1
    # A successful task with missing request evidence is a recording failure.
    return 0 if model_identity_verified and nonthinking_request_verified and not request_capture["errors"] else 2


def main(default_scenario="write_text_01"):
    # Inspection modes never acquire a runtime lock, load weights or execute a task.
    if {"--check-config", "--check-server", "--help", "-h"} & set(sys.argv[1:]):
        return _main_unlocked(default_scenario)
    with model_runtime_lock(ROOT / ".cache/model-runtime.lock"):
        return _main_unlocked(default_scenario)


if __name__ == "__main__":
    sys.exit(main())
