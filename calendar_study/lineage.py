"""Export and verify one logical task across native compression continuations."""
import hashlib
import json
from pathlib import Path
import subprocess
from .protocol import ROOT,read,save


def document(path,identifier=None):
    rows=[json.loads(line) for line in Path(path).read_text(encoding="utf-8-sig").splitlines() if line.strip()]
    if len(rows)!=1 or not isinstance(rows[0],dict) or not isinstance(rows[0].get("messages"),list):
        raise RuntimeError("Unrecognized native full-session export: "+str(path))
    if identifier is not None and rows[0].get("id")!=identifier:raise RuntimeError("Exported session identity differs from requested session")
    return rows[0]


def export_lineage(cli,env,run,number,tip,previous=None,execute=None):
    execute=subprocess.run if execute is None else execute
    receipt=read(run/"receipt.json");model=receipt["model"]
    profile=cli[cli.index("-p")+1] if "-p" in cli else None
    nodes=[];seen=set();identifier=tip
    for depth in range(32):
        if identifier in seen:raise RuntimeError("Cyclic native session lineage")
        seen.add(identifier)
        path=run/f"session-{number}.jsonl" if depth==0 else run/"lineage"/f"turn-{number}"/(hashlib.sha256(identifier.encode()).hexdigest()+".jsonl")
        path.parent.mkdir(parents=True,exist_ok=True)
        command=cli+["sessions","export",str(path),"--session-id",identifier,"--redact"]
        result=execute(command,cwd=ROOT,env=env,capture_output=True,timeout=60)
        with (run/f"export-{number}.log").open("ab") as log:log.write(result.stdout+result.stderr)
        if result.returncode:raise RuntimeError("Full session export failed")
        data=document(path,identifier)
        if data.get("model") not in (None,model):raise RuntimeError("Model changed across native session lineage")
        if profile and data.get("profile_name") not in (None,profile):raise RuntimeError("Profile changed across native session lineage")
        nodes.append({"session_id":identifier,"parent_session_id":data.get("parent_session_id"),
            "export":path.relative_to(run).as_posix(),"sha256":hashlib.sha256(path.read_bytes()).hexdigest()})
        identifier=data.get("parent_session_id")
        if not identifier:break
    else:raise RuntimeError("Native session lineage exceeds the supported depth of 32")
    if previous and previous not in seen:raise RuntimeError("Continuation changed session identity without a verified parent chain")
    result={"tip":tip,"previous":previous,"session_ids":[n["session_id"] for n in reversed(nodes)],"exports":list(reversed(nodes)),
        "scope":"Native exports from the same private profile; parent chain and model verified; CLI resume preserves frozen launch policy."}
    save(run/f"lineage-{number}.json",result)
    return result


def logical_messages(run):
    """Use newest snapshots per physical session; deduplicate stable message IDs."""
    run=Path(run);manifests=sorted(run.glob("lineage-*.json"),key=lambda p:int(p.stem.split("-")[-1]))
    if not manifests:
        exports=sorted(run.glob("session-*.jsonl"),key=lambda p:int(p.stem.split("-")[-1]))
        if not exports:return []
        path=exports[-1];data=document(path)
        return [(m,f"{path.name}: messages[{i}]") for i,m in enumerate(data["messages"])]
    latest={}
    for path in manifests:
        for row in read(path)["exports"]:latest[row["session_id"]]=row["export"]
    ordered=read(manifests[-1])["session_ids"]
    seen=set();messages=[]
    for identifier in ordered:
        path=run/latest[identifier];data=document(path,identifier)
        for i,message in enumerate(data["messages"]):
            uid=message.get("message_uid")
            key=("uid",uid) if uid else ("row",identifier,message["id"]) if message.get("id") is not None else ("position",identifier,i)
            if key in seen:continue
            seen.add(key);messages.append((message,f"{path.relative_to(run).as_posix()}: messages[{i}]"))
    return messages
