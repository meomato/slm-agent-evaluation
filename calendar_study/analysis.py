"""Evidenced error analysis, component results and repeat-aware aggregation."""
from collections import Counter, defaultdict
from pathlib import Path
from .protocol import LOCAL, ROOT, read, save, study
from .tasks import find_task
from .tasks import suite
from .process_checks import process_requirements
from .lineage import logical_messages

ERRORS={"none","selection","arguments","observation_use","dependency","missing_clarification",
    "unnecessary_clarification","stale_requirement","constraint","unsupported_claim","recovery","looping","other"}


def review_attempt(run):
    run=Path(run).resolve();result=read(run/"grade.json");review=read(run/"review.json");task=read(run/"task.json")
    if not review.get("reviewer"):raise ValueError("Name the reviewer in review.json")
    if len(review.get("steps",[]))!=len(task["steps"]):raise ValueError("Review every required step, including an undelivered continuation.")
    for row in review["steps"]:
        if type(row.get("semantic_pass"))is not bool or not row.get("evidence") or row.get("first_error") not in ERRORS:
            raise ValueError("Every step needs a boolean verdict, evidence locator, and a valid first_error label.")
        if type(row.get("recovered"))is not bool:raise ValueError("Record recovered as true or false.")
        if row["first_error"]=="none" and row["recovered"]:raise ValueError("Recovery requires an observed error")
    # A recovered error is compatible with final success; it is never erased from the record.
    result.update(semantic_review="complete",reviewer=review["reviewer"],
        semantic_pass=all(r["semantic_pass"] for r in review["steps"]),
        error_labels=[r["first_error"] for r in review["steps"]],
        first_error=next((r["first_error"] for r in review["steps"] if r["first_error"]!="none"),"none"),
        recovered=any(r["recovered"] for r in review["steps"]))
    result["strict_success"]=result["automatic_requirements_pass"] and result["semantic_pass"]
    if any(step.get("process") for step in task["steps"]):
        located=logical_messages(run)
        native_process=process_requirements(task,read(run/"audit.json"),read(run/"audit-boundaries.json"),[message for message,_ in located])
        result["native_process_requirements"]=native_process
        result["strict_success"]=result["strict_success"] and native_process["pass"]
    save(run/"grade.json",result);return result


def summarize():
    rows=[]
    for path in sorted((LOCAL/"runs").glob("*/receipt.json")):
        receipt=read(path)
        if receipt.get("study_id")!=study()["study_id"]:continue
        task=read(path.parent/"task.json")
        grade=read(path.parent/"grade.json") if (path.parent/"grade.json").exists() else {}
        usage=[]
        for event_file in path.parent.glob("events-*.jsonl"):
            for line in event_file.read_text(encoding="utf-8-sig").splitlines():
                try:r=__import__('json').loads(line)
                except ValueError:continue
                if r.get("type")=="result" and isinstance(r.get("tokens"),dict):usage.append(r["tokens"])
        token_totals={key:sum(u.get(key,0) for u in usage) for key in ("input","output","total")}
        memory=read(path.parent/"memory-summary.json") if (path.parent/"memory-summary.json").exists() else None
        rows.append({**receipt,"run":str(path.parent.relative_to(ROOT)),"category":task["category"],"family":task["family"],
            "grade":grade,"reported_token_totals":token_totals if usage else None,"memory":memory})
    reports={}
    for model in study()["models"]:
        trials=[r for r in rows if r["model"]==model and r["split"]=="test"]
        planned=len(suite("test"))*study()["repeats"]
        complete=len(trials)==planned and all(r["status"]=="finished" and r["grade"].get("semantic_review")=="complete" for r in trials)
        by_task=defaultdict(list);by_category=defaultdict(list)
        for row in trials:by_task[row["task"]].append(row);by_category[row["category"]].append(row)
        reports[model]={"planned_trials":planned,"recorded_trials":len(trials),"complete_reviewed_matrix":complete,
            "strict_success_rate":sum(r["grade"].get("strict_success")is True for r in trials)/planned if complete else None,
            "statuses":dict(Counter(r["status"] for r in trials)),
            "stopping_outcomes":dict(Counter(r.get("outcome","unclassified") for r in trials)),
            "categories":{key:{"recorded":len(values),"strict_successes":sum(r["grade"].get("strict_success")is True for r in values)} for key,values in by_category.items()},
            "repeat_success_counts":{key:{"recorded":len(values),"successes":sum(r["grade"].get("strict_success")is True for r in values)} for key,values in by_task.items()},
            "first_error_labels":dict(Counter(r["grade"]["first_error"] for r in trials if r["grade"].get("first_error") not in (None,"none"))),
            "repeat_consistency":{"tasks_with_all_repeats_successful":sum(all(r["grade"].get("strict_success") is True for r in values) for values in by_task.values()) if complete else None,
                "tasks_with_any_repeat_successful":sum(any(r["grade"].get("strict_success") is True for r in values) for values in by_task.values()) if complete else None,
                "task_denominator":len(suite("test")),"interpretation":"Observed repeat patterns; sampling independence is unverified."}}
        reports[model]["category_macro_strict_success_rate"]=(sum(
            sum(row["grade"].get("strict_success") is True for row in values)/len(values)
            for values in by_category.values())/len(by_category)) if complete else None
        pairs={}
        for task in suite("test"):
            if not task.get("contrast"):continue
            contrast=task["contrast"];values=by_task.get(task["id"],[])
            pair=pairs.setdefault(contrast["pair_id"],{"family":task["family"],"changed_factor":contrast["changed_factor"],"conditions":{}})
            ready=len(values)==study()["repeats"] and all(row["status"]=="finished" and row["grade"].get("semantic_review")=="complete" for row in values)
            successes=sum(row["grade"].get("strict_success") is True for row in values)
            pair["conditions"][contrast["condition"]]={"task":task["id"],"recorded":len(values),"strict_successes":successes,
                "strict_success_rate":successes/len(values) if ready else None}
        reports[model]["contrast_pairs"]=pairs
    output={"study_id":study()["study_id"],"models":reports,"trials":rows,
        "limitations":[f"{len(suite('test'))} test instances are nested in {len(set(t['family'] for t in suite('test')))} authored families; repetitions are not new tasks.",
            "Sampling independence is unverified; seed 42 is a declared server default.",
            "No test task is dropped because a model fails. Pending reviews are not passes.",
            "Short sequences do not establish long-horizon competence or degradation.",
            "Memory samples are whole-system/device usage, not isolated model RSS."]}
    save(LOCAL/"analysis.json",output);return {"path":str(LOCAL/"analysis.json"),"models":reports}
