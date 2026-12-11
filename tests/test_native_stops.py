"""Only a typed, matched native truncation can settle an executed failure."""
import unittest
from calendar_study.outcomes import classify_terminal
from tools.native_stops import classify_native_stop


class NativeStopTests(unittest.TestCase):
    def fixture(self):
        event={'session_id':'s','exit_code':1,'error':'native truncation','text':'native truncation'}
        usage={'session_id':'s','failed':True,'completed':False}
        native={'available':True,'session_id':'s','admission_id':'a','source_sha256':'a'*64,
                'status':'terminal','outcome':'failed','result':{'failed':True,'completed':False,
                'partial':True,'interrupted':False,'failure_reason':'truncated','error':'native truncation'}}
        return [1,event,usage,8,native]

    def classify(self, args):return classify_native_stop(classify_terminal,*args)

    def test_typed_truncation_is_unsuccessful_with_incomplete_cost_warning(self):
        result=self.classify(self.fixture())
        self.assertEqual(result['kind'],'output_truncated')
        self.assertIs(result['completed'],False)
        self.assertIn('omit',result['cost_warning'])

    def test_missing_or_mismatched_evidence_stays_technical(self):
        changes=[(1,'session_id','other'),(1,'exit_code',2),(1,'error','other'),
                 (2,'session_id','other'),(2,'failed',False),(2,'completed',True),
                 (4,'available',False),(4,'session_id','other'),(4,'status','running'),
                 (4,'outcome','completed'),(4,'admission_id',None),(4,'source_sha256','bad')]
        for index,key,value in changes:
            with self.subTest(index=index,key=key):
                args=self.fixture();args[index][key]=value
                self.assertEqual(self.classify(args)['kind'],'technical_failure')
        args=self.fixture();args[4]=None
        self.assertEqual(self.classify(args)['kind'],'technical_failure')

    def test_other_native_failures_and_untyped_text_are_not_reclassified(self):
        for key,value in [('failure_reason','timeout'),('failure_reason','invalid_response'),
                          ('failed',False),('completed',True),('partial',False),('interrupted',True)]:
            args=self.fixture();args[4]['result'][key]=value
            self.assertEqual(self.classify(args)['kind'],'technical_failure')
        args=self.fixture();args[4]['result']={}
        self.assertEqual(self.classify(args)['kind'],'technical_failure')

    def test_existing_typed_outcomes_are_unchanged(self):
        sentinel={'kind':'budget_exhausted','completed':False}
        self.assertIs(classify_native_stop(lambda *a:sentinel,*self.fixture()),sentinel)
        args=self.fixture();args[4]['result'].update(failure_reason='context_overflow',compaction_disabled=True)
        expected=classify_terminal(*args)
        self.assertEqual(expected['kind'],'context_exhausted')
        self.assertEqual(self.classify(args),expected)
        args=self.fixture();args[2]['interrupted']=True
        self.assertEqual(self.classify(args),classify_terminal(*args))


if __name__=='__main__':unittest.main()
