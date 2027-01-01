"""Continue the frozen study with a registered post-generation verifier repair.

Model-facing source, task state and the native plugin remain byte-identical.
Only JSON object-key order is ignored when checking captured scaffold data.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT/'.local/calendar/confirmation/calendar-confirm-four-hypotheses-v2'
AMENDMENT = BASE/'validator-amendment-v1/registration.json'


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load_amendment():
    registration = json.loads(AMENDMENT.read_text(encoding='utf-8'))
    if registration['helper_sha256'] != sha(__file__) or registration['blueprint_sha256'] != sha(BASE/'blueprint.json'):
        raise RuntimeError('Registered verifier repair changed')
    for project, digest in registration['context_code_sha256'].items():
        if sha(Path(project)/'calendar_study/evidence_context.py') != digest:
            raise RuntimeError('Frozen context source changed')
    return registration


def _no_duplicate_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Duplicate JSON object key')
        result[key] = value
    return result


def validate_semantic(messages, mode, *, scaffold_text, marker):
    if not messages or not isinstance(messages[0].get('content'), str):
        raise RuntimeError('Missing model-facing scaffold')
    actual = messages[0]['content']
    expected = scaffold_text(messages, mode)
    if actual.count(marker) != 1:
        raise RuntimeError('Missing or duplicated evidence scaffold')
    actual = actual.split(marker, 1)[1]
    expected = expected.split(marker, 1)[1]
    try:
        ap, aj, af = actual.rsplit('\n', 2)
        ep, ej, ef = expected.rsplit('\n', 2)
        a = json.loads(aj, object_pairs_hook=_no_duplicate_keys)
        e = json.loads(ej, object_pairs_hook=_no_duplicate_keys)
        canonical = lambda obj: json.dumps(obj, sort_keys=True, ensure_ascii=True, separators=(',', ':'), allow_nan=False)
        equal = ap == ep and af == ef and canonical(a) == canonical(e)
    except (ValueError, TypeError):
        equal = False
    if not equal:
        raise RuntimeError('Missing or inconsistent model-facing evidence scaffold')
    return {'mode': mode, 'verified_against_visible_history': True,
            'validator_amendment': 'json-object-order-v1', 'json_object_order_normalized': actual != expected}


def _entry(project, args):
    # This branch runs before importing the root calendar package: the staged
    # evaluator and its grader must be imported from the selected project.
    registration = load_amendment()
    project = Path(project).resolve()
    if str(project) not in registration['context_code_sha256'] or not args or args[0] not in ('dev', 'case'):
        raise RuntimeError('Repair entry is restricted to registered context projects')
    sys.path.insert(0, str(project))
    from calendar_study import evidence_context as core, runner
    core.validate_request = lambda messages, mode: validate_semantic(
        messages, mode, scaffold_text=core.scaffold_text, marker=core.MARKER)
    setup = runner._setup

    def recorded_setup(exe, home, run, model):
        # Record the evaluator amendment before any admission. Native archive,
        # plugin and provider request assembly still use the frozen source.
        record = {'registration': str(AMENDMENT), 'registration_sha256': sha(AMENDMENT),
                  'helper_sha256': sha(__file__), 'scope': 'Post-generation capture verification only; unchanged native plugin and model inputs.'}
        (run/'validator-amendment.json').write_text(json.dumps(record, indent=2)+'\n', encoding='utf-8')
        return setup(exe, home, run, model)

    runner._setup = recorded_setup
    sys.argv = [str(project/'entry.py'), *args]
    runpy.run_path(str(project/'entry.py'), run_name='__main__')


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ['_entry']:
        _entry(argv[1], argv[2:]); return
    registration = load_amendment()
    if registration.get('offline_controls_passed') is not True:
        raise RuntimeError('Offline verifier controls are required')
    sys.path.insert(0, str(ROOT))
    from tools import interventions, confirmation
    ordinary_child = confirmation.child

    def child(project, command, *args, capture=False):
        if str(Path(project).resolve()) not in registration['context_code_sha256'] or command not in ('dev', 'case'):
            return ordinary_child(project, command, *args, capture=capture)
        result = subprocess.run([sys.executable, str(Path(__file__).resolve()), '_entry', str(Path(project).resolve()), command, *args],
            cwd=project, capture_output=capture, text=True, encoding='utf-8', env={**os.environ, 'PYTHONIOENCODING':'utf-8'})
        if result.returncode:
            raise RuntimeError(result.stderr if capture else 'Condition command failed; original evidence retained')
        return json.loads(result.stdout) if capture else None

    confirmation.child = child
    try:
        interventions.main(argv)
    finally:
        confirmation.child = ordinary_child


if __name__ == '__main__':
    main()
