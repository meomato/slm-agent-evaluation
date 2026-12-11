"""Client startup wait must not extend model/tool/prompt budgets or allow retry."""
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import sys
from tools import run_resilient as transport
from tools.run_resilient import rpc_deadline,require_empty_snapshot


class GatewayInitTests(unittest.TestCase):
    def test_only_implicit_session_initialization_wait_is_extended(self):
        for method in ('session.create','session.resume'):
            self.assertEqual(rpc_deadline(method,None),90)
            self.assertEqual(rpc_deadline(method,4),4)
        for method in ('prompt','prompt.submit','tools.call','session.close','runtime.describe'):
            self.assertIsNone(rpc_deadline(method,None))
            self.assertEqual(rpc_deadline(method,240),240)

    def fixture(self):
        keys=('message_count','tool_call_count','api_call_count','input_tokens','output_tokens','cache_read_tokens','cache_write_tokens')
        return {'counts':{'sessions':1,'messages':0,'session_model_usage':0,'session_admissions':0,'session_turn_leases':0},
                'sessions':[{'id':'empty',**dict.fromkeys(keys,0)}]}

    def test_empty_native_session_guard_accepts_only_no_admissions_usage_or_messages(self):
        require_empty_snapshot(self.fixture(),'empty')
        for table in ('messages','session_model_usage','session_admissions','session_turn_leases'):
            d=self.fixture();d['counts'][table]=1
            with self.assertRaises(RuntimeError):require_empty_snapshot(d,'empty')
        d=self.fixture();d['sessions'][0]['api_call_count']=1
        with self.assertRaises(RuntimeError):require_empty_snapshot(d,'empty')
        with self.assertRaises(RuntimeError):require_empty_snapshot(self.fixture(),'other')

    def test_native_command_flags_and_process_guard_are_preserved(self):
        project=Path('fixture-project').resolve();calls=[];records=[]
        native=SimpleNamespace(Popen=lambda command,**kwargs:calls.append((command,kwargs)),run=lambda *a,**k:None)
        runner=SimpleNamespace(subprocess=native,save=lambda p,v:records.append((p,v)),_setup=lambda *args:('cli','env','profile'),classify_terminal=lambda *a,**k:{'kind':'technical_failure'})
        command=[str(transport.ROOT/'.cache/hermes-home/bin/hermes.exe'),'-p','calendar-test','chat','--oneshot','--query-file','prompt-1.txt','--format','stream-json','--max-turns','8','--reasoning','none']
        def entry(project,args):
            runner.subprocess.Popen(command,cwd=project,env={'KEEP':'value'},creationflags=512)
            runner.save(Path('receipt.json'),{'status':'running'})
        scripted=SimpleNamespace(_entry=entry)
        with patch.object(transport,'load_registration',return_value={'projects':[str(project)]}), \
             patch.object(transport,'load_scripted',return_value=scripted), \
             patch.object(transport,'native_python',return_value=Path('native-python')), \
             patch.object(transport,'sha',return_value='registered-hash'), \
             patch.dict(sys.modules,{'calendar_study':SimpleNamespace(runner=runner)}):
            transport._entry(str(project),['case'])
        rewritten,kwargs=calls[0]
        self.assertEqual(rewritten[3:],command[1:])
        self.assertEqual(kwargs['env']['KEEP'],'value')
        self.assertEqual(kwargs['creationflags'],512)
        self.assertEqual(records[0][1]['infrastructure_phase'],'gateway-init90-v1')


if __name__=='__main__':unittest.main()
