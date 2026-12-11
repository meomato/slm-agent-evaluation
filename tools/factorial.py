"""Registered 2x2 follow-up: tool exposure x closed input contracts.

stage/status are offline. Only operator-invoked dev/run load or query models.
The original exposure package and its dev are reused byte-for-byte, not rerun.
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
from tools import confirmation as original

CONDITIONS = ('control', 'direct', 'closed-control', 'closed-direct')
CLOSED = ('closed-control', 'closed-direct')
DEFAULT_ID = 'calendar-confirm-schema-v1'
BASE_ID = 'calendar-confirm-tools-v1'

SCHEMA_CLASS = '''
# Versioned input-contract intervention; operation semantics remain unchanged.
from copy import deepcopy as _copy_schema
from mcp.server.fastmcp.exceptions import ToolError as _ToolError

class _ClosedInputMCP(FastMCP):
    async def list_tools(self):
        tools = await super().list_tools()
        for tool in tools:
            tool.inputSchema = _copy_schema(tool.inputSchema)
            tool.inputSchema['additionalProperties'] = False
        return tools

    async def call_tool(self, name, arguments):
        # Also honor the advertised contract for non-Hermes MCP clients.
        definitions = {tool.name: tool for tool in await self.list_tools()}
        if name in definitions and isinstance(arguments, dict):
            allowed = definitions[name].inputSchema.get('properties', {})
            extra = sorted(set(arguments) - set(allowed))
            if extra:
                raise _ToolError('Unsupported argument(s): ' + ', '.join(extra) +
                    '. The tool was NOT invoked. Valid parameters: ' + ', '.join(allowed))
        return await super().call_tool(name, arguments)

FastMCP = _ClosedInputMCP

'''


def closed_server(source):
    anchor = '\ndef make_server(database):'
    if source.count(anchor) != 1:
        raise ValueError('Unexpected server source; cannot install the reviewed intervention')
    return source.replace(anchor, '\n' + SCHEMA_CLASS + anchor, 1)


def balanced_schedule(task_ids, models):
    # Williams design: every condition occupies every position, and each ordered
    # adjacent pair occurs equally often. The A/B projection preserves v1 order.
    rows = ((0, 1, 3, 2), (1, 2, 0, 3), (3, 0, 2, 1), (2, 3, 1, 0))
    result = []
    for model_index, model in enumerate(models):
        for index, task in enumerate(task_ids):
            order = rows[index % 4]
            if model_index % 2:
                order = tuple(reversed(order))
            result.extend({'model': model, 'task': task, 'condition': CONDITIONS[c], 'repeat': 1} for c in order)
    return result


def assert_untouched_reserve(blueprint):
    identities = {spec['study_id'] for spec in blueprint['conditions'].values()}
    for path in (LOCAL / 'runs').glob('*/receipt.json'):
        r = read(path)
        if r.get('study_id') in identities and r.get('split') == 'test':
            raise RuntimeError('A confirmation slot already exists. Cannot extend the registered design after exposure to reserve outcomes.')


def assert_closed_delta(old, new):
    if old['tasks'] != new['tasks'] or old['policy'] != new['policy']:
        raise RuntimeError('Closed condition changed tasks/policy')
    left, right = deepcopy(old['study']), deepcopy(new['study'])
    left.pop('study_id'); right.pop('study_id')
    if left != right:
        raise RuntimeError('Closed condition changed model/runtime settings')
    allowed = {'calendar_study/server.py', 'config/study.toml'}
    if set(old['sources']) != set(new['sources']):
        raise RuntimeError('Closed condition changed the execution source inventory')
    if {p for p in old['sources'] if old['sources'][p] != new['sources'][p]} != allowed:
        raise RuntimeError('Unexpected closed-condition source delta')


def stage(identifier=DEFAULT_ID):
    require_frozen()
    _, parent = original.load_package(BASE_ID)
    assert_untouched_reserve(parent)
    destination = original.package_dir(identifier)
    if destination.exists():
        raise FileExistsError('Expanded package already exists; preserve its evidence')
    registration = {
        'id': identifier, 'status': 'registered', 'registered_at': datetime.now().astimezone().isoformat(),
        'parent_id': BASE_ID, 'registered_before_any_confirmation_attempt': True,
        'hypotheses': {
            'H1': 'Direct exposure reduces discovery/schema errors and wasted steps relative to deferred exposure.',
            'H2': 'Rejecting unsupported keys with explicit feedback improves correct operation/repair compared with silently tolerated keys.',
            'interaction': 'The effect of a closed input contract may depend on exposure and model configuration.'},
        'primary_metric': 'Paired strict success, separately per model. Compare direct-control under open contracts and closed-direct minus closed-control under closed contracts; compare closure at each exposure. Report wins, regressions and ties on all40 cases.',
        'interaction_contrast': '(closed-direct - closed-control) - (direct - control), calculated per matched case then summarized per model.',
        'secondary_metrics': ['unsupported names/keys and missing required keys', 'first observed errors and local recovery', 'budget stops', 'native per-admission tokens/API calls', 'phase-aware wall time and sampled memory'],
        'fixed': 'Identical40 reserved cases, policies, models, six operations, contexts, sampler and step/time budgets. One trial per model/case/condition.',
        'independent_factors': {'exposure': ['deferred', 'direct'], 'input_contract': ['existing open schema/adapter behavior', 'additionalProperties:false plus explicit nonexecuting refusal of extra keys']},
        'scope_of_H2': 'Missing required-key feedback already exists. Closure changes unsupported-key behavior only; values, permissions and null normalization keep their original semantics.',
        'dev': 'Reuse original16 dev slots for the unchanged open conditions; add16 fresh native dev slots for the two closed conditions. Review and freeze all four.',
        'order': 'Four balanced Williams sequences cycled by case and reversed for the other model. The projection onto control/direct exactly retains the parent schedule.',
        'limitations': ['Same20 authored families, fresh content; not unseen-family generalization.', 'One trial per condition; no changed-system repeat reliability claim.', 'Shared cases/families and seed limit independence; report descriptive paired effects.', 'More refusals may consume budget and remove successful tolerated solutions.', 'Assisted annotation and unresolved adjudication constrain score certainty.', 'Wall time/memory include background load; retain maintenance phases.'],
        'stopping_rule': 'Finished model failures retained. Unknown/unfinished/duplicate work blocks collection. No automatic replacement or reserve-guided tuning.',
        'not_required': ['H3 state scaffolding', 'H4 report-format intervention', 'Terminal-Bench']}
    destination.mkdir(parents=True)
    save(destination / 'registration.json', registration)
    conditions = deepcopy(parent['conditions'])
    for condition, source_condition in [('closed-control', 'control'), ('closed-direct', 'direct')]:
        source_spec = parent['conditions'][source_condition]
        source = Path(source_spec['project'])
        project = destination / condition / 'project'
        project.mkdir(parents=True)
        for name in source_spec['snapshot']['sources']:
            target = project / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes((source / name).read_bytes())
        (project / '.local').mkdir()
        (project / '.local/settings.toml').write_bytes((source / '.local/settings.toml').read_bytes())
        path = project / 'calendar_study/server.py'
        path.write_text(closed_server(path.read_text(encoding='utf-8')), encoding='utf-8')
        path = project / 'config/study.toml'
        study_id = f'{identifier}-{condition}'
        text, count = re.subn(r'^study_id\s*=.*$', f'study_id = "{study_id}"', path.read_text(encoding='utf-8'), count=1, flags=re.M)
        if count != 1:
            raise ValueError('Missing study identity')
        path.write_text(text, encoding='utf-8')
        save(project / 'staging.json', {'sources': {}})
        snapshot = original.child(project, 'snapshot', capture=True)
        assert_closed_delta(source_spec['snapshot'], snapshot)
        save(project / 'staging.json', {'sources': snapshot['sources']})
        conditions[condition] = {'project': str(project.resolve()), 'study_id': study_id,
                                 'snapshot': snapshot, 'exposure_parent': source_condition}
    tasks = [t['id'] for t in parent['conditions']['control']['snapshot']['tasks'] if t['split'] == 'test']
    models = parent['conditions']['control']['snapshot']['study']['models']
    schedule = balanced_schedule(tasks, models)
    assert [r for r in schedule if r['condition'] in original.CONDITIONS] == parent['schedule']
    blueprint = {'registration': registration, 'conditions': conditions, 'schedule': schedule,
                 'display_conditions': ['direct', 'control', 'closed-control', 'closed-direct'],
                 'launcher': 'tools\\factorial.py', 'launcher_sha256': original.sha(__file__),
                 'parent_blueprint_sha256': original.sha(original.package_dir(BASE_ID) / 'blueprint.json'),
                 'baseline_lock_sha256': parent['baseline_lock_sha256'], 'reserve_sha256': parent['reserve_sha256'],
                 'attempts': len(schedule), 'dev_attempts': 32, 'additional_dev_attempts': 16,
                 'reused_conditions': ['control', 'direct'], 'model_requests': 0}
    save(destination / 'blueprint.json', blueprint)
    # Activate only after offline controls; --activate is separate from stage.
    return {'staged': str(destination), 'confirmation_attempts_total': 320,
            'additional_native_dev_attempts': 16, 'model_requests': 0, 'active': False}


def load_package(identifier=DEFAULT_ID):
    _, parent = original.load_package(BASE_ID)
    base = original.package_dir(identifier)
    b = read(base / 'blueprint.json')
    if b['launcher_sha256'] != original.sha(__file__):
        raise RuntimeError('Expanded launcher changed after registration')
    if b['parent_blueprint_sha256'] != original.sha(original.package_dir(BASE_ID) / 'blueprint.json'):
        raise RuntimeError('Parent registration/snapshots changed')
    for condition in original.CONDITIONS:
        if b['conditions'][condition] != parent['conditions'][condition]:
            raise RuntimeError('Reused condition changed')
    for condition in CLOSED:
        spec = b['conditions'][condition]
        if original.child(Path(spec['project']), 'snapshot', capture=True) != spec['snapshot']:
            raise RuntimeError('Closed condition source/config/policy changed')
    return base, b


def require_gates(b):
    for condition, spec in b['conditions'].items():
        path = Path(spec['project']) / '.local/confirmation.protocol.lock.json'
        if not path.exists() or read(path).get('protocol') != spec['snapshot']:
            raise RuntimeError('All four conditions need reviewed native dev and matching freezes before confirmation')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['stage', 'status', 'activate', 'dev', 'review', 'freeze', 'run'])
    parser.add_argument('--id', default=DEFAULT_ID)
    parser.add_argument('--condition', choices=CONDITIONS)
    parser.add_argument('--model', choices=('qwen3.5-2b', 'qwen3.5-4b'))
    parser.add_argument('--run', type=Path)
    parser.add_argument('--review', type=Path)
    a = parser.parse_args(argv)
    if a.command == 'stage':
        print(json.dumps(stage(a.id), indent=2)); return
    base, b = load_package(a.id)
    if a.command == 'status':
        print(json.dumps({'attempts': b['attempts'], 'required_dev': b['dev_attempts'],
              'frozen': {c: (Path(s['project']) / '.local/confirmation.protocol.lock.json').exists() for c, s in b['conditions'].items()},
              'model_requests': 0}, indent=2)); return
    if a.command == 'activate':
        controls = read(base / 'offline-validation.json')
        if controls.get('passed') is not True or controls.get('launcher_sha256') != b['launcher_sha256']:
            raise RuntimeError('Complete offline controls for this launcher before activation')
        assert_untouched_reserve(b)
        save(LOCAL / 'confirmation/active-experiment.json', {'id': a.id, 'kind': 'factorial', 'model_requests': 0})
        print(json.dumps({'active': a.id, 'model_requests': 0})); return
    if a.command in ('dev', 'review', 'freeze') and not a.condition:
        parser.error('--condition is required')
    if a.command in ('dev', 'run') and not a.model:
        parser.error('--model is required')
    if a.command in ('review', 'freeze'):
        if a.command == 'review' and a.run:
            extra = ['--run', str(a.run.resolve())]
        elif a.command == 'freeze' and a.review:
            extra = ['--review', str(a.review.resolve())]
        else:
            parser.error('--run or --review is required')
        original.child(Path(b['conditions'][a.condition]['project']), a.command, *extra); return
    require_quiescent()
    if a.command == 'run':
        require_gates(b)
        queue = [r for r in b['schedule'] if r['model'] == a.model]
    else:
        tasks = [t['id'] for t in b['conditions'][a.condition]['snapshot']['tasks'] if t['split'] == 'dev']
        queue = [{'condition': a.condition, 'model': a.model, 'task': task} for task in tasks]
    todo = []
    for row in queue:
        spec = b['conditions'][row['condition']]
        if original.attempt_action(original.matching(spec['study_id'], a.model, row['task'])) == 'run':
            todo.append(row)
    for row in todo:
        spec = b['conditions'][row['condition']]
        original.child(Path(spec['project']), 'dev' if a.command == 'dev' else 'case', '--model', a.model, '--task', row['task'])
        receipts = original.matching(spec['study_id'], a.model, row['task'])
        if len(receipts) != 1 or receipts[0]['status'] != 'finished':
            raise RuntimeError('Attempt not settled/finished; inspect evidence')
        original.park_finished(receipts[0])
    print(json.dumps({'finished_this_invocation': len(todo), 'model': a.model, 'kind': a.command}))


if __name__ == '__main__':
    main()
