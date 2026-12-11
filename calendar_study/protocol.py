"""Versioned protocol, immutable attempt identities, and evidence gates."""
from __future__ import annotations
from datetime import datetime
import hashlib
import json
from pathlib import Path
import tomllib
import uuid
from .tasks import suite, POLICY

ROOT=Path(__file__).resolve().parents[1]
LOCAL=ROOT/".local/calendar"
LOCK=LOCAL/"protocol.lock.json"


def save(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(value,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")


def read(path):return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def study():
    with (ROOT/"config/study.toml").open("rb") as f:return tomllib.load(f)


def source_fingerprint():
    paths=sorted(list((ROOT/"calendar_study").glob("*.py"))+list((ROOT/"scripts").glob("*.py"))+list((ROOT/"config").glob("*.toml"))+[ROOT/"pyproject.toml",ROOT/"uv.lock",
        ROOT/"tasks/confirmation-reserve.json",ROOT/"tasks/research-design.json"])
    missing=[str(p) for p in paths if not p.is_file()]
    if missing:raise FileNotFoundError(str(missing))
    return {p.relative_to(ROOT).as_posix():hashlib.sha256(p.read_bytes().replace(b"\r\n",b"\n")).hexdigest() for p in paths}


def snapshot_protocol():
    return {"study":study(),"sources":source_fingerprint(),"tasks":suite(),"policy":POLICY}


def require_frozen():
    if not LOCK.is_file():raise RuntimeError("Run and review dev on both models, then freeze before test.")
    frozen=read(LOCK)
    if frozen["protocol"]!=snapshot_protocol():raise RuntimeError("Protocol changed after freeze. Preserve old evidence and version the study.")
    return frozen


def freeze(review_file,carry_dev_from=None):
    if LOCK.exists():raise FileExistsError("A frozen protocol already exists; it cannot be replaced.")
    review=read(review_file)
    for key in ("task_cards_reviewed","grader_controls_reviewed","sampling_settings_verified","runtime_estimate_reviewed"):
        if review.get(key) is not True:raise ValueError("Missing explicit review: "+key)
    if not review.get("reviewer"):raise ValueError("Name the reviewer.")
    from .validation import validate
    controls=validate()
    evidence={}
    inherited=None
    if carry_dev_from:
        previous=read(carry_dev_from)
        old=previous["protocol"];current=snapshot_protocol()
        amendment=review.get("context_amendment") is True
        if amendment and (current["study"]["study_id"]!="calendar-v2.1" or current["study"].get("compression_enabled") is not False):
            raise ValueError("Invalid context amendment configuration")
        if old["policy"]!=current["policy"]:raise ValueError("Agent policy changed; fresh user-operated dev is required")
        ignored=("study_id","status","compression_enabled") if amendment else ("study_id","status")
        if {k:v for k,v in old["study"].items() if k not in ignored}!={k:v for k,v in current["study"].items() if k not in ignored}:
            raise ValueError("Runtime settings changed; fresh user-operated dev is required")
        execution_files=["runner","runtime","readiness","lineage","store","server","exposure","outcomes","quiescence"]
        if amendment:execution_files=[name for name in execution_files if name not in ("runner","outcomes")]
        for name in [f"calendar_study/{name}.py" for name in execution_files]+["config/models.toml","pyproject.toml","uv.lock"]:
            if old["sources"][name]!=current["sources"][name]:raise ValueError("Execution source changed: "+name)
        if [t for t in old["tasks"] if t["split"]=="dev"]!=suite("dev"):
            raise ValueError("Dev task definitions changed")
        for model in study()["models"]:
            evidence[model]=previous["dev_evidence"][model]
            for path in evidence[model]:
                path=ROOT/path;receipt=read(path/"receipt.json");result=read(path/"grade.json")
                if receipt["status"]!="finished" or receipt["sources"]!=old["sources"] or result.get("semantic_review")!="complete":
                    raise ValueError("Inherited dev is missing, unreviewed or modified")
        inherited={"from":str(carry_dev_from),"previous_study_id":old["study"]["study_id"],
            "scope":"Operational readiness carried over only: identical policy/dev/runtime/execution sources; v2 task/grader controls validated separately.",
            "new_model_dev_performed":False}
        if amendment:
            definition=read(review["native_amendment_dev_definition"])
            cases=definition.get("tasks",[])
            if len(cases)!=4 or any(t.get("split")!="dev" or not t["id"].startswith("dev2-") for t in cases):
                raise ValueError("Need the four independent integration dev definitions")
            native_evidence={}
            for model in study()["models"]:
                native_evidence[model]=[]
                for task in cases:
                    matches=[]
                    for p in (LOCAL/"runs").glob("*/receipt.json"):
                        receipt=read(p)
                        if (receipt.get("study_id"),receipt.get("task"),receipt.get("model"),receipt.get("status"))!=(study()["study_id"],task["id"],model,"finished"):continue
                        if receipt.get("sources")!=current["sources"] or read(p.parent/"task.json")!=task:continue
                        if read(p.parent/"grade.json").get("semantic_review")=="complete":matches.append(str(p.parent.relative_to(ROOT)))
                    if not matches:raise RuntimeError(f"Missing current-source reviewed native amendment dev: {model}/{task['id']}")
                    native_evidence[model].append(matches[-1])
            inherited.update(scope="Prior operational dev retained; fresh current-source native amendment dev validates changed runner/context outcome handling.",
                             new_model_dev_performed=True,amendment_dev_evidence=native_evidence)
    for model in study()["models"]:
        if inherited:continue
        evidence[model]=[]
        for task in suite("dev"):
            matches=[]
            for path in (LOCAL/"runs").glob("*/receipt.json"):
                receipt=read(path)
                if receipt.get("model")==model and receipt.get("task")==task["id"] and receipt.get("status")=="finished":
                    result=read(path.parent/"grade.json")
                    if result.get("semantic_review")=="complete" and receipt.get("sources")==source_fingerprint():matches.append(str(path.parent.relative_to(ROOT)))
            if not matches:raise RuntimeError(f"Missing completed and reviewed dev evidence: {model}/{task['id']}. A model task failure may count; infrastructure failure cannot.")
            evidence[model].append(matches[0])
    payload={"frozen_at":datetime.now().astimezone().isoformat(),"protocol":snapshot_protocol(),"review":review,"controls":controls,"dev_evidence":evidence,
             "inherited_dev_validation":inherited}
    save(LOCK,payload);return {"frozen":True,"path":str(LOCK)}


def new_attempt(task,model,repeat):
    if task["split"]=="test":
        require_frozen()
        for p in (LOCAL/"runs").glob("*/receipt.json"):
            old=read(p)
            if (old.get("study_id"),old.get("task"),old.get("model"),old.get("repeat"))==(study()["study_id"],task["id"],model,repeat):
                raise RuntimeError(f"Attempt already exists: {p.parent}. Inspect it; failures are not silently replaced.")
    name=f"{task['id']}-{model}-r{repeat}-{datetime.now().strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}"
    path=LOCAL/"runs"/name;path.mkdir(parents=True,exist_ok=False)
    save(path/"receipt.json",{"study_id":study()["study_id"],"task":task["id"],"split":task["split"],"model":model,"repeat":repeat,
        "status":"prepared","sources":source_fingerprint(),"created_at":datetime.now().astimezone().isoformat()})
    save(path/"task.json",task)
    return path
