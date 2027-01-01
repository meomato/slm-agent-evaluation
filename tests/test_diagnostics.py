import contextlib
import hashlib
import io
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from calendar_study.diagnostics import run_diagnostics
from calendar_study.protocol import read,save,study
from calendar_study.tasks import build_case


class DiagnosticTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.models=study()["models"]
        self.tasks=[build_case("dev-read",0,"dev"),build_case("dev-cancel",0,"dev")]
        self.output=io.StringIO()
        self.addCleanup(patch.stopall)
        patch("calendar_study.diagnostics.LOCAL",self.root).start()
        self.redirect=contextlib.redirect_stdout(self.output);self.redirect.__enter__()
        self.addCleanup(self.redirect.__exit__,None,None,None)

    def finish(self,task,model,*,diagnostic_run):
        receipt=read(diagnostic_run/"receipt.json");receipt.update(status="finished",outcome="completed")
        save(diagnostic_run/"receipt.json",receipt)

    def test_errors_are_retained_and_each_remaining_task_and_model_is_attempted_once(self):
        calls=[];prepared=[]
        def fake(task,model,*,diagnostic_run):
            calls.append((model,task["id"]))
            if len(calls)==1:
                (diagnostic_run/"stderr-1.log").write_text("native partial stderr")
                raise ValueError("bad native result")
            self.finish(task,model,diagnostic_run=diagnostic_run)
        result=run_diagnostics(self.models,self.tasks,prepare_fn=prepared.append,run_fn=fake)
        report=read(Path(result["directory"])/"summary.json")
        self.assertEqual(prepared,self.models)
        self.assertEqual(len(calls),4);self.assertEqual(len(set(calls)),4)
        self.assertEqual(result["counts"],{"technical_failure":1,"finished":3})
        self.assertFalse(report["baseline_eligible"])
        failed=Path(result["directory"])/report["tasks"][0]["evidence"]
        self.assertIn("ValueError: bad native result",(failed/"traceback.log").read_text())
        self.assertEqual((failed/"stderr-1.log").read_text(),"native partial stderr")
        self.assertIn("bad native result",(Path(result["directory"])/"console.log").read_text())
        self.assertFalse((self.root/"runs").exists())

    def test_model_preparation_failure_blocks_that_model_and_continues_the_other(self):
        prepared=[];calls=[]
        def prepare(model):
            prepared.append(model)
            if model==self.models[0]:raise ConnectionError("server unavailable")
        def fake(task,model,**kwargs):
            calls.append(model);self.finish(task,model,**kwargs)
        result=run_diagnostics(self.models,self.tasks,prepare_fn=prepare,run_fn=fake)
        self.assertEqual(prepared,self.models);self.assertEqual(calls,[self.models[1]]*2)
        self.assertEqual(result["counts"],{"blocked":2,"finished":2})

    def test_ctrl_c_stops_collection_and_preserves_partial_report(self):
        prepared=[];calls=[]
        def fake(task,model,**kwargs):calls.append(task["id"]);raise KeyboardInterrupt()
        result=run_diagnostics(self.models,self.tasks,prepare_fn=prepared.append,run_fn=fake)
        self.assertEqual(result["status"],"interrupted")
        self.assertEqual(len(calls),1);self.assertEqual(prepared,[self.models[0]])
        self.assertEqual(result["counts"],{"interrupted":1,"queued":3})

    def test_unsettled_gateway_is_snapshotted_and_blocks_overlapping_inference(self):
        prepared=[];calls=[]
        def fake(task,model,*,diagnostic_run):
            calls.append((model,task["id"]))
            profile=self.root/"profile";(profile/"logs").mkdir(parents=True);(profile/"sessions").mkdir()
            (profile/"logs/agent.log").write_text("native tool trace")
            (profile/"sessions/request_dump_one.json").write_text('{"request":{"body":{"messages":[]}}}')
            with contextlib.closing(sqlite3.connect(profile/"state.db")) as db:
                db.execute("create table session_admissions(admission_id text,status text)")
                db.execute("insert into session_admissions values ('a','running')")
                db.commit()
            receipt=read(diagnostic_run/"receipt.json");receipt.update(status="running",profile_home=str(profile));save(diagnostic_run/"receipt.json",receipt)
            save(diagnostic_run/"stage.json",{"stage":"model_turn"})
            raise TimeoutError("client deadline")
        result=run_diagnostics(self.models,self.tasks,prepare_fn=prepared.append,run_fn=fake)
        self.assertEqual(len(calls),1);self.assertEqual(prepared,[self.models[0]])
        self.assertEqual(result["counts"],{"technical_failure":1,"blocked":3})
        report=read(Path(result["directory"])/"summary.json");run=Path(result["directory"])/report["tasks"][0]["evidence"]
        self.assertEqual((run/"profile-logs/agent.log").read_text(),"native tool trace")
        self.assertTrue((run/"profile-requests/request_dump_one.json").exists())
        with contextlib.closing(sqlite3.connect(run/"hermes-state.sqlite")) as db:self.assertEqual(db.execute("select status from session_admissions").fetchone()[0],"running")
        # A fresh process/batch must check the previous batch before preparation.
        prepared.clear();calls.clear()
        again=run_diagnostics(self.models,self.tasks,prepare_fn=prepared.append,run_fn=fake)
        self.assertEqual(prepared,[]);self.assertEqual(calls,[])
        self.assertEqual(again["counts"],{"blocked":4})

    def test_task_failures_are_reported_separately_from_recording_failures(self):
        def fake(task,model,*,diagnostic_run):
            self.finish(task,model,diagnostic_run=diagnostic_run)
            save(diagnostic_run/"grade.json",{"automatic_requirements_pass":False,"semantic_review":"pending"})
        result=run_diagnostics(self.models[:1],self.tasks[:1],prepare_fn=lambda _:None,run_fn=fake)
        report=read(Path(result["directory"])/"summary.json")
        self.assertEqual(result["status"],"completed_with_task_failures")
        self.assertEqual(report["recording"]["technical_failures"],0)
        self.assertEqual(report["automatic_checks"],{"passed":0,"failed":1,"not_evaluated":0})
        self.assertEqual(report["semantic_review"]["status"],"separate_review_required")

    def test_native_turn_interruption_is_retained_and_collection_continues(self):
        calls=[]
        def fake(task,model,*,diagnostic_run):
            calls.append(task["id"]);self.finish(task,model,diagnostic_run=diagnostic_run)
            receipt=read(diagnostic_run/"receipt.json");receipt["outcome"]="interrupted";save(diagnostic_run/"receipt.json",receipt)
        result=run_diagnostics(self.models[:1],self.tasks,prepare_fn=lambda _:None,run_fn=fake)
        self.assertEqual(len(calls),2);self.assertEqual(result["counts"],{"finished":2})
        self.assertEqual(result["status"],"completed_with_task_failures")

    def test_test_tasks_are_rejected_before_model_preparation(self):
        prepared=[]
        with self.assertRaises(ValueError):
            run_diagnostics(self.models,[build_case("single-create",0)],prepare_fn=prepared.append,run_fn=self.finish)
        self.assertEqual(prepared,[])

    def test_diagnostic_question_reply_never_asks_operator_and_stays_separate(self):
        from calendar_study.runner import run_task
        task=build_case("dev-question",0,"dev")
        run=self.root/"diagnostics/batch/trial";run.mkdir(parents=True)
        save(run/"receipt.json",{"status":"prepared","purpose":"diagnostic","task":task["id"],"model":self.models[0],"baseline_eligible":False})
        save(run/"task.json",task)
        artifact=self.root/"model.gguf";artifact.write_bytes(b"offline identity")
        spec={"gguf_relative_path":artifact.name,"gguf_sha256":hashlib.sha256(artifact.read_bytes()).hexdigest()}
        local={"base_url":"http://localhost:1235/v1","models_dir":str(self.root),"server_generation_profiles":{self.models[0]:study()["server_generation_profile"]}}
        body=json.loads((Path(__file__).parent/"fixtures/deferred_calendar_tools.json").read_text())
        def capture(*args):save(run/"requests/request.json",{"request":{"url":local["base_url"]+"/chat/completions","body":{**body,"model":self.models[0]}}})
        with contextlib.ExitStack() as stack:
            stack.enter_context(patch("calendar_study.runner.LOCAL",self.root))
            patches={"binaries":(local,self.root,Path("hermes.exe"),self.root),"doctor":{},"catalog":{self.models[0]:spec},
                "check_server":{},"read_model_inventory":{},"model_runtime_lock":contextlib.nullcontext(),"MemoryCapture":contextlib.nullcontext(),
                "_setup":([],{},self.root),"wait_for_calendar_gateway":{}}
            for name,value in patches.items():stack.enter_context(patch("calendar_study.runner."+name,return_value=value))
            stack.enter_context(patch("calendar_study.runner.collect_request_dumps",side_effect=capture))
            turn=stack.enter_context(patch("calendar_study.runner._turn",return_value=("s","What title?",0.01,{"kind":"completed","completed":True})))
            run_task(task,self.models[0],diagnostic_run=run,input_fn=lambda _:self.fail("Unattended diagnostic asked for user input"))
        self.assertEqual(turn.call_count,2)
        self.assertEqual(read(run/"delivery-2.json")["decision"],"diagnostic_scripted_reply")
        self.assertFalse(read(run/"delivery-2.json")["question_condition_verified"])
        self.assertFalse(read(run/"receipt.json")["baseline_eligible"])


if __name__=="__main__":unittest.main()
