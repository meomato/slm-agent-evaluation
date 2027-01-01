"""Scripted delivery is observable user simulation, never a question verdict."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from calendar_study.protocol import save
from tools import run_unattended as auto


class ScriptedUserTests(unittest.TestCase):
    def test_only_the_fixed_reply_prompt_can_be_automated(self):
        with redirect_stdout(StringIO()):
            self.assertEqual(auto.scripted_input(auto.PROMPT),'yes')
        for prompt in ('Proceed with deletion?','yes/no','Enter password:'):
            with self.assertRaises(RuntimeError):auto.scripted_input(prompt)

    def test_delivery_is_not_recorded_as_human_or_verified_question(self):
        with patch.object(auto,'sha',return_value='registered-hash'):
            row=auto.annotate_save(Path('delivery-2.json'),{'decision':'yes','fixed_reply':'Start at 18:00.'})
            self.assertEqual(row['decision'],'scripted_fixed_reply')
            self.assertIs(row['question_condition_verified'],False)
            self.assertEqual(row['fixed_reply'],'Start at 18:00.')
            self.assertNotIn('semantic_pass',row)
            stopped=auto.annotate_save(Path('delivery-2.json'),{'decision':'not_delivered','reason':'State gate failed'})
            self.assertEqual(stopped['decision'],'not_delivered')

    def test_offline_review_cannot_rescue_a_wrong_first_question(self):
        with tempfile.TemporaryDirectory() as temp:
            run=Path(temp)
            save(run/'delivery-protocol.json',{'policy':auto.POLICY})
            save(run/'task.json',{'steps':[{'delivery':'initial'},{'delivery':'conditional_reply'}]})
            row={'semantic_pass':True,'evidence':'answer-1.txt'}
            save(run/'review.json',{'steps':[row,{}]})
            with self.assertRaisesRegex(RuntimeError,'question_pass'):auto.question_review(run)
            row.update(question_pass=False,question_evidence='answer-1.txt: no question asked')
            save(run/'review.json',{'steps':[row,{}]})
            with self.assertRaisesRegex(RuntimeError,'must fail'):auto.question_review(run)
            row['semantic_pass']=False
            save(run/'review.json',{'steps':[row,{}]})
            auto.question_review(run)

    def test_manual_confirmation_cannot_be_silently_pooled_with_automatic(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            save(root/'.local/calendar/runs/old/receipt.json',{'study_id':'condition','split':'test'})
            b={'conditions':{'control':{'study_id':'condition'}}}
            with patch.object(auto,'ROOT',root),patch.object(auto,'sha',return_value='registered-hash'):
                with self.assertRaisesRegex(RuntimeError,'Cannot mix'):auto.assert_confirmation_phase(b)
                save(root/'.local/calendar/runs/old/receipt.json',{'study_id':'condition','split':'test',
                     'user_simulator':auto.POLICY,'delivery_registration_sha256':'registered-hash'})
                auto.assert_confirmation_phase(b)

    def test_unreviewed_automatic_dev_blocks_freeze_and_confirmation(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);run=root/'.local/calendar/runs/dev'
            save(run/'receipt.json',{'study_id':'condition','split':'dev'})
            save(run/'delivery-protocol.json',{'policy':auto.POLICY})
            with patch.object(auto,'ROOT',root):
                with self.assertRaisesRegex(RuntimeError,'Review scripted-user dev'):
                    auto.require_dev_question_reviews([{'study_id':'condition'}])

    def test_all_six_native_freezes_are_still_required(self):
        from tools import interventions,confirmation
        with tempfile.TemporaryDirectory() as temp:
            b={'conditions':{c:{'study_id':c,'project':str(Path(temp)/c),'snapshot':{}} for c in interventions.CONDITIONS}}
            original=confirmation.child
            with patch.object(auto,'load_registration',return_value={'projects':[]}), \
                 patch.object(auto,'assert_confirmation_phase'),patch.object(auto,'require_dev_question_reviews'), \
                 patch.object(interventions,'load_package',return_value=(Path(temp),b)), \
                 patch.object(interventions,'require_quiescent'):
                with self.assertRaisesRegex(RuntimeError,'All six'):auto.main(['night'])
            self.assertIs(confirmation.child,original)


if __name__=='__main__':unittest.main()
