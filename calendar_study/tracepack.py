"""Build an evidence-linked annotation packet offline, without changing a trial."""
import hashlib
import json
from pathlib import Path
from .protocol import read, save
from .lineage import logical_messages


def native_decisions(run):
    located=logical_messages(run)
    rows=[]
    messages=[m for m,source in located]
    for index,message in enumerate(messages):
        if message.get("role")!="assistant":continue
        calls=message.get("tool_calls") or []
        if isinstance(calls,str):calls=json.loads(calls)
        for call in calls:
            function=call.get("function",{})
            raw=function.get("arguments")
            try:arguments=json.loads(raw) if isinstance(raw,str) else raw
            except ValueError:arguments=None
            call_id=call.get("id") or call.get("call_id")
            observations=[{"message_index":j,"tool_name":m.get("tool_name"),"content":m.get("content")}
                          for j,m in enumerate(messages[index+1:],index+1)
                          if call_id and m.get("role")=="tool" and m.get("tool_call_id")==call_id]
            rows.append({"decision":len(rows)+1,"source":located[index][1],
                "call_id":call_id,"visible_tool":function.get("name"),"arguments_raw":raw,
                "arguments_parsed":arguments,"observations":observations,
                "annotation":{"selection_ok":None,"arguments_ok":None,"used_observation_correctly":None,
                              "error_labels":[],"recovered":None,"evidence":None,"notes":""}})
    return rows


def tracepack(run):
    run=Path(run).resolve()
    receipt=read(run/"receipt.json");task=read(run/"task.json")
    decisions=native_decisions(run)
    folder=run/"analysis-pack"
    if folder.exists():raise FileExistsError("An annotation packet already exists; preserve any manual labels: "+str(folder))
    folder.mkdir()
    sources=[run/"receipt.json",run/"task.json",*run.glob("session-*.jsonl"),*run.glob("lineage-*.json"),*run.glob("lineage/**/*.jsonl"),*run.glob("answer-*.txt")]
    if (run/"audit.json").exists():sources.append(run/"audit.json")
    save(folder/"provenance.json",{"source_sha256":{p.relative_to(run).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in sources},
        "trial_status":receipt["status"],"inference_requests":0,"reviewer":None,
        "scope":"Native model decisions and executed calendar operations are separate tables, not interchangeable denominators."})
    save(folder/"tool-decisions.json",decisions)
    save(folder/"calendar-actions.json",read(run/"audit.json") if (run/"audit.json").exists() else [])
    lines=["# Evidence packet", "",f"Task: {task['id']}. Trial status: {receipt['status']}.","",
        "A technical failure is retained as technical evidence. This packet does not change its status or supply a completed grade.","",
        "Inspect tool-decisions.json for native model calls and calendar-actions.json for actual operations. A bridge batch can execute multiple operations; a discovery or rejected bridge call can execute none.","",
        "For each mistake, identify the earliest observed decision, available information, observed consequence, recovery and an alternative explanation. Do not infer hidden reasoning or equate every expected conflict with a model error."]
    for number,step in enumerate(task["steps"],1):
        lines += ["",f"## User turn {number}","",step["prompt"]]
        answer=run/f"answer-{number}.txt"
        lines += ["","Saved answer:","",answer.read_text(encoding="utf-8") if answer.exists() else "No saved final answer; inspect the partial session and delivery receipt."]
    (folder/"case.md").write_text("\n".join(lines)+"\n",encoding="utf-8")
    return {"path":str(folder),"native_decisions":len(decisions),"inference_requests":0}
