"""Navigation must not recommend confirmation before collection and freeze gates."""
import unittest
from tools.project_status import collection_state, MODELS, CONDITIONS


class ProjectStatusTests(unittest.TestCase):
    def setUp(self):
        self.blueprint = {"registration": {"id": "example"}, "conditions": {
            c: {"study_id": c, "snapshot": {"tasks": [{"id": "dev-probe", "split": "dev"}]}}
            for c in CONDITIONS}, "schedule": [
                {"condition": c, "model": m, "task": f"test-{i}"}
                for m in MODELS for c in CONDITIONS for i in range(40)]}
        self.receipts = [{"study_id": c, "model": m, "task": "dev-probe", "repeat": 1,
                          "status": "finished", "outcome": "budget_exhausted", "_run": c + m}
                         for c in CONDITIONS for m in MODELS]

    def test_recorded_model_failure_counts_as_collected_but_does_not_bypass_freeze(self):
        result = collection_state(self.blueprint, self.receipts, dict.fromkeys(CONDITIONS, False))
        self.assertTrue(all(b["finished"] == 1 for b in result["dev"]))
        self.assertEqual(result["stage"], "review_dev_and_freeze")
        self.assertIsNone(result["next_command"])

    def test_partial_block_recommends_only_the_missing_dev_condition(self):
        result = collection_state(self.blueprint, self.receipts[:2], dict.fromkeys(CONDITIONS, False))
        self.assertIn("--condition control --model qwen3.5-2b", result["next_command"])
        self.assertNotIn("confirmation.py run", result["next_command"])

    def test_unsettled_or_duplicate_attempt_blocks_further_launches(self):
        for bad in [{**self.receipts[0], "status": "running"}, self.receipts[0]]:
            result = collection_state(self.blueprint, self.receipts + [bad], dict.fromkeys(CONDITIONS, True))
            self.assertEqual(result["stage"], "inspect_recorded_work")
            self.assertIsNone(result["next_command"])

    def test_both_matching_locks_and_complete_dev_allow_the_registered_confirmation(self):
        result = collection_state(self.blueprint, self.receipts, dict.fromkeys(CONDITIONS, True))
        self.assertEqual(result["stage"], "collect_confirmation")
        self.assertIn("confirmation.py run --id example --model qwen3.5-2b", result["next_command"])

    def test_expanded_plan_requires_closed_dev_and_reports_total_without_double_counting(self):
        from tools.factorial import CONDITIONS as four
        from copy import deepcopy
        b = deepcopy(self.blueprint)
        b['launcher'] = 'tools\\factorial.py'
        b['display_conditions'] = list(four)
        for c in four[2:]:
            b['conditions'][c] = {'study_id': c, 'snapshot': {'tasks': [{'id': 'dev-probe', 'split': 'dev'}]}}
            b['schedule'].extend({'condition': c, 'model': m, 'task': f'test-{i}'} for m in MODELS for i in range(40))
        result = collection_state(b, self.receipts, dict.fromkeys(four, False))
        self.assertIn('factorial.py dev', result['next_command'])
        self.assertIn('--condition closed-control', result['next_command'])
        self.assertEqual(result['confirmation']['qwen3.5-2b']['planned'], 160)

    def test_six_condition_status_keeps_context_dev_gated_and_counts_480(self):
        from tools.interventions import CONDITIONS as six
        from copy import deepcopy
        b = deepcopy(self.blueprint)
        b['launcher'] = 'tools\\interventions.py'
        b['display_conditions'] = list(six)
        receipts = list(self.receipts)
        for c in six[2:]:
            b['conditions'][c] = {'study_id': c, 'snapshot': {'tasks': [{'id': 'dev-probe', 'split': 'dev'}]}}
            b['schedule'].extend({'condition': c, 'model': m, 'task': f'test-{i}'} for m in MODELS for i in range(40))
            if c != 'report':
                receipts.extend({'study_id': c, 'model': m, 'task': 'dev-probe', 'repeat': 1,
                                 'status': 'finished', '_run': c+m} for m in MODELS)
        result = collection_state(b, receipts, dict.fromkeys(six, False))
        self.assertIn('--condition report', result['next_command'])
        self.assertNotIn(' night', result['next_command'])
        self.assertEqual(sum(r['planned'] for r in result['confirmation'].values()), 480)

    def test_next_dev_finishes_2b_before_switching_to_remaining_4b(self):
        from tools.interventions import CONDITIONS as six
        from copy import deepcopy
        b = deepcopy(self.blueprint)
        b['display_conditions'] = list(six)
        receipts = list(self.receipts)
        for c in six[2:]:
            b['conditions'][c] = {'study_id': c, 'snapshot': {'tasks': [{'id': 'dev-probe', 'split': 'dev'}]}}
            if c in ('closed-control','closed-direct'):
                receipts.append({'study_id':c,'model':'qwen3.5-2b','task':'dev-probe','repeat':1,'status':'finished','_run':c})
        result = collection_state(b, receipts, dict.fromkeys(six, False))
        self.assertIn('--condition state --model qwen3.5-2b', result['next_command'])


if __name__ == "__main__":
    unittest.main()
