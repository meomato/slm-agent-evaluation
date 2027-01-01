"""User-operated dev launcher. This loads a project model and runs real inference."""
import argparse
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from calendar_study.runner import prepare_model, run_task
from calendar_study.tasks import suite

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model",choices=("qwen3.5-2b","qwen3.5-4b"),default="qwen3.5-2b")
    parser.add_argument("--task",choices=[t["id"] for t in suite("dev")],help="Run one dev probe before the whole batch.")
    args=parser.parse_args()
    prepare_model(args.model)
    for task in suite("dev"):
        if args.task is None or task["id"]==args.task:run_task(task,args.model)
