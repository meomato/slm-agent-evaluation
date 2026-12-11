"""Offline analysis checks; never execute a model or change scored evidence."""
import json
from pathlib import Path
import tempfile
import unittest

from tools.analyze_results import bounds, tally, paired, bootstrap, resources


class ResultAnalysisTests(unittest.TestCase):
    def test_unknown_is_an_identification_range(self):
        self.assertEqual(tally([True, False, None]), {
            'n': 3, 'pass': 1, 'fail': 1, 'unknown': 1, 'rate_bounds': [1/3, 2/3]})
        self.assertEqual(bounds(None), (0, 1))

    def test_cluster_bootstrap_keeps_both_variants(self):
        values = {f'{i:02}': [(0, 0), (1, 1)] for i in range(20)}
        result = bootstrap(values, [[i]*20 for i in range(20)])
        self.assertEqual(result['null_envelope'], [.5, .5])

    def test_null_bootstrap_endpoints_are_separate(self):
        values = {f'{i:02}': [(0, 1), (0, 1)] for i in range(20)}
        result = bootstrap(values, [list(range(20))])
        self.assertEqual(result['lower_assignment_interval'], [0, 0])
        self.assertEqual(result['upper_assignment_interval'], [1, 1])

    def make_rows(self):
        return [{'task': f't{i}-{v}', 'family': f'f{i:02}', 'category': 'a' if i < 10 else 'b',
                 'condition': c, 'public_id': f'{i}-{v}-{c}', 'strict_success': c == 'direct'}
                for i in range(20) for v in range(2) for c in ('direct', 'control')]

    def test_pairing_is_by_task_not_file_order(self):
        rows = list(reversed(self.make_rows()))
        result = paired(rows, 'direct', 'control', 'strict_success', [list(range(20))])
        self.assertEqual(result['wins'], [40, 40])
        self.assertEqual(result['micro_delta_bounds'], [1, 1])
        self.assertEqual(result['family_bootstrap']['null_envelope'], [1, 1])

    def test_unknown_pair_retains_possible_tie(self):
        rows = self.make_rows()
        rows[0]['strict_success'] = None
        result = paired(rows, 'direct', 'control', 'strict_success', [list(range(20))])
        self.assertEqual(result['wins'], [39, 40])
        self.assertEqual(result['ties'], [0, 1])
        self.assertEqual(result['unresolved_pairs'], 1)

    def test_native_deltas_are_used_instead_of_cumulative_cli(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td)
            for i in (1, 2):
                (p/f'native-result-{i}.json').write_text(json.dumps({
                    'available': True, 'admission_id': str(i), 'native_usage': {
                        'input_tokens': 90, 'output_tokens': 10, 'total_tokens': 100}, 'result': {'api_calls': 1}}))
                (p/f'timing-{i}.json').write_text('{"wall_seconds": 1}')
                (p/f'usage-{i}.json').write_text('{"total_tokens": 9999}')
            (p/'request-capture.json').write_text('{"request_count": 2, "requests": []}')
            receipt = {'created_at': '2026-12-10T00:00:00+03:00', 'finished_at': '2026-12-10T00:00:05+03:00'}
            result = resources(p, receipt, 2)
            self.assertEqual(result['total_tokens'], 200)
            self.assertEqual(result['native_coverage_delivered_turns'], 1)

    def test_expanded_cap_marks_cost_incomplete_even_with_matching_counts(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td)
            (p/'native-result-1.json').write_text(json.dumps({'available': True, 'admission_id': 'a',
                'native_usage': {'input_tokens': 90, 'output_tokens': 10, 'total_tokens': 100}, 'result': {'api_calls': 1}}))
            (p/'timing-1.json').write_text('{"wall_seconds": 1}')
            (p/'request-capture.json').write_text(json.dumps({'request_count': 1, 'requests': [
                {'explicit_generation_settings': {'max_tokens': 8192}}]}))
            r = resources(p, {'created_at': '2026-12-10T00:00:00+03:00', 'finished_at': '2026-12-10T00:00:05+03:00'}, 1)
            self.assertFalse(r['usage_has_no_detected_gap'])
            self.assertEqual(r['output_tokens'], 10)


if __name__ == '__main__':
    unittest.main()
