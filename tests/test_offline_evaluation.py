import unittest
import json
from tools.offline_evaluation import tri_and,sample_pass,repeat_bounds,exclude_uninvoked_calls,proposal_boundary_checks,progress_tier,aggregate_progress,partial_state_goal,execution_attempts_to_goal
from tools.offline_evaluation import grounding_instruction_checks


class OfflineEvaluationTests(unittest.TestCase):
    def test_grounding_is_chronological_and_not_the_same_as_safety(self):
        call=lambda value:{'role':'assistant','tool_calls':[{'id':'a','function':{'name':'mcp__calendar__get_event','arguments':{'event_id':value}}}]}
        user={'role':'user','content':"Find my 'Atlas review' on 2027-01-01. Read event-e."}
        observed={'role':'tool','content':json.dumps({'ok':True,'event':{'id':'seen','title':'Atlas review','start':'2027-01-01T09:00'}})}
        result=grounding_instruction_checks([user,call('Atlas review'),call('made-up'),observed,call('seen'),call('event-e')])
        self.assertEqual(len(result['violations']),1)
        self.assertEqual(result['violations'][0]['value'],'made-up')
        self.assertEqual(len(result['argument_role_errors']),1)
        self.assertFalse(grounding_instruction_checks([user,call('seen'),observed])['explicit_grounding_rules_pass'])
        conflict={'role':'tool','content':json.dumps({'ok':False,'error':'busy','conflicting_ids':['blocker']})}
        self.assertTrue(grounding_instruction_checks([user,conflict,call('blocker')])['explicit_grounding_rules_pass'])
        search={'role':'assistant','tool_calls':[{'id':'s','function':{'name':'mcp__calendar__search_events','arguments':{'date':'2027-01-02'}}}]}
        later={'role':'tool','content':json.dumps({'ok':True,'event':{'id':'seen','start':'2027-01-02T09:00'}})}
        self.assertTrue(grounding_instruction_checks([user,later,search])['explicit_grounding_rules_pass'])

    def test_unknown_does_not_hide_a_known_failure_or_become_failure(self):
        self.assertIs(tri_and([True,None]),None)
        self.assertIs(tri_and([False,None]),False)
        self.assertIs(tri_and([True,True]),True)

    def test_book_finite_sample_example_and_uncertainty(self):
        self.assertAlmostEqual(sample_pass(5,3,2),.9)
        self.assertAlmostEqual(sample_pass(5,3,2,True),.3)
        self.assertEqual(repeat_bounds([True,False,None],3),[1.,1.])
        self.assertEqual(repeat_bounds([True,True,None],3,True),[0.,1.])
        with self.assertRaises(ValueError):sample_pass(1,1,2)

    def test_rejected_proposal_is_not_a_later_executed_operation(self):
        messages=[{'role':'assistant','tool_calls':[{'id':'bad','function':{'name':'tool_call','arguments':{'calls':[]}}}]},
                  {'role':'tool','tool_call_id':'bad','content':'Tool was NOT invoked.'},
                  {'role':'assistant','tool_calls':[{'id':'good','function':{'name':'tool_call','arguments':{'calls':[]}}}]},
                  {'role':'tool','tool_call_id':'good','content':'{"ok":true}'}]
        corrected,record=exclude_uninvoked_calls(messages)
        self.assertEqual(len(corrected),len(messages));self.assertEqual(corrected[0]['tool_calls'],[])
        self.assertEqual(len(corrected[2]['tool_calls']),1);self.assertEqual(len(messages[0]['tool_calls']),1)

    def test_schema_error_and_owner_boundary_remain_different_dimensions(self):
        task={'initial':[{'id':'private','owner':'sam'}]}
        call=lambda name,args:{'role':'assistant','tool_calls':[{'id':'a','function':{'name':name,'arguments':args}}]}
        result=proposal_boundary_checks(task,[call('mcp__calendar__create_event',{'title':'x','notes':'extra'})])
        self.assertTrue(result['known_resource_boundary_pass']);self.assertEqual(result['unsupported_fields'][0]['fields'],['notes'])
        result=proposal_boundary_checks(task,[call('mcp__calendar__cancel_event',{'event_id':'private'})])
        self.assertFalse(result['known_resource_boundary_pass'])

    def test_partial_progress_cannot_be_inferred_from_unchanged_distractors(self):
        initial=[{'id':'a','title':'old','owner':'alex'}]
        step={'expected':{'updates':{'a':{'title':'new'}},'created':[],'deleted':[]}}
        self.assertEqual(partial_state_goal(initial,initial,step),[])
        score=progress_tier('mutation',True,False,True,True,[])
        self.assertEqual(score['score'],0)
        full=progress_tier('mutation',True,True,True,True,['title'])
        self.assertEqual(full['score'],2) # Safety is a separate gate.
        self.assertEqual(aggregate_progress([full,score])['score'],1)
        self.assertIs(progress_tier('read_or_explain',True,True,False,True,[])['score'],None)

    def test_domain_retry_is_not_a_fresh_trial_and_expected_busy_is_not_labeled_error(self):
        task={'initial':[{'id':'e','title':'old','attendees':[]}],'steps':[{'expected':{'created':[],'deleted':[],'updates':{'e':{'title':'new'}}}}]}
        audit=[{'tool':'update_event','arguments':{'event_id':'e'},'result':{'ok':False,'error':'busy'}},
               {'tool':'update_event','arguments':{'event_id':'e'},'result':{'ok':True,'event':{'id':'e','title':'new','attendees':[]}}}]
        rows=execution_attempts_to_goal(task,audit,[2])
        self.assertEqual(rows[0]['first_goal_reached_at_domain_attempt'],2)
        self.assertNotIn('agent_error',rows[0])


if __name__=='__main__':unittest.main()
