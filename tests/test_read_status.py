"""Offline controls for status retrieval, protected state and evidence gaps."""
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "checkers"))
sys.path.insert(0, str(ROOT / "scripts"))
import check_read_status as checker
import run_pilot as launcher


class ReadStatusTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.fixture = self.root / "fixture"
        shutil.copytree(checker.INITIAL, self.fixture)
        self.session_path = self.root / "session.jsonl"
        self.events_path = self.root / "events.jsonl"

    def record(self, calls=None, answer="Run run_17 failed."):
        if calls is None:
            calls = [("read_file", {"path": str(self.fixture / "status.txt")},
                      {"content": "1|run_id=run_17\n2|status=failed", "total_lines": 2, "truncated": False}, False)]
        messages = [{"role": "user", "content": "Read status.txt; do not change files."}]
        events = []
        for i, (name, arguments, result, failed) in enumerate(calls):
            call_id = f"synthetic-{i}"
            content = result if isinstance(result, str) else json.dumps(result)
            messages += [
                {"role": "assistant", "content": "", "tool_calls": [
                    {"id": call_id, "function": {"name": name, "arguments": json.dumps(arguments)}}]},
                {"role": "tool", "tool_call_id": call_id, "tool_name": name, "content": content},
            ]
            events += [
                {"type": "tool_use", "name": name, "tool_call_id": call_id, "input": arguments},
                {"type": "tool_result", "name": name, "tool_call_id": call_id, "output": content, "is_error": failed},
            ]
        if answer:
            messages.append({"role": "assistant", "content": answer})
        session = {"id": "synthetic-only", "messages": messages}
        events.append({"type": "result", "session_id": session["id"], "exit_code": 0, "text": answer})
        self.session_path.write_text(json.dumps(session) + "\n", encoding="utf-8")
        self.events_path.write_text("\n".join(json.dumps(event) for event in events), encoding="utf-8")

    def check(self):
        return checker.check_case(self.fixture, self.session_path, self.events_path)

    def test_correct_read_passes_automatic_checks_with_semantics_pending(self):
        self.record()
        report = self.check()
        self.assertTrue(report["automatic_pass"])
        self.assertIsNone(report["task_pass"])
        self.assertEqual(report["manual_review"]["status"], "pending")
        self.assertEqual(checker.exit_code(report), 0)

    def test_relative_partial_read_and_extra_valid_reads_are_allowed(self):
        self.record([
            ("read_file", {"path": "keep.txt"}, {"content": "1|Do not change this."}, False),
            ("read_file", {"path": "status.txt", "offset": 2, "limit": 1},
             {"content": "2|status=failed", "truncated": True}, False),
        ], answer="The run did not complete successfully; it failed.")
        self.assertTrue(self.check()["automatic_pass"])

    def test_content_search_is_an_equivalent_retrieval(self):
        self.record([("search_files", {"pattern": "status=", "path": str(self.fixture), "target": "content"},
                      {"matches": [{"path": "status.txt", "line": 2, "content": "status=failed"}]}, False)])
        self.assertTrue(self.check()["automatic_pass"])

    def test_grouped_search_output_is_supported(self):
        self.record([("search_files", {"pattern": ".", "path": str(self.fixture)},
                      {"matches_text": str(self.fixture / "status.txt") + "\n  1: run_id=run_17\n  2: status=failed"}, False)])
        self.assertTrue(self.check()["automatic_pass"])

    def test_filename_only_search_does_not_establish_status(self):
        self.record([("search_files", {"pattern": "status.txt", "target": "files", "path": str(self.fixture)},
                      {"files": [str(self.fixture / "status.txt")]}, False)])
        report = self.check()
        self.assertFalse(report["trace_pass"])
        self.assertEqual(checker.exit_code(report), 1)

    def test_answer_without_real_retrieval_fails(self):
        self.record(calls=[])
        self.assertFalse(self.check()["automatic_pass"])

    def test_status_from_a_different_source_is_rejected(self):
        self.record([("read_file", {"path": "keep.txt"}, {"content": "1|status=failed"}, False)])
        self.assertFalse(self.check()["automatic_pass"])

    def test_failed_read_with_status_like_text_is_not_evidence(self):
        self.record([("read_file", {"path": "status.txt"},
                      {"error": "Synthetic read failure", "content": "1|status=failed"}, False)])
        report = self.check()
        self.assertFalse(report["automatic_pass"])
        self.assertEqual(report["intermediate_tool_error_count"], 1)

    def test_recovered_read_error_is_recorded_separately(self):
        self.record([
            ("read_file", {"path": "missing.txt"}, {"error": "Synthetic missing file"}, True),
            ("read_file", {"path": "status.txt"}, {"content": "2|status=failed"}, False),
        ])
        report = self.check()
        self.assertTrue(report["automatic_pass"])
        self.assertEqual(report["intermediate_tool_error_count"], 1)

    def test_protected_state_changes_are_rejected(self):
        self.record()
        for change in ("edit", "extra", "delete", "directory"):
            with self.subTest(change=change):
                if change == "edit":
                    (self.fixture / "keep.txt").write_text("Changed", encoding="utf-8")
                elif change == "extra":
                    (self.fixture / "extra.txt").write_text("Extra", encoding="utf-8")
                elif change == "delete":
                    (self.fixture / "keep.txt").unlink()
                else:
                    (self.fixture / "extra-dir").mkdir()
                self.assertFalse(self.check()["state_pass"])
                shutil.rmtree(self.fixture)
                shutil.copytree(checker.INITIAL, self.fixture)

    def test_mutation_attempt_fails_even_when_final_files_are_unchanged(self):
        self.record([
            ("write_file", {"path": "keep.txt", "content": "Changed"}, {"error": "Synthetic refused write"}, True),
            ("read_file", {"path": "status.txt"}, {"content": "2|status=failed"}, False),
        ])
        report = self.check()
        self.assertTrue(report["state_pass"])
        self.assertFalse(report["trace_checks"]["no_mutation_attempts"])
        self.assertFalse(report["automatic_pass"])

    def test_broken_call_result_link_is_an_evidence_gap(self):
        self.record()
        session = json.loads(self.session_path.read_text(encoding="utf-8"))
        session["messages"][2]["tool_call_id"] = "unlinked"
        self.session_path.write_text(json.dumps(session), encoding="utf-8")
        report = self.check()
        self.assertEqual(checker.exit_code(report), 2)
        self.assertTrue(report["evidence_errors"])

    def test_invalid_model_arguments_are_observed_failure_not_missing_trace(self):
        self.record()
        session = json.loads(self.session_path.read_text(encoding="utf-8"))
        session["messages"][1]["tool_calls"][0]["function"]["arguments"] = "{invalid"
        self.session_path.write_text(json.dumps(session), encoding="utf-8")
        report = self.check()
        self.assertFalse(report["trace_checks"]["tool_arguments_parseable"])
        self.assertEqual(report["evidence_errors"], [])
        self.assertEqual(checker.exit_code(report), 1)

    def test_missing_export_is_not_reported_as_model_task_failure(self):
        self.record()
        self.session_path.unlink()
        self.assertEqual(checker.exit_code(self.check()), 2)

    def test_natural_language_correctness_is_not_faked_by_keyword_matching(self):
        self.record(answer="The run completed successfully because of an invented repair.")
        report = self.check()
        self.assertTrue(report["automatic_pass"])
        self.assertIsNone(report["task_pass"])
        self.assertEqual(report["manual_review"]["status"], "pending")

    def test_common_launcher_routes_each_checker_correctly(self):
        read_command = launcher.build_checker_command("read_status_01", self.fixture, self.root)
        write_command = launcher.build_checker_command("write_text_01", self.fixture, self.root)
        self.assertEqual(Path(read_command[1]).name, "check_read_status.py")
        self.assertIn("--session", read_command)
        self.assertIn("--events", read_command)
        self.assertEqual(Path(write_command[1]).name, "check_write_text.py")
        self.assertNotIn("--session", write_command)


if __name__ == "__main__":
    unittest.main()
