"""Independent integration probes must stay outside the research test sets."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from calendar_study.grading import grade_attempt
from calendar_study.protocol import study,save,source_fingerprint,read
from calendar_study.research import confirmation_tasks
from calendar_study.store import Calendar
from calendar_study.tasks import suite
from tools import run_v2_dev


class V2DevTests(unittest.TestCase):
    def test_reference_execution_uses_new_grader_and_resumed_created_event(self):
        with tempfile.TemporaryDirectory() as temp:
            for case in run_v2_dev.dev_tasks():
                with self.subTest(case=case['id']):
                    store=Calendar(Path(temp)/(case['id']+'.sqlite'));store.initialize(case['initial'])
                    states=[];boundaries=[]
                    for step in case['steps']:
                        for name,args in step['oracle']:store.call(name,args)
                        states.append(store.snapshot());boundaries.append(len(store.audit()))
                    result=grade_attempt(case,states,store.audit(),['Observed']*len(states),boundaries)
                    self.assertTrue(result['automatic_requirements_pass'],result)

    def test_probes_are_dev_with_fresh_content_outside_baseline_and_reserve(self):
        research=suite('test')+confirmation_tasks()
        prompts={step['prompt'] for case in research for step in case['steps']}
        ids={case['id'] for case in research}
        for case in run_v2_dev.dev_tasks():
            self.assertEqual(case['split'],'dev')
            self.assertNotIn(case['id'],ids)
            self.assertTrue(all(step['prompt'] not in prompts for step in case['steps']))

    def test_check_mode_never_prepares_or_invokes_a_model(self):
        with tempfile.TemporaryDirectory() as temp,patch.object(run_v2_dev,'LOCAL',Path(temp)),patch.object(run_v2_dev,'prepare_model') as prepare,patch.object(run_v2_dev,'run_task') as run,redirect_stdout(StringIO()):
            save(Path(temp)/'pending-context-amendment.json',{'study_id':study()['study_id'],'sources':source_fingerprint()})
            run_v2_dev.main(['--check'])
        prepare.assert_not_called();run.assert_not_called()
        self.assertIn(study()['study_id'],('calendar-v2','calendar-v2.1'))

    def test_full_check_includes_twelve_cases_without_inference(self):
        from calendar_study.protocol import read
        with tempfile.TemporaryDirectory() as temp,patch.object(run_v2_dev,'LOCAL',Path(temp)),patch.object(run_v2_dev,'prepare_model') as prepare,patch.object(run_v2_dev,'run_task') as run,redirect_stdout(StringIO()) as output:
            save(Path(temp)/'pending-context-amendment.json',{'study_id':study()['study_id'],'sources':source_fingerprint()})
            run_v2_dev.main(['--full','--check'])
            definition=read(next((Path(temp)/'v2-dev').glob('definition-*.json')))
            self.assertEqual(definition['full_controls']['tasks'],12)
            self.assertEqual(len(definition['tasks']),4)
            self.assertEqual(len(definition['operational_tasks']),8)
        prepare.assert_not_called();run.assert_not_called()

    def test_full_collection_keeps_completed_integration_attempt_including_model_failure(self):
        model='qwen3.5-2b';completed=run_v2_dev.dev_tasks()[0]
        with tempfile.TemporaryDirectory() as temp,patch.object(run_v2_dev,'LOCAL',Path(temp)),patch.object(run_v2_dev,'prepare_model') as prepare,patch.object(run_v2_dev,'run_task') as run,redirect_stdout(StringIO()):
            root=Path(temp)
            save(root/'pending-context-amendment.json',{'study_id':study()['study_id'],'sources':source_fingerprint()})
            prior=root/'runs/prior'
            receipt={'study_id':study()['study_id'],'task':completed['id'],'model':model,'status':'finished'}
            save(prior/'receipt.json',receipt);save(prior/'task.json',completed);save(prior/'grade.json',{'automatic_requirements_pass':False})
            def fake(case,selected_model):
                self.assertEqual(selected_model,model)
                folder=root/'runs'/case['id'];folder.mkdir(parents=True,exist_ok=True)
                return folder
            run.side_effect=fake
            run_v2_dev.main(['--full','--model',model])
            prepare.assert_called_once_with(model)
            self.assertEqual(run.call_count,11)
            self.assertNotIn(completed['id'],[call.args[0]['id'] for call in run.call_args_list])
            self.assertTrue(all(call.args[0]['split']=='dev' for call in run.call_args_list))
            self.assertEqual(read(prior/'receipt.json'),receipt)

    def test_incomplete_probe_blocks_collection_before_model_preparation(self):
        case=run_v2_dev.dev_tasks()[0];model='qwen3.5-2b'
        with tempfile.TemporaryDirectory() as temp,patch.object(run_v2_dev,'LOCAL',Path(temp)),patch.object(run_v2_dev,'prepare_model') as prepare,patch.object(run_v2_dev,'run_task') as run,redirect_stdout(StringIO()):
            root=Path(temp);save(root/'pending-context-amendment.json',{'study_id':study()['study_id'],'sources':source_fingerprint()})
            save(root/'runs/prior/receipt.json',{'study_id':study()['study_id'],'task':case['id'],'model':model,'status':'running'})
            with self.assertRaises(RuntimeError):run_v2_dev.main(['--full','--model',model])
        prepare.assert_not_called();run.assert_not_called()

    def test_explicit_interruption_retry_retains_old_evidence_and_records_recovery(self):
        case=run_v2_dev.dev_tasks()[0];model='qwen3.5-2b'
        with tempfile.TemporaryDirectory() as temp,patch.object(run_v2_dev,'LOCAL',Path(temp)),patch.object(run_v2_dev,'prepare_model'),patch.object(run_v2_dev,'run_task') as run,redirect_stdout(StringIO()):
            root=Path(temp);save(root/'pending-context-amendment.json',{'study_id':study()['study_id'],'sources':source_fingerprint()})
            prior=root/'runs/prior';receipt={'study_id':study()['study_id'],'task':case['id'],'model':model,'status':'interrupted'}
            save(prior/'receipt.json',receipt);save(prior/'task.json',case)
            def fake(task,selected_model):
                folder=root/'runs'/task['id'];folder.mkdir(parents=True,exist_ok=True);return folder
            run.side_effect=fake
            run_v2_dev.main(['--full','--model',model,'--retry-interrupted'])
            self.assertEqual(run.call_count,12)
            self.assertEqual(read(prior/'receipt.json'),receipt)
            batch=read(next((root/'v2-dev/batches').glob('*.json')))
            self.assertEqual(batch['explicit_interruption_recovery'][case['id']],[str(prior)])
            self.assertEqual(batch['status'],'collected')


if __name__=='__main__':unittest.main()
