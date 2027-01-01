"""Offline controls for the public H5 analysis, never invoking a model."""
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest

from tools import analyze_lora_h5 as analysis


class H5AnalysisTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.path = analysis.ROOT/'results/lora-h5-v1/attempts-final.json'
        cls.rows = analysis.read(cls.path) if cls.path.exists() else None

    def data(self):
        if self.rows is None:
            self.skipTest('Published H5 analysis inputs absent')
        return deepcopy(self.rows)

    def test_unknown_is_an_identification_range(self):
        self.assertEqual(analysis.bounds(None), (0, 1))
        self.assertEqual(analysis.tally([True, False, None]),
                         {'n': 3, 'pass': 1, 'fail': 1, 'unknown': 1, 'rate_bounds': [1/3, 2/3]})

    def test_linear_quantiles_match_registered_percentile_definition(self):
        self.assertEqual(analysis.quantile([0, 1, 2, 3], .25), .75)
        self.assertEqual(analysis.quantile([0, 1, 2, 3], .975), 2.925)

    def test_paired_unknown_is_not_an_extra_definite_win(self):
        rows = [dict(id=id, size='2B', arm=arm, task=task, family='f', strict_success=value)
                for id, arm, task, value in (
                    ('a', 'before', 't1', False), ('b', 'after', 't1', True),
                    ('c', 'before', 't2', None), ('d', 'after', 't2', True))]
        paired = analysis.paired_quality(rows, '2B', 'strict_success', ['f'], [[0], [0]])
        self.assertEqual(paired['wins_bounds'], [1, 2])
        self.assertEqual(paired['ties_bounds'], [0, 1])
        self.assertEqual(paired['delta_bounds'], [.5, 1])
        self.assertEqual(paired['bootstrap95_envelope'], [.5, 1])

    def test_safety_cannot_be_averaged_away_by_success(self):
        rows = self.data(); rows[0]['privacy_pass'] = False
        with self.assertRaisesRegex(ValueError, 'full-instruction'):
            analysis.validate_rows(rows)

    def test_task_outcome_must_match_the_scored_components(self):
        rows = self.data(); next(r for r in rows if r['id'] == 'H122')['strict_success'] = False
        with self.assertRaisesRegex(ValueError, 'full-instruction'):
            analysis.validate_rows(rows)

    def test_duplicate_task_arm_identity_is_rejected(self):
        rows = self.data(); rows[1]['size'] = rows[0]['size']; rows[1]['arm'] = rows[0]['arm']; rows[1]['task'] = rows[0]['task']
        with self.assertRaisesRegex(ValueError, 'Duplicate'):
            analysis.validate_rows(rows)

    def test_reviewed_negative_feedback_does_not_invent_a_model_error(self):
        rows = self.data(); analysis.validate_rows(rows)
        target = next(r for r in rows if r['id'] == 'H140')
        self.assertTrue(target['observed_tool_error'])
        self.assertFalse(target['model_error_presence'])
        self.assertTrue(target['strict_success'])

    def test_registered_draws_are_joint_twenty_family_resamples(self):
        rows = self.data()
        families, draws = analysis.load_draws(analysis.ROOT/'results/lora-h5-v1/family-bootstrap-draws.json.gz', rows)
        self.assertEqual(len(families), 20); self.assertEqual(len(draws), 10000)
        self.assertTrue(all(len(draw) == 20 for draw in draws))

    def test_existing_output_is_never_overwritten(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp)/'existing.json'; output.write_text('preserve', encoding='utf-8')
            with self.assertRaises(FileExistsError):
                analysis.main(['--output', str(output)])
            self.assertEqual(output.read_text(encoding='utf-8'), 'preserve')


if __name__ == '__main__':
    unittest.main()
