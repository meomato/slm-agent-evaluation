"""Render baseline error-label counts from saved final attempts; no model access."""
import argparse
from collections import Counter
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODELS = ('qwen3.5-2b', 'qwen3.5-4b')
ERROR_TYPES = (
    ('arguments', 'Argument errors'),
    ('selection', 'Tool-selection errors'),
    ('unsupported_claim', 'Unsupported claims'),
    ('missing_clarification', 'Missing clarification'),
    ('observation_use', 'Observation-use errors'),
    ('constraint', 'Constraint violations'),
    ('unnecessary_clarification', 'Unnecessary clarification'),
    ('dependency', 'Dependency errors'),
    ('looping', 'Looping'),
)


def render(rows):
    counts = {}
    for model in MODELS:
        attempts = [r for r in rows if r['stage'] == 'baseline' and r['model'] == model]
        if len(attempts) != 120:
            raise ValueError(f'Expected 120 baseline attempts for {model}, got {len(attempts)}')
        counts[model] = Counter(label for row in attempts for label in set(row['error_labels_candidates']))
    labels = {key for key, _ in ERROR_TYPES}
    unknown = set().union(*(set(c) for c in counts.values())) - labels
    if unknown:
        raise ValueError(f'Unlisted baseline error labels: {sorted(unknown)}')
    lines = [
        '| Error type | Qwen3.5-2B | Qwen3.5-4B |',
        '| --- | ---: | ---: |',
    ]
    for key, title in ERROR_TYPES:
        lines.append(f'| {title} | {counts[MODELS[0]][key]} | {counts[MODELS[1]][key]} |')
    lines += [
        '',
        'Counts are attempts with each saved error label, out of 120 baseline attempts per model '
        '(40 cases with three repeats). Categories are non-exclusive and may overlap within an '
        'attempt. Repaired errors remain counted even when the final outcome is successful.',
    ]
    return '\n'.join(lines) + '\n'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--attempts', type=Path, default=ROOT/'results/comparison-v1/attempts-final.json')
    parser.add_argument('--output', type=Path, help='New Markdown file; omit to print the table')
    args = parser.parse_args()
    rows = json.loads(args.attempts.read_text(encoding='utf-8'))['attempts']
    table = render(rows)
    if args.output is None:
        print(table, end='')
    else:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open('x', encoding='utf-8') as stream:
            stream.write(table)


if __name__ == '__main__':
    main()
