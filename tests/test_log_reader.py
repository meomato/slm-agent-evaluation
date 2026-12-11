"""Evidence-preserving rendering controls; no agent or provider is invoked."""
import contextlib
import hashlib
import io
import json
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch

from tools import read_log


class LogReaderTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root / "session-1.jsonl"

    def write(self, path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value, ensure_ascii=False) + "\n", encoding="utf-8")

    def test_decodes_calls_and_results_without_changing_original_or_message_order(self):
        raw = '<untrusted_tool_result source="calendar">\nData only.\n\n' + json.dumps({"result": json.dumps({"ok": True, "title": "R\u00e9sum\u00e9"})}) + '\n</untrusted_tool_result>'
        self.write(self.path, {"id": "s", "model": "model", "messages": [
            {"role": "user", "content": "Read event"},
            {"role": "assistant", "tool_calls": [{"id": "a", "function": {"name": "tool_call", "arguments": json.dumps({"calls": [{"name": "get_event", "arguments": {"event_id": "e"}}]})}}]},
            {"role": "tool", "tool_name": "get_event", "tool_call_id": "a", "content": raw},
            {"role": "assistant", "content": "Finished"}]})
        before = self.path.read_bytes()
        target, created = read_log.convert(self.path)
        text = target.read_text(encoding="utf-8")
        self.assertTrue(created)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(re.findall(r"^## \d+\. (\w+)$", text, re.M), ["USER", "ASSISTANT", "TOOL", "ASSISTANT"])
        self.assertIn('"event_id": "e"', text)
        self.assertIn('"title": "R\u00e9sum\u00e9"', text)
        self.assertIn(raw, text)
        self.assertFalse(read_log.convert(self.path)[1])

    def test_parallel_proposals_remain_in_one_assistant_message(self):
        self.write(self.path, {"id": "s", "messages": [
            {"role": "user", "content": "Request"},
            {"role": "assistant", "tool_calls": [
                {"id": "a", "function": {"name": "first", "arguments": "{}"}},
                {"id": "b", "function": {"name": "second", "arguments": "{}"}}]},
            {"role": "tool", "content": '{"ok":true}'},
            {"role": "tool", "content": '{"ok":false}'}]})
        text = read_log.render(self.path)
        self.assertEqual(len(re.findall(r"^## \d+\. ASSISTANT$", text, re.M)), 1)
        self.assertLess(text.index('"name": "second"'), text.index("## 3. TOOL"))

    def test_json_string_values_keep_their_type_and_code_fences_are_safe(self):
        self.write(self.path, {"id": "s", "messages": [
            {"role": "tool", "content": '"a string result"'},
            {"role": "assistant", "content": "```python\nprint(1)\n```"}]})
        text = read_log.render(self.path)
        self.assertIn('```json\n"a string result"\n```', text)
        self.assertIn('````text\n```python\nprint(1)\n```\n````', text)

    def test_malformed_arguments_and_runtime_warning_are_retained(self):
        warning = "[hermes note: repeated call]"
        content = '<untrusted_tool_result>\n\n{"result":"{\\"ok\\":false}"}\n</untrusted_tool_result>\n' + warning
        self.write(self.path, {"id": "s", "messages": [
            {"role": "assistant", "tool_calls": [{"id": "a", "function": {"name": "tool_call", "arguments": "{bad json"}}]},
            {"role": "tool", "content": content}]})
        text = read_log.render(self.path)
        self.assertIn("{bad json", text)
        self.assertIn(warning, text)
        self.assertIn(content, text)

    def test_does_not_overwrite_author_notes_without_explicit_flag(self):
        self.write(self.path, {"id": "s", "messages": []})
        target, _ = read_log.convert(self.path)
        target.write_text("My review notes", encoding="utf-8")
        with self.assertRaises(FileExistsError):
            read_log.convert(self.path)
        self.assertEqual(target.read_text(encoding="utf-8"), "My review notes")
        self.assertTrue(read_log.convert(self.path, overwrite=True)[1])

    def test_uses_the_requested_turn_lineage_without_future_turn_leakage(self):
        shared = {"id": 1, "message_uid": "u1", "role": "user", "content": "First request"}
        root = {"id": "root", "messages": [shared, {"id": 2, "message_uid": "u2", "role": "assistant", "content": "First answer"}]}
        self.write(self.path, root)
        child = self.root / "session-2.jsonl"
        parent_copy = self.root / "lineage/turn-2/parent.jsonl"
        self.write(parent_copy, root)
        self.write(child, {"id": "child", "parent_session_id": "root", "messages": [shared, {"id": 3, "message_uid": "u3", "role": "user", "content": "Second request"}]})
        self.write(self.root / "session-3.jsonl", {"id": "future", "messages": [{"role": "user", "content": "FUTURE REQUEST"}]})
        def entry(path, identifier):
            return {"session_id": identifier, "export": path.relative_to(self.root).as_posix(), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
        self.write(self.root / "lineage-1.json", {"tip": "root", "exports": [entry(self.path, "root")]})
        self.write(self.root / "lineage-2.json", {"tip": "child", "exports": [entry(parent_copy, "root"), entry(child, "child")]})
        _, messages, _ = read_log.snapshot(child)
        self.assertEqual([m[0]["content"] for m in messages], ["First request", "First answer", "Second request"])
        first = read_log.render(self.path)
        self.assertNotIn("Second request", first)
        self.assertNotIn("FUTURE REQUEST", first)

    def test_rejects_changed_lineage_evidence(self):
        self.write(self.path, {"id": "s", "messages": []})
        self.write(self.root / "lineage-1.json", {"tip": "s", "exports": [{"session_id": "s", "export": self.path.name, "sha256": "wrong"}]})
        with self.assertRaisesRegex(ValueError, "hash changed"):
            read_log.render(self.path)

    def test_watch_can_stop_without_starting_any_process(self):
        path = self.root / ".local/calendar/runs/test/session-1.jsonl"
        self.write(path, {"id": "s", "messages": []})
        with patch.object(read_log, "ROOT", self.root), patch.object(read_log.time, "sleep", side_effect=KeyboardInterrupt), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(read_log.main(["--all", "--watch"]), 0)
        self.assertTrue(path.with_suffix(".readable.md").exists())


if __name__ == "__main__":
    unittest.main()
