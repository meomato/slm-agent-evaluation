"""Run one existing Hermes dev case from PyCharm; this file is not an agent.

Normal execution sends a local model request. --check-config only validates local settings.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import uuid
import tomllib
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
LOCAL_CONFIG = ROOT / ".local/settings.toml"
MODEL = "qwen3-4b-instruct-2507"
CONTEXT_LENGTH = 8192
EXPECTED_REVISION = "403e21026342e4fb5856fee10926213e10b9e678"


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
    return local


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check-config", action="store_true",
                        help="Check settings and paths without running Hermes or a model.")
    args = parser.parse_args()

    # 0. Read this machine's ignored configuration before creating a run.
    local = read_local_settings()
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
            "model": MODEL,
            "context_length": CONTEXT_LENGTH,
            "server_url": base_url,
            "hermes_present": True,
            "hermes_source_present": True,
            "model_requests_sent": 0,
        }, indent=2))
        return 0
    # 1. Prepare a fresh fixture and resolve the request template.
    case = ROOT / "scenarios/dev/write_text_01"
    run_id = datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]
    run = runs_dir / f"write_text_01-{run_id}"
    run.mkdir(parents=True, exist_ok=False)
    fixture = run / "fixture"
    shutil.copytree(case / "initial", fixture)
    prompt = (case / "request.txt").read_text(encoding="utf-8").replace(
        "{fixture_dir}", fixture.as_posix()
    )
    (run / "prompt.txt").write_text(prompt, encoding="utf-8")
    print(f"Run directory: {run}", flush=True)
    print(f"Request: {prompt}", flush=True)

    # 2. Select the local environment and a helper for logged setup commands.
    env = os.environ.copy()
    env.update(HERMES_HOME=str(hermes_home), LM_BASE_URL=base_url, PYTHONIOENCODING="utf-8")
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

    # 4. Apply official configuration commands; the Hermes source stays unchanged.
    settings = {
        "model.provider": "lmstudio",
        "model.default": MODEL,
        "model.base_url": base_url,
        "model.context_length": str(CONTEXT_LENGTH),
        "agent.run_budget_seconds": "180",
    }
    for key, value in settings.items():
        setup_command([str(hermes), "config", "set", key, value])

    # 5. Build the actual CLI arguments and record requested/reported conditions.
    command = [
        str(hermes), "chat", "--cli", "--ignore-rules", "--oneshot",
        "--provider", "lmstudio", "--model", MODEL,
        "--in", str(fixture), "--toolsets", "file",
        "--query-file", str(run / "prompt.txt"),
        "--max-turns", "6", "--format", "stream-json",
    ]
    metadata = {
        "scenario": "dev/write_text_01",
        "model_id": MODEL,
        "checkpoint": "Qwen/Qwen3-4B-Instruct-2507",
        "gguf_publisher_reported": "unsloth",
        "quantization_reported": "Q4_K_M",
        "model_file_revision": None,
        "model_file_sha256": None,
        "hermes_revision": revision,
        "provider": "lmstudio",
        "base_url": base_url,
        "context_length_configured": CONTEXT_LENGTH,
        "server_app_reported": local.get("server_app_reported") or None,
        "runtime_engine_version": None,
        "gpu_reported": local.get("gpu_reported") or None,
        "gpu_offload_layers_requested": local.get("gpu_offload_layers_requested"),
        "runtime_placement_verified": False,
        "memory_measurement": None,
        "python": sys.version,
        "command": command,
        "profile_home": str(hermes_home),
        "launcher_config_layout": "local-settings-v1",
        "state_policy": "New session; ignore-rules; explicit file toolset; project profile reused.",
        "run_budget_seconds_configured": 180,
    }
    save_json(run / "metadata.json", metadata)

    # 6. Run Hermes; this loop copies its output, not model/tool decisions.
    print("Starting the local Hermes pilot. JSON events follow.", flush=True)
    print(subprocess.list2cmdline(command), flush=True)
    started = datetime.now().astimezone().isoformat()
    with (run / "events.jsonl").open("wb") as events, (run / "stderr.log").open("wb") as errors:
        with subprocess.Popen(command, cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=errors) as process:
            for line in process.stdout:
                events.write(line)
                events.flush()
                print(line.decode("utf-8", errors="replace"), end="", flush=True)
            harness_exit = process.wait()
    finished = datetime.now().astimezone().isoformat()

    # 7. Check actual files using a separate evaluator process after Hermes exits.
    checked = subprocess.run(
        [sys.executable, str(ROOT / "checkers/check_write_text.py"), str(fixture)],
        cwd=ROOT, env=env, capture_output=True
    )
    (run / "state-check.json").write_bytes(checked.stdout)
    (run / "checker-stderr.log").write_bytes(checked.stderr)
    print(checked.stdout.decode("utf-8", errors="replace"), flush=True)

    # 8. Find the completed session and save its official export.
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
        exported = subprocess.run([
            str(hermes), "sessions", "export", str(run / "session.jsonl"),
            "--session-id", session_id, "--redact"
        ], cwd=ROOT, env=env, capture_output=True)
        (run / "export.log").write_bytes(exported.stdout + exported.stderr)
        export_exit = exported.returncode

    # 9. Summarize process outcomes; full trace review remains a separate step.
    report = {
        "started_at": started, "finished_at": finished,
        "harness_exit_code": harness_exit, "checker_exit_code": checked.returncode,
        "session_id": session_id, "export_exit_code": export_exit,
        "event_parsing_error": parsing_error,
        "validated_pilot": False,
        "review_status": "Pending full call/result linkage and request/schema review.",
    }
    save_json(run / "run-summary.json", report)
    print(json.dumps(report, indent=2), flush=True)
    print(f"Logs saved in: {run}", flush=True)
    print("Review stderr.log if the harness failed. State PASS alone is not a validated pilot.", flush=True)
    return 0 if harness_exit == 0 and checked.returncode == 0 and export_exit == 0 and not parsing_error else 1


if __name__ == "__main__":
    sys.exit(main())
