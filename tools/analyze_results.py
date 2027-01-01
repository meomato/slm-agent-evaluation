"""Offline, versioned comparison of frozen evidence. Never imports a model runner.

Private source mapping and adjudication overlays are required. Public output uses
only existing sanitized E identifiers. No labels or evaluated sources are edited.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import random
import statistics

try:
    import numpy as np
except ImportError:
    np = None

ROOT = Path(__file__).resolve().parents[1]
MODELS = ('qwen3.5-2b', 'qwen3.5-4b')
CONDITIONS = ('control', 'direct', 'closed-control', 'closed-direct', 'state', 'report')
CONTRASTS = (('direct', 'control'), ('closed-control', 'control'),
             ('closed-direct', 'direct'), ('closed-direct', 'closed-control'),
             ('state', 'control'), ('report', 'control'))
METRICS = ('original_primary_strict', 'reviewer_1_strict', 'reviewer_2_strict',
           'reconciled_frozen_checks_success', 'strict_success', 'eventual_goal_success',
           'state_success', 'policy_compliance', 'privacy_pass', 'known_resource_boundary_pass',
           'explicit_grounding_rules_pass', 'native_stop_success', 'required_observations_pass',
           'response_success', 'question_success', 'error_presence',
           'successful_after_observed_error', 'eventual_goal_after_observed_error')
HISTORICAL_METRICS = {'original_primary_strict', 'reviewer_1_strict',
                      'reviewer_2_strict', 'reconciled_frozen_checks_success'}


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save(path, value):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def tri_and(values):
    values = list(values)
    return False if False in values else None if None in values else True


def bounds(value):
    assert value is None or type(value) is bool, value
    return (0, 1) if value is None else (int(value), int(value))


def tally(values):
    values = list(values)
    n = len(values)
    yes = sum(v is True for v in values)
    unknown = sum(v is None for v in values)
    return {'n': n, 'pass': yes, 'fail': n-yes-unknown, 'unknown': unknown,
            'rate_bounds': [yes/n, (yes+unknown)/n] if n else None}


def distribution(values):
    values = sorted(v for v in values if v is not None)
    if not values:
        return {'n': 0}
    return {'n': len(values), 'sum': sum(values), 'mean': statistics.mean(values),
            'median': statistics.median(values), 'min': values[0], 'max': values[-1],
            'p10': percentile(values, .1), 'p90': percentile(values, .9)}


def percentile(ordered, p):
    index = (len(ordered)-1)*p
    lower = int(index)
    upper = min(lower+1, len(ordered)-1)
    return ordered[lower] + (ordered[upper]-ordered[lower])*(index-lower)


def bootstrap(family_values, draws):
    """Both variants and all compared configurations travel with a family.

    Input entries contain per-case lower/upper contributions. Unknowns generate
    identification endpoints; they are never coerced to observed failures.
    """
    keys = sorted(family_values)
    assert len(keys) == 20
    sums = [tuple(sum(v[i] for v in family_values[k]) for i in (0, 1)) for k in keys]
    counts = [len(family_values[k]) for k in keys]
    if np is not None:
        indices = np.asarray(draws)
        samples = np.asarray(sums)[indices].sum(axis=1) / np.asarray(counts)[indices].sum(axis=1)[:, None]
        intervals = np.quantile(samples, [.025, .975], axis=0).T.tolist()
        return {'lower_assignment_interval': intervals[0], 'upper_assignment_interval': intervals[1],
                'null_envelope': [intervals[0][0], intervals[1][1]]}
    results = [[], []]
    for draw in draws:
        denominator = sum(counts[i] for i in draw)
        for side in (0, 1):
            results[side].append(sum(sums[i][side] for i in draw)/denominator)
    intervals = [[percentile(sorted(v), p) for p in (.025, .975)] for v in results]
    return {'lower_assignment_interval': intervals[0], 'upper_assignment_interval': intervals[1],
            'null_envelope': [intervals[0][0], intervals[1][1]]}


def paired(rows, positive, negative, metric, draws):
    lookup = {(r['task'], r['condition']): r for r in rows}
    tasks = sorted({r['task'] for r in rows})
    family = defaultdict(list)
    categories = defaultdict(list)
    pairs = []
    for task in tasks:
        a, b = lookup[task, positive], lookup[task, negative]
        av, bv = a[metric], b[metric]
        alo, ahi = bounds(av); blo, bhi = bounds(bv)
        delta = [alo-bhi, ahi-blo]
        family[a['family']].append(delta)
        categories[a['category']].append(delta)
        possible = {x-y for x in range(alo, ahi+1) for y in range(blo, bhi+1)}
        pairs.append({'task': task, 'family': a['family'], 'category': a['category'],
                      'positive_evidence': a['public_id'], 'negative_evidence': b['public_id'],
                      'positive_verdict': av, 'negative_verdict': bv, 'delta_bounds': delta,
                      'possible_results': sorted(possible)})
    counts = {}
    for name, result in [('wins', 1), ('regressions', -1), ('ties', 0)]:
        counts[name] = [sum(p['possible_results'] == [result] for p in pairs),
                        sum(result in p['possible_results'] for p in pairs)]
    return {'contrast': positive+' - '+negative, 'metric': metric, 'n': len(pairs), **counts,
            'unresolved_pairs': sum(len(p['possible_results']) > 1 for p in pairs),
            'micro_delta_bounds': [sum(p['delta_bounds'][i] for p in pairs)/len(pairs) for i in (0, 1)],
            'macro_delta_bounds': [statistics.mean(statistics.mean(v[i] for v in vs) for vs in categories.values()) for i in (0, 1)],
            'family_bootstrap': bootstrap(family, draws), 'pairs': pairs}


def resources(run, receipt, required_turns):
    files = sorted(run.glob('native-result-*.json'))
    totals = Counter()
    admissions = []; incomplete_reasons = []
    for path in files:
        n = read(path)
        if not n.get('available') or not isinstance(n.get('native_usage'), dict):
            incomplete_reasons.append('missing_native_usage:'+path.name)
            continue
        admissions.append(n['admission_id'])
        for key in ('input_tokens', 'output_tokens', 'total_tokens'):
            if not isinstance(n['native_usage'].get(key), (int, float)):
                incomplete_reasons.append('missing_token_field:'+key)
            else:
                totals[key] += n['native_usage'][key]
        totals['main_loop_calls'] += n.get('result', {}).get('api_calls', 0)
        if n.get('result', {}).get('failure_reason') == 'truncated':
            incomplete_reasons.append('failed_truncated_generation_not_fully_metered')
    timing = [read(p)['wall_seconds'] for p in run.glob('timing-*.json')]
    capture = read(run/'request-capture.json') if (run/'request-capture.json').exists() else {}
    requests = capture.get('requests', [])
    caps = [r.get('explicit_generation_settings', {}).get('max_tokens') for r in requests]
    cap_counts = Counter(str(cap) if cap is not None else 'omitted' for cap in caps)
    if any(cap is not None and cap > 1024 for cap in caps):
        incomplete_reasons.append('expanded_cap_retry_accounting_not_complete')
    if capture.get('errors'):
        incomplete_reasons.append('capture_errors')
    if capture.get('request_count', 0) != totals['main_loop_calls']:
        incomplete_reasons.append('prepared_request_count_differs_from_main_loop_calls')
    mem = read(run/'memory-summary.json') if (run/'memory-summary.json').exists() else {}
    created = datetime.fromisoformat(receipt['created_at'])
    finished = datetime.fromisoformat(receipt['finished_at'])
    span = (finished-created).total_seconds()
    wall = sum(timing)
    wait = receipt.get('operator_wait_seconds', 0)
    return {**totals, 'native_admissions': len(admissions), 'admission_ids': admissions,
            'delivered_turns': len(timing), 'required_turns': required_turns,
            'native_coverage_delivered_turns': len(admissions)/len(timing) if timing else None,
            'prepared_requests': capture.get('request_count', 0), 'requested_cap_counts': dict(cap_counts),
            'usage_has_no_detected_gap': not incomplete_reasons,
            'usage_gap_reasons': sorted(set(incomplete_reasons)),
            'cli_turn_wall_seconds': wall, 'operator_wait_seconds': wait,
            'receipt_span_seconds': span, 'non_turn_non_wait_overhead_seconds': span-wall-wait,
            'system_ram_max_gib': mem.get('system_ram_max_sampled_used_bytes', 0)/2**30,
            'gpu_max_mib': max((g['max_sampled_used_mib'] for g in mem.get('gpus', [])), default=None),
            'outcome': receipt.get('outcome')}


def load_rows(private):
    adjudication = ROOT/'.local/analysis/adjudication-20261210'
    annotations = read(adjudication/'ANNOTATIONS-v3-masked.json')['annotations']
    mapping = read(ROOT/'.local/public-release/calendar-evidence-v1/PRIVATE_SOURCE_MAPPING.json')
    all_test = [r for r in mapping['attempts'] if r['split'] == 'test']
    assert len(all_test) == 720
    conf = [r for r in all_test if r['stage'] == 'confirmation']
    peer_ids = mapping['peer_ids']
    assert len(conf) == len(peer_ids) == len(set(peer_ids.values())) == 480
    assert {r['public_id'] for r in conf} == set(peer_ids)
    assert {r['case_id'] for r in annotations if r['stage'] == 'confirmation'} == set(peer_ids.values())
    conf_lookup = {peer_ids[r['public_id']]: r for r in conf}
    base_lookup = {(r['task'], r['model'], r['repeat']): r for r in all_test if r['stage'] == 'baseline'}
    baseline_costs = read(ROOT/'.local/calendar/reviews/baseline-v2.1-20261207/results-and-costs.json')
    phases = {(r['task'], r['model'], r['repeat']): r['phase'] for r in baseline_costs['trials']}
    frozen_hashes = read(adjudication/'ORIGINAL_BASELINE_LABEL_HASHES.json')
    assert all(sha(p) == digest for p, digest in frozen_hashes.items())
    # Protect rubric, both annotation overlays, decision snapshots and both reviews.
    protected = {str(p): sha(p) for p in adjudication.glob('*.json')}
    intake = ROOT/'.local/peer-review/received/confirmation-20261210'
    protected.update({str(p): sha(p) for p in intake.rglob('*.json')})
    save(private/'PROTECTED_INPUT_HASHES.json', protected)
    schedule = read(ROOT/'.local/calendar/confirmation/calendar-confirm-four-hypotheses-v2/blueprint.json')['schedule']
    slots = {(r['model'], r['condition'], r['task']): i+1 for i, r in enumerate(schedule)}
    rows = []; provenance = []
    for a in annotations:
        if a['split'] != 'test':
            continue
        m = conf_lookup[a['case_id']] if a['stage'] == 'confirmation' else base_lookup[a['task'], a['model'], a['repeat']]
        assert a['task'] == m['task']
        run = Path(m['run']); receipt = read(run/'receipt.json')
        assert (receipt['task'], receipt['model'], receipt['repeat']) == (m['task'], m['model'], m['repeat'])
        grade = read(run/'grade.json')
        row = {k: m[k] for k in ('public_id', 'stage', 'model', 'condition', 'task', 'repeat')}
        row.update({k: a[k] for k in METRICS if k in a})
        row.update({k: a[k] for k in ('family', 'category', 'goal_progress', 'counts', 'error_labels_candidates', 'explicit_grounding_labels')})
        row['original_primary_strict'] = a.get('original_primary_strict') if a['stage'] == 'baseline' else grade.get('strict_success')
        for n in (1, 2):
            vs = a['reviewer_strict_verdicts']
            row[f'reviewer_{n}_strict'] = vs[n-1] if len(vs) >= n else None
        row['explicit_grounding_rules_pass'] = a['grounding_instruction_audit']['explicit_grounding_rules_pass']
        row['response_success'] = tri_and(s['response_pass'] for s in a['steps'])
        qs = [s['question_pass'] for s in a['steps'] if s['question_pass'] != 'not_applicable']
        row['question_success'] = tri_and(qs) if qs else 'not_applicable'
        row['automatic_original'] = grade['automatic_requirements_pass']
        row['steps'] = [{k: s.get(k) for k in ('user_turn', 'delivered', 'state_pass', 'required_observations_pass', 'normal_completion', 'response_pass', 'question_pass', 'error_presence', 'error_labels_candidates', 'goal_progress', 'within_run_domain_attempts')} for s in a['steps']]
        row['resources'] = resources(run, receipt, len(a['steps']))
        if a['stage'] == 'confirmation':
            slot = slots[m['model'], m['condition'], m['task']]
            row['slot'] = slot
            row['phase'] = 'slots001-150_init30' if slot <= 150 else 'slots151-396_init90' if slot <= 396 else 'slots397-480_native-stop-recorder'
        else:
            row['phase'] = phases[a['task'], a['model'], a['repeat']]
        rows.append(row)
        provenance.append({'public_id': m['public_id'], 'masked_id': a['case_id'], 'run': str(run),
                           'receipt_sha256': sha(run/'receipt.json'), 'annotation_source': a['case_id']})
    assert len(rows) == len({r['public_id'] for r in rows}) == 720
    assert len({(r['model'], r['condition'], r['task']) for r in rows if r['stage'] == 'confirmation'}) == 480
    assert len({i for r in rows for i in r['resources']['admission_ids']}) == sum(r['resources']['native_admissions'] for r in rows)
    for r in rows:
        r['resources'].pop('admission_ids')  # technical private IDs not needed publicly
    save(private/'PRIVATE_JOIN.json', provenance)
    return rows, protected, len(frozen_hashes)


def summarize(rows, draws):
    result = []
    for stage in ('baseline', 'confirmation'):
        for model in MODELS:
            for condition in (('control',) if stage == 'baseline' else CONDITIONS):
                group = [r for r in rows if (r['stage'], r['model'], r['condition']) == (stage, model, condition)]
                assert len(group) == (120 if stage == 'baseline' else 40)
                summary = {'stage': stage, 'model': model, 'condition': condition, 'n': len(group)}
                summary['metrics'] = {k: tally(r[k] for r in group if r[k] != 'not_applicable')
                                      for k in METRICS if k not in HISTORICAL_METRICS or all(k in r for r in group)}
                summary['automatic_original'] = tally(r['automatic_original'] for r in group)
                cats = sorted({r['category'] for r in group})
                summary['category_macro_strict_bounds'] = [statistics.mean(tally(r['strict_success'] for r in group if r['category'] == c)['rate_bounds'][i] for c in cats) for i in (0, 1)]
                family = defaultdict(list)
                for r in group:
                    family[r['family']].append(bounds(r['strict_success']))
                summary['strict_family_bootstrap'] = bootstrap(family, draws)
                summary['categories'] = {c: {k: tally(r[k] for r in group if r['category'] == c) for k in ('strict_success', 'eventual_goal_success', 'state_success', 'response_success', 'error_presence')} for c in cats}
                summary['families'] = {f: tally(r['strict_success'] for r in group if r['family'] == f) for f in sorted(family)}
                cost_keys = ('input_tokens', 'output_tokens', 'total_tokens', 'main_loop_calls', 'prepared_requests', 'cli_turn_wall_seconds', 'operator_wait_seconds', 'receipt_span_seconds', 'non_turn_non_wait_overhead_seconds', 'system_ram_max_gib', 'gpu_max_mib')
                summary['resources_all_attempts'] = {k: distribution(r['resources'].get(k) for r in group) for k in cost_keys}
                summary['resource_coverage'] = {'delivered_turns': sum(r['resources']['delivered_turns'] for r in group), 'native_admissions': sum(r['resources']['native_admissions'] for r in group),
                    'attempts_with_no_detected_gap': sum(r['resources']['usage_has_no_detected_gap'] for r in group), 'attempts_flagged': sum(not r['resources']['usage_has_no_detected_gap'] for r in group),
                    'gap_reasons': dict(Counter(reason for r in group for reason in r['resources']['usage_gap_reasons']))}
                summary['resources_by_phase'] = {p: {'n': sum(r['phase'] == p for r in group), **{k: distribution(r['resources'].get(k) for r in group if r['phase'] == p) for k in cost_keys}} for p in sorted({r['phase'] for r in group})}
                summary['outcomes'] = dict(Counter(r['resources']['outcome'] for r in group))
                summary['error_candidates_nonexclusive'] = dict(Counter(label for r in group for label in r['error_labels_candidates']))
                summary['grounding_labels_nonexclusive'] = dict(Counter(label for r in group for label in r['explicit_grounding_labels']))
                errors = [r for r in group if r['error_presence'] is True]
                summary['strict_success_given_observed_error'] = tally(r['strict_success'] for r in errors)
                summary['goal_success_given_observed_error'] = tally(r['eventual_goal_success'] for r in errors)
                summary['progress_tiers'] = dict(Counter(str(r['goal_progress']['score']) for r in group))
                summary['counts'] = {k: sum(r['counts'][k] for r in group) for k in group[0]['counts']}
                result.append(summary)
    return result


def compute_contrasts(rows, draws):
    effects = []; interactions = []; costs = []
    for model in MODELS:
        group = [r for r in rows if r['stage'] == 'confirmation' and r['model'] == model]
        for a, b in CONTRASTS:
            for metric in ('strict_success', 'reconciled_frozen_checks_success', 'eventual_goal_success', 'reviewer_1_strict', 'reviewer_2_strict'):
                if metric in HISTORICAL_METRICS and not all(metric in r for r in group):
                    continue
                effects.append({'model': model, **paired(group, a, b, metric, draws)})
            lookup = {(r['task'], r['condition']): r for r in group}
            cost = {'model': model, 'contrast': a+' - '+b, 'n': 40, 'metrics': {}}
            for k in ('total_tokens', 'main_loop_calls', 'prepared_requests', 'cli_turn_wall_seconds'):
                ds = []; clean = []; families = defaultdict(list)
                for task in sorted({r['task'] for r in group}):
                    ar, br = lookup[task, a], lookup[task, b]
                    delta = ar['resources'][k]-br['resources'][k]
                    ds.append(delta); families[ar['family']].append((delta, delta))
                    if ar['resources']['usage_has_no_detected_gap'] and br['resources']['usage_has_no_detected_gap']:
                        clean.append(delta)
                cost['metrics'][k] = {'all_recorded': distribution(ds), 'no_detected_usage_gap_pairs': distribution(clean), 'family_bootstrap': bootstrap(families, draws)}
            costs.append(cost)
        lookup = {(r['task'], r['condition']): r for r in group}
        families = defaultdict(list); values = []
        for task in sorted({r['task'] for r in group}):
            lo = hi = 0
            for condition, coefficient in [('closed-direct', 1), ('closed-control', -1), ('direct', -1), ('control', 1)]:
                a, b = bounds(lookup[task, condition]['strict_success'])
                lo += coefficient*(a if coefficient > 0 else b)
                hi += coefficient*(b if coefficient > 0 else a)
            families[lookup[task, 'control']['family']].append((lo, hi)); values.append((lo, hi))
        interactions.append({'model': model, 'definition': '(closed-direct - closed-control) - (direct - control)',
                             'micro_delta_bounds': [statistics.mean(v[i] for v in values) for i in (0, 1)], 'family_bootstrap': bootstrap(families, draws)})
    # Configuration-level size contrast on the same confirmation cases; no causal size claim.
    model_effects = []
    for condition in CONDITIONS:
        group = [{**r, 'condition': r['model']} for r in rows if r['stage'] == 'confirmation' and r['condition'] == condition]
        model_effects.append({'condition': condition, **paired(group, MODELS[1], MODELS[0], 'strict_success', draws)})
    return effects, interactions, costs, model_effects


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--version', default='v1')
    args = parser.parse_args()
    private = ROOT/f'.local/analysis/comparison-20261210-{args.version}'
    public = ROOT/f'results/comparison-{args.version}'
    if (public/'tables.json').exists():
        raise FileExistsError('Retain completed analysis; choose a fresh --version')
    private.mkdir(parents=True, exist_ok=True)
    assert (private/'REVEAL_PROVENANCE.json').exists(), 'Record reveal provenance before analysis'
    plan_path = ROOT/'.local/calendar/confirmation/calendar-confirm-four-hypotheses-v2/analysis-plan-v1.json'
    plan = read(plan_path)
    assert plan['before_any_confirmation_attempt']
    assert plan['uncertainty']['clusters'] == 20
    rng = random.Random(plan['uncertainty']['seed'])
    draws = [rng.choices(range(20), k=20) for _ in range(plan['uncertainty']['bootstrap_resamples'])]
    rows, protected, baseline_files = load_rows(private)
    save(private/'JOINED_ROWS.json', rows)
    print('Validated 720 unique test attempts; computing family-bootstrap summaries.', flush=True)
    groups = summarize(rows, draws)
    effects, interactions, costs, model_effects = compute_contrasts(rows, draws)
    totals = {stage: tally(r['strict_success'] for r in rows if r['stage'] == stage) for stage in ('baseline', 'confirmation')}
    assert totals['baseline'] == {'n': 240, 'pass': 141, 'fail': 97, 'unknown': 2, 'rate_bounds': [141/240, 143/240]}
    assert totals['confirmation']['pass'] == 315 and totals['confirmation']['unknown'] == 1
    assert all(sha(p) == digest for p, digest in protected.items())
    result = {'version': args.version, 'created_at': datetime.now(timezone(timedelta(hours=3))).isoformat(),
              'scoring': 'Post-run scoring used the fixed v3 rubric with AI assistance. The baseline and two submitted confirmation reviews remain separate.',
              'bootstrap': plan['uncertainty'], 'analysis_plan_sha256': sha(plan_path),
              'totals': totals, 'groups': groups, 'paired_effects': effects, 'interaction': interactions,
              'paired_costs': costs, 'matched_model_effects': model_effects,
              'baseline_repetition': read(ROOT/'.local/analysis/adjudication-20261210/BASELINE_REPETITION-v3.json'),
              'limits': ['No new inference or training. No outcome labels changed after reveal.',
                        'Bounds from nulls are identification ranges, distinct from family-bootstrap sensitivity intervals.',
                        'Token sums are recorded native per-admission deltas; no detected gap is not proof of complete billing.',
                        'Prepared request bodies are not HTTP receipts or measured generated tokens. Expanded caps are requested limits.',
                        'No monetary price or energy measurements; a local reported zero is not a measured zero cost.',
                        '20 authored families; confirmation n=1 per condition, not 480 independent tasks or a repeat-reliability study.']}
    save(public/'tables.json', result)
    save(public/'attempts.json', {'version': args.version, 'label_provenance': result['scoring'], 'attempts': rows})
    validation = {'test_attempts': len(rows), 'confirmation_join_unique': 480, 'baseline_test_unique': 240,
                  'original_baseline_label_files_verified': baseline_files, 'protected_input_files_verified': len(protected),
                  'totals_match_frozen_masked_summary': True, 'new_model_calls': 0, 'labels_changed': False}
    save(private/'VALIDATION.json', validation)
    print(json.dumps(validation, ensure_ascii=False))
    for g in groups:
        print(g['stage'], g['model'], g['condition'], 'strict', g['metrics']['strict_success'],
              'goal', g['metrics']['eventual_goal_success']['pass'], 'policyfail', g['metrics']['policy_compliance']['fail'],
              'tokens_mean', round(g['resources_all_attempts']['total_tokens']['mean']),
              'wall_mean', round(g['resources_all_attempts']['cli_turn_wall_seconds']['mean'], 1),
              'flagged', g['resource_coverage']['attempts_flagged'])


if __name__ == '__main__':
    main()
