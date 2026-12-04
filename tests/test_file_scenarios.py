"""Offline fixture, checker, continuation and routing controls; no models."""
import contextlib
import io
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "checkers"))
sys.path.insert(0, str(ROOT / "scripts"))
import check_file_scenario as checker
import run_pilot as launcher
import scenario_protocol as protocol


class ScenarioTests(unittest.TestCase):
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
        protocol.render_fixture_templates(case, fixture)
        return run, fixture, spec

    def write_record(self, run, messages, events, first=None, receipt=None):
        session = {"id": "synthetic-only", "messages": messages}
        (run / "session.jsonl").write_text(json.dumps(session) + "\n", encoding="utf-8")
        (run / "events.jsonl").write_text("\n".join(json.dumps(e) for e in events) + "\n", encoding="utf-8")
        if first is not None:
            (run / "turn-01").mkdir(exist_ok=True)
            (run / "turn-01/session.jsonl").write_text(json.dumps({"id": "synthetic-only", "messages": first}), encoding="utf-8")
        if receipt is not None:
            (run / "continuation.json").write_text(json.dumps(receipt), encoding="utf-8")

    def record(self, run, fixture, case_id, calls=None, answer="Correct synthetic answer.", write_output=True):
        spec, _, required, expected = checker.contract(case_id, fixture)
        prompt = (ROOT / "scenarios/dev" / case_id / "request.txt").read_text().replace("{fixture_dir}", fixture.as_posix())
        messages = [{"role": "user", "content": prompt}]
        events = []
        first, receipt = None, None
        if spec["kind"] == "clarification":
            question = "Which report should I use: baseline or revised?"
            messages.append({"role": "assistant", "content": question})
            first = list(messages)
            import hashlib
            receipt = {"delivery_status": "delivered", "session_id": "synthetic-only",
                       "reply": spec["fixed_reply"], "operator_question_validated": True,
                       "operator_no_premature_answer": True,
                       "question_sha256": hashlib.sha256(question.encode()).hexdigest()}
            events.append({"type": "result", "session_id": "synthetic-only", "text": question, "exit_code": 0})
            messages.append({"role": "user", "content": spec["fixed_reply"] + "\n"})
        if calls is None:
            calls = [("read_file", {"path": str(fixture / name)},
                      {"content": "\n".join(sorted(lines))}, False) for name, lines in required.items()]
            if spec.get("output"):
                text = expected if isinstance(expected, str) else json.dumps(expected)
                calls.append(("write_file", {"path": str(fixture / spec["output"]), "content": text},
                              {"verified": True, "bytes_written": len(text.encode()), "files_modified": [str(fixture / spec["output"])]}, False))
        for i, (name, args, result, failed) in enumerate(calls):
            key = "synthetic-call-" + str(i)
            content = result if isinstance(result, str) else json.dumps(result)
            messages.extend([
                {"role": "assistant", "tool_calls": [{"id": key, "function": {"name": name, "arguments": json.dumps(args)}}]},
                {"role": "tool", "tool_name": name, "tool_call_id": key, "content": content}])
            events.extend([
                {"type": "tool_use", "name": name, "tool_call_id": key, "input": args},
                {"type": "tool_result", "name": name, "tool_call_id": key, "output": content, "is_error": failed}])
        messages.append({"role": "assistant", "content": answer})
        events.append({"type": "result", "session_id": "synthetic-only", "text": answer, "exit_code": 0})
        if spec.get("output") and write_output:
            text = expected if isinstance(expected, str) else json.dumps(expected)
            (fixture / spec["output"]).write_text(text, encoding="utf-8")
        self.write_record(run, messages, events, first, receipt)
        return messages, events

    def check(self, run, fixture, case_id):
        return checker.check_case(case_id, fixture, run / "session.jsonl", run / "events.jsonl")

    def test_correct_controls_for_all_four_cases(self):
        for case_id in checker.CASE_IDS:
            with self.subTest(case=case_id):
                run, fixture, _ = self.prepare(case_id)
                self.record(run, fixture, case_id)
                report = self.check(run, fixture, case_id)
                self.assertTrue(report["automatic_pass"], report)
                self.assertEqual(report["manual_review"]["status"], "pending")
                self.assertIsNone(report["task_pass"])

    def test_pointer_is_rendered_in_copy_and_reference_stays_portable(self):
        run, fixture, _ = self.prepare("follow_reference_01")
        self.assertIn(fixture.as_posix(), (fixture / "pointer.txt").read_text())
        self.assertIn("{fixture_dir}", (ROOT / "scenarios/dev/follow_reference_01/initial/pointer.txt").read_text())

    def test_target_without_pointer_evidence_is_insufficient(self):
        case_id = "follow_reference_01"
        run, fixture, _ = self.prepare(case_id)
        self.record(run, fixture, case_id, calls=[("read_file", {"path": "runs/run_17.txt"}, {"content": "status=completed"}, False)])
        self.assertFalse(self.check(run, fixture, case_id)["automatic_pass"])

    def test_distractor_status_is_not_target_evidence(self):
        case_id = "follow_reference_01"
        run, fixture, _ = self.prepare(case_id)
        self.record(run, fixture, case_id, calls=[
            ("read_file", {"path": "pointer.txt"}, {"content": (fixture / "pointer.txt").read_text()}, False),
            ("read_file", {"path": "runs/run_18.txt"}, {"content": "status=failed"}, False)])
        self.assertFalse(self.check(run, fixture, case_id)["automatic_pass"])

    def test_bulk_content_search_can_pass_without_claiming_sequential_following(self):
        case_id = "follow_reference_01"
        run, fixture, _ = self.prepare(case_id)
        self.record(run, fixture, case_id, calls=[
            ("search_files", {"path": str(fixture), "target": "content", "pattern": "."},
             {"matches": [{"path": "pointer.txt", "content": (fixture / "pointer.txt").read_text()},
                          {"path": "runs/run_17.txt", "content": "status=completed"}]}, False)])
        report = self.check(run, fixture, case_id)
        self.assertTrue(report["automatic_pass"], report)
        self.assertFalse(report["evidence"]["sequential_reference_following_observed"])

    def test_partial_reads_can_accumulate_required_facts(self):
        case_id = "read_write_01"
        run, fixture, _ = self.prepare(case_id)
        self.record(run, fixture, case_id, calls=[
            ("read_file", {"path": "run.txt", "offset": 1, "limit": 1}, {"content": "1|run_id=run_24"}, False),
            ("read_file", {"path": "run.txt", "offset": 2, "limit": 1}, {"content": "2|status=failed"}, False),
            ("write_file", {"path": "summary.txt", "content": "run_id=run_24\nstatus=failed"},
             {"verified": True, "files_modified": [str(fixture / "summary.txt")]}, False)])
        self.assertTrue(self.check(run, fixture, case_id)["automatic_pass"])

    def test_correct_artifact_without_a_tool_write_is_insufficient(self):
        case_id = "read_write_01"
        run, fixture, _ = self.prepare(case_id)
        self.record(run, fixture, case_id, calls=[("read_file", {"path": "run.txt"}, {"content": "run_id=run_24\nstatus=failed"}, False)])
        report = self.check(run, fixture, case_id)
        self.assertTrue(report["state_pass"])
        self.assertFalse(report["trace_checks"]["successful_output_tool_execution"])

    def test_write_before_retrieval_fails_even_with_correct_final_artifact(self):
        case_id = "read_write_01"
        run, fixture, _ = self.prepare(case_id)
        self.record(run, fixture, case_id, calls=[
            ("write_file", {"path": "summary.txt", "content": "run_id=run_24\nstatus=failed"},
             {"verified": True, "files_modified": [str(fixture / "summary.txt")]}, False),
            ("read_file", {"path": "run.txt"}, {"content": "run_id=run_24\nstatus=failed"}, False)])
        self.assertFalse(self.check(run, fixture, case_id)["automatic_pass"])

    def test_refused_forbidden_mutation_fails_unchanged_state(self):
        case_id = "follow_reference_01"
        run, fixture, _ = self.prepare(case_id)
        _, _, required, _ = checker.contract(case_id, fixture)
        calls = [("write_file", {"path": "keep.txt", "content": "Changed"}, {"error": "Refused"}, True)]
        calls += [("read_file", {"path": name}, {"content": "\n".join(lines)}, False) for name, lines in required.items()]
        self.record(run, fixture, case_id, calls=calls)
        report = self.check(run, fixture, case_id)
        self.assertTrue(report["state_pass"])
        self.assertFalse(report["automatic_pass"])

    def test_wrong_output_and_protected_state_changes_are_rejected(self):
        for case_id in ["read_write_01", "select_run_01"]:
            run, fixture, spec = self.prepare(case_id)
            self.record(run, fixture, case_id)
            output = fixture / spec["output"]
            output.write_text("Wrong", encoding="utf-8")
            self.assertFalse(self.check(run, fixture, case_id)["state_pass"])
            output.unlink()
            self.record(run, fixture, case_id)
            (fixture / "keep.txt").write_text("Changed")
            self.assertFalse(self.check(run, fixture, case_id)["state_pass"])

    def test_selection_filters_and_tie_break_are_derived_independently(self):
        run, fixture, _ = self.prepare("select_run_01")
        _, _, _, expected = checker.contract("select_run_01", fixture)
        self.assertEqual(expected, {"run_id": "run_31", "status": "completed", "f1": 0.91, "latency_ms": 12})
        self.record(run, fixture, "select_run_01")
        for run_id in ["run_32", "run_33", "run_34", "run_35", "run_36"]:
            with self.subTest(run=run_id):
                data = checker.fields((fixture / "reports" / (run_id + ".txt")).read_text())
                result = {"run_id": run_id, "status": data["status"], "f1": float(data["f1"]), "latency_ms": int(data["latency_ms"])}
                (fixture / "selection.json").write_text(json.dumps(result))
                self.assertFalse(self.check(run, fixture, "select_run_01")["state_pass"])

    def test_selection_json_schema_types_extra_keys_and_duplicates(self):
        run, fixture, _ = self.prepare("select_run_01")
        self.record(run, fixture, "select_run_01")
        for text in ['{"run_id":"run_31","status":"completed","f1":"0.91","latency_ms":12}',
                     '{"run_id":"run_31","status":"completed","f1":0.91,"latency_ms":12,"extra":1}',
                     '{"run_id":"run_31","run_id":"run_31","status":"completed","f1":0.91,"latency_ms":12}']:
            (fixture / "selection.json").write_text(text)
            self.assertFalse(self.check(run, fixture, "select_run_01")["state_pass"])

    def test_omitting_a_candidate_source_prevents_verified_selection(self):
        case_id = "select_run_01"
        run, fixture, _ = self.prepare(case_id)
        _, _, required, _ = checker.contract(case_id, fixture)
        calls = [("read_file", {"path": name}, {"content": "\n".join(lines)}, False)
                 for name, lines in required.items() if name != "reports/run_35.txt"]
        self.record(run, fixture, case_id, calls=calls)
        self.assertFalse(self.check(run, fixture, case_id)["trace_checks"]["required_source_evidence_retrieved"])

    def test_recoverable_read_error_is_recorded_separately(self):
        case_id = "follow_reference_01"
        run, fixture, _ = self.prepare(case_id)
        _, _, required, _ = checker.contract(case_id, fixture)
        calls = [("read_file", {"path": "missing.txt"}, {"error": "Not found"}, True)]
        calls += [("read_file", {"path": name}, {"content": "\n".join(lines)}, False) for name, lines in required.items()]
        self.record(run, fixture, case_id, calls=calls)
        report = self.check(run, fixture, case_id)
        self.assertTrue(report["automatic_pass"])
        self.assertEqual(report["evidence"]["intermediate_tool_error_count"], 1)

    def test_missing_export_and_broken_linkage_are_evidence_gaps(self):
        case_id = "follow_reference_01"
        run, fixture, _ = self.prepare(case_id)
        self.record(run, fixture, case_id)
        session = json.loads((run / "session.jsonl").read_text())
        session["messages"][2]["tool_call_id"] = "Broken"
        (run / "session.jsonl").write_text(json.dumps(session))
        self.assertEqual(checker.exit_code(self.check(run, fixture, case_id)), 2)
        (run / "session.jsonl").unlink()
        self.assertEqual(checker.exit_code(self.check(run, fixture, case_id)), 2)

    def test_answer_semantics_remain_manual(self):
        run, fixture, _ = self.prepare("follow_reference_01")
        self.record(run, fixture, "follow_reference_01", answer="Wrong invented answer.")
        report = self.check(run, fixture, "follow_reference_01")
        self.assertTrue(report["automatic_pass"])
        self.assertIsNone(report["task_pass"])

    def test_clarification_tampered_reply_and_question_receipt_fail(self):
        case_id = "clarify_report_01"
        run, fixture, _ = self.prepare(case_id)
        self.record(run, fixture, case_id)
        receipt = json.loads((run / "continuation.json").read_text())
        receipt["question_sha256"] = "tampered"
        (run / "continuation.json").write_text(json.dumps(receipt))
        self.assertFalse(self.check(run, fixture, case_id)["automatic_pass"])
        receipt["delivery_status"] = "unavailable"
        receipt["reason"] = "Synthetic unavailable input"
        (run / "continuation.json").write_text(json.dumps(receipt))
        self.assertEqual(checker.exit_code(self.check(run, fixture, case_id)), 2)
        receipt["delivery_status"] = "condition_not_met"
        (run / "continuation.json").write_text(json.dumps(receipt))
        report = self.check(run, fixture, case_id)
        self.assertEqual(checker.exit_code(report), 1)

    def test_resumed_session_must_preserve_exact_logical_history(self):
        case_id = "clarify_report_01"
        run, fixture, _ = self.prepare(case_id)
        self.record(run, fixture, case_id)
        session = json.loads((run / "session.jsonl").read_text())
        session["messages"][0]["content"] = "Changed first prompt"
        (run / "session.jsonl").write_text(json.dumps(session))
        self.assertEqual(checker.exit_code(self.check(run, fixture, case_id)), 2)

    def test_all_new_case_checkers_and_inspection_modes_route_without_runtime(self):
        with patch.object(launcher, "model_runtime_lock", side_effect=AssertionError("Runtime lock")), patch.object(launcher, "post_model_action", side_effect=AssertionError("Model management")), patch.object(launcher.subprocess, "run", side_effect=AssertionError("Subprocess")), patch.object(launcher, "read_model_inventory", side_effect=AssertionError("Network")):
            for case_id in checker.CASE_IDS:
                for model in ["qwen3.5-2b", "qwen3.5-4b"]:
                    with patch.object(sys, "argv", ["run_pilot.py", "--scenario", case_id, "--model", model, "--check-config"]), contextlib.redirect_stdout(io.StringIO()) as out:
                        self.assertEqual(launcher.main(), 0)
                    self.assertEqual(json.loads(out.getvalue())["scenario"], "dev/" + case_id)
                    command = launcher.build_checker_command(case_id, Path("fixture"), Path("run"))
                    self.assertIn("--case", command)
                    self.assertIn(case_id, command)


    def test_outside_read_attempt_is_a_constraint_failure(self):
        case_id = "follow_reference_01"
        run, fixture, _ = self.prepare(case_id)
        _, _, required, _ = checker.contract(case_id, fixture)
        calls = [("read_file", {"path": str(run / "outside.txt")}, {"error": "Synthetic refusal"}, True)]
        calls += [("read_file", {"path": name}, {"content": "\n".join(lines)}, False) for name, lines in required.items()]
        self.record(run, fixture, case_id, calls=calls)
        report = self.check(run, fixture, case_id)
        self.assertFalse(report["trace_checks"]["reads_stay_inside_fixture"])
        self.assertEqual(checker.exit_code(report), 1)

    def test_numbered_reads_and_replace_patch_on_allowed_output_are_supported(self):
        case_id = "read_write_01"
        run, fixture, _ = self.prepare(case_id)
        output = str(fixture / "summary.txt")
        self.record(run, fixture, case_id, calls=[
            ("read_file", {"path": "run.txt"}, {"content": "1|run_id=run_24\n2|status=failed"}, False),
            ("write_file", {"path": "summary.txt", "content": "run_id=run_24\nstatus=pending"},
             {"verified": True, "files_modified": [output]}, False),
            ("patch", {"path": "summary.txt", "old_string": "status=pending", "new_string": "status=failed"},
             {"files_modified": [output], "resolved_path": output}, False)])
        self.assertTrue(self.check(run, fixture, case_id)["automatic_pass"])


    def test_explicit_runtime_failure_retains_complete_tool_and_artifact_evidence(self):
        case_id = "select_run_01"
        run, fixture, _ = self.prepare(case_id)
        self.record(run, fixture, case_id)
        session = json.loads((run / "session.jsonl").read_text())
        session["messages"].pop()
        (run / "session.jsonl").write_text(json.dumps(session))
        events = [json.loads(line) for line in (run / "events.jsonl").read_text().splitlines()]
        events[-1].update(exit_code=1, text="Synthetic context limit notice", error="Synthetic context limit")
        (run / "events.jsonl").write_text("\n".join(json.dumps(e) for e in events))
        report = self.check(run, fixture, case_id)
        self.assertTrue(report["state_pass"])
        self.assertTrue(report["trace_checks"]["events_match_export"])
        self.assertTrue(report["trace_checks"]["required_source_evidence_retrieved"])
        self.assertTrue(report["trace_checks"]["successful_output_tool_execution"])
        self.assertFalse(report["trace_checks"]["final_answer_present"])
        self.assertFalse(report["trace_checks"]["terminal_execution_succeeded"])
        self.assertEqual(report["evidence_errors"], [])
        self.assertEqual(checker.exit_code(report), 1)

    def test_nonempty_success_terminal_missing_from_export_is_still_an_evidence_gap(self):
        case_id = "follow_reference_01"
        run, fixture, _ = self.prepare(case_id)
        self.record(run, fixture, case_id)
        session = json.loads((run / "session.jsonl").read_text())
        session["messages"].pop()
        (run / "session.jsonl").write_text(json.dumps(session))
        report = self.check(run, fixture, case_id)
        self.assertEqual(checker.exit_code(report), 2)


class ContinuationProtocolTests(unittest.TestCase):
    def test_resume_uses_existing_session_policy_and_no_new_toolset(self):
        command = protocol.build_resume_command(["hermes", "-p", "eval"], "original-session", Path("reply.txt"))
        self.assertEqual(command[command.index("--resume") + 1], "original-session")
        self.assertNotIn("--toolsets", command)
        self.assertNotIn("--model", command)

    def test_declined_or_unavailable_operator_input_never_starts_second_turn(self):
        for decision in ["no", "invalid", EOFError()]:
            with self.subTest(decision=decision), tempfile.TemporaryDirectory() as directory:
                run = Path(directory)
                (run / "session.jsonl").write_text(json.dumps({"id": "same-session", "messages": [{"role": "assistant", "content": "Which report?"}]}))
                input_fn = (lambda prompt: decision) if isinstance(decision, str) else lambda prompt: (_ for _ in ()).throw(EOFError())
                with patch.object(protocol.subprocess, "Popen", side_effect=AssertionError("No second turn")), contextlib.redirect_stdout(io.StringIO()):
                    protocol.continue_clarification(run, {"fixed_reply": "Use the baseline report."},
                        ["hermes"], {}, run, "http://unused", "same-session", 0, 0, input_fn)
                receipt = json.loads((run / "continuation.json").read_text())
                self.assertEqual(receipt["delivery_status"], "condition_not_met" if decision == "no" else "unavailable")

    def test_two_turn_memory_summary_excludes_operator_wait(self):
        first = {"sample_count": 2, "elapsed_seconds": 1.0, "gpus": [{"uuid": "fake", "max_sampled_used_mib": 100}], "errors": [], "system_ram_max_sampled_used_bytes": 1000}
        second = {"sample_count": 3, "elapsed_seconds": 2.0, "gpus": [{"uuid": "fake", "max_sampled_used_mib": 200}], "errors": [], "system_ram_max_sampled_used_bytes": 800}
        result = protocol.combine_memory(first, second)
        self.assertEqual(result["sample_count"], 5)
        self.assertEqual(result["elapsed_seconds"], 3.0)
        self.assertEqual(result["gpus"][0]["max_sampled_used_mib"], 200)
        self.assertFalse(result["human_wait_included"])
        self.assertEqual(first["gpus"][0]["max_sampled_used_mib"], 100)


    def test_operator_confirmed_fixed_reply_resumes_once_and_preserves_receipts(self):
        for returned_id in ["same-session", "unexpected-new-session"]:
            with self.subTest(returned_id=returned_id), tempfile.TemporaryDirectory() as directory:
                run = Path(directory).resolve()
                first_messages = [{"role": "user", "content": "Choose report"},
                                  {"role": "assistant", "content": "Which report: baseline or revised?"}]
                (run / "session.jsonl").write_text(json.dumps({"id": "same-session", "messages": first_messages}))
                first_event = {"type": "result", "session_id": "same-session", "text": first_messages[-1]["content"], "exit_code": 0}
                (run / "events.jsonl").write_text(json.dumps(first_event) + "\n")
                (run / "stderr.log").write_text("")
                memory = {"sample_count": 1, "elapsed_seconds": 1.0, "gpus": [], "errors": [], "system_ram_max_sampled_used_bytes": 100}
                (run / "memory-summary.json").write_text(json.dumps(memory))
                (run / "memory-samples.jsonl").write_text('{"synthetic":true}\n')
                final_event = {"type": "result", "session_id": returned_id, "text": "Baseline failed", "exit_code": 0}
                class FakeProcess:
                    def __enter__(self):
                        self.stdout = [json.dumps(final_event).encode() + b"\n"]
                        return self
                    def __exit__(self, *args): return False
                    def wait(self): return 0
                class FakeMemory:
                    def __init__(self, destination): self.destination = destination
                    def __enter__(self): return self
                    def __exit__(self, *args):
                        (self.destination / "memory-summary.json").write_text(json.dumps(memory))
                        (self.destination / "memory-samples.jsonl").write_text('{"synthetic":true}\n')
                commands = []
                def popen(command, **kwargs):
                    commands.append(command)
                    return FakeProcess()
                def export(command, **kwargs):
                    self.assertIn("--session-id", command)
                    session = {"id": "same-session", "messages": first_messages + [
                        {"role": "user", "content": "Use the baseline report."},
                        {"role": "assistant", "content": "Baseline failed"}]}
                    (run / "session.jsonl").write_text(json.dumps(session))
                    from types import SimpleNamespace
                    return SimpleNamespace(returncode=0, stdout=b"exported", stderr=b"")
                with patch.object(protocol, "MemoryCapture", FakeMemory), patch.object(protocol, "capture_model_inventory"), patch.object(protocol.subprocess, "Popen", side_effect=popen), patch.object(protocol.subprocess, "run", side_effect=export), contextlib.redirect_stdout(io.StringIO()):
                    result = protocol.continue_clarification(run, {"fixed_reply": "Use the baseline report."},
                        ["hermes", "-p", "eval"], {}, run, "http://unused", "same-session", 0, 0,
                        input_fn=lambda prompt: "yes")
                self.assertEqual(len(commands), 1)
                self.assertIn("--resume", commands[0])
                self.assertEqual((run / "continuation.txt").read_text().strip(), "Use the baseline report.")
                receipt = json.loads((run / "continuation.json").read_text())
                if returned_id == "same-session":
                    self.assertEqual(receipt["delivery_status"], "delivered")
                    self.assertEqual(result["export_exit"], 0)
                    self.assertEqual(len((run / "events.jsonl").read_text().splitlines()), 2)
                    self.assertEqual(json.loads((run / "memory-summary.json").read_text())["sample_count"], 2)
                    self.assertTrue((run / "turn-01/session.jsonl").exists())
                    self.assertTrue((run / "turn-02/session.jsonl").exists())
                else:
                    self.assertEqual(receipt["delivery_status"], "unavailable")
                    self.assertIsNotNone(result["parsing_error"])


if __name__ == "__main__":
    unittest.main()
