"""An empty client result must not hide an executed model attempt."""
from contextlib import closing
import sqlite3
import unittest

from calendar_study.protocol import save
from tests import test_preflight_recovery as preflight
from tools.recover_connection import inspect_connection_failure


class ConnectionRecoveryTests(unittest.TestCase):
    def setUp(self):
        preflight.PreflightRecoveryTests.setUp(self)
        self.receipt.update(active_seconds=47.5, observed_turn_wall_seconds=47.5)
        save(self.run / "receipt.json", self.receipt)
        save(self.run / "stage.json", {"stage": "model_turn", "turn": 1})
        self.events = [{"type": "system", "subtype": "init", "session_id": "", "model": "qwen3.5-2b"},
                       {"type": "result", "session_id": "", "exit_code": 1, "text": "",
                        "tokens": {"input": 0, "output": 0, "total": 0},
                        "error": "Gateway connection failed; no local fallback"}]
        self.write_events()
        (self.run / "answer-1.txt").write_bytes(b"")
        with closing(sqlite3.connect(self.profile / "state.db")) as db, db:
            db.execute("drop table sessions")
            db.execute("create table sessions (id text, end_reason text, ended_at real, message_count integer, tool_call_count integer, api_call_count integer, input_tokens integer, output_tokens integer, cache_read_tokens integer, cache_write_tokens integer)")
            db.execute("insert into sessions values ('empty', 'ws_orphan_reap', 10, 0, 0, 0, 0, 0, 0, 0)")

    def write_events(self):
        import json
        (self.run / "events-1.jsonl").write_text("\n".join(json.dumps(e) for e in self.events), encoding="utf-8")
        save(self.run / "terminal-1.json", {"process_exit_code": 1, "event": self.events[-1]})

    def inspect(self):
        return inspect_connection_failure(self.run, root=self.root, protocol=self.protocol)

    def test_accepts_only_settled_empty_orphan(self):
        self.assertEqual(self.inspect()["empty_orphan_session"], "empty")

    def test_explicit_caller_can_account_for_passive_records_and_native_close(self):
        save(self.run / 'delivery-protocol.json', {'policy':'registered-scripted-user'})
        with self.assertRaises(ValueError):self.inspect()
        self.assertEqual(inspect_connection_failure(self.run,root=self.root,protocol=self.protocol,
            passive_artifacts=('delivery-protocol.json',))['empty_orphan_session'],'empty')
        with closing(sqlite3.connect(self.profile/'state.db')) as db,db:
            db.execute("update sessions set end_reason='connection_recovery'")
        with self.assertRaises(ValueError):
            inspect_connection_failure(self.run,root=self.root,protocol=self.protocol,passive_artifacts=('delivery-protocol.json',))
        self.assertEqual(inspect_connection_failure(self.run,root=self.root,protocol=self.protocol,
            passive_artifacts=('delivery-protocol.json',),settled_end_reasons=('connection_recovery',))['empty_orphan_session'],'empty')

    def test_rejects_admissions_messages_usage_and_leases(self):
        for table in ("session_admissions", "messages", "session_model_usage", "session_turn_leases"):
            with self.subTest(table=table):
                with closing(sqlite3.connect(self.profile / "state.db")) as db, db:
                    db.execute('insert into "' + table + '" values (?)', ("evidence",))
                with self.assertRaises(ValueError):
                    self.inspect()
                with closing(sqlite3.connect(self.profile / "state.db")) as db, db:
                    db.execute('delete from "' + table + '"')

    def test_rejects_unsettled_or_used_native_session(self):
        for sql in ("update sessions set ended_at=null", "update sessions set api_call_count=1",
                    "update sessions set input_tokens=1", "update sessions set end_reason='completed'"):
            with self.subTest(sql=sql):
                with closing(sqlite3.connect(self.profile / "state.db")) as db, db:
                    db.execute(sql)
                with self.assertRaises(ValueError):
                    self.inspect()
                with closing(sqlite3.connect(self.profile / "state.db")) as db, db:
                    db.execute("update sessions set ended_at=10,api_call_count=0,input_tokens=0,end_reason='ws_orphan_reap'")

    def test_rejects_other_failure_nonzero_tokens_and_session_identity(self):
        for changes in ({"error": "Provider failed"}, {"session_id": "native"}, {"tokens": {"input": 1, "output": 0, "total": 1}}, {"tokens": {}}):
            with self.subTest(changes=changes):
                original = self.events[-1]
                self.events[-1] = {**original, **changes}
                self.write_events()
                with self.assertRaises(ValueError):
                    self.inspect()
                self.events[-1] = original
        self.write_events()

    def test_rejects_captures_followups_calendar_changes_and_stale_sources(self):
        for filename in ("usage-1.json", "session-1.jsonl", "prompt-2.txt"):
            save(self.run / filename, {})
            with self.assertRaises(ValueError):
                self.inspect()
            (self.run / filename).unlink()
        save(self.profile / "request_dump_one.json", {})
        with self.assertRaises(ValueError):
            self.inspect()
        (self.profile / "request_dump_one.json").unlink()
        save(self.run / "receipt.json", {**self.receipt, "sources": {}})
        with self.assertRaises(ValueError):
            self.inspect()
        save(self.run / "receipt.json", self.receipt)
        save(self.run / "audit.json", [{"tool": "get_event"}])
        with self.assertRaises(ValueError):
            self.inspect()


if __name__ == "__main__":
    unittest.main()
