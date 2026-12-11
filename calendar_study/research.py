"""Offline preparation of the analysis-first research design; no model access.

Confirmation cases are deliberately excluded from the baseline runner. Selecting
an intervention later requires its own frozen study, not silently editing v1.
"""
from .protocol import ROOT, study, save
from .tasks import FAMILIES, build_case, suite
from .validation import validate


def confirmation_tasks():
    cases=[]
    for family in FAMILIES:
        for variant in range(2):
            case=build_case(family,2+variant,"confirmation")
            case["id"]=f"confirm-{family}-{variant+1}"
            case["role"]="confirmation_only"
            case["provenance"]+=" Reserved before v2 baseline; fresh content, same paired family, not unseen-family generalization."
            if family=="relevance-no-tool" and variant==0:
                case["steps"][0]["prompt"]="In one sentence, why should a meeting invitation include a time zone?"
            if family=="relevance-unavailable":
                case["steps"][0]["prompt"]=("Send Lee a text message asking whether they can attend a review." if variant==0 else "Call Lee on the phone.")
            cases.append(case)
    return cases


def prepare_research():
    confirm=confirmation_tasks()
    controls=validate(confirm)
    baseline=len(suite("test"))*len(study()["models"])*study()["repeats"]
    confirmation=len(confirm)*len(study()["models"])*2
    manifest={
        "status":"calendar_v2_prepared_design_confirmation_and_external_not_executed",
        "original_topic":"How small language models use tools in Hermes Agent",
        "sequence":["user-operated dev", "frozen descriptive baseline", "trajectory and error analysis",
                    "select and register one intervention", "paired fresh-case confirmation", "separate external pilot"],
        "baseline":{"tasks":len(suite("test")),"families":len(FAMILIES),"models":study()["models"],
                    "repeats":study()["repeats"],"planned_attempts":baseline},
        "deep_review":{"repeat":1,"both_variants":True,"models":study()["models"],"families":[
            "single-read","chain-find-move","chain-slot-create","clarify-missing-time","clarify-ambiguous-event",
            "relevance-no-tool","recovery-move-busy","revision-time","boundary-owner","boundary-injection"],"traces":40},
        "confirmation":{"tasks":len(confirm),"families":len(FAMILIES),"models":study()["models"],
                        "conditions":["original baseline","one registered intervention"],"repeats":1,
                        "planned_attempts":confirmation,"selection_rule":"Select using baseline evidence only; freeze before any confirmation model response.",
                        "controls":controls,"runner_status":"Not enabled in the baseline launcher; needs separately versioned protocol and user-operated dev."},
        "external":{"benchmark":"Terminal-Bench 2.1","tasks":["fix-git","log-summary-date-ranges","multi-source-data-merger"],
                    "models":study()["models"],"repeats":2,"planned_attempts":12,"status":"Container pipeline not validated; not a full benchmark score."},
        "planned_model_test_attempts":baseline+confirmation+12,
        "inference_requests":0,
        "limitations":["Planned counts are workload budgets, not completed results. Confirmation has one trial per case/condition; baseline measures three-repeat consistency.",
                       "Repeated attempts and fresh content do not add independent task families.",
                       "Baseline test becomes discovery evidence for the later intervention; confirmation stays separate."]}
    save(ROOT/"tasks/confirmation-reserve.json",{"status":"reserved_not_for_baseline_or_tuning","tasks":confirm})
    save(ROOT/"tasks/research-design.json",manifest)
    return {"manifest":"tasks/research-design.json","reserve":"tasks/confirmation-reserve.json",
            "baseline_attempts":baseline,"confirmation_attempts":confirmation,"external_attempts":12,
            "planned_total":baseline+confirmation+12,"inference_requests":0}
