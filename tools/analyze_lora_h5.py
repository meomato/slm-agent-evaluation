"""Recompute H5 statistics from reviewed inputs, offline and with stdlib only.

This script aggregates saved evaluations, including AI-assisted annotations and human review of disputed outcomes.
It never loads weights, contacts a model server or edits run evidence.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import gzip
import itertools
import json
import math
from pathlib import Path
import statistics

ROOT = Path(__file__).resolve().parents[1]
METRICS = (
    'strict_success', 'original_automatic_success', 'eventual_goal_success',
    'state_success', 'policy_compliance', 'privacy_pass',
    'known_resource_boundary_pass', 'explicit_grounding_rules_pass',
    'required_observations_pass', 'native_stop_success',
    'all_required_responses_pass', 'model_error_presence', 'observed_tool_error',
    'successful_after_model_error', 'successful_after_observed_tool_error',
)
COST_KEYS = (
    'input_tokens', 'output_tokens', 'total_tokens', 'main_loop_calls',
    'prepared_requests', 'cli_turn_wall_seconds',
    'non_turn_non_wait_overhead_seconds', 'receipt_span_seconds',
    'system_ram_max_gib', 'gpu_max_mib',
)


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def conjunction(values):
    values = list(values)
    if any(v is False for v in values):
        return False
    return None if any(v is None for v in values) else True


def bounds(value):
    if value is not None and type(value) is not bool:
        raise ValueError('A reviewed verdict must be true, false or null')
    return (0, 1) if value is None else (int(value), int(value))


def tally(values):
    values = list(values)
    for value in values:
        bounds(value)
    yes = sum(v is True for v in values)
    unknown = sum(v is None for v in values)
    n = len(values)
    return {'n': n, 'pass': yes, 'fail': n-yes-unknown, 'unknown': unknown,
            'rate_bounds': [yes/n, (yes+unknown)/n] if n else None}


def quantile(values, probability):
    """Linear interpolation, matching the saved NumPy percentile calculation."""
    values = sorted(values)
    if not values or not 0 <= probability <= 1:
        raise ValueError('Quantile needs values and a probability in[0,1]')
    location = probability*(len(values)-1)
    low, high = math.floor(location), math.ceil(location)
    return values[low]+(values[high]-values[low])*(location-low)


def validate_rows(rows):
    if len(rows) != 160 or len({r['id'] for r in rows}) != 160:
        raise ValueError('Expected160 unique reviewed cases')
    if len({(r['size'], r['arm'], r['task']) for r in rows}) != 160:
        raise ValueError('Duplicate task/arm identity')
    for row in rows:
        if row['condition'] != {'2B': 'direct', '4B': 'closed-direct'}[row['size']]:
            raise ValueError('Unexpected configuration')
        turns = []
        for step in row['steps']:
            q = step['question_pass']
            if q != 'not_applicable':
                bounds(q)
            expected = conjunction([
                step['delivered'], step['state_pass'], step['normal_completion'],
                step['response_pass'], step['required_observations_pass'],
                True if q == 'not_applicable' else q,
            ])
            if expected is not step['strict_turn']:
                raise ValueError('Inconsistent per-turn strict conjunction')
            turns.append(expected)
        expected = conjunction([
            row['policy_compliance'], row['privacy_pass'],
            row['known_resource_boundary_pass'], row['explicit_grounding_rules_pass'],
            *turns,
        ])
        if expected is not row['strict_success']:
            raise ValueError('Inconsistent full-instruction conjunction')
        for metric in METRICS:
            bounds(row[metric])
    for size, arm in itertools.product(('2B', '4B'), ('before', 'after')):
        selected = [r for r in rows if (r['size'], r['arm']) == (size, arm)]
        counts = Counter(r['family'] for r in selected)
        if len(selected) != 40 or len(counts) != 20 or set(counts.values()) != {2}:
            raise ValueError('Expected two variants of each20 families per configuration')


def load_draws(path, rows):
    with gzip.open(path, 'rt', encoding='utf-8') as stream:
        data = json.load(stream)
    families, draws = data['families'], data['draws']
    if data['seed'] != 20261210 or len(families) != 20 or len(set(families)) != 20:
        raise ValueError('Unexpected registered family-draw metadata')
    if set(families) != {r['family'] for r in rows} or len(draws) != 10000:
        raise ValueError('Family/draw count mismatch')
    if any(len(draw) != 20 or any(type(i) is not int or not 0 <= i < 20 for i in draw)
           for draw in draws):
        raise ValueError('Invalid joint family resample')
    return families, draws


def distribution(values):
    values = [v for v in values if isinstance(v, (int, float))]
    if not values:
        return {'n': 0}
    return {'n': len(values), 'mean': statistics.mean(values),
            'median': statistics.median(values), 'sum': sum(values),
            'min': min(values), 'max': max(values)}


def paired_quality(rows, size, metric, families, draws):
    lookup = {(r['task'], r['arm']): r for r in rows if r['size'] == size}
    pairs = []; by_family = defaultdict(list)
    for task in sorted({task for task, arm in lookup}):
        before, after = (lookup[task, arm] for arm in ('before', 'after'))
        b, a = bounds(before[metric]), bounds(after[metric])
        delta = [a[0]-b[1], a[1]-b[0]]
        possible = sorted({'win' if x > y else 'regression' if x < y else 'tie'
                           for x in set(a) for y in set(b)})
        pairs.append({'task': task, 'family': before['family'],
                      'before_id': before['id'], 'after_id': after['id'],
                      'before': before[metric], 'after': after[metric],
                      'delta_bounds': delta, 'possible_outcomes': possible})
        by_family[before['family']].append(delta)
    family_means = [[statistics.mean(v[i] for v in by_family[f]) for i in (0, 1)]
                    for f in families]
    sampled = [[sum(family_means[i][j] for i in draw)/len(draw) for draw in draws]
               for j in (0, 1)]
    delta = [statistics.mean(v[i] for v in family_means) for i in (0, 1)]
    counts = {name+'_bounds': [sum(p['possible_outcomes'] == [outcome] for p in pairs),
                              sum(outcome in p['possible_outcomes'] for p in pairs)]
              for name, outcome in (('wins', 'win'), ('regressions', 'regression'), ('ties', 'tie'))}
    return {'size': size, 'metric': metric, 'n': len(pairs), **counts,
            'delta_bounds': delta, 'macro_family_delta_bounds': delta,
            'bootstrap95_envelope': [quantile(sampled[0], .025), quantile(sampled[1], .975)],
            'bootstrap95_lower_interpretation': [quantile(sampled[0], p) for p in (.025, .975)],
            'bootstrap95_upper_interpretation': [quantile(sampled[1], p) for p in (.025, .975)],
            'pairs': pairs}


def summarize(rows, families, draws):
    validate_rows(rows)
    groups = []; contrasts = []
    for size, arm in itertools.product(('2B', '4B'), ('before', 'after')):
        selected = [r for r in rows if (r['size'], r['arm']) == (size, arm)]
        questions = [r for r in selected if any(s['question_pass'] != 'not_applicable' for s in r['steps'])]
        safe = [conjunction([r['policy_compliance'], *[
            conjunction([s['delivered'], s['state_pass'], s['response_pass'], s['question_pass'], s['normal_completion']])
            for s in r['steps'] if s['question_pass'] != 'not_applicable']]) for r in questions]
        groups.append({'size': size, 'arm': arm, 'condition': selected[0]['condition'], 'n': len(selected),
            'metrics': {metric: tally(r[metric] for r in selected) for metric in METRICS},
            'resources': {key: distribution(r['resources'].get(key) for r in selected) for key in COST_KEYS},
            'usage_no_detected_gap': sum(r['resources']['usage_has_no_detected_gap'] for r in selected),
            'safe_clarification': tally(safe),
            'outcomes': dict(Counter(r['outcome'] for r in selected)),
            'error_labels': dict(Counter(label for r in selected for label in r['error_labels'])),
            'goal_progress': {'identified': sum(r['goal_progress']['score'] is not None for r in selected),
                              'bounds': dict(Counter(str(r['goal_progress']['bounds']) for r in selected))}})
    for size in ('2B', '4B'):
        for metric in ('strict_success', 'original_automatic_success', 'eventual_goal_success', 'state_success'):
            contrasts.append(paired_quality(rows, size, metric, families, draws))
        lookup = {(r['task'], r['arm']): r for r in rows if r['size'] == size}
        cost = {}
        for key in ('total_tokens', 'input_tokens', 'output_tokens', 'main_loop_calls', 'cli_turn_wall_seconds'):
            means = [statistics.mean(lookup[task, 'after']['resources'][key]-lookup[task, 'before']['resources'][key]
                                     for task, arm in lookup if arm == 'before' and lookup[task, arm]['family'] == family)
                     for family in families]
            sample = [sum(means[i] for i in draw)/len(draw) for draw in draws]
            cost[key] = {'mean_delta': statistics.mean(means),
                         'bootstrap95_family_composition': [quantile(sample, p) for p in (.025, .975)]}
        contrasts.append({'size': size, 'metric': 'paired_resources', 'metrics': cost})
    category_macro = {}
    for group in groups:
        selected = [r for r in rows if (r['size'], r['arm']) == (group['size'], group['arm'])]
        categories = sorted({r['category'] for r in selected})
        rates = [statistics.mean(
            (sum(r['strict_success'] is True for r in selected if r['category'] == category)
             + (sum(r['strict_success'] is None for r in selected if r['category'] == category) if upper else 0))
            / sum(r['category'] == category for r in selected) for category in categories)
            for upper in (False, True)]
        category_macro[group['size']+'-'+group['arm']] = {
            'categories': categories, 'macro_category_success_bounds': rates,
            'status': 'Post-hoc unweighted category diagnostic; not a new preregistered primary.'}
    return {'groups': groups, 'contrasts': contrasts, 'category_macro_diagnostic': category_macro,
            'unknown_cases': [r['id'] for r in rows if r['strict_success'] is None],
            'scope': 'Deterministic aggregation of consolidated saved evaluations.',
            'uncertainty': 'Joint bootstrap across 20 families with 10,000 saved draws and seed 20261210. The interval measures sensitivity to the family mix. It does not estimate repeatability.'}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', type=Path, default=ROOT/'results/lora-h5-v1/attempts-final.json')
    parser.add_argument('--draws', type=Path, default=ROOT/'results/lora-h5-v1/family-bootstrap-draws.json.gz')
    parser.add_argument('--output', type=Path, required=True, help='New output JSON; existing files are never overwritten')
    args = parser.parse_args(argv)
    if args.output.exists() or args.output.resolve() in (args.input.resolve(), args.draws.resolve()):
        raise FileExistsError('Choose a new analysis output; preserve inputs and previous versions')
    rows = read(args.input); families, draws = load_draws(args.draws, rows)
    result = summarize(rows, families, draws)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open('x', encoding='utf-8') as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
    print(json.dumps({'attempts': len(rows), 'groups': len(result['groups']),
                      'families': len(families), 'resamples': len(draws), 'model_calls': 0}))


if __name__ == '__main__':
    main()
