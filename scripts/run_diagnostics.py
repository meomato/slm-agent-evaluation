"""User-operated, unattended dev diagnostics with retained failures and full evidence."""
import argparse
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from calendar_study.diagnostics import run_diagnostics
from calendar_study.protocol import study
from calendar_study.tasks import suite


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model",choices=["both",*study()["models"]],default="both")
    parser.add_argument("--task",choices=[t["id"] for t in suite("dev")])
    args=parser.parse_args()
    tasks=[t for t in suite("dev") if args.task is None or t["id"]==args.task]
    result=run_diagnostics(None if args.model=="both" else [args.model],tasks)
    return 130 if result["status"]=="interrupted" else 0


if __name__=="__main__":raise SystemExit(main())
