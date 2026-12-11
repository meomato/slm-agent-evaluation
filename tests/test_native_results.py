"""A context-budget stop requires a typed, matched, settled native receipt."""
import ast
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import tempfile
from types import SimpleNamespace
import unittest

from calendar_study.native_results import settled_result
from calendar_study.outcomes import classify_terminal


class NativeResultTests(unittest.TestCase):
    def setUp(self):
        temporary=tempfile.TemporaryDirectory();self.addCleanup(temporary.cleanup)
        self.profile=Path(temporary.name)
        self.result={'completed':False,'failed':True,'partial':True,'compaction_disabled':True,'failure_reason':'context_overflow',
                     'messages':[{'role':'user','content':'not duplicated'}]}
        with closing(sqlite3.connect(self.profile/'state.db')) as db,db:
            db.execute('create table session_admissions(seq integer,admission_id text,status text,outcome text,payload_json text,target_session_id text)')
            db.execute('create table state_meta(key text,value text)')
            db.execute('insert into session_admissions values(1,?,?,?,?,?)',('a','terminal','failed',json.dumps({'text':'Exact prompt'}),'s'))
            db.execute('insert into state_meta values(?,?)',('gateway.admission.result.v1.a',json.dumps({'result':self.result,'usage':{'input_tokens':1234}})))
        self.event={'session_id':'s','exit_code':1,'error':'Too long','text':'Too long'}
        self.usage={'session_id':'s','completed':False,'failed':True}

    def test_reads_matched_typed_receipt_without_copying_history(self):
        native=settled_result(self.profile,'s','Exact prompt')
        self.assertTrue(native['available'])
        self.assertNotIn('messages',native['result'])
        self.assertEqual(native['native_usage']['input_tokens'],1234)
        self.assertEqual(len(native['source_sha256']),64)
        result=classify_terminal(1,self.event,self.usage,8,native)
        self.assertEqual(result['kind'],'context_exhausted')
        self.assertFalse(result['completed'])

    def test_wrong_session_prompt_or_unsettled_execution_cannot_authorize_classification(self):
        self.assertFalse(settled_result(self.profile,'different','Exact prompt')['available'])
        self.assertFalse(settled_result(self.profile,'s','Different prompt')['available'])
        with closing(sqlite3.connect(self.profile/'state.db')) as db,db:db.execute("update session_admissions set status='running'")
        native=settled_result(self.profile,'s','Exact prompt')
        self.assertFalse(native['available'])
        self.assertEqual(classify_terminal(1,self.event,self.usage,8,native)['kind'],'technical_failure')

    def test_generic_context_text_or_compression_error_remains_technical_failure(self):
        self.assertEqual(classify_terminal(1,self.event,self.usage,8)['kind'],'technical_failure')
        native=settled_result(self.profile,'s','Exact prompt')
        native['result'].pop('compaction_disabled')
        self.assertEqual(classify_terminal(1,self.event,self.usage,8,native)['kind'],'technical_failure')
        native['result']['compaction_disabled']=True;native['session_id']='another'
        self.assertEqual(classify_terminal(1,self.event,self.usage,8,native)['kind'],'technical_failure')

    def test_missing_native_receipt_fails_closed(self):
        with closing(sqlite3.connect(self.profile/'state.db')) as db,db:db.execute('delete from state_meta')
        self.assertFalse(settled_result(self.profile,'s','Exact prompt')['available'])

    def test_pinned_native_feasibility_does_not_resolve_any_helper_when_disabled(self):
        source=Path(__file__).resolve().parents[1]/'.cache/hermes-agent/agent/conversation_compression.py'
        if not source.is_file():
            self.skipTest('Optional pinned Hermes checkout is not installed')
        tree=ast.parse(source.read_text(encoding='utf-8'))
        fn=next(node for node in tree.body if isinstance(node,ast.FunctionDef) and node.name=='check_compression_model_feasibility')
        namespace={'Any':object}
        exec(compile(ast.Module(body=[fn],type_ignores=[]),str(source),'exec'),namespace)
        self.assertIsNone(namespace[fn.name](SimpleNamespace(compression_enabled=False)))


if __name__=='__main__':unittest.main()
