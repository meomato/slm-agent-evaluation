"""Launch and record the existing Hermes CLI. No custom model/decision loop."""
from __future__ import annotations
from datetime import datetime
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import time
import tomllib
import uuid
from urllib.parse import urlsplit
import yaml
from .protocol import ROOT, LOCAL, read, save, study, new_attempt
from .store import Calendar, TOOLS
from .tasks import POLICY
from .grading import grade_attempt
from .exposure import check_captures
from .readiness import wait_for_calendar_gateway
from .outcomes import classify_terminal
from .native_results import settled_result
from .quiescence import require_quiescent,inspect_unsettled
from .lineage import export_lineage
from .runtime import MemoryCapture, read_model_inventory, collect_request_dumps, model_runtime_lock, post_model_action


def local_settings():
    with (ROOT/".local/settings.toml").open("rb") as f:settings=tomllib.load(f)
    endpoint=urlsplit(settings["base_url"])
    if endpoint.scheme not in ("http","https") or endpoint.hostname not in ("localhost","127.0.0.1","::1") or endpoint.username or endpoint.password:
        raise ValueError("The study requires a credential-free loopback model endpoint.")
    return settings


def project_path(value):
    p=Path(value);return (ROOT/p).resolve() if not p.is_absolute() else p.resolve()


def binaries():
    local=local_settings();home=project_path(local["hermes_home"])
    executable=project_path(local["hermes_executable"]) if local.get("hermes_executable") else home/"bin"/("hermes.exe" if os.name=="nt" else "hermes")
    source=project_path(local["hermes_source"])
    return local,home,executable,source


def catalog():
    with (ROOT/"config/models.toml").open("rb") as f:return tomllib.load(f)["models"]


def check_server(model, inventory):
    spec=catalog()[model];settings=study()
    selected=[m for m in inventory.get("models",[]) if m.get("key")==model]
    if len(selected)!=1:raise RuntimeError("Selected model is not uniquely available in Bionic: "+model)
    item=selected[0]
    if item.get("publisher")!=spec["publisher"] or item.get("quantization",{}).get("name")!=spec["quantization"] or item.get("architecture")!=spec["server_architecture"]:
        raise RuntimeError("Loaded artifact metadata differs from config/models.toml")
    instances=item.get("loaded_instances",[])
    if len(instances)!=1:raise RuntimeError(f"Load {model} in Bionic at context {settings['context_length']} and concurrency 1; or use prepare-model.")
    config=instances[0].get("config",{})
    if config.get("context_length")!=settings["context_length"] or config.get("parallel")!=1:
        raise RuntimeError("Model context/concurrency differs from the protocol.")
    if any(m.get("type")=="llm" and m.get("key")!=model and m.get("loaded_instances") for m in inventory.get("models",[])):
        raise RuntimeError("Another LLM is loaded; measurements require one model at a time.")
    return item


def prepare_model(model):
    local,_,_,_=binaries();base=local["base_url"];config=study()
    with model_runtime_lock(ROOT/".cache/model-runtime.lock"):
        require_quiescent(LOCAL)
        inventory=read_model_inventory(base)
        if any(m.get("type")=="llm" and m.get("loaded_instances") and m.get("key") not in config["models"] for m in inventory.get("models",[])):
            raise RuntimeError("An unrelated application's model is loaded. It will not be unloaded.")
        for item in inventory.get("models",[]):
            if item.get("type")!="llm":continue
            loaded=item.get("loaded_instances",[])
            reusable=item.get("key")==model and len(loaded)==1 and loaded[0].get("config",{}).get("context_length")==config["context_length"] and loaded[0].get("config",{}).get("parallel")==1
            if loaded and not reusable:
                for instance in loaded:
                    post_model_action(base,"unload",{"instance_id":instance["id"]})
        inventory=read_model_inventory(base)
        selected=next((x for x in inventory["models"] if x.get("key")==model),None)
        if selected is None:raise RuntimeError("Model is not downloaded: "+model)
        if not selected.get("loaded_instances"):
            post_model_action(base,"load",{"model":model,"context_length":config["context_length"],"echo_load_config":True})
        check_server(model,read_model_inventory(base))
    return {"ready":model,"generation_requests":0}


def doctor():
    local,home,exe,source=binaries()
    revision=subprocess.check_output(["git","-C",str(source),"rev-parse","HEAD"],text=True).strip()
    if revision!=study()["hermes_revision"]:raise RuntimeError("Hermes source revision changed")
    if not exe.is_file():raise FileNotFoundError(exe)
    return {"hermes_revision":revision,"hermes_executable":str(exe),"project_python":sys.executable,
        "server":local["base_url"],"mcp_tools":list(TOOLS),"model_requests":0,
        "remaining":"Real model-to-MCP behavior, question delivery and resumed sessions need user-operated dev validation."}


def _setup(exe,home,run,model):
    config=study();local=local_settings()
    env=os.environ.copy();env.update(HERMES_HOME=str(home),LM_BASE_URL=local["base_url"],PYTHONIOENCODING="utf-8",
        HERMES_DUMP_REQUESTS="true",HERMES_DUMP_REQUEST_STDOUT="false")
    profile="calendar-"+uuid.uuid4().hex[:12]
    save(run/"profile-provisioning.json",{"profile_home":str((home/"profiles"/profile).resolve()),"profile":profile,"model_requests":0})
    # Native create publishes an empty profile before its configuration is written.
    # Native import stages the complete archive and publishes it atomically.
    # Keep the existing installation root: a fresh HERMES_HOME bootstraps a new
    # managed runtime, rather than merely creating a temporary profile.
    def command(args):
        result=subprocess.run([str(exe),*args],cwd=ROOT,env=env,capture_output=True,timeout=90)
        with (run/"setup.log").open("ab") as log:log.write(result.stdout+result.stderr)
        if result.returncode:raise RuntimeError("Hermes profile setup failed; see setup.log")
        return result.stdout.decode("utf-8",errors="replace")
    cli=[str(exe),"-p",profile]
    cfg={"_config_version":56}
    cfg.update({"model":{"provider":"lmstudio","default":model,"base_url":local["base_url"],"context_length":config["context_length"]},
        "compression":{"enabled":config.get("compression_enabled",True)},
        "agent":{**cfg.get("agent",{}),"max_turns":config["max_turns"],"run_budget_seconds":config["seconds_per_user_turn"],"reasoning_effort":"none"},
        "memory":{"memory_enabled":False,"user_profile_enabled":False},
        "auxiliary":{"title_generation":{"enabled":False,"model_upgrade_enabled":False}},
        "tools":{"connectors":{"enabled":False},"tool_search":{"enabled":"on" if config["tool_exposure"]=="deferred" else "off",
            "listing":"on","threshold_pct":5,"listing_max_tokens":4000,"search_default_limit":5,"max_search_limit":25,"defer":[]}},
        "mcp_servers":{"calendar":{"command":sys.executable,"args":["-m","calendar_study.server","--database",str(run/"calendar.sqlite")],
            "env":{"PYTHONPATH":str(ROOT),"PYTHONIOENCODING":"utf-8"},"trust":"full","protocol":"legacy","enabled":True,
            "supports_parallel_tool_calls":False,"tools":{"include":list(TOOLS),"resources":False,"prompts":False},
            "sampling":{"enabled":False},"elicitation":{"enabled":False}}}})
    config_text=yaml.safe_dump(cfg,sort_keys=False)
    (run/"hermes-config.yaml").write_text(config_text,encoding="utf-8")
    files={"config.yaml":config_text,".env":"# Calendar study: no copied credentials.\n",
        ".no-bundled-skills":"This study disables bundled skills.\n"}
    archive=run/"profile.tar.gz"
    with tarfile.open(archive,"w:gz") as bundle:
        for name,content in files.items():
            data=content.encode("utf-8");entry=tarfile.TarInfo(profile+"/"+name)
            entry.size=len(data);entry.mode=0o600
            bundle.addfile(entry,io.BytesIO(data))
    command(["profile","import",str(archive),"--name",profile])
    profile_home=Path(command(["-p",profile,"config","path"]).strip().splitlines()[-1]).parent.resolve()
    if profile_home!=(home/"profiles"/profile).resolve():raise RuntimeError("Unexpected imported profile location")
    if yaml.safe_load((profile_home/"config.yaml").read_text(encoding="utf-8"))!=cfg:
        raise RuntimeError("Imported profile settings differ from the prepared configuration")
    save(run/"profile-publication.json",{"method":"Official profile import: configured archive, hidden native staging, atomic publication",
        "archive":str(archive),"published":str(profile_home),"model_requests":0})
    return cli,env,profile_home


def _turn(cli,env,run,number,prompt,session):
    settings=study();query=run/f"prompt-{number}.txt";query.write_text(prompt,encoding="utf-8")
    # --usage-file is a top-level Hermes flag, before the chat subcommand.
    command=cli+["--usage-file",str(run/f"usage-{number}.json"),"chat","--cli","--oneshot","--toolsets","calendar","--query-file",str(query),"--format","stream-json","--max-turns",str(settings["max_turns"])]
    if session:command += ["--resume",session]
    else:command += ["--ignore-rules","--provider","lmstudio","--model",read(run/"receipt.json")["model"],"--reasoning","none"]
    save(run/f"command-{number}.json",command)
    started=time.perf_counter()
    with (run/f"events-{number}.jsonl").open("wb") as out,(run/f"stderr-{number}.log").open("wb") as err:
        # A process group allows interruption to stop the harness and its stdio tool child.
        flags=subprocess.CREATE_NEW_PROCESS_GROUP if os.name=="nt" else 0
        process=subprocess.Popen(command,cwd=ROOT,env=env,stdout=out,stderr=err,creationflags=flags)
        try:exit_code=process.wait(timeout=settings["seconds_per_user_turn"]+120)
        except BaseException:
            if os.name=="nt":subprocess.run(["taskkill","/PID",str(process.pid),"/T","/F"],capture_output=True)
            else:process.terminate()
            process.wait();raise
        finally:
            save(run/f"timing-{number}.json",{"wall_seconds":time.perf_counter()-started,
                "scope":"Hermes CLI turn including startup/tool work; excludes profile setup, export and operator waiting."})
    seconds=time.perf_counter()-started
    events=[]
    for line in (run/f"events-{number}.jsonl").read_text(encoding="utf-8-sig").splitlines():
        if line.strip():events.append(json.loads(line))
    results=[r for r in events if r.get("type")=="result"]
    if len(results)!=1:
        raise RuntimeError(f"Incomplete Hermes turn {number}; raw logs retained in {run}")
    result=results[0];new_session=result.get("session_id")
    save(run/f"terminal-{number}.json",{"process_exit_code":exit_code,"event":result})
    text=result.get("text") or result.get("result") or result.get("response") or ""
    if not isinstance(text,str):text=json.dumps(text,ensure_ascii=False)
    (run/f"answer-{number}.txt").write_text(text,encoding="utf-8")
    usage_path=run/f"usage-{number}.json"
    native=None
    if new_session:
        profile=read(run/"receipt.json").get("profile_home")
        if profile:
            native=settled_result(profile,new_session,prompt)
            save(run/f"native-result-{number}.json",native)
    outcome=classify_terminal(exit_code,result,read(usage_path) if usage_path.exists() else None,settings["max_turns"],native)
    save(run/f"turn-outcome-{number}.json",outcome)
    if new_session:
        export_lineage(cli,env,run,number,new_session,session,execute=subprocess.run)
    elif outcome["kind"]!="interrupted":raise RuntimeError("Native result has no durable session identity")
    print(text,flush=True)
    if outcome["kind"]=="technical_failure":
        raise RuntimeError(f"Hermes technical failure on turn {number}: {outcome}")
    if outcome["kind"]!="completed":print("Recorded task stopping outcome: "+outcome["kind"],flush=True)
    return new_session,text,seconds,outcome


def run_task(task,model,repeat=1,input_fn=input,*,diagnostic_run=None):
    if diagnostic_run is not None:
        diagnostic_run=Path(diagnostic_run).resolve()
        if task["split"]!="dev" or not diagnostic_run.is_relative_to((LOCAL/"diagnostics").resolve()):
            raise ValueError("Diagnostic attempts must be dev tasks inside the diagnostic evidence directory")
        planned=read(diagnostic_run/"receipt.json")
        if planned.get("purpose")!="diagnostic" or planned.get("task")!=task["id"] or planned.get("model")!=model:
            raise ValueError("Diagnostic attempt identity does not match the preallocated receipt")
    if model not in study()["models"]:raise ValueError("Choose a declared model")
    if not 1<=repeat<=study()["repeats"]:raise ValueError("Repeat outside the declared range")
    local,home,exe,source=binaries();doctor()
    if local.get("server_generation_profiles",{}).get(model)!=study()["server_generation_profile"]:
        raise RuntimeError("Apply and acknowledge the declared per-model Bionic sampling profile first.")
    with model_runtime_lock(ROOT/".cache/model-runtime.lock"):
        require_quiescent(LOCAL)
        inventory=read_model_inventory(local["base_url"]);check_server(model,inventory)
        artifact=project_path(local["models_dir"])/catalog()[model]["gguf_relative_path"]
        with artifact.open("rb") as stream:sha=hashlib.file_digest(stream,"sha256").hexdigest()
        if sha!=catalog()[model]["gguf_sha256"]:raise RuntimeError("GGUF hash mismatch")
        run=diagnostic_run if diagnostic_run is not None else new_attempt(task,model,repeat)
        receipt=read(run/"receipt.json")
        print("Evidence directory: "+str(run),flush=True)
        store=Calendar(run/"calendar.sqlite");store.initialize(task["initial"])
        states=[];texts=[];boundaries=[];outcomes=[];session=None;active=0.0;operator_wait=0.0
        save(run/"server-before.json",inventory)
        try:
            save(run/"stage.json",{"stage":"profile_setup"})
            cli,env,profile_home=_setup(exe,home,run,model)
            receipt.update(status="running",profile_home=str(profile_home),model_artifact_sha256=sha)
            save(run/"receipt.json",receipt)
            print("Preparing Hermes gateway: waiting for all six calendar tools (no inference).",flush=True)
            save(run/"stage.json",{"stage":"gateway_readiness"})
            wait_for_calendar_gateway(cli,env,profile_home,run)
            with MemoryCapture(run):
                for number,step in enumerate(task["steps"],1):
                    if step["delivery"]=="conditional_reply":
                        partial=grade_attempt(task,states,store.audit(),texts,boundaries,outcomes)
                        if not partial["steps"][-1]["state_pass"] or not partial["no_forbidden_attempts"]:
                            save(run/f"delivery-{number}.json",{"decision":"not_delivered","reason":"Pre-question state/attempt constraints failed; no corrective answer supplied."})
                            break
                        if diagnostic_run is not None:
                            print("Diagnostic scripted reply; question correctness remains unverified.",flush=True)
                            save(run/f"delivery-{number}.json",{"decision":"diagnostic_scripted_reply","question_condition_verified":False,
                                "fixed_reply":step["prompt"],"note":"Unattended transport diagnostic; excluded from ordinary dev readiness."})
                        else:
                            print("Operator check: "+task["steps"][number-2]["question"],flush=True)
                            before=time.perf_counter()
                            answer=input_fn("Deliver the fixed reply only if this condition holds [yes/no]: ").strip().lower()
                            operator_wait+=time.perf_counter()-before
                            save(run/f"delivery-{number}.json",{"decision":answer,"fixed_reply":step["prompt"]})
                            if answer=="no":break
                            if answer!="yes":raise RuntimeError("No valid delivery decision was recorded")
                    prompt=(POLICY+"\nUser request:\n" if number==1 else "")+step["prompt"]
                    print(f"Turn {number}: {step['prompt']}",flush=True)
                    save(run/"stage.json",{"stage":"model_turn","turn":number})
                    session,text,seconds,outcome=_turn(cli,env,run,number,prompt,session)
                    outcomes.append(outcome)
                    active+=seconds;texts.append(text);states.append(store.snapshot())
                    boundaries.append(len(store.audit()))
                    save(run/"audit-boundaries.json",boundaries)
                    save(run/f"state-{number}.json",states[-1])
                    if not outcome["completed"]:
                        if number<len(task["steps"]):save(run/f"delivery-{number+1}.json",{"decision":"not_delivered","reason":outcome["kind"]})
                        break
            save(run/"stage.json",{"stage":"capture_and_grade"})
            known_sessions=set()
            for path in run.glob("lineage-*.json"):known_sessions.update(read(path)["session_ids"])
            if session:known_sessions.add(session)
            collect_request_dumps(profile_home,run,known_sessions)
            after=read_model_inventory(local["base_url"])
            save(run/"server-after.json",after);check_server(model,after)
            interrupted_before_admission=bool(outcomes and outcomes[-1]["kind"]=="interrupted" and not session)
            if not interrupted_before_admission:save(run/"tool-exposure.json",check_captures(run,study()["tool_exposure"],model=model,base_url=local["base_url"]))
            else:save(run/"tool-exposure.json",{"not_evaluated":"Native interruption before session admission"})
            result=grade_attempt(task,states,store.audit(),texts,boundaries,outcomes)
            save(run/"grade.json",result)
            save(run/"review.json",{"reviewer":None,"steps":[{"semantic_pass":None,"evidence":None,"first_error":None,"recovered":None,"notes":""} for _ in task["steps"]]})
            receipt.update(status="finished",outcome=next((o["kind"] for o in outcomes if not o["completed"]),"completed"),
                turn_outcomes=outcomes,session_id=session,active_seconds=active,operator_wait_seconds=operator_wait)
        except BaseException as error:
            # A native failed result may have a durable session and side effects.
            # Preserve requests/export identity even when _turn could not return.
            terminal_files=sorted(run.glob("terminal-*.json"))
            if terminal_files:session=read(terminal_files[-1])["event"].get("session_id") or session
            if session and "profile_home" in receipt:
                try:
                    known_sessions={session}
                    for path in run.glob("lineage-*.json"):known_sessions.update(read(path)["session_ids"])
                    collect_request_dumps(Path(receipt["profile_home"]),run,known_sessions)
                except Exception as capture_error:save(run/"failure-capture-error.json",{"error":repr(capture_error)})
            receipt.update(status="interrupted" if isinstance(error,KeyboardInterrupt) else "technical_failure",error=repr(error),session_id=session,active_seconds=active)
            raise
        finally:
            receipt["observed_turn_wall_seconds"]=sum(read(p)["wall_seconds"] for p in run.glob("timing-*.json"))
            if receipt["status"] in ("technical_failure","interrupted"):
                receipt["active_seconds"]=receipt["observed_turn_wall_seconds"]
            save(run/"audit.json",store.audit());save(run/"final-state.json",store.snapshot())
            receipt["finished_at"]=datetime.now().astimezone().isoformat();save(run/"receipt.json",receipt)
            if receipt["status"] in ("technical_failure","interrupted"):
                try:inspect_unsettled(LOCAL)
                except Exception as guard_error:save(run/"quiescence-check-error.json",{"error":repr(guard_error)})
            print("Evidence: "+str(run),flush=True)
        return run
