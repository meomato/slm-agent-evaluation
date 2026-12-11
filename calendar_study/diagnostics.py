"""Unattended dev collection: one attempt per task, failures retained, no retries.

Model inference occurs only when the user explicitly launches this batch. The
module is also testable with offline prepare/run callbacks.
"""
from collections import Counter
import contextlib
from datetime import datetime
import json
from pathlib import Path
import shutil
import sqlite3
import sys
import time
import traceback
import uuid
from .protocol import LOCAL, read, save, source_fingerprint, study
from .tasks import suite
from .quiescence import require_quiescent


class Tee:
    def __init__(self,terminal,log):self.terminal,self.log=terminal,log
    def write(self,value):
        self.terminal.write(value);self.log.write(value);self.flush();return len(value)
    def flush(self):self.terminal.flush();self.log.flush()
    def isatty(self):return False
    @property
    def encoding(self):return getattr(self.terminal,"encoding","utf-8")


def harvest(run):
    """Snapshot this fresh profile's raw evidence, including failed exports.

    An unsettled admission blocks additional inference until reviewed; continuing
    the report must not overlap a detached gateway turn with another model task.
    """
    report={"files":[],"errors":[],"unsettled_turn":False,"model_requests":0}
    receipt=read(run/"receipt.json")
    profile=receipt.get("profile_home")
    if not profile and (run/"profile-provisioning.json").exists():profile=read(run/"profile-provisioning.json").get("profile_home")
    if not profile:
        save(run/"harvest.json",report);return report
    profile=Path(profile)
    try:
        for folder,pattern,target in ((profile/"logs","*.log","profile-logs"),(profile/"sessions","request_dump_*.json","profile-requests")):
            for path in folder.glob(pattern):
                destination=run/target/path.name;destination.parent.mkdir(parents=True,exist_ok=True)
                shutil.copyfile(path,destination);report["files"].append(str(destination.relative_to(run)))
        database=profile/"state.db"
        stage=read(run/"stage.json").get("stage") if (run/"stage.json").exists() else "preflight"
        may_have_run=stage in ("model_turn","capture_and_grade")
        if database.exists():
            with contextlib.closing(sqlite3.connect(database.resolve().as_uri()+"?mode=ro",uri=True,timeout=5)) as source:
                tables={row[0] for row in source.execute("select name from sqlite_master where type='table'")}
                if "session_admissions" in tables:
                    pending=source.execute("select admission_id,status from session_admissions where status!='terminal'").fetchall()
                    report["unsettled_turn"]=bool(pending)
                    report["unsettled_admissions"]=[{"id":a,"status":s} for a,s in pending]
                elif may_have_run:report["unsettled_turn"]=True
                started=time.monotonic()
                def progress(*args):
                    if time.monotonic()-started>10:raise TimeoutError("Diagnostic database snapshot exceeded ten seconds")
                with contextlib.closing(sqlite3.connect(run/"hermes-state.sqlite")) as destination:
                    source.backup(destination,pages=100,progress=progress,sleep=0.1)
                report["files"].append("hermes-state.sqlite")
        elif may_have_run:report["unsettled_turn"]=True
    except Exception:
        report["errors"].append(traceback.format_exc())
        if receipt.get("status") in ("running","technical_failure","interrupted"):
            report["unsettled_turn"]=True
    save(run/"harvest.json",report)
    return report


def write_report(folder,report):
    report["counts"]=dict(Counter(row["status"] for row in report["tasks"]))
    rows=report["tasks"]
    report["recording"]={"finished":sum(r["status"]=="finished" for r in rows),
        "technical_failures":sum(r["status"]=="technical_failure" for r in rows),
        "blocked":sum(r["status"]=="blocked" for r in rows),
        "operator_interruptions":sum(r["status"]=="interrupted" for r in rows),
        "harvest_errors":sum(r.get("harvest_errors",0) for r in rows)}
    report["task_outcomes"]=dict(Counter(r["outcome"] for r in rows if r.get("outcome")))
    report["automatic_checks"]={"passed":sum(r.get("automatic_requirements_pass") is True for r in rows),
        "failed":sum(r.get("automatic_requirements_pass") is False for r in rows),
        "not_evaluated":sum(r.get("automatic_requirements_pass") is None for r in rows)}
    report["semantic_review"]={"status":"separate_review_required","note":"Automatic checks do not certify factual correctness or clarification. See per-attempt review and evidence."}
    report["updated_at"]=datetime.now().astimezone().isoformat()
    save(folder/"summary.json",report)
    issues=[row for row in report["tasks"] if row["status"] in ("technical_failure","blocked","interrupted") or row.get("harvest_errors") or row.get("automatic_requirements_pass") is False or row.get("outcome") not in (None,"completed")]
    save(folder/"issues.json",{"issues":issues,"note":"Observed recording/stopping/automatic-check issues. Factual answer errors still need semantic review."})
    lines=["# Dev diagnostic collection","",f"Status: {report['status']}. This is diagnostic evidence, not a model score.","",
        f"Recording: {json.dumps(report['recording'])}. Task outcomes: {json.dumps(report['task_outcomes'])}.","",
        f"Automatic checks: {json.dumps(report['automatic_checks'])}. Semantic answer review is separate and still required.","",
        "Outcome is the native stopping classification of recorded turns, not proof that all requested user steps succeeded.","",
        "Scripted clarification replies are supplied without a human question check. These attempts cannot satisfy ordinary dev readiness or enter the baseline test.","",
        "| Model | Task | Recording status | Outcome | Automatic checks | Evidence |","| --- | --- | --- | --- | --- | --- |"]
    for row in report["tasks"]:
        evidence=f"[{row['task']}]({row['evidence']}/receipt.json)"
        lines.append(f"| {row['model']} | {row['task']} | {row['status']} | {row.get('outcome') or ''} | {row.get('automatic_requirements_pass','pending')} | {evidence} |")
    for model,error in report.get("preparation_errors",{}).items():
        lines += ["",f"## Model preparation: {model}","",error["error"],"",f"See `{error['traceback']}`."]
    for row in report["tasks"]:
        if row.get("error"):
            lines += ["",f"## {row['model']} / {row['task']}","",row["error"],"",f"See `{row['evidence']}/traceback.log` and the per-attempt evidence."]
    (folder/"summary.md").write_text("\n".join(lines)+"\n",encoding="utf-8")


def run_diagnostics(models=None,tasks=None,*,prepare_fn=None,run_fn=None):
    models=list(study()["models"] if models is None else models)
    tasks=list(suite("dev") if tasks is None else tasks)
    if not models or len(set(models))!=len(models) or any(m not in study()["models"] for m in models):
        raise ValueError("Choose each declared model at most once")
    if not tasks or any(t["split"]!="dev" for t in tasks) or len({t["id"] for t in tasks})!=len(tasks):
        raise ValueError("Diagnostics accepts distinct dev tasks only")
    if prepare_fn is None or run_fn is None:
        from .runner import prepare_model,run_task
        prepare_fn=prepare_model if prepare_fn is None else prepare_fn
        run_fn=run_task if run_fn is None else run_fn
    folder=LOCAL/"diagnostics"/(datetime.now().strftime("%Y%m%d-%H%M%S")+"-"+uuid.uuid4().hex[:6])
    folder.mkdir(parents=True,exist_ok=False)
    report={"purpose":"diagnostic","status":"running","baseline_eligible":False,"models":models,
        "attempt_retries":0,"clarification_delivery":"scripted_without_human_question_verification",
        "sources":source_fingerprint(),"preparation_errors":{},"tasks":[]}
    for model in models:
        for task in tasks:
            relative=Path(model)/task["id"];run=folder/relative;run.mkdir(parents=True)
            save(run/"receipt.json",{"purpose":"diagnostic","baseline_eligible":False,"study_id":study()["study_id"],
                "model":model,"task":task["id"],"split":"dev","repeat":1,"status":"queued","sources":report["sources"]})
            save(run/"task.json",task)
            report["tasks"].append({"model":model,"task":task["id"],"status":"queued","evidence":relative.as_posix()})
    write_report(folder,report)
    active=None;blocked=None
    with (folder/"console.log").open("w",encoding="utf-8") as console,contextlib.redirect_stdout(Tee(sys.stdout,console)),contextlib.redirect_stderr(Tee(sys.stderr,console)):
        print("Diagnostic evidence directory: "+str(folder),flush=True)
        try:
            for model in models:
                model_error=None
                if not blocked:
                    print("Preparing diagnostic model: "+model,flush=True)
                    try:
                        require_quiescent(LOCAL)
                        prepare_fn(model)
                    except Exception:
                        model_error=traceback.format_exc()
                        (folder/(model+"-preparation.traceback.log")).write_text(model_error,encoding="utf-8")
                        report["preparation_errors"][model]={"error":model_error.strip().splitlines()[-1],"traceback":model+"-preparation.traceback.log"}
                for task in tasks:
                    active=next(r for r in report["tasks"] if r["model"]==model and r["task"]==task["id"])
                    run=folder/active["evidence"];receipt=read(run/"receipt.json")
                    if blocked or model_error:
                        reason=blocked or "Model preparation failed: "+model_error.strip().splitlines()[-1]
                        active.update(status="blocked",error=reason)
                        receipt.update(status="blocked",error=reason)
                        save(run/"receipt.json",receipt)
                        (run/"traceback.log").write_text(model_error or reason,encoding="utf-8")
                        write_report(folder,report);active=None;continue
                    print(f"Diagnostic task: {model} / {task['id']}",flush=True)
                    active["status"]="running";receipt["status"]="prepared"
                    save(run/"receipt.json",receipt);write_report(folder,report)
                    try:
                        run_fn(task,model,diagnostic_run=run)
                        receipt=read(run/"receipt.json")
                        active.update(status=receipt["status"],outcome=receipt.get("outcome"))
                        if (run/"grade.json").exists():
                            grade=read(run/"grade.json")
                            active.update(state_success=grade.get("state_success"),automatic_requirements_pass=grade.get("automatic_requirements_pass"),semantic_review=grade.get("semantic_review"))
                    except Exception as error:
                        text=traceback.format_exc();(run/"traceback.log").write_text(text,encoding="utf-8")
                        active.update(status="technical_failure",error=repr(error))
                        receipt=read(run/"receipt.json");receipt.update(status="technical_failure",error=repr(error))
                        save(run/"receipt.json",receipt)
                        print("Recorded diagnostic error; proceeding after evidence capture: "+repr(error),flush=True)
                    finally:
                        try:
                            active["stage"]=read(run/"stage.json") if (run/"stage.json").exists() else {"stage":"preflight"}
                            evidence=harvest(run)
                        except Exception:
                            text=traceback.format_exc();(run/"harvest-error.log").write_text(text,encoding="utf-8")
                            evidence={"errors":[text],"unsettled_turn":True}
                        active["harvest_errors"]=len(evidence["errors"])
                        if evidence["unsettled_turn"]:
                            blocked="Previous gateway turn is not confirmed settled. Remaining slots are recorded as blocked; no overlapping model inference or model switch is started."
                        write_report(folder,report)
                    active=None
            if any(r["status"]!="finished" or r.get("harvest_errors") for r in report["tasks"]):
                report["status"]="completed_with_infrastructure_errors"
            elif any(r.get("automatic_requirements_pass") is False or r.get("outcome") not in (None,"completed") for r in report["tasks"]):
                report["status"]="completed_with_task_failures"
            else:report["status"]="completed"
        except KeyboardInterrupt:
            report["status"]="interrupted"
            if active is not None:
                active.update(status="interrupted",error="Stopped by operator")
                run=folder/active["evidence"];receipt=read(run/"receipt.json");receipt["status"]="interrupted";save(run/"receipt.json",receipt)
                (run/"traceback.log").write_text(traceback.format_exc(),encoding="utf-8")
        finally:
            write_report(folder,report)
            print("Diagnostic collection: "+report["status"]+"; counts="+json.dumps(report.get("counts",{})),flush=True)
            print("Recording: "+json.dumps(report["recording"])+"; automatic checks="+json.dumps(report["automatic_checks"])+"; semantic review: separate review required",flush=True)
            print("Report: "+str(folder/"summary.md"),flush=True)
    return {"directory":str(folder),"status":report["status"],"counts":report["counts"]}
