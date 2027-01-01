"""Resource accounting checks; no runtime or model calls."""
import json
from pathlib import Path
import unittest

from tools.summarize_runtime import summarize


class RuntimeSummaryTests(unittest.TestCase):
    def test_missing_times_keep_explicit_coverage(self):
        rows = [{'resources': {'total_tokens': 100, 'usage_has_no_detected_gap': True,
                               'receipt_span_seconds': value}}
                for value in (10, None)]
        result = summarize(rows)
        self.assertEqual(result['attempts'], 2)
        self.assertEqual(result['timing']['receipt_span_seconds']['covered'], 1)
        self.assertEqual(result['timing']['receipt_span_seconds']['seconds'], 10)
        self.assertEqual(result['timing']['cli_turn_wall_seconds']['covered'], 0)

    def test_published_time_phases_reconcile_without_double_counting(self):
        root = Path(__file__).resolve().parents[1]
        ledger = json.loads((root/'results/runtime-summary-final.json').read_text())
        self.assertEqual(sum(r['attempts'] for r in ledger['phases'].values()), 880)
        for row in ledger['phases'].values():
            timing = row['timing']
            components = sum(timing[key]['seconds'] for key in
                             ('cli_turn_wall_seconds', 'operator_wait_seconds', 'non_turn_non_wait_overhead_seconds'))
            self.assertAlmostEqual(components, timing['receipt_span_seconds']['seconds'], places=5)
            self.assertTrue(all(value['covered'] == row['attempts'] for value in timing.values()))


if __name__ == '__main__':
    unittest.main()
