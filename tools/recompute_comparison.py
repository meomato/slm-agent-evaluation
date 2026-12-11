"""Recompute the main comparison from public reviewed rows; no model access."""
import argparse
import json
import math
from pathlib import Path
import random
import statistics
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.analyze_results import summarize, compute_contrasts, tally


def baseline_repetition(rows):
    result = {'definition': 'Finite-sample combinatorial estimates averaged per task, n=3; uncertainty bounds from unresolved labels. Descriptive observed repeat behavior, not proof of IID sampling under the fixed declared seed. Not within-run tool retry ordinals; no confirmation pass@2/pass^2 from n=1.', 'models': {}}
    for model in ('qwen3.5-2b', 'qwen3.5-4b'):
        selected = [r for r in rows if r['stage'] == 'baseline' and r['model'] == model]
        tasks = sorted({r['task'] for r in selected})
        metrics = {}
        per_task = []
        for metric in ('strict_success', 'eventual_goal_success'):
            counts = []
            for task in tasks:
                attempts = sorted((r for r in selected if r['task'] == task), key=lambda r: r['repeat'])
                if [r['repeat'] for r in attempts] != [1, 2, 3]:
                    raise ValueError('Baseline needs exactly three repeats per task')
                values = [r[metric] for r in attempts]
                lo = sum(v is True for v in values)
                hi = lo+sum(v is None for v in values)
                counts.append((lo, hi))
                if metric == 'strict_success':
                    per_task.append({'task': task, 'outcomes': values, 'success_count_bounds': [lo, hi]})
            summary = {}
            for k in (1, 2, 3):
                summary['pass_at_'+str(k)] = [statistics.mean(1-math.comb(3-c[i], k)/math.comb(3, k) for c in counts) for i in (0, 1)]
                summary['pass_all_'+str(k)] = [statistics.mean(math.comb(c[i], k)/math.comb(3, k) for c in counts) for i in (0, 1)]
            metrics[metric] = summary
        result['models'][model] = {'tasks': len(tasks), 'sampled_trials_per_task': 3,
                                    'metrics': metrics, 'per_task': per_task}
    return result


def recompute(rows, plan):
    keys = [(r['stage'], r['model'], r['condition'], r['task'], r['repeat']) for r in rows]
    if len(rows) != 720 or len(set(keys)) != 720:
        raise ValueError('Expected 720 unique reviewed test attempts')
    uncertainty = plan['uncertainty']
    rng = random.Random(uncertainty['seed'])
    draws = [rng.choices(range(20), k=20) for _ in range(uncertainty['bootstrap_resamples'])]
    effects, interactions, costs, models = compute_contrasts(rows, draws)
    return {'totals': {s: tally(r['strict_success'] for r in rows if r['stage'] == s)
                       for s in ('baseline', 'confirmation')},
            'groups': summarize(rows, draws), 'paired_effects': effects,
            'interaction': interactions, 'paired_costs': costs, 'matched_model_effects': models,
            'baseline_repetition': baseline_repetition(rows),
            'bootstrap': uncertainty,
            'label_provenance': 'Aggregated saved final evaluations; no new semantic ratings.',
            'model_calls': 0}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--attempts', type=Path, default=ROOT/'results/comparison-v1/attempts-final.json')
    parser.add_argument('--plan', type=Path, default=ROOT/'reproduction/main/analysis-plan-v1.json')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError('Choose a new output file; previous results are preserved')
    rows = json.loads(args.attempts.read_text(encoding='utf-8'))['attempts']
    plan = json.loads(args.plan.read_text(encoding='utf-8'))
    print('Recomputing 720 reviewed attempts and 10,000 family resamples.', flush=True)
    result = recompute(rows, plan)
    result['label_provenance'] = json.loads(args.attempts.read_text(encoding='utf-8')).get('label_provenance', result['label_provenance'])
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open('x', encoding='utf-8') as handle:
        json.dump(result, handle, ensure_ascii=False, indent=2, allow_nan=False)
        handle.write('\n')
    print(json.dumps({'output': str(args.output), 'attempts': len(rows), 'model_calls': 0}))


if __name__ == '__main__':
    main()
