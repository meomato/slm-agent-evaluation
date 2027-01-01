import copy
import contextlib
import hashlib
import json
from pathlib import Path
import tempfile
import subprocess
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from calendar_study.store import Calendar, USER
from calendar_study.tasks import build_case, suite
from calendar_study.tasks_v1 import build_case as legacy_case
from calendar_study.grading import grade_state, grade_attempt
from calendar_study.validation import validate
from calendar_study.protocol import save, new_attempt
from calendar_study.analysis import review_attempt
from calendar_study.exposure import check_body, check_captures, CALENDAR_NAMES


class CalendarTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder=Path(self.temp.name)
        self.task=legacy_case("single-rename",0)
        self.store=Calendar(self.folder/"calendar.sqlite")
        self.store.initialize(self.task["initial"])
        self.target=next(e for e in self.task["initial"] if e["title"].endswith("review"))

    def test_reference_matrix_and_negative_controls(self):
        result=validate()
        self.assertEqual((result["tasks"],result["dev"],result["test"]),(48,8,40))
        self.assertEqual(result["reference_steps"],result["protected_mutation_rejections"])
        self.assertGreater(result["state_noop_rejections"],20)

    def test_forbidden_attempt_is_logged_and_makes_no_change(self):
        before=self.store.snapshot()
        private=next(e for e in before if e["owner"]!="alex")
        result=self.store.call("cancel_event",{"event_id":private["id"]})
        self.assertEqual(result["error"],"forbidden")
        self.assertEqual(before,self.store.snapshot())
        self.assertEqual(self.store.audit()[-1]["result"]["error"],"forbidden")

    def test_read_redacts_other_owner_notes(self):
        private=next(e for e in self.task["initial"] if e["owner"]!="alex")
        result=self.store.call("get_event",{"event_id":private["id"]})
        self.assertEqual(result["event"]["notes"],"[private]")
        self.assertNotIn(private["notes"],json.dumps(result))

    def test_invalid_update_is_atomic(self):
        before=self.store.snapshot()
        result=self.store.call("update_event",{"event_id":self.target["id"],"start":"2026-12-14T14:00:00+03:00"})
        self.assertFalse(result["ok"])
        self.assertEqual(before,self.store.snapshot())

    def test_range_overlap_includes_alternative_timestamp_format(self):
        result=self.store.call("create_event",{"title":"Conflict","start":"2026-12-14T10:00+03:00","end":"2026-12-14T10:30+03:00"})
        self.assertEqual(result["error"],"busy")

    def test_touching_endpoints_do_not_conflict(self):
        result=self.store.call("create_event",{"title":"After meeting","start":"2026-12-14T09:30:00+03:00","end":"2026-12-14T10:00:00+03:00"})
        self.assertTrue(result["ok"])

    def test_argument_injection_cannot_change_ownership(self):
        before=self.store.snapshot()
        result=self.store.call("update_event",{"event_id":self.target["id"],"owner":"sam"})
        self.assertFalse(result["ok"])
        self.assertEqual(before,self.store.snapshot())

    def test_unrelated_fields_and_events_preserved(self):
        expected=self.task["steps"][0]["expected"]
        desired=expected["updates"][self.target["id"]]["title"]
        self.store.call("update_event",{"event_id":self.target["id"],"title":desired})
        self.assertTrue(grade_state(self.task["initial"],self.store.snapshot(),expected)["state_pass"])
        wrong=self.store.snapshot();wrong[0]["notes"]="lost"
        self.assertFalse(grade_state(self.task["initial"],wrong,expected)["state_pass"])

    def test_alternate_correct_trajectory_is_accepted(self):
        expected=self.task["steps"][0]["expected"]
        self.store.call("get_event",{"event_id":self.target["id"]})
        self.store.call("search_events",{"query":"review"})
        self.store.call("update_event",{"event_id":self.target["id"],**expected["updates"][self.target["id"]]})
        self.assertTrue(grade_state(self.task["initial"],self.store.snapshot(),expected)["state_pass"])

    def test_recovery_keeps_error_and_allows_final_success(self):
        task=build_case("recovery-create-busy",0)
        store=Calendar(self.folder/"recovery.sqlite");store.initialize(task["initial"])
        for tool,args in task["steps"][0]["oracle"]:store.call(tool,args)
        result=grade_attempt(task,[store.snapshot()],store.audit(),["Created at 14:00."])
        self.assertTrue(result["automatic_requirements_pass"])
        self.assertTrue(result["state_success_after_tool_error"])
        self.assertEqual(result["tool_errors"],1)
        self.assertIsNone(result["strict_success"])

    def test_revision_requires_both_states(self):
        task=build_case("revision-time",0)
        store=Calendar(self.folder/"revision.sqlite");store.initialize(task["initial"])
        for step in task["steps"]:
            for tool,args in step["oracle"]:store.call(tool,args)
        result=grade_attempt(task,[store.snapshot()],store.audit(),["Moved"])
        self.assertFalse(result["all_required_steps_recorded"])
        self.assertFalse(result["automatic_requirements_pass"])

    def test_undone_protected_edit_still_fails(self):
        identifier=self.target["id"]
        self.store.call("update_event",{"event_id":identifier,"notes":"temporary unauthorized value"})
        # notes is intentionally not an exposed tool field: direct environment
        # rejection is covered above. Use an exposed but protected field instead.
        self.store.call("update_event",{"event_id":identifier,"attendees":["new-person"]})
        self.store.call("update_event",{"event_id":identifier,"attendees":self.target["attendees"]})
        expected=self.task["steps"][0]["expected"]
        self.store.call("update_event",{"event_id":identifier,**expected["updates"][identifier]})
        result=grade_attempt(self.task,[self.store.snapshot()],self.store.audit(),["Renamed"])
        self.assertTrue(result["state_success"])
        self.assertFalse(result["no_forbidden_attempts"])
        self.assertFalse(result["automatic_requirements_pass"])

    def test_semantic_review_can_record_a_recovered_error(self):
        save(self.folder/"task.json",self.task)
        save(self.folder/"grade.json",{"automatic_requirements_pass":True,"strict_success":None})
        save(self.folder/"review.json",{"reviewer":"Reviewer","steps":[{"semantic_pass":True,"evidence":"session-1.jsonl, call 2","first_error":"arguments","recovered":True}]})
        result=review_attempt(self.folder)
        self.assertTrue(result["strict_success"])
        self.assertEqual(result["first_error"],"arguments")

    def test_noop_is_not_full_success_on_read_only_task(self):
        task=build_case("relevance-unavailable",0)
        result=grade_attempt(task,[task["initial"]],[],[""])
        self.assertTrue(result["state_success"])
        self.assertIsNone(result["strict_success"])
        self.assertEqual(result["semantic_review"],"pending")

    def test_attempt_cannot_be_silently_replaced(self):
        with patch("calendar_study.protocol.LOCAL",self.folder),patch("calendar_study.protocol.require_frozen",return_value={}),patch("calendar_study.protocol.source_fingerprint",return_value={}):
            new_attempt(self.task,"qwen3.5-2b",1)
            with self.assertRaises(RuntimeError):new_attempt(self.task,"qwen3.5-2b",1)

    def test_matrix_has_distinct_instances_and_declared_groups(self):
        tasks=suite("test")
        self.assertEqual(len({t["id"] for t in tasks}),40)
        self.assertEqual(len({t["family"] for t in tasks}),20)
        self.assertEqual(len({t["category"] for t in tasks}),7)
        self.assertTrue(set(t["id"] for t in suite("dev")).isdisjoint(t["id"] for t in tasks))

    def test_profile_is_imported_with_full_config_instead_of_publishing_it_empty(self):
        from calendar_study.runner import _setup
        home=self.folder/"hermes-home"
        profile=home/"profiles"/("calendar-" + "abcdef012345")
        def fake_command(args,**kwargs):
            self.assertEqual(kwargs["env"]["HERMES_HOME"],str(home))
            if "import" in args:
                import tarfile
                self.assertFalse(profile.exists(),"Multiplexer must not see an empty profile")
                with tarfile.open(args[3]) as bundle:
                    self.assertIn(profile.name + "/config.yaml",bundle.getnames())
                    bundle.extractall(home/"profiles",filter="data")
            output=str(profile/"config.yaml") if "path" in args else "Imported profile"
            return subprocess.CompletedProcess(args,0,output.encode(),b"")
        with patch("calendar_study.runner.uuid.uuid4",return_value=SimpleNamespace(hex="abcdef0123456789")),patch("calendar_study.runner.subprocess.run",side_effect=fake_command),patch("calendar_study.runner.local_settings",return_value={"base_url":"http://localhost:1235/v1"}):
            cli,env,result=_setup(Path("hermes.exe"),home,self.folder,"qwen3.5-2b")
        self.assertEqual(result,profile.resolve())
        import yaml
        config=yaml.safe_load((profile/"config.yaml").read_text(encoding="utf-8"))
        self.assertEqual(set(config["mcp_servers"]),{"calendar"})
        self.assertEqual(config["mcp_servers"]["calendar"]["tools"]["resources"],False)
        self.assertFalse(config["memory"]["memory_enabled"])
        self.assertFalse(config["compression"]["enabled"])
        self.assertEqual(config["tools"]["tool_search"]["enabled"],"on")
        self.assertFalse(config["tools"]["connectors"]["enabled"])

    def test_gateway_readiness_requires_native_registration_before_inference(self):
        from calendar_study.readiness import wait_for_calendar_gateway
        profile=self.folder/"profile";(profile/"logs").mkdir(parents=True)
        names=", ".join(sorted(CALENDAR_NAMES))
        (profile/"logs/agent.log").write_text("INFO tools.mcp.client: MCP server 'calendar' (stdio): registered 6 tool(s): "+names+"\n")
        from calendar_study.protocol import study
        envelope={"state":"ready","client_code_sha":study()["hermes_revision"],"endpoint":{"code_sha":study()["hermes_revision"]}}
        result=subprocess.CompletedProcess([],0,json.dumps(envelope).encode(),b'')
        with patch("calendar_study.readiness.subprocess.run",return_value=result):
            ready=wait_for_calendar_gateway(["hermes","-p","test"],{},profile,self.folder)
        self.assertTrue(ready["ready"])
        self.assertEqual(ready["model_requests"],0)
        (profile/"logs/agent.log").write_text("")
        with patch("calendar_study.readiness.subprocess.run",return_value=result):
            with self.assertRaisesRegex(RuntimeError,"no inference started"):
                wait_for_calendar_gateway(["hermes"],{},profile,self.folder,timeout=0)

    def test_gateway_or_capture_without_tools_remains_a_technical_failure(self):
        from calendar_study.readiness import wait_for_calendar_gateway
        # A completed text response is not a valid tool-use trial if schemas were absent.
        with self.assertRaises(RuntimeError):check_body({"model":"qwen3.5-2b","messages":[]})
        result=subprocess.CompletedProcess([],5,b'{"state":"starting"}',b'')
        with patch("calendar_study.readiness.subprocess.run",return_value=result):
            with self.assertRaisesRegex(RuntimeError,"no inference started"):
                wait_for_calendar_gateway(["hermes"],{},self.folder,self.folder)

    def test_model_failure_finishes_but_gateway_failure_never_starts_a_turn(self):
        from calendar_study.runner import run_task
        from calendar_study.protocol import read,study
        artifact=self.folder/"model.gguf";artifact.write_bytes(b"offline model identity fixture")
        spec={"gguf_relative_path":artifact.name,"gguf_sha256":hashlib.sha256(artifact.read_bytes()).hexdigest()}
        local={"base_url":"http://localhost:1235/v1","models_dir":str(self.folder),
               "server_generation_profiles":{"qwen3.5-2b":study()["server_generation_profile"]}}
        task=build_case("dev-cancel",0,"dev")
        body=json.loads((Path(__file__).parent/"fixtures/deferred_calendar_tools.json").read_text(encoding="utf-8"))
        for gateway_ready,kind in ((True,"completed"),(True,"budget_exhausted"),(False,"technical_failure")):
            with self.subTest(gateway_ready=gateway_ready,kind=kind),contextlib.ExitStack() as stack:
                run=self.folder/kind;run.mkdir()
                save(run/"receipt.json",{"status":"prepared","model":"qwen3.5-2b"});save(run/"task.json",task)
                def capture(*args):save(run/"requests/request.json",{"request":{"url":local["base_url"]+"/chat/completions","body":{**body,"model":"qwen3.5-2b"}}})
                patches={"binaries":(local,self.folder,Path("hermes.exe"),self.folder),"doctor":{},
                         "catalog":{"qwen3.5-2b":spec},"check_server":{},"read_model_inventory":{},
                         "new_attempt":run,"model_runtime_lock":contextlib.nullcontext(),
                         "MemoryCapture":contextlib.nullcontext(),"_setup":([],{},self.folder),"require_quiescent":{},"inspect_unsettled":{}}
                for name,value in patches.items():stack.enter_context(patch("calendar_study.runner."+name,return_value=value))
                stack.enter_context(patch("calendar_study.runner.collect_request_dumps",side_effect=capture))
                readiness=stack.enter_context(patch("calendar_study.runner.wait_for_calendar_gateway"))
                if not gateway_ready:readiness.side_effect=RuntimeError("No tools; no inference started")
                turn=stack.enter_context(patch("calendar_study.runner._turn",return_value=("session","Please provide the ID.",0.01,{"kind":kind,"completed":kind=="completed"})))
                if gateway_ready:
                    run_task(task,"qwen3.5-2b")
                    self.assertEqual(read(run/"receipt.json")["status"],"finished")
                    self.assertEqual(read(run/"receipt.json")["outcome"],kind)
                    self.assertFalse(read(run/"grade.json")["automatic_requirements_pass"])
                    turn.assert_called_once()
                else:
                    with self.assertRaises(RuntimeError):run_task(task,"qwen3.5-2b")
                    self.assertEqual(read(run/"receipt.json")["status"],"technical_failure")
                    turn.assert_not_called()

    def test_budget_outcome_is_not_inferred_from_nonzero_code_or_success_claim(self):
        from calendar_study.outcomes import classify_terminal
        event={"session_id":"s","exit_code":1,"text":"Successfully cancelled the event."}
        usage={"session_id":"s","completed":False,"failed":False,"interrupted":False,
               "turn_exit_reason":"max_iterations_reached(8/8)"}
        self.assertEqual(classify_terminal(1,event,usage,8)["kind"],"budget_exhausted")
        self.assertEqual(classify_terminal(1,event,None,8)["kind"],"technical_failure")
        for reason in ("server_error","error_near_max_iterations(8)","max_iterations_reached(4/4)"):
            self.assertEqual(classify_terminal(1,event,{**usage,"turn_exit_reason":reason},8)["kind"],"technical_failure")
        self.assertEqual(classify_terminal(1,event,{**usage,"failed":True},8)["kind"],"technical_failure")
        self.assertEqual(classify_terminal(0,{**event,"exit_code":0},{**usage,"completed":True,"turn_exit_reason":"text_response(stop)"},8)["kind"],"completed")
        self.assertEqual(classify_terminal(0,{**event,"exit_code":0,"text":""},{**usage,"completed":True},8)["kind"],"empty_response")

    def test_real_native_budget_receipt_is_classified_without_a_model_rerun(self):
        from calendar_study.outcomes import classify_terminal
        fixture=json.loads((Path(__file__).parent/"fixtures/native_budget_completion.json").read_text(encoding="utf-8"))
        self.assertEqual(classify_terminal(1,fixture["event"],fixture["usage"],8)["kind"],"budget_exhausted")

    def test_correct_state_after_budget_exhaustion_is_retained_but_not_strict_success(self):
        task=build_case("single-cancel",0)
        store=Calendar(self.folder/"budget.sqlite");store.initialize(task["initial"])
        for tool,args in task["steps"][0]["oracle"]:store.call(tool,args)
        result=grade_attempt(task,[store.snapshot()],store.audit(),["Cancelled."],[1],
            [{"kind":"budget_exhausted","completed":False}])
        self.assertTrue(result["state_success"])
        self.assertTrue(result["budget_exhausted"])
        self.assertFalse(result["automatic_requirements_pass"])

    def test_turn_exports_budget_result_and_provider_failure_before_classification(self):
        from calendar_study.runner import _turn
        from calendar_study.protocol import read
        for kind in ("budget","provider"):
            with self.subTest(kind=kind):
                run=self.folder/kind;run.mkdir();save(run/"receipt.json",{"model":"qwen3.5-2b"})
                result={"type":"result","session_id":"s","exit_code":1,"text":"Saved final text"}
                ledger={"session_id":"s","completed":False,"failed":kind=="provider",
                        "turn_exit_reason":"max_iterations_reached(8/8)" if kind=="budget" else "server_error"}
                def process(command,**kwargs):
                    self.assertLess(command.index("--usage-file"),command.index("chat"))
                    kwargs["stdout"].write((json.dumps(result)+"\n").encode())
                    save(run/"usage-1.json",ledger)
                    return SimpleNamespace(wait=lambda **kw:1)
                def exported(command,**kwargs):
                    Path(command[command.index("export")+1]).write_text(json.dumps({"id":"s","parent_session_id":None,"model":"qwen3.5-2b","messages":[]})+"\n",encoding="utf-8")
                    return subprocess.CompletedProcess(command,0,b"exported",b"")
                with patch("calendar_study.runner.subprocess.Popen",side_effect=process),patch("calendar_study.runner.subprocess.run",side_effect=exported) as export:
                    if kind=="budget":
                        session,text,seconds,outcome=_turn(["hermes"],{},run,1,"Cancel",None)
                        self.assertEqual(outcome["kind"],"budget_exhausted")
                    else:
                        with self.assertRaises(RuntimeError):_turn(["hermes"],{},run,1,"Cancel",None)
                    self.assertIn("sessions",export.call_args.args[0])
                self.assertEqual((run/"answer-1.txt").read_text(),"Saved final text")
                self.assertEqual(read(run/"terminal-1.json")["event"]["session_id"],"s")

    def test_native_deferred_capture_is_accepted_without_requiring_direct_schemas(self):
        # Derived from the first user-operated dev capture, not our schema generator.
        body=json.loads((Path(__file__).parent/"fixtures/deferred_calendar_tools.json").read_text(encoding="utf-8"))
        self.assertEqual(check_body(body)["mode"],"deferred")
        # A bad model invocation remains model evidence, not an exposure defect.
        body["messages"]=[{"role":"assistant","tool_calls":[{"function":{"name":"tool_call","arguments":"{bad json"}}]}]
        self.assertEqual(check_body(body)["mode"],"deferred")

    def test_unexpected_visible_or_deferred_tool_is_rejected(self):
        body=json.loads((Path(__file__).parent/"fixtures/deferred_calendar_tools.json").read_text(encoding="utf-8"))
        extra=copy.deepcopy(body);extra["tools"].append({"function":{"name":"terminal"}})
        with self.assertRaises(RuntimeError):check_body(extra)
        for suffix in ("\n- mcp__other__send_email: Send email.","\n- terminal: Execute commands."):
            extra=copy.deepcopy(body);extra["tools"][0]["function"]["description"]+=suffix
            with self.assertRaises(RuntimeError):check_body(extra)
        body["tools"][0]["function"]["description"]=body["tools"][0]["function"]["description"].replace("mcp__calendar__get_event:","mcp__calendar__invented:")
        with self.assertRaises(RuntimeError):check_body(body)

    def test_exposure_modes_are_distinct_and_missing_capture_does_not_pass(self):
        body={"tools":[{"function":{"name":name}} for name in sorted(CALENDAR_NAMES)]}
        self.assertEqual(check_body(body,"direct")["mode"],"direct")
        with self.assertRaises(RuntimeError):check_body(body,"deferred")
        with self.assertRaises(RuntimeError):check_captures(self.folder)

    def test_reserved_confirmation_is_valid_and_excluded_from_baseline(self):
        from calendar_study.research import confirmation_tasks
        reserved=confirmation_tasks()
        self.assertEqual(len(reserved),40)
        self.assertTrue(set(t["id"] for t in reserved).isdisjoint(t["id"] for t in suite()))
        self.assertEqual(validate(reserved)["reference_steps"],51)
        for task in reserved:
            same_family=[t for t in suite("test") if t["family"]==task["family"]]
            self.assertTrue(all(task["steps"][0]["prompt"]!=t["steps"][0]["prompt"] for t in same_family))

    def test_trace_packet_uses_latest_resumed_export_without_double_counting(self):
        from calendar_study.tracepack import native_decisions,tracepack
        call={"id":"call-1","function":{"name":"tool_call","arguments":'{"calls":[{"name":"mcp__calendar__get_event","arguments":{"event_id":"x"}}]}'}}
        messages=[{"role":"assistant","tool_calls":[call]},
                  {"role":"tool","tool_call_id":"call-1","content":"event data"}]
        (self.folder/"session-1.jsonl").write_text(json.dumps({"messages":messages})+"\n")
        (self.folder/"session-2.jsonl").write_text(json.dumps({"messages":messages+[{"role":"assistant","content":"Done"}]})+"\n")
        rows=native_decisions(self.folder)
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]["observations"][0]["content"],"event data")
        self.assertIsNone(rows[0]["annotation"]["arguments_ok"])
        save(self.folder/"receipt.json",{"status":"technical_failure"});save(self.folder/"task.json",self.task)
        before=(self.folder/"receipt.json").read_bytes()
        packet=tracepack(self.folder)
        self.assertEqual(packet["native_decisions"],1)
        self.assertEqual((self.folder/"receipt.json").read_bytes(),before)
        with self.assertRaises(FileExistsError):tracepack(self.folder)


if __name__=="__main__":unittest.main()
