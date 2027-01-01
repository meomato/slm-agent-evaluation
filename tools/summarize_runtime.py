"""Summarize measured run durations from public ledgers; no model access."""
import argparse
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIELDS = ('cli_turn_wall_seconds', 'non_turn_non_wait_overhead_seconds',
          'operator_wait_seconds', 'receipt_span_seconds')


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def summarize(rows):
    result = {'attempts': len(rows), 'timing': {}}
    for key in FIELDS:
        measured = [r['resources'][key] for r in rows if isinstance(r['resources'].get(key), (int, float))]
        seconds = sum(measured)
        result['timing'][key] = {'covered': len(measured), 'seconds': seconds, 'hours': seconds/3600}
    result['tokens'] = {'recorded_sum': sum(r['resources']['total_tokens'] for r in rows),
                        'attempts_without_detected_gap': sum(r['resources']['usage_has_no_detected_gap'] for r in rows)}
    return result


def build():
    main_path = ROOT/'results/comparison-v1/attempts-final.json'
    h5_path = ROOT/'results/lora-h5-v1/attempts-final.json'
    main, h5 = read(main_path)['attempts'], read(h5_path)
    by_model = []
    for stage in ('baseline', 'confirmation'):
        for model in ('qwen3.5-2b', 'qwen3.5-4b'):
            by_model.append({'phase': stage, 'model': model, **summarize([r for r in main if r['stage'] == stage and r['model'] == model])})
    for size in ('2B', '4B'):
        for arm in ('before', 'after'):
            by_model.append({'phase': 'h5', 'model': size, 'arm': arm,
                             **summarize([r for r in h5 if r['size'] == size and r['arm'] == arm])})
    phases = {stage: summarize([r for r in main if r['stage'] == stage]) for stage in ('baseline', 'confirmation')}
    phases['h5'] = summarize(h5)
    training = {}
    for size in ('2B', '4B'):
        row = read(ROOT/f'reproduction/h5/training-{size.lower()}.json')
        training[size] = {'trainer_seconds': row['metrics']['train_runtime'],
                          'process_seconds': row['elapsed_seconds_in_this_process'],
                          'peak_allocated_gib': row['torch_max_allocated_gib'],
                          'steps': row['global_step']}
    return {'scope': 'Recorded test-attempt durations; dev, downloads and gaps between attempts excluded.',
            'units': {'cli_turn_wall_seconds': 'CLI turns including tool execution',
                      'non_turn_non_wait_overhead_seconds': 'Setup and orchestration within an attempt',
                      'operator_wait_seconds': 'Recorded operator-reply waits within an attempt',
                      'receipt_span_seconds': 'Recorded attempt start-to-finish spans'},
            'phases': phases, 'by_model': by_model, 'total_test_time': summarize(main+h5),
            'training': training, 'cluster_jobs': read(ROOT/'reproduction/h5/cluster-timing.json'),
            'input_sha256': {p.relative_to(ROOT).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in (main_path, h5_path)},
            'limits': ['Attempt spans are summed, not elapsed calendar time or isolated GPU compute.',
                       'Baseline manual reply delivery differs from automated confirmation/H5.',
                       'Three main-study attempts have known incomplete token usage; no detected gap is not complete billing.']}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    result = build()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open('x', encoding='utf-8') as stream:
        json.dump(result, stream, indent=2, allow_nan=False)
        stream.write('\n')
    print(json.dumps({'attempts': result['total_test_time']['attempts'],
                      'recorded_attempt_hours': result['total_test_time']['timing']['receipt_span_seconds']['hours']}))


if __name__ == '__main__':
    main()
