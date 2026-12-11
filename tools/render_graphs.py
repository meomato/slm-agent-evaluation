"""Redraw saved comparison/H5 figures with a custom two-model palette.

The launcher uses stdlib; drawing uses an existing ReportLab Python runtime and
optional existing Node/Sharp for PNG. No packages, models or reports are created.
Machine-specific runtime paths belong in ignored .local/graphics-runtime.json.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_RUNTIME = ROOT/'.local/graphics-runtime.json'


def hex_color(value):
    if not re.fullmatch(r'#[0-9a-fA-F]{6}', value):
        raise argparse.ArgumentTypeError('Use a six-digit HEX color, for example "#2563eb"')
    return value.lower()


def load_runtime(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig')) if Path(path).exists() else {}


def reportlab_python(explicit, configured):
    candidates = [explicit] if explicit else [sys.executable, configured.get('python')]
    for candidate in dict.fromkeys(str(p) for p in candidates if p):
        if not Path(candidate).is_file():
            continue
        check = subprocess.run([candidate, '-c', 'import reportlab'], capture_output=True, timeout=20)
        if check.returncode == 0:
            return candidate
    raise RuntimeError('No existing ReportLab runtime found. Supply --python or configure .local/graphics-runtime.json; this command installs nothing.')


def worker(args):
    sys.path.insert(0, str(ROOT))
    from tools import render_comparison, render_lora_h5
    requested = ('comparison', 'lora') if args.which == 'all' else (args.which,)
    figures = []
    for name in requested:
        folder = ('comparison-v1' if name == 'comparison' else 'lora-h5-v1')
        output = args.output_root/folder if args.output_root is not None else ROOT/'results'/folder
        renderer = render_comparison if name == 'comparison' else render_lora_h5
        figures.extend(renderer.render(args.color_2b, args.color_4b, output))
    return {'svg_files': [str(p.resolve()) for p in figures],
            'pdf_files': [str(p.with_suffix('.pdf').resolve()) for p in figures]}


def input_hashes(which):
    paths = []
    if which in ('all', 'comparison'):
        paths.append(ROOT/'results/comparison-v1/tables-final.json')
    if which in ('all', 'lora'):
        paths.extend([ROOT/'results/lora-h5-v1/tables-final.json', ROOT/'results/lora-h5-v1/attempts-final.json'])
    return {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}


def retry_file_operation(operation):
    """Allow a short-lived Windows file scan to release a generated file."""
    for delay in (.1, .2, .4, .8, 1.6, None):
        try:
            return operation()
        except OSError as error:
            if getattr(error, 'winerror', None) not in (32, 33) or delay is None:
                raise
            time.sleep(delay)


def publish_figures(rendered, staging, destination, include_png):
    """Check every destination, then replace each figure using a nearby temp file."""
    sources = [Path(p) for key in ('svg_files', 'pdf_files') for p in rendered[key]]
    if include_png:
        sources.extend(Path(p).with_suffix('.png') for p in rendered['svg_files'])
    pairs = [(source, destination/source.relative_to(staging)) for source in sources]
    pending = []
    target = destination
    try:
        # Opening without truncation catches existing locks before replacing figures.
        for _, target in pairs:
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.exists():
                with target.open('r+b'):
                    pass
        for source, target in pairs:
            with tempfile.NamedTemporaryFile(dir=target.parent, prefix='.'+target.name+'.',
                                             suffix='.tmp', delete=False) as handle:
                pending.append((Path(handle.name), target))
                handle.write(source.read_bytes())
        for temporary, target in pending:
            retry_file_operation(lambda: os.replace(temporary, target))
    except PermissionError as error:
        raise RuntimeError(f'Cannot write figure: {target}. Close apps using this file, '
                           'or use --output-root .local/graph-preview.') from error
    finally:
        for temporary, _ in pending:
            try:
                retry_file_operation(lambda: temporary.unlink(missing_ok=True))
            except OSError:
                # Cleanup must not hide the destination error that needs fixing.
                print(f'Could not remove temporary figure: {temporary}', file=sys.stderr)
    return [destination/Path(p).relative_to(staging) for p in rendered['svg_files']]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--set', dest='which', choices=['all', 'comparison', 'lora'], default='all')
    parser.add_argument('--color-2b', type=hex_color, default='#15803d')
    parser.add_argument('--color-4b', type=hex_color, default='#dc2626')
    parser.add_argument('--output-root', type=Path, help='Optional preview directory; default replaces existing figure files under results/')
    parser.add_argument('--runtime-config', type=Path, default=DEFAULT_RUNTIME)
    parser.add_argument('--python', type=Path, help='Existing Python executable containing ReportLab')
    parser.add_argument('--node', type=Path, help='Existing Node executable for PNG conversion')
    parser.add_argument('--sharp-module', type=Path, help='Existing Sharp module directory')
    parser.add_argument('--no-png', action='store_true', help='Write only SVG and PDF')
    parser.add_argument('--_worker', action='store_true', help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args._worker:
        print(json.dumps(worker(args))); return
    before = input_hashes(args.which)
    config = load_runtime(args.runtime_config)
    python = reportlab_python(args.python, config)
    node = args.node or config.get('node')
    sharp = args.sharp_module or config.get('sharp_module')
    if not args.no_png and (not node or not sharp or not Path(node).is_file() or not Path(sharp).exists()):
        raise RuntimeError('PNG needs an existing Node/Sharp runtime. Configure it or pass --no-png. No packages are installed.')
    command = [str(python), str(Path(__file__).resolve()), '--_worker', '--set', args.which,
               '--color-2b', args.color_2b, '--color-4b', args.color_4b]
    with tempfile.TemporaryDirectory(prefix='nlp-graphs-') as temporary:
        staging = Path(temporary).resolve()
        command.extend(['--output-root', str(staging)])
        result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, encoding='utf-8',
                                env={**os.environ, 'PYTHONIOENCODING': 'utf-8'})
        if result.returncode:
            raise RuntimeError('Figure rendering failed: '+result.stderr.strip().splitlines()[-1])
        rendered = json.loads(result.stdout)
        if not args.no_png:
            raster = subprocess.run([str(node), str(ROOT/'tools/rasterize_graphs.cjs'), str(sharp), *rendered['svg_files']],
                                   cwd=ROOT, capture_output=True, text=True, encoding='utf-8')
            if raster.returncode:
                raise RuntimeError('PNG conversion failed: '+raster.stderr.strip())
        if input_hashes(args.which) != before:
            raise RuntimeError('Analysis input changed during figure rendering')
        destination = args.output_root.resolve() if args.output_root else ROOT/'results'
        published = publish_figures(rendered, staging, destination, not args.no_png)
    print(json.dumps({'figures': len(published), 'formats': ['SVG', 'PDF']+([] if args.no_png else ['PNG']),
                      'color_2b': args.color_2b, 'color_4b': args.color_4b, 'output_directories': sorted({str(p.parent) for p in published}),
                      'model_calls': 0, 'analysis_data_changed': False}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    try:
        main()
    except (OSError, RuntimeError) as error:
        print(f'Error: {error}', file=sys.stderr)
        raise SystemExit(1)
