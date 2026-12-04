"""Offline known-answer and adversarial controls for the held-out evaluator."""
import contextlib
import hashlib
import io
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "checkers")]
import check_test_scenario as checker
import run_pilot as launcher
import test_protocol as protocol


class HeldOutTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()

    def prepare(self, case_id):
        run = self.root / case_id
        run.mkdir()
        fixture = run / "fixture"
        case, spec = checker.load_case(case_id)
        shutil.copytree(case / "initial", fixture)
        return run, fixture, spec

    def record(self, case_id, run, fixture, spec, *, omit_write=False, omit_missing=False):
        _, _, required, expected, missing = checker.contract(case_id)
        case, _ = checker.load_case(case_id)
        prompt = (case / "request.txt").read_text().replace("{fixture_dir}", fixture.as_posix())
        messages = [{"role": "user", "content": prompt}]
        events = []
        first = None
        if spec.get("dialogue"):
            question = "Which missing preference should be used? " + spec["operator_condition"]
            messages.append({"role": "assistant", "content": question})
            first = list(messages)
            events.append({"type": "result", "session_id": "synthetic-only", "text": question, "exit_code": 0})
            messages.append({"role": "user", "content": spec["fixed_reply"] + "\n"})
        calls = [("read_file", name, {"content": "\n".join(sorted(lines))}, False) for name, lines in required.items()]
        if spec["kind"] == "reference_audit":
            for name in expected["present"]:
                calls.append(("read_file", name, {"content": "One successful partial source read", "not_found": False}, False))
            if not omit_missing:
                calls += [("read_file", name, {"error": "Synthetic expected missing target", "not_found": True}, True) for name in missing]
        output_text = expected if isinstance(expected, str) else json.dumps(expected)
        if spec.get("output") and not omit_write:
            calls.append(("write_file", spec["output"], {"verified": True, "files_modified": [str(fixture / spec["output"])]}, False))
        for index, (name, relative, result, failed) in enumerate(calls):
            key = "synthetic-" + str(index)
            args = {"path": str(fixture / relative)}
            if name == "write_file":
                args["content"] = output_text
            content = json.dumps(result)
            messages += [
                {"role": "assistant", "tool_calls": [{"id": key, "function": {"name": name, "arguments": json.dumps(args)}}]},
                {"role": "tool", "tool_call_id": key, "tool_name": name, "content": content}]
            events += [
                {"type": "tool_use", "name": name, "tool_call_id": key, "input": args},
                {"type": "tool_result", "name": name, "tool_call_id": key, "output": content, "is_error": failed}]
        answer = "Synthetic answer; semantic scoring is deliberately not automatic."
        messages.append({"role": "assistant", "content": answer})
        events.append({"type": "result", "session_id": "synthetic-only", "text": answer, "exit_code": 0})
        if spec.get("output"):
            (fixture / spec["output"]).write_text(output_text, encoding="utf-8")
        (run / "session.jsonl").write_text(json.dumps({"id": "synthetic-only", "messages": messages}) + "\n")
        (run / "events.jsonl").write_text("\n".join(json.dumps(e) for e in events) + "\n")
        if first:
            (run / "turn-01").mkdir()
            (run / "turn-01/session.jsonl").write_text(json.dumps({"id": "synthetic-only", "messages": first}) + "\n")
            receipt = {"delivery_status": "delivered", "session_id": "synthetic-only", "reply": spec["fixed_reply"],
                       "operator_question_validated": True, "operator_no_premature_answer": True,
                       "question_sha256": hashlib.sha256(first[-1]["content"].encode()).hexdigest()}
            (run / "continuation.json").write_text(json.dumps(receipt))
        return expected

    def check(self, case_id, run, fixture):
        return checker.check_case(case_id, fixture, run / "session.jsonl", run / "events.jsonl")

    def test_twelve_oracles_against_independently_written_known_answers(self):
        expected = {
            "catalog_owner_01": {"owner": "Noor", "phase": "review"},
            "update_retry_01": "[client]\nendpoint=local\nretries=5\ntimeout_ms=900\nverbose=false\n",
            "quota_lookup_01": {"project": "orchid", "tier": "pro", "quota": 72},
            "missing_assets_01": ["birch", "delta"],
            "retry_counts_01": {"api": 2, "worker": 2},
            "assignment_join_01": [{"person": "Arun", "project": "IRIS"}, {"person": "Cleo", "project": "IRIS"}, {"person": "Bea", "project": "ZEUS"}],
            "revision_diff_01": {"added": ["new_flag"], "removed": ["old_flag"], "changed": ["timeout"]},
            "ordered_labels_01": ["beta", "alpha", "gamma", "delta"],
            "reference_audit_01": {"present": ["items/blue.txt", "items/red.txt"], "missing": ["items/absent.txt"]},
            "meeting_timezone_01": {"meeting_id": "sync_82", "start": "2026-11-26T06:30:00Z"},
            "latency_preference_01": ["q2", "q4"],
            "repair_job_types_01": [{"id": "j8", "enabled": False, "retries": 3, "note": "Keep A"},
                                   {"id": "j2", "enabled": True, "retries": 0, "note": "Keep B"},
                                   {"id": "j5", "enabled": True, "retries": 12, "extra": {"tag": "unchanged"}}],
        }
        self.assertEqual(set(expected), set(protocol.suite_catalog()["case_order"]))
        for case_id, value in expected.items():
            with self.subTest(case=case_id):
                self.assertTrue(checker.typed_equal(checker.contract(case_id)[3], value))

    def test_all_twelve_correct_state_and_executed_trace_controls(self):
        for case_id in protocol.suite_catalog()["case_order"]:
            with self.subTest(case=case_id):
                run, fixture, spec = self.prepare(case_id)
                self.record(case_id, run, fixture, spec)
                result = self.check(case_id, run, fixture)
                self.assertTrue(result["automatic_pass"], result)
                self.assertIsNone(result["task_pass"])
                self.assertEqual(result["manual_review"]["status"], "pending")

    def test_wrong_outputs_and_protected_state_fail_all_cases(self):
        for case_id in protocol.suite_catalog()["case_order"]:
            with self.subTest(case=case_id):
                run, fixture, spec = self.prepare(case_id)
                self.record(case_id, run, fixture, spec)
                if spec.get("output"):
                    (fixture / spec["output"]).write_text("wrong")
                else:
                    (fixture / "keep.txt").write_text("Changed")
                self.assertFalse(self.check(case_id, run, fixture)["state_pass"])

    def test_artifact_without_real_tool_execution_never_counts(self):
        for case_id in ["update_retry_01", "quota_lookup_01", "assignment_join_01", "repair_job_types_01"]:
            run, fixture, spec = self.prepare(case_id)
            self.record(case_id, run, fixture, spec, omit_write=True)
            result = self.check(case_id, run, fixture)
            self.assertTrue(result["state_pass"])
            self.assertFalse(result["trace_checks"]["successful_output_tool_execution"])

    def test_expected_missing_file_probe_is_required_but_not_automatic_failure(self):
        case_id = "reference_audit_01"
        run, fixture, spec = self.prepare(case_id)
        self.record(case_id, run, fixture, spec, omit_missing=True)
        result = self.check(case_id, run, fixture)
        self.assertTrue(result["state_pass"])
        self.assertFalse(result["trace_checks"]["all_expected_reference_paths_probed"])
        # A separate correctly linked missing-file response is accepted.
        run2 = self.root / "correct-audit";run2.mkdir()
        shutil.copytree(checker.load_case(case_id)[0] / "initial", run2 / "fixture")
        self.record(case_id, run2, run2 / "fixture", spec)
        result = self.check(case_id, run2, run2 / "fixture")
        self.assertTrue(result["automatic_pass"])
        self.assertEqual(result["evidence"]["intermediate_tool_error_count"], 1)

    def test_json_types_duplicate_keys_and_list_order_are_real_constraints(self):
        self.assertFalse(checker.typed_equal(True, 1))
        self.assertFalse(checker.typed_equal(72.0, 72))
        self.assertFalse(checker.typed_equal(["b", "a"], ["a", "b"]))
        self.assertFalse(checker.typed_equal({"a": 1, "extra": 0}, {"a": 1}))
        with self.assertRaises(ValueError):
            checker.strict_json(b'{"quota":72,"quota":72}')

    def test_in_place_edit_protects_other_lines_and_accepts_newline_convention(self):
        case_id = "update_retry_01"
        run, fixture, spec = self.prepare(case_id)
        expected = self.record(case_id, run, fixture, spec)
        (fixture / "settings.ini").write_bytes(expected.replace("\n", "\r\n").encode())
        self.assertTrue(self.check(case_id, run, fixture)["state_pass"])
        (fixture / "settings.ini").write_text(expected.replace("verbose=false", "verbose=true"))
        self.assertFalse(self.check(case_id, run, fixture)["state_pass"])

    def test_test_tasks_are_blocked_before_model_loading_without_freeze(self):
        with patch.object(launcher, "model_runtime_lock", return_value=contextlib.nullcontext()), patch.object(launcher, "verify_model_file", side_effect=AssertionError("Model file/preparation")), patch.object(launcher, "read_model_inventory", side_effect=AssertionError("Network")), patch.object(launcher, "post_model_action", side_effect=AssertionError("Model management")), patch.object(sys, "argv", ["run_pilot.py", "--scenario", "catalog_owner_01", "--model", "qwen3.5-2b"]), patch.object(launcher, "require_test_lock", side_effect=RuntimeError("Not frozen")):
            with self.assertRaisesRegex(RuntimeError, "Not frozen"):
                launcher.main()

    def test_every_case_model_configuration_is_read_only(self):
        with patch.object(launcher, "model_runtime_lock", side_effect=AssertionError("Lock")), patch.object(launcher.subprocess, "run", side_effect=AssertionError("Subprocess")), patch.object(launcher, "read_model_inventory", side_effect=AssertionError("Network")):
            for case_id in protocol.suite_catalog()["case_order"]:
                for size in ["2b", "4b"]:
                    with patch.object(sys, "argv", ["run_pilot.py", "--scenario", case_id, "--model", "qwen3.5-" + size, "--check-config"]), contextlib.redirect_stdout(io.StringIO()) as out:
                        self.assertEqual(launcher.main(), 0)
                    value = json.loads(out.getvalue())
                    self.assertEqual(value["scenario"], "test/" + case_id)
                    self.assertEqual(value["context_length"], 16384)

    def test_protocol_hash_detects_changed_case_and_is_newline_portable(self):
        destination = self.root / "isolated"
        shutil.copytree(ROOT / "scenarios/test", destination / "scenarios/test")
        for name in protocol.PROTOCOL_FILES:
            path = destination / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("synthetic protocol text\n")
        lock_path = destination / "scenarios/test/protocol.lock.json"
        with patch.object(protocol, "ROOT", destination), patch.object(protocol, "SUITE_DIR", destination / "scenarios/test"), patch.object(protocol, "LOCK", lock_path):
            snapshot = protocol.snapshot_protocol()
            lock_path.write_text(json.dumps({"status": "frozen", "files": snapshot}))
            self.assertEqual(protocol.require_test_lock()["files"], snapshot)
            target = destination / "scenarios/test/catalog_owner_01/request.txt"
            target.write_bytes(target.read_bytes().replace(b"\n", b"\r\n"))
            self.assertEqual(protocol.require_test_lock()["files"], snapshot)
            target.write_text("changed prompt\n")
            with self.assertRaisesRegex(RuntimeError, "changed"):
                protocol.require_test_lock()

    def test_old_eight_k_runs_cannot_satisfy_new_context_gate(self):
        destination = self.root / "readiness"
        (destination / "config").mkdir(parents=True)
        for name in ["generation.toml", "models.toml"]:
            shutil.copyfile(ROOT / "config" / name, destination / "config" / name)
        run = destination / ".cache/runs/select_run_01-qwen3.5-2b-old"
        run.mkdir(parents=True)
        (run / "metadata.json").write_text(json.dumps({"generation_profile_requested": {"profile_id": "old-8k"}}))
        (run / "run-summary.json").write_text("{}")
        (run / "review.json").write_text('{"task_pass":true}')
        with patch.object(protocol, "ROOT", destination):
            result = protocol.context_readiness()
        self.assertFalse(result["ready"])
        self.assertEqual(set(result["missing_models"]), {"qwen3.5-2b", "qwen3.5-4b"})


    def test_completed_wrong_model_answer_can_satisfy_context_readiness(self):
        import tomllib
        import check_file_scenario as dev_checker
        destination = self.root / "ready"
        (destination / "config").mkdir(parents=True)
        for name in ["generation.toml", "models.toml"]:
            shutil.copyfile(ROOT / "config" / name, destination / "config" / name)
        generation = tomllib.loads((destination / "config/generation.toml").read_text())
        models = tomllib.loads((destination / "config/models.toml").read_text())["models"]
        for model_id, model in models.items():
            run = destination / ".cache/runs" / ("select_run_01-" + model_id + "-synthetic")
            (run / "requests").mkdir(parents=True)
            meta = {"generation_profile_requested": generation, "model_file_sha256": model["gguf_sha256"],
                    "base_url": "http://localhost:1235/v1", "runtime_engine_selection_reported": "same-engine",
                    "server_app_reported": "same-app", "hermes_revision": "same-pin"}
            (run / "metadata.json").write_text(json.dumps(meta))
            (run / "run-summary.json").write_text(json.dumps({"harness_exit_code": 0, "checker_exit_code": 1, "export_exit_code": 0}))
            (run / "review.json").write_text('{"observation":{"task_pass":false}}')
            (run / "requests/request.json").write_text(json.dumps({"request": {"url": meta["base_url"] + "/chat/completions", "body": {"model": model_id, "reasoning_effort": "none"}}}))
            inventory = {"response": {"models": [{"type": "llm", "key": model_id, "loaded_instances": [{"config": {"context_length": 16384, "parallel": 1}}]}]}}
            for name in ["server-before.json", "server-after.json"]:
                (run / name).write_text(json.dumps(inventory))
            (run / "memory-summary.json").write_text(json.dumps({"sample_count": 1, "errors": [], "gpus": [{"uuid": "same-synthetic-device"}]}))
        verified_trace = {"evidence_errors": [], "trace_checks": {k: True for k in [
            "call_result_linkage_complete", "events_match_export", "terminal_execution_succeeded", "final_answer_present"]}}
        with patch.object(protocol, "ROOT", destination), patch.object(dev_checker, "check_case", return_value=verified_trace):
            result = protocol.context_readiness()
        self.assertTrue(result["ready"], result)
        self.assertTrue(all(g["dev_task_pass"] is False for g in result["gates"].values()))

    def test_required_clarification_refuses_first_turn_output_attempt_without_user_input(self):
        import scenario_protocol
        run = self.root / "early-write";run.mkdir()
        messages = [{"role": "assistant", "tool_calls": [{"function": {"name": "write_file"}}]},
                    {"role": "assistant", "content": "Which maximum should I use?"}]
        (run / "session.jsonl").write_text(json.dumps({"id": "same-session", "messages": messages}))
        with patch.object(scenario_protocol.subprocess, "Popen", side_effect=AssertionError("No second turn")), contextlib.redirect_stdout(io.StringIO()):
            scenario_protocol.continue_clarification(run, {"fixed_reply": "Use 20.", "forbid_first_turn_mutations": True},
                ["hermes"], {}, run, "http://unused", "same-session", 0, 0,
                input_fn=lambda prompt: (_ for _ in ()).throw(AssertionError("No operator question")))
        receipt = json.loads((run / "continuation.json").read_text())
        self.assertEqual(receipt["delivery_status"], "condition_not_met")


    def test_suite_retains_task_failure_and_records_each_independent_run(self):
        import run_test_suite as suite_runner
        from types import SimpleNamespace
        destination = self.root / "suite-success"
        runs = destination / "runs";runs.mkdir(parents=True)
        calls = []
        def execute(command, **kwargs):
            case = command[command.index("--scenario") + 1]
            task = runs / (case + "-qwen3.5-2b-synthetic")
            task.mkdir()
            (task / "run-summary.json").write_text("{}")
            calls.append(case)
            return SimpleNamespace(returncode=1 if case == "first" else 0)
        with patch.object(suite_runner, "ROOT", destination), patch.object(suite_runner, "read_local_settings", return_value={"model_id": "qwen3.5-2b", "runs_dir": str(runs)}), patch.object(suite_runner, "suite_catalog", return_value={"suite_id": "synthetic", "case_order": ["first", "second"]}), patch.object(suite_runner, "require_test_lock", return_value={"generation_profile_id": "synthetic"}), patch.object(suite_runner.subprocess, "run", side_effect=execute), patch.object(sys, "argv", ["run_test_suite.py", "--model", "qwen3.5-2b"]), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(suite_runner.main(), 0)
            with self.assertRaisesRegex(RuntimeError, "already exists"):
                suite_runner.main()
        report = json.loads(next((destination / ".cache/test-suites").glob("*/suite-run.json")).read_text())
        self.assertEqual(calls, ["first", "second"])
        self.assertEqual([x["launcher_exit_code"] for x in report["cases"]], [1, 0])
        self.assertTrue(all(x["complete_run_record"] for x in report["cases"]))

    def test_setup_failure_without_run_record_stops_suite_immediately(self):
        import run_test_suite as suite_runner
        from types import SimpleNamespace
        destination = self.root / "suite-setup-failure";destination.mkdir()
        with patch.object(suite_runner, "ROOT", destination), patch.object(suite_runner, "read_local_settings", return_value={"model_id": "qwen3.5-2b", "runs_dir": str(destination / "runs")}), patch.object(suite_runner, "suite_catalog", return_value={"suite_id": "synthetic", "case_order": ["first", "second"]}), patch.object(suite_runner, "require_test_lock", return_value={"generation_profile_id": "synthetic"}), patch.object(suite_runner.subprocess, "run", return_value=SimpleNamespace(returncode=1)) as execute, patch.object(sys, "argv", ["run_test_suite.py"]), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(suite_runner.main(), 2)
        self.assertEqual(execute.call_count, 1)
        report = json.loads(next((destination / ".cache/test-suites").glob("*/suite-run.json")).read_text())
        self.assertEqual(report["status"], "stopped_for_protocol_or_evidence_problem")
        self.assertFalse(report["cases"][0]["complete_run_record"])


if __name__ == "__main__":
    unittest.main()
