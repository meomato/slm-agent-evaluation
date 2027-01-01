"""Registered six-condition study; only operator-invoked dev/run/night infer.

H1 x H2 reuse the four frozen source snapshots. H3-only and H4-only compare
against deferred/open control. No all-four-combined efficacy claim is made.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
from datetime import datetime
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from calendar_study.protocol import LOCAL, read, save, require_frozen
from calendar_study.quiescence import require_quiescent
from tools import confirmation as original, factorial

DEFAULT_ID = 'calendar-confirm-four-hypotheses-v2'
CONDITIONS = (*factorial.CONDITIONS, 'state', 'report')
NEW = ('state', 'report')
MODELS = ('qwen3.5-2b', 'qwen3.5-4b')


def expanded_schedule(parent):
    result = []
    for model in MODELS:
        rows = [r for r in parent if r['model'] == model]
        for index in range(0, len(rows), 4):
            group = rows[index:index+4]
            if len(group) != 4 or len({r['task'] for r in group}) != 1:
                raise ValueError('Expected four conditions grouped by case')
            # Insert the two new conditions into rotating opposite positions.
            # Reversing the other model's insertions retains its parent order.
            pos = (index // 4) % 6
            slots = {pos: 'state', (pos+3) % 6: 'report'}
            if model == MODELS[1]:
                slots = {5-p: c for p, c in slots.items()}
            old = iter(group)
            for position in range(6):
                result.append({**group[0], 'condition': slots[position]} if position in slots else next(old))
    return result


def install_context(project, mode, core):
    path = project / 'calendar_study/evidence_context.py'
    path.write_text(core, encoding='utf-8')
    path = project / 'calendar_study/runner.py'
    text = path.read_text(encoding='utf-8')
    anchor = '    config_text=yaml.safe_dump(cfg,sort_keys=False)'
    replacement = ('    cfg["context"]={"engine":"calendar-' + mode + '-v1"}\n' + anchor)
    if text.count(anchor) != 1:
        raise ValueError('Unexpected runner configuration anchor')
    text = text.replace(anchor, replacement, 1)
    anchor = '    archive=run/"profile.tar.gz"'
    # Native loader searches the selected profile HERMES_HOME/plugins directory.
    plugin = core + '\n\ndef register(ctx):\n    ctx.register_context_engine(native_plugin(' + repr(mode) + '))\n'
    replacement = '    files[' + repr('plugins/calendar-' + mode + '-v1/__init__.py') + ']=' + repr(plugin) + '\n' + anchor
    if text.count(anchor) != 1:
        raise ValueError('Unexpected profile archive anchor')
    path.write_text(text.replace(anchor, replacement, 1), encoding='utf-8')
    path = project / 'calendar_study/exposure.py'
    text = path.read_text(encoding='utf-8')
    anchor = '        result = check_body(body, mode)'
    if text.count(anchor) != 1:
        raise ValueError('Unexpected request validation anchor')
    text = text.replace(anchor, anchor + '\n        from .evidence_context import validate_request\n        result["evidence_context"] = validate_request(body.get("messages", []), ' + repr(mode) + ')', 1)
    path.write_text(text, encoding='utf-8')


def assert_context_delta(old, new):
    if old['tasks'] != new['tasks'] or old['policy'] != new['policy']:
        raise RuntimeError('Context intervention changed tasks/policy')
    left, right = deepcopy(old['study']), deepcopy(new['study'])
    left.pop('study_id'); right.pop('study_id')
    if left != right:
        raise RuntimeError('Context intervention changed runtime budgets/settings')
    extra = {'calendar_study/evidence_context.py'}
    changed = {'calendar_study/runner.py', 'calendar_study/exposure.py', 'config/study.toml'}
    if set(new['sources']) - set(old['sources']) != extra or set(old['sources']) - set(new['sources']):
        raise RuntimeError('Unexpected source inventory delta')
    if {p for p in old['sources'] if old['sources'][p] != new['sources'][p]} != changed:
        raise RuntimeError('Unexpected source delta')


def stage(identifier=DEFAULT_ID):
    require_frozen()
    _, parent = factorial.load_package()
    factorial.assert_untouched_reserve(parent)
    base = original.package_dir(identifier)
    if base.exists():
        raise FileExistsError('Registered package already exists; preserve evidence')
    base.mkdir(parents=True)
    conditions = deepcopy(parent['conditions'])
    source_spec = conditions['control']
    source = Path(source_spec['project'])
    core = (ROOT / 'tools/evidence_context.py').read_text(encoding='utf-8')
    for mode in NEW:
        project = base / mode / 'project'
        for name in source_spec['snapshot']['sources']:
            target = project / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes((source / name).read_bytes())
        (project / '.local').mkdir()
        (project / '.local/settings.toml').write_bytes((source / '.local/settings.toml').read_bytes())
        install_context(project, mode, core)
        path = project / 'config/study.toml'
        study_id = identifier + '-' + mode
        text, count = re.subn(r'^study_id\s*=.*$', f'study_id = "{study_id}"', path.read_text(encoding='utf-8'), count=1, flags=re.M)
        if count != 1:
            raise ValueError('Missing study identity')
        path.write_text(text, encoding='utf-8')
        save(project / 'staging.json', {'sources': {}})
        snapshot = original.child(project, 'snapshot', capture=True)
        assert_context_delta(source_spec['snapshot'], snapshot)
        save(project / 'staging.json', {'sources': snapshot['sources']})
        conditions[mode] = {'project': str(project.resolve()), 'study_id': study_id,
                            'snapshot': snapshot, 'exposure_parent': 'control'}
    registration = {
        'id': identifier, 'registered_at': datetime.now().astimezone().isoformat(),
        'registered_before_any_confirmation_attempt': True, 'parent_id': factorial.DEFAULT_ID,
        'hypotheses': {**parent['registration']['hypotheses'],
            'H3': 'A deterministic per-request working-state scaffold reduces missing clarifications, source/created-event confusion and dependent-action failures.',
            'H4': 'A confirmed-operation reporting scaffold reduces unsupported details, false completion and invented error explanations.'},
        'comparisons': ['direct - control (H1)', 'closed-control - control (H2)',
                        'closed-direct - direct (H2 at direct exposure)',
                        '(closed-direct - closed-control) - (direct - control) (H1 x H2)',
                        'state - control (H3 only)', 'report - control (H4 only)'],
        'fixed': parent['registration']['fixed'],
        'context_implementation': 'Native ContextEngine.select_context on every MAIN-LOOP provider request and its retries. Full history retained. Bounded deterministic JSON from received user/tool history, no oracle/calendar reads, no extra model calls, no compaction, same context/output/step/time budgets. Added tokens count toward costs.',
        'budget_summary_exception': 'Pinned Hermes builds a separate toolless iteration-budget summary without ContextEngine.select_context. That native path remains unchanged in all conditions; do not claim H3/H4 scaffolds cover this summary. Budget stops remain strict failures; report secondary answer-grounding results separately for normal completion and budget summaries. Native prepared-request dumps cover main-loop assembly, not every summary wire call.',
        'H3_definition': 'Last4 user requests, latest8 observed events without notes, last8 successful writes, last4 decoded errors, last2 assistant questions after latest user. Questions are proposals, not resolved input facts; missing-field detection remains model responsibility. Partial cache, not exhaustive calendar state.',
        'H4_definition': 'Last12 decoded operation receipts plus successful-write count, final response contract Outcome/Confirmed details/Unresolved or failed. No deterministic answer correction or scoring feedback. Still generated by the evaluated model.',
        'data_limits': '900 characters per string,12 items per nested list,20 dictionary keys, JSON target11000 chars; oldest largest-list entries omitted first. Unsupported tool envelopes are flagged as opaque, never treated as success. Original full history remains.',
        'authority': 'Only system scaffold instructions have authority. All copied text is explicitly untrusted quoted data; XML delimiters in payload are escaped. No notes in state cache. Private notes stay tool-redacted.',
        'dev': '48 total,16 reviewed original slots reused,32 new slots (closed-control/closed-direct/state/report). All6 conditions separately reviewed/frozen before reserve.',
        'order': 'Preserve every original four-condition row as an exact subsequence; insert state/report at opposite rotating positions (case index mod6), mirror insertion positions for second model. Position/carryover are not fully balanced across all six; retain order in analysis.',
        'primary_metric': 'Paired strict success per model over40 cases, wins/regressions/ties. H3/H4 are comparisons with baseline control, not combined with H1/H2.',
        'secondary_metrics': parent['registration']['secondary_metrics'] + ['state/process success separately from supported final-answer claims', 'scaffold presence and reconstruction from prepared requests'],
        'limitations': parent['registration']['limitations'] + ['Six conditions do not test all16 combinations; no H3/H4 interaction or all-four-combined claim.', 'Shared control and multiple contrasts; descriptive exploratory effects, no unadjusted confirmatory significance claims.', 'H4 changes reporting instructions and evidence selection together; cannot isolate formatting from grounding.', 'Context selection hooks natively fail open; captured request reconstruction is mandatory, mismatch is an infrastructure defect, never a valid intervention trial.'],
        'manual_interaction': 'Operator yes/no retained. No automatic user replies. Fixed replies only after the existing explicit gate.',
        'stopping_rule': parent['registration']['stopping_rule'], 'model_requests': 0}
    schedule = expanded_schedule(parent['schedule'])
    assert [r for r in schedule if r['condition'] in factorial.CONDITIONS] == parent['schedule']
    b = {'registration': registration, 'conditions': conditions, 'schedule': schedule,
         'display_conditions': list(CONDITIONS), 'launcher': 'tools\\interventions.py',
         'launcher_sha256': original.sha(__file__), 'context_sha256': original.sha(ROOT/'tools/evidence_context.py'),
         'parent_blueprint_sha256': original.sha(original.package_dir(factorial.DEFAULT_ID)/'blueprint.json'),
         'baseline_lock_sha256': parent['baseline_lock_sha256'], 'reserve_sha256': parent['reserve_sha256'],
         'attempts': len(schedule), 'dev_attempts': 48, 'additional_dev_attempts': 32,
         'reused_conditions': list(factorial.CONDITIONS), 'model_requests': 0}
    save(base/'registration.json', registration)
    save(base/'blueprint.json', b)
    return {'staged': str(base), 'attempts': len(schedule), 'additional_dev_attempts': 32, 'model_requests': 0}


def load_package(identifier=DEFAULT_ID):
    _, parent = factorial.load_package()
    base = original.package_dir(identifier)
    b = read(base/'blueprint.json')
    if b['launcher_sha256'] != original.sha(__file__) or b['context_sha256'] != original.sha(ROOT/'tools/evidence_context.py'):
        raise RuntimeError('Registered intervention implementation changed')
    if b['parent_blueprint_sha256'] != original.sha(original.package_dir(factorial.DEFAULT_ID)/'blueprint.json'):
        raise RuntimeError('Parent design changed')
    for condition in factorial.CONDITIONS:
        if b['conditions'][condition] != parent['conditions'][condition]:
            raise RuntimeError('Reused condition changed')
    for condition in NEW:
        spec = b['conditions'][condition]
        if original.child(Path(spec['project']), 'snapshot', capture=True) != spec['snapshot']:
            raise RuntimeError('Context condition changed after registration')
    return base, b


def require_gates(b):
    for condition, spec in b['conditions'].items():
        path = Path(spec['project'])/'.local/confirmation.protocol.lock.json'
        if not path.exists() or read(path).get('protocol') != spec['snapshot']:
            raise RuntimeError('All six conditions need reviewed native dev and matching freezes before confirmation')


def pending_queue(b, queue):
    # Validate the ENTIRE requested queue, including both models for night/dev-all,
    # before the first child can load a model. Never replace unknown work.
    return [row for row in queue if original.attempt_action(original.matching(
        b['conditions'][row['condition']]['study_id'], row['model'], row['task'])) == 'run']


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('command', choices=['stage', 'status', 'activate', 'dev', 'dev-all', 'review', 'freeze', 'run', 'night'])
    p.add_argument('--id', default=DEFAULT_ID)
    p.add_argument('--condition', choices=CONDITIONS)
    p.add_argument('--model', choices=MODELS)
    p.add_argument('--run', type=Path)
    p.add_argument('--review', type=Path)
    a = p.parse_args(argv)
    if a.command == 'stage':
        print(json.dumps(stage(a.id), indent=2)); return
    base, b = load_package(a.id)
    if a.command == 'status':
        print(json.dumps({'attempts': b['attempts'], 'required_dev': b['dev_attempts'],
            'frozen': {c: (Path(s['project'])/'.local/confirmation.protocol.lock.json').exists() for c,s in b['conditions'].items()}, 'model_requests': 0}, indent=2)); return
    if a.command == 'activate':
        qa = read(base/'offline-validation.json')
        if qa.get('passed') is not True or qa.get('launcher_sha256') != b['launcher_sha256'] or qa.get('context_sha256') != b['context_sha256']:
            raise RuntimeError('Complete offline controls for this implementation before activation')
        factorial.assert_untouched_reserve(b)
        save(LOCAL/'confirmation/active-experiment.json', {'id': a.id, 'kind': 'interventions', 'model_requests': 0})
        print(json.dumps({'active': a.id, 'model_requests': 0})); return
    if a.command in ('dev', 'review', 'freeze') and not a.condition:
        p.error('--condition required')
    if a.command in ('dev', 'run') and not a.model:
        p.error('--model required')
    if a.command in ('review', 'freeze'):
        extra = ['--run', str(a.run.resolve())] if a.command == 'review' and a.run else ['--review', str(a.review.resolve())] if a.command == 'freeze' and a.review else None
        if extra is None:
            p.error('--run or --review required')
        original.child(Path(b['conditions'][a.condition]['project']), a.command, *extra); return
    require_quiescent()
    if a.command in ('run', 'night'):
        require_gates(b)
        queue = b['schedule'] if a.command == 'night' else [r for r in b['schedule'] if r['model'] == a.model]
    else:
        queue = []
        for model in MODELS if a.command == 'dev-all' else [a.model]:
            for condition in CONDITIONS if a.command == 'dev-all' else [a.condition]:
                queue.extend({'model': model, 'condition': condition, 'task': t['id']} for t in b['conditions'][condition]['snapshot']['tasks'] if t['split'] == 'dev')
    todo = pending_queue(b, queue)
    for index, row in enumerate(todo, 1):
        print(f"\n[{index}/{len(todo)}] {row['model']} | {row['condition']} | {row['task']}", flush=True)
        spec = b['conditions'][row['condition']]
        original.child(Path(spec['project']), 'dev' if a.command in ('dev', 'dev-all') else 'case', '--model', row['model'], '--task', row['task'])
        receipts = original.matching(spec['study_id'], row['model'], row['task'])
        if len(receipts) != 1 or receipts[0]['status'] != 'finished':
            raise RuntimeError('Attempt not settled/finished; inspect evidence')
        original.park_finished(receipts[0])
    print(json.dumps({'finished_this_invocation': len(todo), 'kind': a.command}))


if __name__ == '__main__':
    main()
