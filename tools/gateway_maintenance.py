"""Preserve idle study data while bounding native gateway cold-start recovery.

Only the shared routing index and parked markers are changed. Callers must hold
the project execution lock and verify global quiescence. Native gateway locks
are held throughout maintenance, so a live host is never edited or stopped.
"""
from __future__ import annotations

from contextlib import closing, contextmanager, ExitStack
from datetime import datetime
import json
import os
from pathlib import Path
import sqlite3

from calendar_study.protocol import read, save


class GatewayBusy(RuntimeError):
    pass


# Pinned gateway/status.py locks beyond its JSON owner record on Windows.
WINDOWS_GATEWAY_LOCK_OFFSET = 1024 * 1024


@contextmanager
def gateway_lock(home):
    """Use the pinned Hermes lock byte without rewriting its owner record."""
    with (Path(home) / "gateway.lock").open("a+b") as handle:
        handle.seek(WINDOWS_GATEWAY_LOCK_OFFSET if os.name == 'nt' else 0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            raise GatewayBusy("Gateway lock is held or cannot be verified: " + str(home)) from error
        try:
            yield
        finally:
            handle.seek(WINDOWS_GATEWAY_LOCK_OFFSET if os.name == 'nt' else 0)
            if os.name == "nt":
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def checked_profile(home, profile):
    home, profile = Path(home).resolve(), Path(profile)
    resolved = profile.resolve()
    if (profile.is_symlink() or resolved != profile.absolute()
            or resolved.parent != home / "profiles"
            or not resolved.name.startswith("calendar-") or not resolved.is_dir()):
        raise ValueError("Profile is outside the project's ordinary calendar installation: " + str(profile))
    return resolved


def finished_profiles(home, root):
    """An unfinished/unknown receipt prevents retirement of its whole profile."""
    grouped = {}
    for path in (Path(root) / "runs").glob("*/receipt.json"):
        receipt = read(path)
        if receipt.get("profile_home"):
            profile = checked_profile(home, receipt["profile_home"])
            grouped.setdefault(profile, []).append(receipt)
    return {p for p, rows in grouped.items() if all(r.get("status") == "finished" for r in rows)}


def readonly(path):
    path = Path(path)
    if path.is_symlink() or path.resolve().parent != path.parent.resolve():
        raise ValueError("Refusing a redirected native database")
    return sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=3)


def check_idle(profile):
    with closing(readonly(profile / "state.db")) as db:
        pending = db.execute("SELECT COUNT(*) FROM session_admissions WHERE status IS NULL OR status!='terminal'").fetchone()[0]
        leases = db.execute("SELECT COUNT(*) FROM session_turn_leases").fetchone()[0]
    if pending or leases:
        raise RuntimeError("Native admissions or turn leases are not settled: " + str(profile))


def routing_rows(db):
    return db.execute("SELECT scope,session_key,entry_json,updated_at FROM gateway_routing ORDER BY scope,session_key").fetchall()


def maintain_cold_gateway(home, keep_profile, root, report_directory):
    """Archive only recorded finished routes when the root and profile locks are free.

    A running gateway skips cleanup and proceeds through ordinary readiness.
    Unknown routes are retained, and an ambiguous legacy mirror is never edited.
    The SQLite backup and exact rows are saved before any index/marker mutation.
    """
    home = Path(home).resolve()
    keep_profile = checked_profile(home, keep_profile)
    report_directory = Path(report_directory)
    try:
        with ExitStack() as locks:
            locks.enter_context(gateway_lock(home))
            profiles = finished_profiles(home, root)
            for profile in sorted(profiles | {keep_profile}):
                locks.enter_context(gateway_lock(profile))
            return _maintain_locked(home, keep_profile, profiles, report_directory)
    except GatewayBusy as error:
        result = {"action": "skipped_gateway_running_or_lock_unverifiable", "detail": str(error),
                  "archived_routes": 0, "parked_profiles": 0, "model_requests": 0}
        save(report_directory / "gateway-maintenance.json", result)
        return result


def _maintain_locked(home, keep_profile, profiles, report_directory):
    for profile in profiles:
        check_idle(profile)
    database = home / "state.db"
    if not database.exists():
        result = {"action": "skipped_no_root_database", "archived_routes": 0,
                  "parked_profiles": 0, "model_requests": 0}
        save(report_directory / "gateway-maintenance.json", result)
        return result
    with closing(readonly(database)) as db:
        original = routing_rows(db)
    candidates = []
    scope_expected = str((home / "sessions").resolve())
    for row in original:
        scope, key, payload, _ = row
        parts = key.split(":")
        if len(parts) < 2 or not parts[1].startswith("calendar-"):
            continue
        # Match the full, already validated profile path, never a loose prefix.
        profile = home / "profiles" / parts[1]
        if profile not in profiles:
            continue
        if scope != scope_expected:
            raise RuntimeError("Unexpected calendar routing namespace; no maintenance applied")
        entry = json.loads(payload)
        if entry.get("active_turn_token") or entry.get("active_turn_started_at"):
            raise RuntimeError("Routing entry still names an active turn; no maintenance applied")
        with closing(readonly(profile / "state.db")) as db:
            if not db.execute("SELECT 1 FROM sessions WHERE id=?", (entry.get("session_id"),)).fetchone():
                raise RuntimeError("Routing entry has no durable session in its own profile")
        candidates.append(row)
    park = sorted(p for p in profiles if p != keep_profile and not (p / "gateway.parked").exists())
    if candidates and (home / "sessions/sessions.json").exists():
        raise RuntimeError("Legacy routing mirror needs separate review; no maintenance applied")
    if not candidates and not park:
        result = {"action": "no_finished_metadata_to_archive", "archived_routes": 0,
                  "parked_profiles": 0, "model_requests": 0}
        save(report_directory / "gateway-maintenance.json", result)
        return result
    report_directory.mkdir(parents=True, exist_ok=True)
    backup_path = report_directory / "gateway-state-before.sqlite"
    # Reserve the backup name before opening SQLite, so prior evidence is never replaced.
    with backup_path.open("xb"):
        pass
    with closing(readonly(database)) as source, closing(sqlite3.connect(backup_path)) as backup:
        source.backup(backup)
    before = {"recorded_at": datetime.now().astimezone().isoformat(), "routing_rows": candidates,
              "park_profiles": [str(p) for p in park], "keep_profile": str(keep_profile),
              "backup": str(backup_path), "model_requests": 0}
    save(report_directory / "gateway-maintenance-before.json", before)
    created = []
    try:
        with closing(sqlite3.connect(database, timeout=3)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if routing_rows(db) != original:
                raise RuntimeError("Routing index changed after backup; maintenance refused")
            if candidates and (home / "sessions/sessions.json").exists():
                raise RuntimeError("Legacy mirror appeared after inspection; maintenance refused")
            # Recheck native state after taking all locks and creating the backup.
            for profile in profiles:
                check_idle(profile)
            for scope, key, payload, updated_at in candidates:
                if db.execute("DELETE FROM gateway_routing WHERE scope=? AND session_key=? AND entry_json=? AND updated_at=?",
                              (scope, key, payload, updated_at)).rowcount != 1:
                    raise RuntimeError("Reviewed routing row changed; maintenance refused")
            for profile in park:
                marker = profile / "gateway.parked"
                with marker.open("xb"):
                    pass
                created.append(marker)
    except BaseException:
        for marker in created:
            marker.unlink()  # Only empty markers created by this transaction; no evidence files.
        raise
    result = {"action": "archived_finished_metadata", "archived_routes": len(candidates),
              "parked_profiles": len(park), "keep_profile": str(keep_profile),
              "backup": str(backup_path), "model_requests": 0,
              "scope": "Shared routing index and native parked markers only; session/message/usage/admission tables and run evidence retained.",
              "measurement_note": "Record this maintenance boundary when comparing wall time or memory."}
    save(report_directory / "gateway-maintenance.json", result)
    return result
