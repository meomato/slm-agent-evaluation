"""Offline audit of the pinned Hermes contract. Never starts Hermes or a model.

Executes selected native pure functions/stdlib modules and mocked boundary calls.
Writes only this audit directory and disposable temporary files. Known gaps are
reported, not patched into a running experiment.
"""
import argparse
import ast
import contextlib
from datetime import datetime
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
sys.dont_write_bytecode=True
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from calendar_study.protocol import source_fingerprint,study
from calendar_study.outcomes import classify_terminal
from calendar_study.exposure import CALENDAR_NAMES
from calendar_study import readiness
from calendar_study import runner,diagnostics
from calendar_study.protocol import read,save
from calendar_study.tasks import build_case

HERE=Path(__file__).resolve().parent
NATIVE=ROOT/".cache/hermes-agent"
CHECKS=[]
READ_FILES={}


def source(relative):
    path=NATIVE/relative
    raw=path.read_bytes()
    READ_FILES[relative]=hashlib.sha256(raw.replace(b"\r\n",b"\n")).hexdigest()
    return raw.decode("utf-8-sig")


def selected(relative,names,extra=None,constants=()):
    tree=ast.parse(source(relative))
    nodes=[ast.ImportFrom(module="__future__",names=[ast.alias(name="annotations")],level=0)]
    namespace={} if extra is None else dict(extra)
    for node in tree.body:
        if isinstance(node,(ast.Assign,ast.AnnAssign)):
            targets=node.targets if isinstance(node,ast.Assign) else [node.target]
            for target in targets:
                if isinstance(target,ast.Name) and target.id in constants:
                    namespace[target.id]=ast.literal_eval(node.value)
        if isinstance(node,(ast.FunctionDef,ast.ClassDef)) and node.name in names:nodes.append(node)
    found={n.name for n in nodes if isinstance(n,(ast.FunctionDef,ast.ClassDef))}
    if found!=set(names):raise AssertionError((relative,found,set(names)))
    exec(compile(ast.fix_missing_locations(ast.Module(body=nodes,type_ignores=[])),relative,"exec"),namespace)
    return namespace


def stdlib_module(relative):
    source(relative)
    spec=importlib.util.spec_from_file_location("audit_"+Path(relative).stem,NATIVE/relative)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module


def check(name,observed,expected,evidence):
    CHECKS.append({"check":name,"status":"pass" if observed==expected else "gap",
                   "observed":observed,"expected":expected,"evidence":evidence})


def run():
    before=source_fingerprint()
    pin=study()["hermes_revision"]
    revision=subprocess.check_output(["git","-C",str(NATIVE),"rev-parse","HEAD"],text=True).strip()
    dirty=subprocess.check_output(["git","-C",str(NATIVE),"status","--porcelain"],text=True).strip()
    check("native_revision",revision,pin,"config/study.toml and native Git HEAD")
    check("native_worktree_clean",dirty,"","Native tracked source must match the pinned commit")
    emitter=stdlib_module("hermes_cli/stream_json.py")
    exit_policy=stdlib_module("hermes_cli/turn_exit.py")
    oneshot=selected("hermes_cli/oneshot.py",["_oneshot_exit_code","_write_usage_file","_auxiliary_report"],
        {"Path":Path,"json":json},["_INTERRUPTED_EXIT_CODE","_USAGE_KEYS","_AUX_COUNTERS"])
    cases=[
        ("text",{"completed":True},"Done",0,0,"completed"),
        ("empty",{"completed":True},"",0,1,"empty_response"),
        ("budget_summary",{"completed":False,"turn_exit_reason":"max_iterations_reached(8/8)"},"Wrap-up",1,2,"budget_exhausted"),
        ("budget_no_summary",{"completed":False,"turn_exit_reason":"max_iterations_reached(8/8)"},"",1,2,"budget_exhausted"),
        ("shared_budget",{"completed":False,"turn_exit_reason":"budget_exhausted"},"Partial",1,2,"budget_exhausted"),
        ("interrupt",{"completed":False,"interrupted":True},"",130,130,"interrupted"),
        ("provider_error",{"completed":False,"failed":True,"error":"HTTP 503"},"Failure",1,2,"technical_failure"),
        ("compression_error",{"completed":False,"failed":True,"turn_exit_reason":"context_compression_timeout"},"",1,2,"technical_failure"),
        ("partial",{"completed":False,"partial":True,"turn_exit_reason":"partial_stream_recovery"},"Partial",1,2,"technical_failure"),
        ("unknown_stop",{"completed":False},"Partial",1,2,"technical_failure"),
        ("recovered_stream",{"completed":True,"replay_gap":True},"Whole answer",0,0,"completed"),
    ]
    with tempfile.TemporaryDirectory() as temp:
        temp=Path(temp)
        for name,flags,text,classic_expected,oneshot_expected,wrapper_expected in cases:
            result={"session_id":"audit-session","final_response":text,"failed":False,"interrupted":False,
                    "partial":False,"input_tokens":20,"output_tokens":5,"total_tokens":25,**flags}
            classic=exit_policy.turn_exit_code(result,kanban_worker=False)
            one=oneshot["_oneshot_exit_code"](text,result)
            check(name+"/native_classic_exit",classic,classic_expected,"hermes_cli/turn_exit.py:20")
            check(name+"/native_oneshot_exit",one,oneshot_expected,"hermes_cli/oneshot.py:97")
            ledger=temp/(name+".json")
            failure=result.get("error") or "failed" if result.get("failed") else None
            oneshot["_write_usage_file"](ledger,result,failure=failure)
            usage=json.loads(ledger.read_text(encoding="utf-8"))
            out=io.StringIO()
            with contextlib.redirect_stdout(out),contextlib.redirect_stderr(io.StringIO()):
                stream=emitter.StreamJsonEmitter();stream.bind_session("audit-session")
                stream.emit_result(result,session_id="audit-session",exit_code=classic)
            event=json.loads(out.getvalue().splitlines()[-1])
            observed=classify_terminal(classic,event,usage,8)["kind"]
            check(name+"/wrapper_from_native_event_and_ledger",observed,wrapper_expected,"Native stream_json + oneshot usage writer -> calendar_study/outcomes.py")
            if name=="recovered_stream":check("replay_gap_full_text",event["text"],text,"hermes_cli/stream_json.py:emit_result")
        # A frontend interrupt can happen before the usage writer is reached.
        # Native launch_from_args emits exit 130 directly in that exception path.
        observed=classify_terminal(130,{"session_id":"audit-session","exit_code":130,"text":""},None,8)["kind"]
        check("interrupt_without_usage_ledger",observed,"interrupted","hermes_cli/gateway_chat.py:launch_from_args KeyboardInterrupt path")
        unwritable=temp/"usage-directory";unwritable.mkdir()
        oneshot["_write_usage_file"](unwritable,{"completed":True})
        check("native_usage_write_failure_is_nonfatal",unwritable.is_dir(),True,"hermes_cli/oneshot.py:_write_usage_file intentionally suppresses I/O failure")
        check("missing_ledger_is_not_a_success",classify_terminal(0,{"session_id":"audit-session","exit_code":0,"text":"Done"},None,8)["kind"],"technical_failure","Recorder needs independent ledger existence/shape checks")
        out=io.StringIO()
        with contextlib.redirect_stdout(out):
            stream=emitter.StreamJsonEmitter();stream.on_text_delta(" ");stream.on_text_delta("answer")
            stream.on_tool_progress("tool.completed",tool_name="read",result="X"*6000,tool_call_id="a")
        events=[json.loads(line) for line in out.getvalue().splitlines()]
        check("stream_whitespace_preserved","".join(e["text"] for e in events if e["type"]=="text")," answer","hermes_cli/stream_json.py:on_text_delta")
        tool=next(e for e in events if e["type"]=="tool_result")
        check("stream_tool_output_is_truncated",len(tool["output"]),5003,"Native _TOOL_OUTPUT_CAP=5000; full export/database is necessary")
        # CLI parsing in isolation: no profile/config lookup, gateway or bootstrap.
        parser_code=selected("hermes_cli/_parser.py",["_inherited_flag","_add_top_level_flags","_build_chat_parser"],
                             {"argparse":argparse,"_cfg_path":lambda:"isolated/config.yaml"})
        parser=argparse.ArgumentParser();parser_code["_add_top_level_flags"](parser)
        subs=parser.add_subparsers(dest="command");parser_code["_build_chat_parser"](subs)
        args=parser.parse_args(["--usage-file","ledger.json","chat","--cli","--oneshot","--toolsets","calendar","--query-file","prompt.txt","--format","stream-json","--max-turns","8"])
        check("cli_usage_flag_before_subcommand",args.usage_file,"ledger.json","hermes_cli/_parser.py:_add_top_level_flags")
        check("cli_finite_chat_flag",args.oneshot_exit,True,"hermes_cli/_parser.py:_build_chat_parser")
        with contextlib.redirect_stderr(io.StringIO()):
            try:parser.parse_args(["chat","--usage-file","ledger.json"]);accepted=True
            except SystemExit:accepted=False
        check("cli_usage_flag_after_subcommand_rejected",accepted,False,"Canonical placement is required for the pinned parser")
        resume_code=selected("hermes_cli/gateway_chat.py",["_launch_flags","_requested_policy","check_resume_policy"],
            {"Path":Path,"resume_policy_error":lambda fields:ValueError("changed: "+",".join(fields))},["_POLICY"])
        snapshot={"info":{"launch_request":{"max_turns":8,"toolsets":["calendar"]}}}
        resume_code["check_resume_policy"](SimpleNamespace(max_turns=8,toolsets="calendar"),snapshot)
        check("resume_same_frozen_policy",True,True,"hermes_cli/gateway_chat.py:check_resume_policy")
        try:resume_code["check_resume_policy"](SimpleNamespace(max_turns=9,toolsets="calendar"),snapshot);rejected=False
        except ValueError:rejected=True
        check("resume_changed_budget_is_refused",rejected,True,"Native resume preserves its frozen execution policy")
        # Native atomic publication, in a disposable tree only.
        publication=stdlib_module("hermes_cli/profiles_initialization.py")
        stage=temp/".profile.staging";stage.mkdir();(stage/"config.yaml").write_text("ready: true\n")
        target=temp/"published"
        publication.publish_staging(stage,target,lambda:RuntimeError("already exists"))
        check("native_atomic_publication_contains_config",(target/"config.yaml").read_text(),"ready: true\n","hermes_cli/profiles_initialization.py:publish_staging")
        check("native_atomic_publication_consumes_staging",stage.exists(),False,"Official import publishes only after extracting all files")
        # A valid-looking readiness envelope with the wrong runtime pin is not rejected today.
        profile=temp/"profile";(profile/"logs").mkdir(parents=True)
        (profile/"logs/agent.log").write_text("MCP server 'calendar' (stdio): registered 6 tool(s): "+", ".join(sorted(CALENDAR_NAMES))+"\n")
        run=temp/"readiness";run.mkdir()
        fake={"state":"ready","client_code_sha":"wrong-revision","endpoint":{"code_sha":"wrong-revision","profile_id":str(profile)}}
        mock=SimpleNamespace(run=lambda *a,**kw:subprocess.CompletedProcess([],0,json.dumps(fake).encode(),b""))
        with patch.object(readiness,"subprocess",mock):
            try:readiness.wait_for_calendar_gateway(["not-an-executable"],{},profile,run,timeout=0);rejected=False
            except RuntimeError:rejected=True
        check("readiness_rejects_wrong_runtime_pin",rejected,True,"calendar_study/readiness.py:wait_for_calendar_gateway")
        # A normal compression continuation can have a new physical session ID.
        # Replay the wrapper boundary with a synthetic valid child, no processes.
        trial=temp/"compression-trial";trial.mkdir();save(trial/"receipt.json",{"model":study()["models"][0]})
        def fake_process(command,**kwargs):
            event={"type":"result","session_id":"new-continuation","exit_code":0,"text":"Continued normally"}
            kwargs["stdout"].write((json.dumps(event)+"\n").encode())
            save(trial/"usage-2.json",{"session_id":"new-continuation","completed":True,"failed":False})
            return SimpleNamespace(wait=lambda **kw:0)
        def fake_export(command,**kwargs):
            identifier=command[command.index("--session-id")+1]
            path=Path(command[command.index("export")+1])
            path.write_text(json.dumps({"id":identifier,"parent_session_id":"old-session" if identifier=="new-continuation" else None,"messages":[]})+"\n",encoding="utf-8")
            return subprocess.CompletedProcess([],0,b"",b"")
        boundary=SimpleNamespace(Popen=fake_process,run=fake_export,CREATE_NEW_PROCESS_GROUP=0)
        with patch.object(runner,"subprocess",boundary),contextlib.redirect_stdout(io.StringIO()):
            try:runner._turn(["never-executed"],{},trial,2,"Continue","old-session");accepted=True
            except RuntimeError as error:accepted=False
        check("wrapper_accepts_verified_compression_continuation",accepted,True,"Native compression has parent/child sessions; wrapper must verify and export the parent chain")
        # Cross-batch quiescence: a previous diagnostic's pending admission must
        # be considered before a fresh batch prepares or queries a model.
        diagnostic_root=temp/"diagnostic-root";old_profile=temp/"old-profile";old_profile.mkdir()
        with contextlib.closing(sqlite3.connect(old_profile/"state.db")) as db:
            db.execute("create table session_admissions(admission_id text,status text)")
            db.execute("insert into session_admissions values ('pending-audit','running')");db.commit()
        task=build_case("dev-read",0,"dev");model=study()["models"][0]
        def detached(task,model,*,diagnostic_run):
            receipt=read(diagnostic_run/"receipt.json");receipt.update(status="running",profile_home=str(old_profile));save(diagnostic_run/"receipt.json",receipt)
            save(diagnostic_run/"stage.json",{"stage":"model_turn"})
            raise TimeoutError("synthetic detached CLI")
        started=[]
        def fresh(task,model,*,diagnostic_run):
            started.append(task["id"]);receipt=read(diagnostic_run/"receipt.json");receipt.update(status="finished",outcome="completed");save(diagnostic_run/"receipt.json",receipt)
        with patch.object(diagnostics,"LOCAL",diagnostic_root),contextlib.redirect_stdout(io.StringIO()):
            diagnostics.run_diagnostics([model],[task],prepare_fn=lambda model:None,run_fn=detached)
            diagnostics.run_diagnostics([model],[task],prepare_fn=lambda model:None,run_fn=fresh)
        check("new_batch_waits_for_previous_unsettled_batch",len(started),0,"A fresh collection must inspect the earlier pending admission before preparation/inference")
        # Pure native timeout and deferral decisions, no SDK/agent construction.
        budget=selected("agent/chat_completion_helpers.py",["cap_to_run_budget"],{"time":SimpleNamespace(time=lambda:1000.0)})["cap_to_run_budget"]
        check("wall_budget_cap_before_deadline",budget(SimpleNamespace(run_budget_seconds=240,_run_budget_started_at=900),900),70.0,"agent/chat_completion_helpers.py:cap_to_run_budget")
        check("wall_budget_cap_after_deadline_is_not_zero",budget(SimpleNamespace(run_budget_seconds=240,_run_budget_started_at=700),900),60.0,"Budget cannot be described as a hard kill deadline")
        activation=selected("tools/deferral.py",["should_activate"])["should_activate"]
        for mode,tokens,expected in [("off",775,False),("auto",775,True),("on",775,True),("auto",0,False)]:
            check(f"deferral/{mode}/{tokens}",activation(SimpleNamespace(enabled=mode),tokens,16384),expected,"tools/deferral.py:should_activate")
        summary_calls=[]
        fallback=selected("agent/turn_finalizer.py",["_resolve_budget_fallback"],
            {"time":SimpleNamespace(time=lambda:1000.0),"os":os,"is_dispatcher_owned_worker_context":lambda:False})["_resolve_budget_fallback"]
        agent=SimpleNamespace(max_iterations=8,iteration_budget=SimpleNamespace(remaining=0),quiet_mode=True,
            _emit_diagnostic_status=lambda text:None,
            _handle_max_iterations=lambda messages,calls:summary_calls.append(calls) or "Wrap-up summary")
        outcome=fallback(agent,final_response=None,api_call_count=8,interrupted=False,failed=False,messages=[],
            _turn_exit_reason="unknown",_pending_verification_response=None,_pending_verification_response_previewed=False,logger=None)
        check("budget_fallback_makes_extra_summary_invocation",summary_calls,[8],"agent/turn_finalizer.py:_resolve_budget_fallback")
        check("budget_fallback_retains_exhaustion_reason",outcome[1],"max_iterations_reached(8/8)","A successful-looking summary is not normal budgeted completion")
    # Static, task-independent evidence for other integration obligations.
    review_sources=["hermes_cli/gateway_chat.py","hermes_cli/gateway_chat_view.py","hermes_cli/profiles.py",
        "hermes_cli/config_defaults.py","hermes_cli/config_migrations.py","hermes_cli/gateway_runtime_cli.py","hermes_cli/subcommands/sessions.py","agent/runtime_session_compression.py","agent/turn_context.py",
        "agent/conversation_loop.py","gateway/session_local_inventory.py","gateway/session_controls.py"]
    for path in review_sources:source(path)
    current_schema=next(value.value for node in ast.walk(ast.parse(source("hermes_cli/config_defaults.py")))
        if isinstance(node,ast.Dict) for key,value in zip(node.keys,node.values)
        if isinstance(key,ast.Constant) and key.value=="_config_version" and isinstance(value,ast.Constant))
    check("native_config_schema_version",current_schema,56,"hermes_cli/config_defaults.py:_config_version")
    check("project_source_unchanged_during_audit",source_fingerprint(),before,"No live runner/config edits; only isolated audit artifacts")
    return {"audited_at":datetime.now().astimezone().isoformat(),"native_revision":revision,"native_source_hashes":READ_FILES,
        "project_sources":before,"model_requests":0,"gateway_commands":0,"checks":CHECKS,
        "counts":{key:sum(c["status"]==key for c in CHECKS) for key in ("pass","gap")},
        "limits":["Pure native-function replay and mocked boundaries; no real inference, gateway restart, active cancellation or race stress test.",
                  "The audit reports observed contract gaps; it never changes original diagnostic evidence or running profiles.",
                  "A finite contract matrix does not prove correctness for all future tasks, tool schemas, servers or concurrency patterns."]}


if __name__=="__main__":
    report=run()
    (HERE/"results.json").write_text(json.dumps(report,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
    print(json.dumps({"native_revision":report["native_revision"],"checks":len(CHECKS),"counts":report["counts"],
        "model_requests":0,"gateway_commands":0,"report":str(HERE/"results.json")},indent=2))
