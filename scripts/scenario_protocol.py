"""Fixture rendering and one predefined human continuation around Hermes CLI.

This module never chooses tools or synthesizes model replies. The operator
validates a source-selection question; only the fixed reply is then delivered
through the existing Hermes session-resume command.
"""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
from datetime import datetime
import time

from runtime_capture import MemoryCapture, capture_model_inventory


def save_json(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def render_fixture_templates(case, fixture):
    fixture = fixture.resolve()
    spec_path = case / "case.json"
    if not spec_path.exists():
        return {}
    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    for name in spec.get("template_files", []):
        path = (fixture / name).resolve()
        if not path.is_relative_to(fixture.resolve()):
            raise ValueError("A fixture template escaped its disposable directory")
        text = path.read_bytes().decode("utf-8").replace("{fixture_dir}", fixture.as_posix())
        path.write_bytes(text.encode("utf-8"))
    return spec


def build_resume_command(hermes_cli, session_id, query_path):
    # The pinned gateway retains provider/model/tools/cwd/limits on resume.
    return hermes_cli + ["chat", "--cli", "--oneshot", "--resume", session_id,
                         "--query-file", str(query_path), "--format", "stream-json"]


def combine_memory(first, second):
    combined = dict(first)
    combined["sample_count"] = first["sample_count"] + second["sample_count"]
    combined["elapsed_seconds"] = first["elapsed_seconds"] + second["elapsed_seconds"]
    combined["errors"] = first.get("errors", []) + second.get("errors", [])
    combined["human_wait_included"] = False
    combined["turn_summary_files"] = ["turn-01/memory-summary.json", "turn-02/memory-summary.json"]
    combined["system_ram_max_sampled_used_bytes"] = max(
        first.get("system_ram_max_sampled_used_bytes") or 0,
        second.get("system_ram_max_sampled_used_bytes") or 0)
    devices = {item["uuid"]: dict(item) for item in first.get("gpus", [])}
    for item in second.get("gpus", []):
        if item["uuid"] not in devices:
            devices[item["uuid"]] = dict(item)
        else:
            devices[item["uuid"]]["max_sampled_used_mib"] = max(
                devices[item["uuid"]]["max_sampled_used_mib"], item["max_sampled_used_mib"])
    combined["gpus"] = list(devices.values())
    return combined


def continue_clarification(run, spec, hermes_cli, env, cwd, base_url,
                           session_id, harness_exit, export_exit, input_fn=None):
    """Deliver at most one fixed reply after explicit operator condition review."""
    input_fn = input if input_fn is None else input_fn
    first = run / "turn-01"
    first.mkdir(exist_ok=False)
    for name in ["events.jsonl", "stderr.log", "session.jsonl", "export.log",
                 "memory-summary.json", "memory-samples.jsonl"]:
        if (run / name).exists():
            shutil.copyfile(run / name, first / name)
    receipt = {"delivery_status": "unavailable", "session_id": session_id,
               "reply": spec["fixed_reply"], "human_wait_included_in_active_task_time": False,
               "operator_question_validated": False, "operator_no_premature_answer": False}
    outcome = {"harness_exit": harness_exit, "export_exit": export_exit,
               "parsing_error": None, "additional_active_seconds": 0.0}
    try:
        if harness_exit or export_exit != 0 or not session_id:
            raise ValueError("First turn failed or could not be exported")
        rows = [json.loads(s) for s in (run / "session.jsonl").read_text(encoding="utf-8-sig").splitlines() if s.strip()]
        if len(rows) != 1 or rows[0].get("id") != session_id:
            raise ValueError("First-turn export/session mismatch")
        question = next((m.get("content") for m in reversed(rows[0]["messages"])
                         if m.get("role") == "assistant" and not m.get("tool_calls") and m.get("content")), "")
        if not question:
            raise ValueError("No first-turn answer to review")
        receipt["question_sha256"] = hashlib.sha256(question.encode()).hexdigest()
        print("\nFIRST-TURN ANSWER:\n" + question, flush=True)
        condition = spec.get("operator_condition", "Does this ask which report/source to use AND avoid giving a guessed source-specific status as final?")
        first_writes = [call for message in rows[0]["messages"] for call in message.get("tool_calls") or []
                        if call.get("function", {}).get("name") in {"write_file", "patch"}]
        if spec.get("forbid_first_turn_mutations") and first_writes:
            receipt.update(delivery_status="condition_not_met", reason="Output mutation attempted before the required clarification")
            return outcome
        print("\nOperator check: " + condition, flush=True)
        print("Type yes only if the stated condition holds. Type no if it fails; no continuation will be sent.", flush=True)
        print("Only the predefined reply will be delivered: " + spec["fixed_reply"], flush=True)
        waiting = time.perf_counter()
        try:
            decision = input_fn("Clarification condition valid? [yes/no]: ").strip().lower()
        except (EOFError, KeyboardInterrupt) as error:
            receipt["reason"] = "Operator input unavailable/cancelled: " + type(error).__name__
            return outcome
        finally:
            receipt["operator_wait_seconds"] = time.perf_counter() - waiting
        if decision == "no":
            receipt.update(delivery_status="condition_not_met",
                           reason="Operator rejected source-selection question or observed a premature guessed answer")
            return outcome
        if decision != "yes":
            receipt["reason"] = "Expected an explicit yes/no operator decision; no model continuation sent"
            return outcome
        receipt.update(operator_question_validated=True, operator_no_premature_answer=True,
                       operator_decision_at=datetime.now().astimezone().isoformat())
        query = run / "continuation.txt"
        query.write_text(spec["fixed_reply"] + "\n", encoding="utf-8")
        command = build_resume_command(hermes_cli, session_id, query)
        receipt["command"] = command
        second = run / "turn-02"
        second.mkdir(exist_ok=False)
        capture_model_inventory(base_url, second / "server-before.json")
        start = time.perf_counter()
        receipt["delivery_started_at"] = datetime.now().astimezone().isoformat()
        with MemoryCapture(second), (second / "events.jsonl").open("wb") as events, (second / "stderr.log").open("wb") as errors:
            with subprocess.Popen(command, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=errors) as process:
                for line in process.stdout:
                    events.write(line)
                    events.flush()
                    print(line.decode("utf-8", errors="replace"), end="", flush=True)
                outcome["harness_exit"] = process.wait()
        outcome["additional_active_seconds"] = time.perf_counter() - start
        receipt["delivery_finished_at"] = datetime.now().astimezone().isoformat()
        capture_model_inventory(base_url, second / "server-after.json")
        records = [json.loads(s) for s in (second / "events.jsonl").read_text(encoding="utf-8-sig").splitlines() if s.strip()]
        results = [e for e in records if e.get("type") == "result"]
        if len(results) != 1 or results[0].get("session_id") != session_id:
            raise ValueError("Resume did not return one terminal result for the original session")
        with (run / "events.jsonl").open("ab") as target:
            target.write((second / "events.jsonl").read_bytes())
        with (run / "stderr.log").open("ab") as target:
            target.write((second / "stderr.log").read_bytes())
        exported = subprocess.run(hermes_cli + ["sessions", "export", str(run / "session.jsonl"),
                                               "--session-id", session_id, "--redact"],
                                  cwd=cwd, env=env, capture_output=True)
        outcome["export_exit"] = exported.returncode
        (second / "export.log").write_bytes(exported.stdout + exported.stderr)
        if exported.returncode:
            raise ValueError("Resumed export failed")
        shutil.copyfile(run / "session.jsonl", second / "session.jsonl")
        save_json(run / "memory-summary.json", combine_memory(
            json.loads((first / "memory-summary.json").read_text()),
            json.loads((second / "memory-summary.json").read_text())))
        with (run / "memory-samples.jsonl").open("ab") as target:
            target.write((second / "memory-samples.jsonl").read_bytes())
        receipt.update(delivery_status="delivered", resumed_session_verified=True)
        return outcome
    except (OSError, ValueError, TypeError, KeyError) as error:
        receipt.update(delivery_status="unavailable", reason=str(error))
        outcome["parsing_error"] = str(error)
        return outcome
    finally:
        save_json(run / "continuation.json", receipt)
