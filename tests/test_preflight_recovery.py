"""Recovery must preserve evidence and reject every possibly executed attempt."""
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest

from calendar_study.protocol import read, save
from calendar_study.store import Calendar
from calendar_study.tasks import find_task
from tools.prepare_test import inspect_startup_failure, release_startup_slot


class PreflightRecoveryTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name) / "calendar"
        self.run = self.root / "runs" / "startup-failure"
        self.profile = Path(temporary.name) / "profiles/calendar-test"
        self.run.mkdir(parents=True)
        self.profile.mkdir(parents=True)
        self.task = find_task("single-read-1")
        self.protocol = {"study": {"study_id": "calendar-v2", "models": ["qwen3.5-2b"], "repeats": 3,
                                    "hermes_revision": "pinned"}, "sources": {"source": "sha"}, "tasks": [self.task]}
        self.receipt = {"study_id": "calendar-v2", "task": self.task["id"], "model": "qwen3.5-2b", "repeat": 1,
                        "split": "test", "sources": self.protocol["sources"], "status": "technical_failure",
                        "session_id": None, "active_seconds": 0, "observed_turn_wall_seconds": 0,
                        "profile_home": str(self.profile)}
        save(self.run / "receipt.json", self.receipt)
        save(self.run / "task.json", self.task)
        save(self.run / "stage.json", {"stage": "gateway_readiness"})
        save(self.run / "gateway-readiness.stdout", {"state": "starting", "reason_code": "deadline", "client_code_sha": "pinned"})
        calendar = Calendar(self.run / "calendar.sqlite")
        calendar.initialize(self.task["initial"])
        save(self.run / "final-state.json", calendar.snapshot())
        save(self.run / "audit.json", [])
        with closing(sqlite3.connect(self.profile / "state.db")) as db, db:
            for table in ("sessions", "messages", "session_model_usage", "session_admissions", "session_turn_leases"):
                db.execute('create table "' + table + '" (value text)')

    def inspect(self):
        return inspect_startup_failure(self.run, root=self.root, protocol=self.protocol)

    def test_release_preserves_original_receipt_and_records_incident(self):
        originals = {p.name: p.read_bytes() for p in self.run.iterdir()}
        check = self.inspect()
        record = release_startup_slot(self.run, check, self.root / "preflight/check")
        self.assertFalse((self.run / "receipt.json").exists())
        self.assertEqual((self.run / "receipt.preflight-failure.json").read_bytes(), originals.pop("receipt.json"))
        for name, data in originals.items():
            self.assertEqual((self.run / name).read_bytes(), data)
        self.assertFalse(record["counts_as_model_attempt"])
        self.assertEqual(record["model_requests"], 0)
        self.assertEqual(read(self.run / "recovery-decision.json"), record)

    def test_rejects_executed_finished_stale_or_incomplete_receipts(self):
        for changes in ({"status": "finished"}, {"session_id": "native"}, {"active_seconds": 0.1},
                        {"observed_turn_wall_seconds": None}, {"sources": {}}, {"repeat": 4},
                        {"turn_outcomes": [{"kind": "completed"}]}):
            with self.subTest(changes=changes):
                save(self.run / "receipt.json", {**self.receipt, **changes})
                with self.assertRaises(ValueError):
                    self.inspect()
                self.assertTrue((self.run / "receipt.json").exists())
        save(self.run / "receipt.json", self.receipt)
        save(self.run / "stage.json", {"stage": "model_turn", "turn": 1})
        with self.assertRaises(ValueError):
            self.inspect()

    def test_rejects_even_terminal_admission_or_native_request(self):
        for table in ("sessions", "messages", "session_model_usage", "session_admissions", "session_turn_leases"):
            with self.subTest(table=table):
                with closing(sqlite3.connect(self.profile / "state.db")) as db, db:
                    db.execute('insert into "' + table + '" values (?)', ("terminal",))
                with self.assertRaises(ValueError):
                    self.inspect()
                with closing(sqlite3.connect(self.profile / "state.db")) as db, db:
                    db.execute('delete from "' + table + '"')
        save(self.profile / "request_dump_test.json", {})
        with self.assertRaises(ValueError):
            self.inspect()

    def test_rejects_calendar_reads_mutations_and_execution_artifacts(self):
        calendar = Calendar(self.run / "calendar.sqlite")
        calendar.call("get_event", {"event_id": self.task["initial"][0]["id"]})
        with self.assertRaises(ValueError):
            self.inspect()
        with closing(sqlite3.connect(calendar.path)) as db, db:
            db.execute("delete from audit")
            db.execute("update events set title='changed' where id=?", (self.task["initial"][0]["id"],))
        with self.assertRaises(ValueError):
            self.inspect()
        save(self.run / "prompt-1.txt", {"prompt": "not sent yet"})
        with self.assertRaises(ValueError):
            self.inspect()

    def test_refuses_changed_receipt_and_overwriting_preserved_failure(self):
        check = self.inspect()
        save(self.run / "receipt.json", {**self.receipt, "new": "evidence"})
        with self.assertRaises(ValueError):
            release_startup_slot(self.run, check, self.root / "preflight/check")
        save(self.run / "receipt.json", self.receipt)
        check = self.inspect()
        save(self.run / "receipt.preflight-failure.json", {"keep": True})
        with self.assertRaises(ValueError):
            release_startup_slot(self.run, check, self.root / "preflight/check")
        self.assertEqual(read(self.run / "receipt.preflight-failure.json"), {"keep": True})


if __name__ == "__main__":
    unittest.main()
