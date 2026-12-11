"""Public reproduction checks: no inference, installs or private inputs."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from tools.recompute_comparison import baseline_repetition
from tools.reproduce_study import question_review

ROOT = Path(__file__).resolve().parents[1]


class PublicReproductionTests(unittest.TestCase):
    def test_training_kit_stages_without_weights_or_private_files(self):
        with tempfile.TemporaryDirectory() as temporary:
            workspace = Path(temporary)/'h5'
            result = subprocess.run([sys.executable, str(ROOT/'tools/h5_workflow.py'),
                                     'stage', '--workspace', str(workspace)],
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            release = json.loads((workspace/'H5_RELEASE_MANIFEST-v2.json').read_text())
            for name, digest in release['files_sha256'].items():
                self.assertEqual(hashlib.sha256((workspace/name).read_bytes()).hexdigest(), digest)
            self.assertFalse(list((workspace/'outputs').iterdir()))
            self.assertFalse(list(workspace.rglob('*.safetensors')))
            self.assertFalse(list(workspace.rglob('settings.toml')))
            again = subprocess.run([sys.executable, str(ROOT/'tools/h5_workflow.py'),
                                    'stage', '--workspace', str(workspace)], capture_output=True)
            self.assertNotEqual(again.returncode, 0)

    def test_public_training_splits_have_expected_counts(self):
        counts = {}
        for split in ('train', 'dev', 'heldout'):
            tasks = json.loads((ROOT/'reproduction/h5/data'/(split+'-tasks.json')).read_text())['tasks']
            counts[split] = len(tasks)
        self.assertEqual(counts, {'train': 400, 'dev': 40, 'heldout': 40})

    def test_wrong_question_cannot_be_rescued_by_later_success(self):
        task = {'steps': [{'delivery': 'initial'}, {'delivery': 'conditional_reply'}]}
        review = {'steps': [{'question_pass': False, 'question_evidence': 'No question asked', 'semantic_pass': True}]}
        with self.assertRaisesRegex(ValueError, 'must fail'):
            question_review(task, review)
        review['steps'][0]['semantic_pass'] = False
        question_review(task, review)

    def test_conditional_reply_requires_question_evidence(self):
        with self.assertRaisesRegex(ValueError, 'question_pass'):
            question_review({'steps': [{'delivery': 'initial'}, {'delivery': 'conditional_reply'}]},
                            {'steps': [{'semantic_pass': True}]})

    def test_three_repeat_bounds_keep_unknown_distinct_from_failure(self):
        rows = [{'stage': 'baseline', 'model': model, 'task': 'one-task', 'repeat': i,
                 'strict_success': outcome, 'eventual_goal_success': outcome}
                for model in ('qwen3.5-2b', 'qwen3.5-4b')
                for i, outcome in enumerate((True, False, None), 1)]
        result = baseline_repetition(rows)['models']['qwen3.5-2b']['metrics']['strict_success']
        self.assertEqual(result['pass_at_3'], [1, 1])
        self.assertEqual(result['pass_all_2'], [0, 1/3])
        for observed, expected in zip(result['pass_at_1'], (1/3, 2/3)):
            self.assertAlmostEqual(observed, expected)


if __name__ == '__main__':
    unittest.main()
