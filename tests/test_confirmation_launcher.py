"""The reserve must stay behind dev/freeze gates and failed attempts must be retained."""
from collections import Counter
import unittest
from pathlib import Path
import tempfile
from unittest.mock import patch
from tools import confirmation
from tools.confirmation import balanced_schedule, attempt_action, package_dir


class ConfirmationLauncherTests(unittest.TestCase):
    def test_schedule_has_matched_pairs_and_balanced_order(self):
        tasks=[f'case-{i}' for i in range(40)]
        rows=balanced_schedule(tasks,['2b','4b'])
        self.assertEqual(len(rows),160)
        self.assertEqual(len({(r['model'],r['task'],r['condition'],r['repeat']) for r in rows}),160)
        for model in ['2b','4b']:
            rr=[r for r in rows if r['model']==model]
            self.assertEqual(Counter(rr[i]['condition'] for i in range(0,80,2)),{'control':20,'direct':20})
            for i in range(0,80,2):
                self.assertEqual(rr[i]['task'],rr[i+1]['task'])
                self.assertNotEqual(rr[i]['condition'],rr[i+1]['condition'])
        self.assertNotEqual(rows[0]['condition'],rows[80]['condition'])

    def test_finished_model_failures_are_skipped_not_replaced(self):
        for outcome in ['completed','budget_exhausted','context_exhausted']:
            self.assertEqual(attempt_action([{'status':'finished','outcome':outcome}]),'skip')
        self.assertEqual(attempt_action([]),'run')

    def test_unfinished_and_duplicate_attempts_fail_closed(self):
        for rows in [[{'status':'running'}],[{'status':'technical_failure'}],[{'status':'interrupted'}],
                     [{'status':'finished'},{'status':'finished'}]]:
            with self.assertRaises(RuntimeError):attempt_action(rows)

    def test_package_identifier_cannot_escape_private_workspace(self):
        for identifier in ['../other','A','a/b','a\\b','', 'a'*49]:
            with self.assertRaises(ValueError):package_dir(identifier)

    def test_run_refuses_unfrozen_conditions_before_any_model_child(self):
        with tempfile.TemporaryDirectory() as temp:
            base=Path(temp)
            blueprint={'conditions':{c:{'project':str(base/c)} for c in confirmation.CONDITIONS},'schedule':[]}
            with patch.object(confirmation,'load_package',return_value=(base,blueprint)), \
                 patch.object(confirmation,'require_quiescent'),patch.object(confirmation,'child') as child:
                with self.assertRaisesRegex(RuntimeError,'Both conditions need reviewed native dev'):
                    confirmation.main(['run','--id','example','--model','qwen3.5-2b'])
                child.assert_not_called()


if __name__=='__main__':unittest.main()
