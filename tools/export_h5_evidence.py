"""Export sanitized H5 trajectories without individual reviews or model calls."""
from __future__ import annotations

import argparse
from copy import deepcopy
import hashlib
import html
import json
from pathlib import Path
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from calendar_study.lineage import logical_messages
from tools.analyze_lora_h5 import validate_rows
from tools.export_review import (execution_record, parse_file, project_file,
                                 sanitize, source_files, transcript)
from tools.check_public_release import scan_bytes


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False)+'\n', encoding='utf-8')


def select_pairs(rows):
    """All changed verdicts, including regressions, plus the H122 wording pair."""
    validate_rows(rows)
    lookup = {(r['size'], r['task'], r['arm']): r for r in rows}
    pairs = []
    for size, task in sorted({(r['size'], r['task']) for r in rows}):
        before, after = (lookup[size, task, arm] for arm in ('before', 'after'))
        changed = before['strict_success'] != after['strict_success']
        if not changed and 'H122' not in (before['id'], after['id']):
            continue
        pairs.append({'size': size, 'task': task, 'family': before['family'],
                      'before_id': before['id'], 'after_id': after['id'],
                      'before_success': before['strict_success'], 'after_success': after['strict_success'],
                      'selection': 'changed_verdict' if changed else 'wording_limitation'})
    return pairs


def verify_archive(archive, manifest):
    if sha(archive) != manifest['sha256']:
        raise ValueError('H5 archive checksum mismatch')
    with zipfile.ZipFile(archive) as z:
        hashes = json.loads(z.read('FILE_HASHES.json'))
        if set(z.namelist()) != set(hashes) | {'FILE_HASHES.json'}:
            raise ValueError('Archive file inventory mismatch')
        for name, digest in hashes.items():
            if hashlib.sha256(z.read(name)).hexdigest() != digest:
                raise ValueError('H5 evidence checksum mismatch: '+name)
        selection = json.loads(z.read('selection.json'))
        if selection['pairs'] != manifest['pairs']:
            raise ValueError('H5 pair selection mismatch')
    return {'files_checked': len(hashes), 'attempts': manifest['attempts'],
            'pairs': len(manifest['pairs']), 'archive_sha256_valid': True}


def export(source_manifest, rows, archive, manifest_path):
    if archive.exists() or manifest_path.exists():
        raise FileExistsError('Retain completed exports; choose new output paths')
    annotations = read(source_manifest)['annotations']
    sources = {r['id']: Path(r['run']) for r in annotations}
    if len(sources) != 160:
        raise ValueError('Expected160 unique private source identities')
    lookup = {r['id']: r for r in rows}
    pairs = select_pairs(rows)
    ids = sorted({p[arm+'_id'] for p in pairs for arm in ('before', 'after')})
    protected = {}
    # Keep exported request filenames below Windows' legacy path limit.
    (ROOT/'.local').mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='h5-evidence-', dir=ROOT/'.local') as tmp:
        stage = Path(tmp)
        save(stage/'selection.json', {'rule': 'All changed strict verdict pairs in both models, including regressions; plus the H122 wording-limitation pair.',
                                     'pairs': pairs, 'attempts': len(ids),
                                     'scope': 'Selected qualitative evidence, not a representative prevalence sample.'})
        index = ['<!doctype html><html lang="en"><meta charset="utf-8"><title>H5 trajectories</title>',
                 '<style>body{font:16px/1.5 system-ui;max-width:1100px;margin:32px auto;padding:0 20px}td,th{padding:8px;text-align:left;border-bottom:1px solid #ddd}a{color:#1454a0}</style>',
                 '<h1>H5 trajectories</h1><p>All changed outcome pairs, including regressions, and one pair illustrating a wording limitation. These selected cases are not a prevalence sample.</p>',
                 '<table><tr><th>Model</th><th>Task</th><th>Before</th><th>After</th></tr>']
        for pair in pairs:
            cells = []
            for arm in ('before', 'after'):
                case = pair[arm+'_id']
                outcome = 'success' if pair[arm+'_success'] else 'failure'
                cells.append(f'<a href="attempts/{case}/transcript.html">{case}: {outcome}</a>')
            index.append('<tr><td>'+html.escape(pair['size'])+'</td><td>'+html.escape(pair['task'])+'</td><td>'+cells[0]+'</td><td>'+cells[1]+'</td></tr>')
        index.append('</table><p>Each case links to its task, delivered answers, tool calls, observations, intermediate states and final consolidated assessment.</p></html>')
        (stage/'index.html').write_text('\n'.join(index), encoding='utf-8')
        for case in ids:
            row, run = lookup[case], sources[case]
            receipt, task = read(run/'receipt.json'), read(run/'task.json')
            expected_model = f"qwen3.5-{row['size'].lower()}-{row['arm']}-h5v3"
            if (receipt['task'], receipt['model'], receipt['repeat']) != (row['task'], expected_model, 1):
                raise ValueError('Private/public attempt identity mismatch: '+case)
            if task['id'] != row['task']:
                raise ValueError('Task identity mismatch: '+case)
            output = stage/'attempts'/case
            files = source_files(run)
            for name, path in files.items():
                protected[str(path)] = sha(path)
                kind, value = parse_file(path)
                project_file(output, name, kind, value, masked=False, projects=())
            protected[str(run/'receipt.json')] = sha(run/'receipt.json')
            execution = sanitize(execution_record(receipt, task, row['condition'], False))
            save(output/'execution.json', execution)
            save(output/'assessment.json', row)
            messages = [(sanitize(message), locator) for message, locator in logical_messages(run)]
            (output/'transcript.html').write_text(transcript(case, sanitize(task), execution, messages), encoding='utf-8')
            for path in output.glob('lineage-*.json'):
                lineage = read(path)
                for entry in lineage['exports']:
                    target = (output / entry['export']).resolve()
                    if not target.is_relative_to(output.resolve()):
                        raise ValueError('Unsafe session export path')
                    entry['original_source_sha256'] = entry['sha256']
                    entry['sha256'] = sha(target)
                save(path, lineage)
            evidence = {p.relative_to(output).as_posix(): {'sha256': sha(p), 'bytes': p.stat().st_size}
                        for p in sorted(output.rglob('*')) if p.is_file()}
            save(output/'evidence-files.json', evidence)
        hashes = {p.relative_to(stage).as_posix(): sha(p) for p in sorted(stage.rglob('*')) if p.is_file()}
        save(stage/'FILE_HASHES.json', hashes)
        archive.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(archive, 'x', compression=zipfile.ZIP_DEFLATED, compresslevel=9) as z:
            for path in sorted(stage.rglob('*')):
                if path.is_file():
                    z.write(path, path.relative_to(stage).as_posix())
    findings = []
    scan_bytes(archive.name, archive.read_bytes(), findings)
    if findings:
        raise ValueError('Sanitization check failed: '+json.dumps(findings))
    for name, digest in protected.items():
        if sha(name) != digest:
            raise ValueError('Source evidence changed: '+name)
    manifest = {'dataset': 'h5-evidence-v1', 'archive': archive.name, 'sha256': sha(archive),
                'bytes': archive.stat().st_size, 'attempts': len(ids), 'changed_pairs': sum(p['selection'] == 'changed_verdict' for p in pairs),
                'additional_wording_pairs': sum(p['selection'] == 'wording_limitation' for p in pairs),
                'pairs': pairs, 'sanitized_derivative': True,
                'reviewer_records_included': False, 'model_calls': 0,
                'assessment_source': 'lora-h5-v1/attempts-final.json',
                'assessment_source_sha256': sha(ROOT/'results/lora-h5-v1/attempts-final.json'),
                'scope': 'Qualitative evidence subset; final outcomes unchanged. No claim of representative error prevalence.'}
    save(manifest_path, manifest)
    return manifest, protected


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sources', type=Path, help='Private annotation/source mapping with id and run fields; never copied to the archive')
    parser.add_argument('--archive', type=Path, default=ROOT/'results/h5-evidence-v1.zip')
    parser.add_argument('--manifest', type=Path, default=ROOT/'results/h5-evidence-manifest.json')
    parser.add_argument('--verify', action='store_true')
    parser.add_argument('--preservation-output', type=Path, help='Optional private source checksums under .local')
    args = parser.parse_args(argv)
    if args.verify:
        print(json.dumps(verify_archive(args.archive, read(args.manifest))))
        return
    if args.sources is None:
        parser.error('Export requires --sources; verification needs only the public archive')
    rows = read(ROOT/'results/lora-h5-v1/attempts-final.json')
    manifest, protected = export(args.sources, rows, args.archive, args.manifest)
    if args.preservation_output:
        if not args.preservation_output.resolve().is_relative_to((ROOT/'.local').resolve()):
            raise ValueError('Save source checksums only under ignored .local')
        save(args.preservation_output, protected)
    print(json.dumps(verify_archive(args.archive, manifest)))


if __name__ == '__main__':
    main()
