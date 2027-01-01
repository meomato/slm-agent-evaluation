"""One entry point. Only run/batch and prepare-model operate the model runtime."""
import argparse
import asyncio
import json
from pathlib import Path
from .tasks import suite, find_task
from .protocol import ROOT, LOCAL, save, read, freeze, study


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    commands=parser.add_subparsers(dest="command",required=True)
    commands.add_parser("doctor");commands.add_parser("validate");commands.add_parser("probe")
    commands.add_parser("probe-hermes")
    commands.add_parser("catalog");commands.add_parser("summarize")
    commands.add_parser("prepare-research")
    f=commands.add_parser("freeze");f.add_argument("--review",required=True);f.add_argument("--carry-dev-from")
    r=commands.add_parser("review");r.add_argument("--run",required=True)
    r=commands.add_parser("tracepack");r.add_argument("--run",required=True)
    p=commands.add_parser("prepare-model");p.add_argument("--model",required=True,choices=study()["models"])
    for name in ("run","batch"):
        p=commands.add_parser(name);p.add_argument("--model",required=True,choices=study()["models"])
        if name=="run":p.add_argument("--task",required=True);p.add_argument("--repeat",type=int,default=1)
        else:p.add_argument("--split",choices=("dev","test"),required=True);p.add_argument("--repeat",type=int,default=1)
    args=parser.parse_args()
    if args.command=="doctor":
        from .runner import doctor
        output=doctor()
    elif args.command=="validate":
        from .validation import validate
        output=validate()
    elif args.command=="probe":
        from .probe import probe
        output=asyncio.run(probe())
    elif args.command=="probe-hermes":
        from .probe import probe_hermes
        output=probe_hermes()
    elif args.command=="catalog":
        tasks=suite();save(ROOT/"tasks/suite.json",{"study_id":study()["study_id"],"tasks":tasks})
        lines=["# Calendar task inventory","","Authored synthetic tasks prepared before baseline test. Development feedback may inform protocol preparation.","",
            "| Task | Split | Category | Contrast condition | User turns |","| --- | --- | --- | --- | --- |"]
        lines += [f"| {t['id']} | {t['split']} | {t['category']} | {t.get('contrast',{}).get('condition','operational dev')} | {len(t['steps'])} |" for t in tasks]
        for t in tasks:
            lines += ["",f"## {t['id']}","",t["provenance"]]
            if t.get("contrast"):lines += ["",f"Contrast: {t['contrast']['changed_factor']}; condition: {t['contrast']['condition']}."]
            for i,s in enumerate(t["steps"],1):
                lines += ["",f"Turn {i} ({s['delivery']}): {s['prompt']}"]
                if s.get("process"):lines += ["", "Required process evidence: `"+json.dumps(s["process"],ensure_ascii=True)+"`."]
                if s.get("answer_facts"):lines += ["", "Review facts: `"+json.dumps(s["answer_facts"],ensure_ascii=True)+"`."]
                if s.get("semantic_requirements"):lines += ["", "Review: "+" ".join(s["semantic_requirements"])]
        (ROOT/"docs/TASKS.md").write_text("\n".join(lines)+"\n",encoding="utf-8")
        output={"test":len(suite("test")),"dev":len(suite("dev")),"path":"tasks/suite.json"}
    elif args.command=="prepare-research":
        from .research import prepare_research
        output=prepare_research()
    elif args.command=="freeze":output=freeze(args.review,args.carry_dev_from)
    elif args.command=="tracepack":
        from .tracepack import tracepack
        output=tracepack(args.run)
    elif args.command=="review":
        from .analysis import review_attempt
        output=review_attempt(args.run)
    elif args.command=="summarize":
        from .analysis import summarize
        output=summarize()
    elif args.command=="prepare-model":
        from .runner import prepare_model
        output=prepare_model(args.model)
    else:
        from .runner import run_task
        tasks=[find_task(args.task)] if args.command=="run" else suite(args.split)
        completed=[]
        for task in tasks:
            # Completed attempts are retained during batch recovery; interrupted/failed
            # attempts stop recovery for review rather than silently being rerun.
            previous=[read(p) for p in (LOCAL/"runs").glob("*/receipt.json") if (lambda r:r.get("study_id")==study()["study_id"] and r.get("task")==task["id"] and r.get("model")==args.model and r.get("repeat")==args.repeat)(read(p))]
            if args.command=="batch" and previous and task["split"]=="test":
                if all(r.get("status")=="finished" for r in previous):continue
                raise RuntimeError("An unfinished attempt exists; inspect it before planning recovery: "+task["id"])
            completed.append(str(run_task(task,args.model,args.repeat)))
        output={"completed":completed}
    print(json.dumps(output,indent=2,ensure_ascii=False))


if __name__=="__main__":main()
