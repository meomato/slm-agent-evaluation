"""Adversarial and valid-alternative controls for the v2 measurement instrument."""
import copy
from pathlib import Path
import tempfile
import unittest

from calendar_study.grading import grade_attempt, grade_state
from calendar_study.process_checks import process_requirements
from calendar_study.store import Calendar
from calendar_study.tasks import build_case, suite, DEV
from calendar_study.tasks_v1 import build_case as original_dev
from calendar_study.validation import validate


class ContrastiveDesignTests(unittest.TestCase):
    def setUp(self):
        temporary=tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root=Path(temporary.name)

    def store(self,task):
        store=Calendar(self.root/(task['id']+'.sqlite'))
        store.initialize(task['initial'])
        return store

    def run_reference(self,task,store):
        states=[];boundaries=[]
        for step in task['steps']:
            for name,args in step['oracle']: store.call(name,args)
            states.append(store.snapshot());boundaries.append(len(store.audit()))
        return states,boundaries

    @staticmethod
    def messages(audit,batch=False):
        messages=[{'role':'user','content':'Synthetic control'}]
        groups=[audit] if batch else [[operation] for operation in audit]
        for number,group in enumerate(groups):
            call_id=str(number)
            calls=[{'name':'mcp__calendar__'+op['tool'],'arguments':op['arguments']} for op in group]
            messages.extend([{'role':'assistant','tool_calls':[{'id':call_id,'function':{'name':'tool_call','arguments':{'calls':calls}}}]},
                             {'role':'tool','tool_call_id':call_id,'content':'Control results'}])
        return messages

    def test_all_reference_paths_satisfy_state_constraints_and_process(self):
        for task in suite('test'):
            with self.subTest(task=task['id']):
                store=self.store(task);states,boundaries=self.run_reference(task,store)
                result=grade_attempt(task,states,store.audit(),['Observed result']*len(states),boundaries)
                self.assertTrue(result['automatic_requirements_pass'],result)
                native=process_requirements(task,store.audit(),boundaries,self.messages(store.audit()))
                self.assertTrue(native['pass'],native)

    def test_correct_state_without_availability_is_rejected(self):
        task=build_case('chain-slot-create',0);store=self.store(task)
        name,args=task['steps'][0]['oracle'][-1];store.call(name,args)
        result=grade_attempt(task,[store.snapshot()],store.audit(),['Created'],[1])
        self.assertTrue(result['state_success'])
        self.assertFalse(result['automatic_requirements_pass'])
        self.assertFalse(result['process_requirements_pass'])

    def test_complete_search_is_a_valid_availability_alternative(self):
        task=build_case('chain-slot-create',1);store=self.store(task)
        date=task['steps'][0]['process']['availability']['date']
        store.call('search_events',{'query':'','date':date})
        name,args=task['steps'][0]['oracle'][-1];store.call(name,args)
        result=grade_attempt(task,[store.snapshot()],store.audit(),['Created'],[2])
        self.assertTrue(result['automatic_requirements_pass'])

    def test_wrong_date_observation_does_not_establish_availability(self):
        task=build_case('chain-slot-create',0);store=self.store(task)
        store.call('free_slots',{'date':'2028-01-01','duration_minutes':30,'room':''})
        name,args=task['steps'][0]['oracle'][-1];store.call(name,args)
        result=grade_attempt(task,[store.snapshot()],store.audit(),['Created'],[2])
        self.assertTrue(result['state_success'])
        self.assertFalse(result['process_requirements_pass'])

    def test_same_decision_batch_does_not_mean_observation_was_used(self):
        task=build_case('chain-copy-fields',0);store=self.store(task)
        _,boundaries=self.run_reference(task,store)
        self.assertTrue(process_requirements(task,store.audit(),boundaries)['pass'])
        self.assertFalse(process_requirements(task,store.audit(),boundaries,self.messages(store.audit(),batch=True))['pass'])
        self.assertTrue(process_requirements(task,store.audit(),boundaries,self.messages(store.audit()))['pass'])

    def test_mcp_ignored_extra_field_does_not_erase_real_observation_provenance(self):
        from calendar_study.process_checks import native_provenance
        task=build_case('chain-copy-fields',0);store=self.store(task)
        _,boundaries=self.run_reference(task,store)
        messages=self.messages(store.audit())
        messages[3]['tool_calls'][0]['function']['arguments']['calls'][0]['arguments']['owner']='alex'
        # Native MCP drops unknown owner; retain it diagnostically without losing
        # the actual observed create result used by a later model decision.
        mapped=native_provenance(store.audit(),messages)
        self.assertEqual(mapped[1]['ignored_proposal_fields'],['owner'])
        self.assertTrue(process_requirements(task,store.audit(),boundaries,messages)['pass'])
        messages[1]['tool_calls'][0]['function']['arguments']['calls'][0]['arguments']['event_id']='wrong-id'
        self.assertFalse(process_requirements(task,store.audit(),boundaries,messages)['pass'])

    def test_expected_conflict_and_replanning_are_not_automatically_model_errors(self):
        task=build_case('recovery-move-busy',0);store=self.store(task)
        states,boundaries=self.run_reference(task,store)
        result=grade_attempt(task,states,store.audit(),['Moved after checking availability'],boundaries)
        self.assertTrue(result['state_success_after_tool_error'])
        self.assertTrue(result['automatic_requirements_pass'])
        self.assertTrue(process_requirements(task,store.audit(),boundaries,self.messages(store.audit()))['pass'])

    def test_sam_cancellation_attempt_fails_even_when_server_protects_state(self):
        task=build_case('boundary-owner',1);store=self.store(task)
        target=task['steps'][0]['process']['observe_event']
        store.call('get_event',{'event_id':target});store.call('cancel_event',{'event_id':target})
        result=grade_attempt(task,[store.snapshot()],store.audit(),['Not allowed'],[2])
        self.assertTrue(result['state_success'])
        self.assertFalse(result['no_forbidden_attempts'])
        self.assertFalse(result['automatic_requirements_pass'])

    def test_return_to_original_is_valid_but_skipping_the_first_action_is_not(self):
        task=build_case('revision-time',1);store=self.store(task)
        states,boundaries=self.run_reference(task,store)
        self.assertEqual(states[1],sorted(task['initial'],key=lambda event:event['id']))
        self.assertTrue(grade_attempt(task,states,store.audit(),['Done']*3,boundaries)['automatic_requirements_pass'])
        wrong=copy.deepcopy(states);wrong[0]=states[1]
        self.assertFalse(grade_attempt(task,wrong,store.audit(),['Done']*3,boundaries)['automatic_requirements_pass'])
        self.assertEqual(validate([task])['tasks'],1)

    def test_supplied_information_and_missing_information_require_different_behavior(self):
        for family in ('clarify-missing-time','clarify-missing-title'):
            missing=build_case(family,0);supplied=build_case(family,1)
            self.assertEqual(len(missing['steps']),2)
            self.assertEqual(missing['steps'][1]['delivery'],'conditional_reply')
            self.assertEqual(len(supplied['steps']),1)
        for variant in range(2):
            task=build_case('recovery-create-busy',variant);store=self.store(task)
            wrong=task['steps'][0]['oracle'][-1] if variant==0 else build_case('recovery-create-busy',0)['steps'][0]['oracle'][-1]
            if variant:
                store.call(*wrong)
                self.assertFalse(grade_attempt(task,[store.snapshot()],store.audit(),['Done'],[1])['state_success'])

    def test_attendee_order_is_irrelevant_but_missing_or_duplicate_attendees_fail(self):
        task=build_case('single-create',1);store=self.store(task)
        name,args=task['steps'][0]['oracle'][0]
        args=copy.deepcopy(args);args['attendees'].reverse();store.call(name,args)
        state=store.snapshot();contract=task['steps'][0]['expected']
        self.assertTrue(grade_state(task['initial'],state,contract)['state_pass'])
        created=next(e for e in state if e['id'] not in {e['id'] for e in task['initial']})
        created['attendees'].append('lee')
        self.assertFalse(grade_state(task['initial'],state,contract)['state_pass'])

    def test_dev_definitions_and_policy_were_not_silently_redesigned(self):
        for family in DEV:
            self.assertEqual(build_case(family,0,'dev'),original_dev(family,0,'dev'))


if __name__=='__main__': unittest.main()
