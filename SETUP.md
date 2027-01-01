# Setup

## Install

Git, [uv](https://docs.astral.sh/uv/getting-started/installation/) and Python 3.14. Common commands for Windows PowerShell and macOS Terminal:

```shell
git clone https://github.com/meomato/slm-agent-evaluation.git
cd slm-agent-evaluation
uv python install 3.14
uv sync --locked
```

Windows:

```powershell
New-Item -ItemType Directory -Force .local | Out-Null
Copy-Item config/local.toml.example .local/settings.toml
```

macOS:

```bash
mkdir -p .local
cp config/local.toml.example .local/settings.toml
```

## Analyze saved results

Before running `tools/verify_results.py`, download [calendar-evidence-v1.zip](https://github.com/meomato/slm-agent-evaluation/releases/download/calendar-evidence-v1/calendar-evidence-v1.zip) and save it as `results/calendar-evidence-v1.zip`.

```shell
uv run python tools/recompute_comparison.py --output .local/main.json
uv run python tools/analyze_lora_h5.py --output .local/h5.json
uv run python tools/summarize_runtime.py --output .local/runtime.json
uv run python tools/render_error_table.py --output .local/baseline-errors.md
uv run python tools/verify_results.py
uv run python -m unittest discover -s tests -q
```

The commands read the supplied final attempt tables. Use a new output filename to repeat a calculation. The evidence ZIP opens through its extracted `index.html`.

The [CI workflow](.github/workflows/offline-checks.yml) runs offline tests, result recomputation and archive checks on Linux, Windows and macOS for pushes and pull requests.

## Figures

SVG/PDF, both operating systems:

```shell
uv run --with reportlab==4.4.9 python tools/render_graphs.py --color-2b "#8a9a5b" --color-4b "#1c281e" --no-png --output-root .local/graph-preview
```

The renderer reads `tables-final.json`. `--set comparison` selects H1-H4; `--set lora` selects H5. Omit `--output-root` to update figures in `results/`.

<details>
<summary>PNG output</summary>

Install Node.js, then:

```shell
npm install --prefix .local/graph-node --no-save sharp@0.35.5
```

Windows:

```powershell
$graphNode = (Get-Command node).Source
uv run --with reportlab==4.4.9 python tools/render_graphs.py --node "$graphNode" --sharp-module .local/graph-node/node_modules/sharp --color-2b "#8a9a5b" --color-4b "#1c281e" --output-root .local/graph-preview
```

macOS:

```bash
uv run --with reportlab==4.4.9 python tools/render_graphs.py --node "$(command -v node)" --sharp-module .local/graph-node/node_modules/sharp --color-2b "#8a9a5b" --color-4b "#1c281e" --output-root .local/graph-preview
```

</details>

## Model experiments

| Workflow | Guide |
| --- | --- |
| Runtime, baseline, H1-H4 | [Model runs](docs/RUNS.md) |
| LoRA training, matched export, H5 | [LoRA](docs/LORA.md) |
