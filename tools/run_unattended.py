"""Registered fixed-reply user simulator; no online semantic judge or manual yes/no.

Existing native completion/state/forbidden-action gates stay in the frozen runner.
Question correctness is explicitly unverified until mandatory offline review.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT/'.local/calendar/confirmation/calendar-confirm-four-hypotheses-v2'
REGISTRATION = BASE/'scripted-user-v1/registration.json'
POLICY = 'fixed-reply-state-gated-v1'
PROMPT = 'Deliver the fixed reply only if this condition holds [yes/no]: '


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def load_registration():
    registration = read(REGISTRATION)
    if registration['launcher_sha256'] != sha(__file__) or registration['blueprint_sha256'] != sha(BASE/'blueprint.json'):
        raise RuntimeError('Registered scripted-user implementation changed')
    if not registration.get('offline_controls_passed'):
        raise RuntimeError('Validate the scripted-user implementation before use')
    return registration


def scripted_input(prompt):
    if prompt != PROMPT:
        raise RuntimeError('Unexpected interactive prompt; automatic input is restricted to fixed-reply delivery')
    print('Scripted user: delivering the authored reply after the native state/action gates. Question correctness remains pending review.', flush=True)
    return 'yes'


def annotate_save(path, value):
    """Clarify provenance in NEW records, without changing runner decisions."""
    if Path(path).name == 'receipt.json':
        return {**value, 'user_simulator': POLICY, 'delivery_registration_sha256': sha(REGISTRATION)}
    if Path(path).name.startswith('delivery-'):
        value = {**value, 'delivery_policy': POLICY, 'delivery_registration_sha256': sha(REGISTRATION),
                 'question_condition_verified': False, 'question_review': 'pending_offline_review'}
        if value.get('decision') == 'yes':
            value.update(decision='scripted_fixed_reply', source='authored_fixed_reply',
                         note='Completion/state/action gates passed. No online semantic judgment of the question; not a human yes.')
    return value


def question_review(run):
    """A later successful state cannot rescue a missing/wrong first question."""
    run = Path(run)
    if not (run/'delivery-protocol.json').exists():
        return
    task, review = read(run/'task.json'), read(run/'review.json')
    for i, step in enumerate(task['steps']):
        if step['delivery'] != 'conditional_reply':
            continue
        row = review['steps'][i-1]
        if type(row.get('question_pass')) is not bool or not row.get('question_evidence'):
            raise RuntimeError('Scripted-user attempts require question_pass and question_evidence on each pre-reply step')
        if not row['question_pass'] and row.get('semantic_pass') is not False:
            raise RuntimeError('A missing/wrong clarification question must fail that step even if the later state is correct')


def assert_confirmation_phase(b):
    identities = {s['study_id'] for s in b['conditions'].values()}
    for path in (ROOT/'.local/calendar/runs').glob('*/receipt.json'):
        receipt = read(path)
        if receipt.get('study_id') not in identities or receipt.get('split') != 'test':
            continue
        if receipt.get('user_simulator') != POLICY or receipt.get('delivery_registration_sha256') != sha(REGISTRATION):
            raise RuntimeError('Cannot mix manual/other delivery policies into the scripted-user confirmation matrix')


def require_dev_question_reviews(specs):
    identities = {s['study_id'] for s in specs}
    for path in (ROOT/'.local/calendar/runs').glob('*/receipt.json'):
        receipt = read(path)
        if receipt.get('study_id') in identities and receipt.get('split') == 'dev' and (path.parent/'delivery-protocol.json').exists():
            grade = read(path.parent/'grade.json') if (path.parent/'grade.json').exists() else {}
            if grade.get('semantic_review') != 'complete':
                raise RuntimeError('Review scripted-user dev, including question correctness, before freeze or confirmation')
            question_review(path.parent)


def _entry(project, args):
    registration = load_registration()
    project = Path(project).resolve()
    if str(project) not in registration['projects'] or not args or args[0] not in ('dev','case'):
        raise RuntimeError('Unattended entry restricted to the registered six conditions')
    sys.path.insert(0, str(project))
    from calendar_study import runner
    # Keep the previously registered POST-GENERATION verifier correction.
    spec = importlib.util.spec_from_file_location('capture_verifier_repair', ROOT/'tools/continue_interventions.py')
    repair = importlib.util.module_from_spec(spec); spec.loader.exec_module(repair)
    repair.load_amendment()
    if (project/'calendar_study/evidence_context.py').exists():
        from calendar_study import evidence_context as core
        core.validate_request = lambda messages, mode: repair.validate_semantic(
            messages, mode, scaffold_text=core.scaffold_text, marker=core.MARKER)
    setup, save, run_task = runner._setup, runner.save, runner.run_task

    def recorded_setup(exe, home, run, model):
        save(run/'delivery-protocol.json', {'policy': POLICY, 'registration': str(REGISTRATION),
             'registration_sha256': sha(REGISTRATION), 'question_semantics_verified_online': False,
             'offline_question_review_required': True})
        if (project/'calendar_study/evidence_context.py').exists():
            save(run/'validator-amendment.json', {'registration':str(repair.AMENDMENT),
                 'registration_sha256':sha(repair.AMENDMENT), 'helper_sha256':sha(ROOT/'tools/continue_interventions.py')})
        return setup(exe, home, run, model)

    def simulated_task(task, model, repeat=1, **kwargs):
        if 'input_fn' in kwargs or kwargs.get('diagnostic_run') is not None:
            raise RuntimeError('Scripted-user protocol cannot be mixed with another input policy or diagnostic mode')
        return run_task(task, model, repeat, input_fn=scripted_input, **kwargs)

    runner._setup = recorded_setup
    runner.save = lambda path, value: save(path, annotate_save(path, value))
    runner.run_task = simulated_task
    sys.argv = [str(project/'entry.py'), *args]
    runpy.run_path(str(project/'entry.py'), run_name='__main__')


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ['_entry']:
        _entry(argv[1], argv[2:]); return
    if not argv or argv[0] not in ('dev','dev-all','review','freeze','run','night','status'):
        raise ValueError('Use dev-all, dev, status, review, freeze, run or night')
    registration = load_registration()
    sys.path.insert(0, str(ROOT))
    from tools import interventions, confirmation
    _, b = interventions.load_package()
    if '--id' in argv and argv[argv.index('--id')+1] != interventions.DEFAULT_ID:
        raise ValueError('Scripted-user registration applies to the active six-condition study only')
    assert_confirmation_phase(b)
    if argv[0] in ('run','night'):
        require_dev_question_reviews(list(b['conditions'].values()))
    ordinary_child = confirmation.child

    def child(project, command, *args, capture=False):
        if command == 'review' and '--run' in args:
            question_review(Path(args[args.index('--run')+1]))
        if command == 'freeze':
            require_dev_question_reviews([s for s in b['conditions'].values() if Path(s['project']).resolve() == Path(project).resolve()])
        if command not in ('dev','case'):
            return ordinary_child(project, command, *args, capture=capture)
        if str(Path(project).resolve()) not in registration['projects']:
            raise RuntimeError('Foreign project refused by scripted-user launcher')
        result = subprocess.run([sys.executable, str(Path(__file__).resolve()), '_entry', str(Path(project).resolve()), command, *args],
            cwd=project, capture_output=capture, text=True, encoding='utf-8', env={**os.environ,'PYTHONIOENCODING':'utf-8'})
        if result.returncode:
            raise RuntimeError(result.stderr if capture else 'Condition command failed; original evidence retained')
        return json.loads(result.stdout) if capture else None

    confirmation.child = child
    try:
        interventions.main(argv)
    finally:
        confirmation.child = ordinary_child


if __name__ == '__main__':main()
