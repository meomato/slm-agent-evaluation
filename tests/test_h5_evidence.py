"""Public H5 evidence selection must retain regressions and protect source reviews."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
import zipfile

from tools.export_h5_evidence import read, select_pairs, verify_archive
from tools.verify_results import compare

ROOT = Path(__file__).resolve().parents[1]


class H5EvidenceTests(unittest.TestCase):
    def test_selection_includes_every_change_and_the_wording_pair(self):
        rows = read(ROOT/'results/lora-h5-v1/attempts-final.json')
        pairs = select_pairs(rows)
        changes = [p for p in pairs if p['selection'] == 'changed_verdict']
        self.assertEqual(len(changes), 8)
        self.assertEqual(len(pairs), 9)
        for size in ('2B', '4B'):
            selected = [p for p in changes if p['size'] == size]
            self.assertEqual(sum(p['after_success'] for p in selected), 3)
            self.assertEqual(sum(p['before_success'] for p in selected), 1)
        self.assertTrue(any('H122' in (p['before_id'], p['after_id']) for p in pairs))

    def test_published_archive_matches_its_checksums_and_pair_selection(self):
        manifest = read(ROOT/'results/h5-evidence-manifest.json')
        self.assertEqual(manifest['pairs'], select_pairs(read(ROOT/'results/lora-h5-v1/attempts-final.json')))
        result = verify_archive(ROOT/'results'/manifest['archive'], manifest)
        self.assertEqual(result['attempts'], 18)
        self.assertEqual(result['pairs'], 9)
        with zipfile.ZipFile(ROOT/'results'/manifest['archive']) as z:
            names = z.namelist()
            self.assertFalse(any(Path(n).name in {'grade.json', 'review.json'} for n in names))
            self.assertFalse(any('.local' in Path(n).parts for n in names))
            cases = {p[arm+'_id'] for p in manifest['pairs'] for arm in ('before', 'after')}
            for case in cases:
                for name in ('task.json', 'assessment.json', 'execution.json', 'transcript.html', 'audit.json', 'final-state.json'):
                    self.assertIn('attempts/'+case+'/'+name, names)

    def test_archive_content_tampering_is_rejected_even_with_a_new_outer_hash(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary)/'evidence.zip'
            with zipfile.ZipFile(path, 'w') as z:
                z.writestr('selection.json', '{"pairs": []}')
                z.writestr('FILE_HASHES.json', json.dumps({'selection.json': 'wrong'}))
            manifest = {'sha256': hashlib.sha256(path.read_bytes()).hexdigest(), 'pairs': [], 'attempts': 0}
            with self.assertRaisesRegex(ValueError, 'evidence checksum'):
                verify_archive(path, manifest)

    def test_statistics_verifier_rejects_changed_counts_and_missing_fields(self):
        with self.assertRaisesRegex(ValueError, 'Numeric mismatch'):
            compare({'successes': 33}, {'successes': 32})
        with self.assertRaisesRegex(ValueError, 'Missing field'):
            compare({'successes': 33}, {})
        self.assertEqual(compare({'delta': .05}, {'delta': .05+1e-12}), 1)


if __name__ == '__main__':
    unittest.main()
