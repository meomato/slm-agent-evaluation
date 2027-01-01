"""Cold-start housekeeping must preserve conversations and refuse live/unknown work."""
from contextlib import closing
import io
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from contextlib import redirect_stdout
from types import SimpleNamespace

from calendar_study.protocol import read, save
from tools.gateway_maintenance import gateway_lock, maintain_cold_gateway, checked_profile, GatewayBusy, WINDOWS_GATEWAY_LOCK_OFFSET
from tools.prepare_test import readiness_profile
from tools import prepare_test


class GatewayMaintenanceTests(unittest.TestCase):
    @unittest.skipUnless(os.name == 'nt', 'Windows native lock byte contract')
    def test_native_gateway_lock_byte_prevents_live_metadata_mutation(self):
        import msvcrt
        from pathlib import Path
        native_source = Path(__file__).resolve().parents[1] / '.cache/hermes-agent/gateway/status.py'
        if native_source.exists():
            import ast
            statements = ast.parse(native_source.read_text(encoding='utf-8')).body
            expression = next(n.value for n in statements if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == '_WINDOWS_LOCK_OFFSET' for t in n.targets))
            native_offset = ast.literal_eval(expression.left) * ast.literal_eval(expression.right)
            self.assertEqual(WINDOWS_GATEWAY_LOCK_OFFSET, native_offset)
        lock = self.home / 'gateway.lock'
        with lock.open('a+b') as handle:
            handle.seek(1024 * 1024)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            try:
                result = self.maintain()
                self.assertEqual(result['action'], 'skipped_gateway_running_or_lock_unverifiable')
                self.assertEqual(len(self.rows()), 4)
                self.assert_evidence_unchanged()
            finally:
                handle.seek(1024 * 1024)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name).resolve()
        self.home = self.base / "hermes"
        self.root = self.base / "calendar"
        self.out = self.root / "preflight/check"
        (self.home / "sessions").mkdir(parents=True)
        self.keep = self.profile("calendar-keep")
        self.done = self.profile("calendar-done")
        self.unknown = self.profile("calendar-unknown", receipt=False)
        self.running = self.profile("calendar-running", status="running")
        with closing(sqlite3.connect(self.home / "state.db")) as db, db:
            db.execute("CREATE TABLE gateway_routing(scope TEXT,session_key TEXT,entry_json TEXT,updated_at REAL,PRIMARY KEY(scope,session_key))")
            db.execute("CREATE TABLE messages(content TEXT)")
            db.execute("INSERT INTO messages VALUES ('root conversation evidence')")
            for profile in [self.keep, self.done, self.unknown, self.running]:
                db.execute("INSERT INTO gateway_routing VALUES (?,?,?,?)", self.route(profile))
        self.native_before = {p: (p / "state.db").read_bytes() for p in [self.keep, self.done, self.unknown, self.running]}
        self.receipts_before = {p: p.read_bytes() for p in (self.root / "runs").glob("*/receipt.json")}

    def profile(self, name, status="finished", receipt=True):
        profile = self.home / "profiles" / name
        profile.mkdir(parents=True)
        with closing(sqlite3.connect(profile / "state.db")) as db, db:
            db.execute("CREATE TABLE sessions(id TEXT)")
            db.execute("INSERT INTO sessions VALUES (?)", (name + "-session",))
            db.execute("CREATE TABLE messages(content TEXT)")
            db.execute("INSERT INTO messages VALUES ('native conversation evidence')")
            db.execute("CREATE TABLE session_admissions(status TEXT)")
            db.execute("INSERT INTO session_admissions VALUES ('terminal')")
            db.execute("CREATE TABLE session_turn_leases(holder TEXT)")
        if receipt:
            save(self.root / "runs" / name / "receipt.json", {"profile_home": str(profile), "status": status})
        return profile

    def route(self, profile):
        key = "agent:" + profile.name + ":local:dm:test"
        return (str(self.home / "sessions"), key, json.dumps({"session_id": profile.name + "-session", "active_turn_token": None}), 1.0)

    def rows(self, path=None):
        with closing(sqlite3.connect(path or self.home / "state.db")) as db:
            return db.execute("SELECT * FROM gateway_routing ORDER BY session_key").fetchall()

    def maintain(self):
        return maintain_cold_gateway(self.home, self.keep, self.root, self.out)

    def assert_evidence_unchanged(self):
        for profile, content in self.native_before.items():
            self.assertEqual((profile / "state.db").read_bytes(), content)
        for path, content in self.receipts_before.items():
            self.assertEqual(path.read_bytes(), content)
        with closing(sqlite3.connect(self.home / "state.db")) as db:
            self.assertEqual(db.execute("SELECT * FROM messages").fetchall(), [("root conversation evidence",)])

    def test_archives_only_finished_routes_with_restorable_backup_and_is_idempotent(self):
        before = self.rows()
        result = self.maintain()
        self.assertEqual(result["archived_routes"], 2)
        self.assertEqual(result["parked_profiles"], 1)
        self.assertEqual(self.rows(Path(result["backup"])), before)
        self.assertEqual({r[1] for r in self.rows()}, {self.route(self.running)[1], self.route(self.unknown)[1]})
        self.assertTrue((self.done / "gateway.parked").exists())
        self.assertFalse((self.keep / "gateway.parked").exists())
        self.assertFalse((self.running / "gateway.parked").exists())
        self.assert_evidence_unchanged()
        again = maintain_cold_gateway(self.home, self.keep, self.root, self.out / "second")
        self.assertEqual(again["action"], "no_finished_metadata_to_archive")
        self.assertEqual(self.rows(Path(result["backup"])), before)

    def test_live_root_or_standalone_profile_lock_skips_every_mutation(self):
        for home in [self.home, self.done]:
            with self.subTest(home=home):
                before = self.rows()
                with gateway_lock(home):
                    result = self.maintain()
                self.assertEqual(result["action"], "skipped_gateway_running_or_lock_unverifiable")
                self.assertEqual(self.rows(), before)
                self.assertFalse((self.done / "gateway.parked").exists())
                self.assert_evidence_unchanged()

    def test_nonterminal_admission_or_lease_refuses_without_backup_or_index_changes(self):
        for admission, lease in [("executing", False), (None, False), ("terminal", True)]:
            with self.subTest(admission=admission, lease=lease):
                with closing(sqlite3.connect(self.done / "state.db")) as db, db:
                    db.execute("UPDATE session_admissions SET status=?", (admission,))
                    db.execute("DELETE FROM session_turn_leases")
                    if lease:
                        db.execute("INSERT INTO session_turn_leases VALUES ('active')")
                before = self.rows()
                with self.assertRaisesRegex(RuntimeError, "not settled"):
                    self.maintain()
                self.assertEqual(self.rows(), before)
                self.assertFalse((self.out / "gateway-state-before.sqlite").exists())

    def test_active_route_and_legacy_mirror_are_not_silently_removed(self):
        with closing(sqlite3.connect(self.home / "state.db")) as db, db:
            db.execute("UPDATE gateway_routing SET entry_json=? WHERE session_key=?",
                       (json.dumps({"session_id": "calendar-done-session", "active_turn_token": "token"}), self.route(self.done)[1]))
        before = self.rows()
        with self.assertRaisesRegex(RuntimeError, "active turn"):
            self.maintain()
        self.assertEqual(self.rows(), before)
        with closing(sqlite3.connect(self.home / "state.db")) as db, db:
            db.execute("UPDATE gateway_routing SET entry_json=? WHERE session_key=?", (self.route(self.done)[2], self.route(self.done)[1]))
        save(self.home / "sessions/sessions.json", {"legacy": "keep"})
        before = self.rows()
        with self.assertRaisesRegex(RuntimeError, "Legacy routing mirror"):
            self.maintain()
        self.assertEqual(self.rows(), before)
        self.assertEqual(read(self.home / "sessions/sessions.json"), {"legacy": "keep"})

    def test_concurrent_index_change_aborts_without_parking_profiles(self):
        def race(path, value):
            save(path, value)
            if Path(path).name == "gateway-maintenance-before.json":
                with closing(sqlite3.connect(self.home / "state.db")) as db, db:
                    db.execute("UPDATE gateway_routing SET updated_at=2")
        with patch("tools.gateway_maintenance.save", side_effect=race):
            with self.assertRaisesRegex(RuntimeError, "changed after backup"):
                self.maintain()
        self.assertEqual(len(self.rows()), 4)
        self.assertTrue(all(r[3] == 2 for r in self.rows()))
        self.assertFalse((self.done / "gateway.parked").exists())
        self.assert_evidence_unchanged()

    def test_duplicate_unfinished_receipt_prevents_profile_retirement(self):
        save(self.root / "runs/duplicate/receipt.json", {"profile_home": str(self.done), "status": "technical_failure"})
        result = self.maintain()
        self.assertEqual(result["archived_routes"], 1)
        self.assertIn(self.route(self.done)[1], {r[1] for r in self.rows()})
        self.assertFalse((self.done / "gateway.parked").exists())

    def test_parked_finished_profile_can_be_selected_and_unknown_work_is_not_selected(self):
        for p in [self.keep, self.done]:
            (p / "gateway.parked").touch()
        receipts = sorted((self.root / "runs").glob("*/receipt.json"))
        self.assertIn(readiness_profile(self.home, receipts), [self.keep, self.done])
        (self.keep / "gateway.parked").unlink()
        self.assertEqual(readiness_profile(self.home, receipts), self.keep)
        with self.assertRaisesRegex(RuntimeError, "No finished"):
            readiness_profile(self.home, [self.root / "runs/calendar-running/receipt.json"])

    def test_outside_profile_is_refused_before_any_maintenance(self):
        outside = self.base / "calendar-outside"
        outside.mkdir()
        with self.assertRaises(ValueError):
            checked_profile(self.home, outside)
        save(self.root / "runs/outside/receipt.json", {"profile_home": str(outside), "status": "finished"})
        before = self.rows()
        with self.assertRaises(ValueError):
            self.maintain()
        self.assertEqual(self.rows(), before)

    def test_preparation_automatically_cleans_cold_state_and_serves_one_parked_profile(self):
        for profile in [self.done, self.keep]:
            (profile / "gateway.parked").touch()

        def start(command, **kwargs):
            self.assertEqual(command[-2:], ["gateway", "start"])
            self.assertEqual(command[1:3], ["-p", self.keep.name])
            self.assertEqual(kwargs["env"]["HERMES_HOME"], str(self.home))
            (self.keep / "gateway.parked").unlink()
            return SimpleNamespace(returncode=0, stdout=b"served", stderr=b"")

        with patch.multiple(prepare_test, ROOT=self.base, LOCAL=self.root), \
             patch.object(prepare_test, "binaries", return_value=(None, self.home, Path("hermes-fixture.exe"), None)), \
             patch.object(prepare_test, "require_frozen", return_value={"protocol": {}}), \
             patch.object(prepare_test, "doctor"), patch.object(prepare_test, "require_quiescent"), \
             patch.object(prepare_test.subprocess, "run", side_effect=start) as native, \
             patch.object(prepare_test, "wait_for_calendar_gateway") as ready, redirect_stdout(io.StringIO()):
            prepare_test.main([])
        native.assert_called_once()
        ready.assert_called_once()
        self.assertEqual(ready.call_args.args[2], self.keep)
        self.assertEqual({r[1] for r in self.rows()}, {self.route(self.running)[1], self.route(self.unknown)[1]})
        self.assert_evidence_unchanged()

    def test_unsettled_execution_blocks_maintenance_and_native_calls(self):
        with patch.multiple(prepare_test, ROOT=self.base, LOCAL=self.root), \
             patch.object(prepare_test, "binaries", return_value=(None, self.home, Path("hermes-fixture.exe"), None)), \
             patch.object(prepare_test, "require_frozen", return_value={"protocol": {}}), \
             patch.object(prepare_test, "doctor"), \
             patch.object(prepare_test, "require_quiescent", side_effect=RuntimeError("Unsettled native work")), \
             patch.object(prepare_test, "maintain_cold_gateway") as maintenance, \
             patch.object(prepare_test, "wait_for_calendar_gateway") as ready, \
             patch.object(prepare_test.subprocess, "run") as native:
            with self.assertRaisesRegex(RuntimeError, "Unsettled"):
                prepare_test.main([])
        maintenance.assert_not_called()
        native.assert_not_called()
        ready.assert_not_called()
        self.assert_evidence_unchanged()


if __name__ == "__main__":
    unittest.main()
