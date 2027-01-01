"""Verify public statistics, evidence checksums and paired trace coverage offline."""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.recompute_comparison import recompute
from tools import analyze_lora_h5 as h5
from tools.summarize_runtime import build as timing
from tools.export_h5_evidence import select_pairs, verify_archive


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def compare(expected, actual, path='', tolerance=1e-10):
    """Require every calculated statistical field, allowing extra metadata."""
    count = 0
    if isinstance(expected, dict):
        for key, value in expected.items():
            if key in {'label_provenance', 'scope'}:
                continue
            if key not in actual:
                raise ValueError('Missing field: '+path+'/'+key)
            count += compare(value, actual[key], path+'/'+key, tolerance)
    elif isinstance(expected, list):
        if not isinstance(actual, list) or len(actual) != len(expected):
            raise ValueError('List length mismatch: '+path)
        count += sum(compare(a, b, path+'/'+str(i), tolerance) for i, (a, b) in enumerate(zip(expected, actual)))
    elif type(expected) in (float, int):
        if type(actual) not in (float, int) or not math.isclose(expected, actual, abs_tol=tolerance, rel_tol=0):
            raise ValueError('Numeric mismatch: '+path)
        count += 1
    elif expected != actual or type(expected) is not type(actual):
        raise ValueError('Value mismatch: '+path)
    return count


def verify():
    main_rows = read(ROOT/'results/comparison-v1/attempts-final.json')['attempts']
    h5_rows = read(ROOT/'results/lora-h5-v1/attempts-final.json')
    main = recompute(main_rows, read(ROOT/'reproduction/main/analysis-plan-v1.json'))
    count = compare(main, read(ROOT/'results/comparison-v1/tables-final.json'), 'main')
    families, draws = h5.load_draws(ROOT/'results/lora-h5-v1/family-bootstrap-draws.json.gz', h5_rows)
    count += compare(h5.summarize(h5_rows, families, draws), read(ROOT/'results/lora-h5-v1/tables-final.json'), 'h5')
    count += compare(timing(), read(ROOT/'results/runtime-summary-final.json'), 'timing')
    for path in ('results/comparison-v1/manifest-final.json', 'results/runtime-summary-final.json'):
        data = read(ROOT/path)
        for name, digest in data.get('artifacts_sha256', data.get('input_sha256', {})).items():
            if hashlib.sha256((ROOT/name).read_bytes()).hexdigest() != digest:
                raise ValueError('Input checksum mismatch: '+name)
    main_evidence = read(ROOT/'results/evidence-manifest.json')
    archive = ROOT/'results'/main_evidence['archive']
    if hashlib.sha256(archive.read_bytes()).hexdigest() != main_evidence['sha256']:
        raise ValueError('Main evidence archive checksum mismatch')
    manifest = read(ROOT/'results/h5-evidence-manifest.json')
    if manifest['pairs'] != select_pairs(h5_rows):
        raise ValueError('H5 archive must include all changed pairs and H122')
    if manifest['assessment_source_sha256'] != hashlib.sha256((ROOT/'results/lora-h5-v1/attempts-final.json').read_bytes()).hexdigest():
        raise ValueError('H5 evidence assessment source changed')
    evidence = verify_archive(ROOT/'results'/manifest['archive'], manifest)
    return {'test_attempts': len(main_rows)+len(h5_rows), 'numeric_values_checked': count,
            'h5_evidence': evidence, 'new_model_calls': 0, 'training_runs': 0}


if __name__ == '__main__':
    print(json.dumps(verify(), indent=2))
