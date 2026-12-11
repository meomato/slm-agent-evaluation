"""Persistently check owned native admissions before starting/switching a model.

No gateway is started, no admission is cancelled, and no evidence is deleted.
Only the project's recorded profile databases are read.
"""
import contextlib
from datetime import datetime
from pathlib import Path
import sqlite3
from .protocol import LOCAL,read,save


def inspect_unsettled(root=None):
    root=Path(LOCAL if root is None else root)
    pending=[];checked=[];seen=set()
    receipts=list((root/"runs").glob("*/receipt.json"))+list((root/"diagnostics").glob("*/*/*/receipt.json"))
    for path in receipts:
        try:
            receipt=read(path);profile=receipt.get("profile_home")
            if not profile and (path.parent/"profile-provisioning.json").exists():profile=read(path.parent/"profile-provisioning.json").get("profile_home")
            if not profile:continue
            profile=Path(profile).resolve()
            if profile in seen:continue
            seen.add(profile)
            stage=read(path.parent/"stage.json").get("stage") if (path.parent/"stage.json").exists() else None
            may_have_run=bool(receipt.get("session_id") or receipt.get("observed_turn_wall_seconds") or stage in ("model_turn","capture_and_grade") or list(path.parent.glob("events-*.jsonl")))
            database=profile/"state.db"
            if not database.exists():
                if may_have_run:pending.append({"run":str(path.parent),"profile":str(profile),"reason":"Native execution database unavailable after possible execution"})
                continue
            with contextlib.closing(sqlite3.connect(database.as_uri()+"?mode=ro",uri=True,timeout=2)) as db:
                tables={row[0] for row in db.execute("select name from sqlite_master where type='table'")}
                if "session_admissions" not in tables:
                    if may_have_run:pending.append({"run":str(path.parent),"profile":str(profile),"reason":"Native admission state unavailable"})
                    continue
                rows=db.execute("select admission_id,status from session_admissions where status!='terminal'").fetchall()
            checked.append(str(profile))
            if rows:pending.append({"run":str(path.parent),"profile":str(profile),"reason":"Unsettled native admissions",
                "admissions":[{"id":a,"status":s} for a,s in rows]})
        except Exception as error:
            pending.append({"run":str(path.parent),"reason":"Unable to verify recorded execution state","error":repr(error)})
    report={"checked_at":datetime.now().astimezone().isoformat(),"settled":not pending,"pending":pending,
        "checked_profiles":checked,"model_requests":0}
    root.mkdir(parents=True,exist_ok=True);save(root/"unsettled-work.json",report)
    return report


def require_quiescent(root=None):
    report=inspect_unsettled(root)
    if not report["settled"]:
        raise RuntimeError("Previous project gateway work is unsettled or unverifiable. No model preparation/inference started; inspect unsettled-work.json and let or explicitly interrupt the native session before retrying.")
    return report
