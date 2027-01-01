"""Final tables must remain consistent without publishing reviewer records."""
import json
from pathlib import Path
import unittest

from tools.analyze_lora_h5 import validate_rows
from tools.recompute_comparison import baseline_repetition
from tools.render_graphs import input_hashes
from tools.check_public_release import scan_bytes

ROOT = Path(__file__).resolve().parents[1]


def read(name):
    return json.loads((ROOT/name).read_text(encoding='utf-8'))


class FinalResultTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.main = read('results/comparison-v1/attempts-final.json')['attempts']
        cls.h5 = read('results/lora-h5-v1/attempts-final.json')

    def test_final_task_totals_and_trial_identities(self):
        self.assertEqual(len(self.main), 720)
        self.assertEqual(len({(r['stage'], r['model'], r['condition'], r['task'], r['repeat']) for r in self.main}), 720)
        for stage, count in (('baseline', 143), ('confirmation', 316)):
            rows = [r for r in self.main if r['stage'] == stage]
            self.assertEqual(sum(r['strict_success'] is True for r in rows), count)
            self.assertFalse(any(r['strict_success'] is None for r in rows))
        validate_rows(self.h5)

    def test_individual_reviewer_fields_are_not_published(self):
        forbidden = {'reviewer_1_strict', 'reviewer_2_strict', 'reviewer_dispositions',
                     'original_primary_strict', 'semantic_review', 'author_resolution'}
        def check(value):
            if isinstance(value, dict):
                self.assertFalse(forbidden.intersection(value))
                for item in value.values():
                    check(item)
            elif isinstance(value, list):
                for item in value:
                    check(item)
        for filename in ('comparison-v1/attempts-final.json', 'comparison-v1/tables-final.json',
                         'lora-h5-v1/attempts-final.json', 'lora-h5-v1/tables-final.json'):
            check(read('results/'+filename))

    def test_successful_wording_cases_retain_their_limitations(self):
        lookup = {r.get('public_id', r.get('id')): r for r in self.main+self.h5}
        for key in ('E0033', 'E0195', 'E0677', 'H122'):
            self.assertTrue(lookup[key]['strict_success'])
            self.assertTrue(lookup[key]['nonblocking_reporting_imprecisions'])
        for key in ('E0033', 'E0195', 'E0677'):
            self.assertTrue(lookup[key]['error_presence'])
        self.assertFalse(lookup['H122']['successful_after_model_error'])

    def test_h5_paired_changes_and_saved_baseline_repeat_estimates(self):
        main = read('results/comparison-v1/tables-final.json')
        self.assertEqual(main['baseline_repetition'], baseline_repetition(self.main))
        h5 = read('results/lora-h5-v1/tables-final.json')
        for contrast in h5['contrasts']:
            if contrast['metric'] == 'strict_success':
                self.assertEqual(contrast['wins_bounds'], [3, 3])
                self.assertEqual(contrast['regressions_bounds'], [1, 1])
                self.assertEqual(contrast['ties_bounds'], [36, 36])

    def test_figures_use_final_inputs_without_rendering(self):
        paths = {Path(p).relative_to(ROOT).as_posix() for p in input_hashes('all')}
        self.assertEqual(paths, {'results/comparison-v1/tables-final.json',
                                'results/lora-h5-v1/tables-final.json',
                                'results/lora-h5-v1/attempts-final.json'})

    def test_release_scan_rejects_embedded_individual_ratings(self):
        findings = []
        scan_bytes('results/cases.json', b'{"cases": [{"reviewer_1_strict": true}]}', findings)
        self.assertEqual(findings, [{'file': 'results/cases.json', 'rule': 'individual-review-records'}])


if __name__ == '__main__':
    unittest.main()
