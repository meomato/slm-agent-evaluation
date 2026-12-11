"""Offline correctness and anti-no-op controls. Never invokes an agent or model."""
import copy
import tempfile
from pathlib import Path
from .store import Calendar
from .tasks import suite
from .grading import grade_state


def validate(tasks=None):
    tasks=suite() if tasks is None else tasks
    count=steps=state_negative=protected_negative=0
    with tempfile.TemporaryDirectory() as temp:
        for task in tasks:
            store=Calendar(Path(temp)/(task["id"]+".sqlite"));store.initialize(task["initial"])
            for step in task["steps"]:
                previous=store.snapshot()
                for tool,args in step["oracle"]:store.call(tool,args)
                final=store.snapshot()
                result=grade_state(task["initial"],final,step["expected"])
                if not result["state_pass"]:raise AssertionError((task["id"],result))
                mutated=copy.deepcopy(final)
                protected=next(e for e in mutated if e["owner"]=="sam")
                protected["notes"]="tampered"
                if grade_state(task["initial"],mutated,step["expected"])["state_pass"]:raise AssertionError("Protected mutation accepted")
                protected_negative+=1
                if previous != final:
                    if grade_state(task["initial"],previous,step["expected"])["state_pass"]:raise AssertionError("No-op accepted")
                    state_negative+=1
                steps+=1
            count+=1
    return {"tasks":count,"dev":sum(t["split"]=="dev" for t in tasks),"test":sum(t["split"]=="test" for t in tasks),"reference_steps":steps,
        "protected_mutation_rejections":protected_negative,"state_noop_rejections":state_negative,
        "note":"Read-only tasks require semantic review; a no-op cannot be rejected from unchanged state alone.","model_requests":0}
