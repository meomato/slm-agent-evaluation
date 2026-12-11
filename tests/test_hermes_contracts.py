"""Offline regressions for Hermes boundaries; no gateway or model is started."""
import contextlib
import json
from pathlib import Path
import sqlite3
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from calendar_study.exposure import check_captures, CALENDAR_NAMES
from calendar_study.lineage import export_lineage, logical_messages
from calendar_study.outcomes import classify_terminal
from calendar_study.protocol import read, save, study
from calendar_study.quiescence import require_quiescent
from calendar_study.readiness import wait_for_calendar_gateway
from calendar_study.runtime import collect_request_dumps


class ContractTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        self.root=Path(temp.name);self.model=study()["models"][0]
        self.run=self.root/"run";self.run.mkdir()
        save(self.run/"receipt.json",{"model":self.model})

    def exporter(self,documents):
        def execute(command,**kwargs):
            identifier=command[command.index("--session-id")+1]
            path=Path(command[command.index("export")+1])
            path.write_text(json.dumps(documents[identifier])+"\n",encoding="utf-8")
            return subprocess.CompletedProcess(command,0,b"",b"")
        return execute

    def test_compression_child_keeps_ancestors_and_deduplicates_message_identity(self):
        shared={"id":1,"message_uid":"uid-a","role":"user","content":"Same words"}
        second={"id":2,"message_uid":"uid-b","role":"user","content":"Same words"}
        docs={"parent":{"id":"parent","messages":[shared]},
              "child":{"id":"child","parent_session_id":"parent","model":self.model,"profile_name":"calendar-test","messages":[shared,second]}}
        result=export_lineage(["hermes","-p","calendar-test"],{},self.run,2,"child","parent",self.exporter(docs))
        self.assertEqual(result["session_ids"],["parent","child"])
        messages=logical_messages(self.run)
        self.assertEqual([m["message_uid"] for m,_ in messages],["uid-a","uid-b"])
        self.assertIn("lineage/turn-2/",messages[0][1])
        self.assertIn("session-2.jsonl",messages[1][1])

    def test_unrelated_continuation_cycle_and_changed_execution_identity_are_rejected(self):
        cases=[({"id":"child","messages":[]},"verified parent"),
               ({"id":"child","parent_session_id":"child","messages":[]},"Cyclic"),
               ({"id":"child","model":"wrong-model","messages":[]},"Model changed"),
               ({"id":"child","profile_name":"other-profile","messages":[]},"Profile changed")]
        for doc,reason in cases:
            with self.subTest(reason=reason),self.assertRaisesRegex(RuntimeError,reason):
                export_lineage(["hermes","-p","calendar-test"],{},self.run,1,"child","parent",self.exporter({"child":doc}))

    def test_latest_snapshot_of_each_session_avoids_counting_resumed_turns_twice(self):
        doc={"id":"same","messages":[{"id":1,"role":"user","content":"first"}]}
        export_lineage(["hermes"],{},self.run,1,"same",execute=self.exporter({"same":doc}))
        doc["messages"].append({"id":2,"role":"assistant","content":"reply"})
        export_lineage(["hermes"],{},self.run,2,"same","same",self.exporter({"same":doc}))
        self.assertEqual(len(logical_messages(self.run)),2)

    def test_native_interruption_without_usage_is_not_a_provider_failure(self):
        event={"exit_code":130,"session_id":"","text":""}
        self.assertEqual(classify_terminal(130,event,None,8)["kind"],"interrupted")
        self.assertEqual(classify_terminal(1,event,None,8)["kind"],"technical_failure")
        self.assertEqual(classify_terminal(130,{**event,"session_id":"a"},{"session_id":"b"},8)["kind"],"technical_failure")

    def test_interruption_before_admission_retains_envelope_without_fabricating_export(self):
        from calendar_study.runner import _turn
        def process(command,**kwargs):
            kwargs["stdout"].write(b'{"type":"result","session_id":"","exit_code":130,"text":""}\n')
            return SimpleNamespace(wait=lambda **kw:130)
        with patch("calendar_study.runner.subprocess.Popen",side_effect=process),patch("calendar_study.runner.subprocess.run") as command:
            session,text,seconds,outcome=_turn(["never-executed"],{},self.run,1,"Read",None)
        self.assertEqual(outcome["kind"],"interrupted");self.assertFalse(session)
        self.assertTrue((self.run/"terminal-1.json").exists())
        self.assertFalse((self.run/"session-1.jsonl").exists());command.assert_not_called()

    def test_readiness_checks_both_client_and_gateway_revision_before_inference(self):
        profile=self.root/"profile";(profile/"logs").mkdir(parents=True)
        (profile/"logs/agent.log").write_text("MCP server 'calendar' (stdio): registered 6 tool(s): "+", ".join(sorted(CALENDAR_NAMES)))
        pin=study()["hermes_revision"]
        for client,server in (("wrong",pin),(pin,"wrong"),(None,pin),(pin,None)):
            envelope={"state":"ready","client_code_sha":client,"endpoint":{"code_sha":server}}
            result=subprocess.CompletedProcess([],0,json.dumps(envelope).encode(),b"")
            with self.subTest(client=client,server=server),patch("calendar_study.readiness.subprocess.run",return_value=result):
                with self.assertRaisesRegex(RuntimeError,"no inference started"):
                    wait_for_calendar_gateway(["hermes"],{},profile,self.run)

    def test_cross_session_captures_preserve_model_route_and_exclude_foreign_work(self):
        profile=self.root/"profile";profile.mkdir()
        fixture=json.loads((Path(__file__).parent/"fixtures/deferred_calendar_tools.json").read_text())
        url="http://localhost:1235/v1"
        for sid in ("parent","child","foreign"):
            save(profile/("request_dump_"+sid+".json"),{"session_id":sid,"request":{"url":url+"/chat/completions","body":{**fixture,"model":self.model}}})
        capture=collect_request_dumps(profile,self.run,{"parent","child"})
        self.assertEqual({row["session_id"] for row in capture["requests"]},{"parent","child"})
        self.assertEqual(check_captures(self.run,model=self.model,base_url=url)["request_count"],2)
        for field,value,reason in (("model","wrong-model","model"),("url","http://foreign/v1/chat/completions","route")):
            path=self.run/"requests/request_dump_child.json";data=read(path)
            if field=="model":data["request"]["body"]["model"]=value
            else:data["request"]["url"]=value;data["request"]["body"]["model"]=self.model
            save(path,data)
            with self.subTest(field=field),self.assertRaisesRegex(RuntimeError,reason):check_captures(self.run,model=self.model,base_url=url)

    def test_pending_work_guard_persists_until_native_admission_is_terminal(self):
        profile=self.root/"profile";profile.mkdir()
        path=self.root/"diagnostics/old-batch/model/task"
        save(path/"receipt.json",{"profile_home":str(profile),"status":"technical_failure"})
        save(path/"stage.json",{"stage":"model_turn"})
        with self.assertRaises(RuntimeError):require_quiescent(self.root)
        with contextlib.closing(sqlite3.connect(profile/"state.db")) as db:
            db.execute("create table session_admissions(admission_id text,status text)")
            db.execute("insert into session_admissions values ('a','running')");db.commit()
        with self.assertRaises(RuntimeError):require_quiescent(self.root)
        self.assertFalse(read(self.root/"unsettled-work.json")["settled"])
        with contextlib.closing(sqlite3.connect(profile/"state.db")) as db:
            db.execute("update session_admissions set status='terminal'");db.commit()
        self.assertTrue(require_quiescent(self.root)["settled"])


if __name__=="__main__":unittest.main()
