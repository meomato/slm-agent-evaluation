"""Carry operational dev only when the agent execution contract is unchanged."""
import copy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from calendar_study.protocol import freeze, save, snapshot_protocol


class ProtocolMigrationTests(unittest.TestCase):
    def setUp(self):
        temporary=tempfile.TemporaryDirectory();self.addCleanup(temporary.cleanup)
        self.root=Path(temporary.name)
        self.current=snapshot_protocol()
        self.old=copy.deepcopy(self.current);self.old['study']['study_id']='calendar-v1'
        self.old['sources']['calendar_study/tasks.py']='old task source'
        self.old['sources']['calendar_study/grading.py']='old grading source'
        evidence={}
        for model in self.current['study']['models']:
            folder=self.root/model;folder.mkdir()
            save(folder/'receipt.json',{'status':'finished','sources':self.old['sources']})
            save(folder/'grade.json',{'semantic_review':'complete'})
            evidence[model]=[str(folder)]
        self.previous={'protocol':self.old,'dev_evidence':evidence}
        self.review=self.root/'review.json';self.prior=self.root/'prior.json'
        save(self.review,{'reviewer':'Automated fixture','task_cards_reviewed':True,'grader_controls_reviewed':True,
                          'sampling_settings_verified':True,'runtime_estimate_reviewed':True})

    def freeze_fixture(self):
        save(self.prior,self.previous)
        with patch('calendar_study.protocol.LOCK',self.root/'lock.json'),patch('calendar_study.protocol.snapshot_protocol',return_value=self.current),patch('calendar_study.validation.validate',return_value={'offline':True}):
            return freeze(self.review,self.prior)

    def test_task_and_grader_redesign_can_inherit_operational_dev(self):
        self.assertTrue(self.freeze_fixture()['frozen'])
        from calendar_study.protocol import read
        lock=read(self.root/'lock.json')
        self.assertFalse(lock['inherited_dev_validation']['new_model_dev_performed'])
        self.assertEqual(lock['dev_evidence'],self.previous['dev_evidence'])

    def test_changed_agent_policy_runtime_code_or_dev_prevents_carryover(self):
        for change in ('policy','budget','runner','dev'):
            with self.subTest(change=change):
                old=copy.deepcopy(self.old)
                if change=='policy':old['policy']+='changed'
                elif change=='budget':old['study']['max_turns']+=1
                elif change=='runner':old['sources']['calendar_study/runner.py']='changed'
                else:
                    next(t for t in old['tasks'] if t['split']=='dev')['steps'][0]['prompt']+='changed'
                self.previous['protocol']=old
                with self.assertRaises(ValueError):self.freeze_fixture()
                self.assertFalse((self.root/'lock.json').exists())

    def test_context_amendment_cannot_freeze_without_new_reviewed_native_dev(self):
        from calendar_study.protocol import read
        from tools.run_v2_dev import dev_tasks
        review=read(self.review)
        definition=self.root/'definition.json';save(definition,{'tasks':dev_tasks()})
        review.update(context_amendment=True,native_amendment_dev_definition=str(definition))
        save(self.review,review)
        self.current['study']['study_id']='calendar-v2.1'
        self.current['study']['compression_enabled']=False
        self.old['study']['compression_enabled']=False
        save(self.prior,self.previous)
        with patch('calendar_study.protocol.LOCK',self.root/'lock.json'),patch('calendar_study.protocol.LOCAL',self.root),patch('calendar_study.protocol.snapshot_protocol',return_value=self.current),patch('calendar_study.validation.validate',return_value={'offline':True}):
            with self.assertRaisesRegex(RuntimeError,'Missing current-source reviewed native amendment dev'):
                freeze(self.review,self.prior)
        self.assertFalse((self.root/'lock.json').exists())


if __name__=='__main__':unittest.main()
