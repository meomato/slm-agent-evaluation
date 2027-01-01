# Small Language Models as Tool-Calling Agents

[![Offline checks](https://github.com/meomato/slm-agent-evaluation/actions/workflows/offline-checks.yml/badge.svg)](https://github.com/meomato/slm-agent-evaluation/actions/workflows/offline-checks.yml)

A study of Qwen3.5-2B and Qwen3.5-4B using tools in a fixed Hermes agent. The environment is a synthetic SQLite calendar with six MCP tools. Tasks cover single actions, dependent tool chains, clarification, revision, recovery and access boundaries.

Evaluation combined automated calendar checks with human review of the recorded actions and replies. AI assisted with annotation and consistency checks. [Evaluation methods](docs/METHODS.md#evaluation)

## Repository

```text
.
|-- calendar_study/       Calendar, MCP server, runner and grading
|-- config/               Protocol, model identities and settings templates
|-- tasks/                Task definitions and confirmation cases
|-- scripts/              Baseline launchers
|-- tools/                Analysis, reproduction and figure commands
|-- tests/                Offline tests and fixtures
|-- audits/               Hermes contract checks
|-- reproduction/         Training data, recipes and execution snapshots
|-- results/              Reviewed data, evidence and figures
|   |-- comparison-v1/    Baseline and H1-H4
|   `-- lora-h5-v1/       Matched LoRA evaluation
|-- docs/                 Design, results, methods and run guides
`-- SETUP.md              Installation, analysis and figures
```

## Documentation

| Read about | Document |
| --- | --- |
| Hypotheses, conditions and sample sizes | [Design](docs/HYPOTHESES.md) |
| Success, gains/regressions, errors and constraints | [Results](docs/RESULTS.md) |
| Run hours, tokens, training, export and hardware | [Time and resources](docs/RESOURCES.md) |
| Scoring rules and uncertainty | [Methods](docs/METHODS.md) |
| Model errors, recovery and reporting examples | [Error analysis](docs/REVIEW.md) |
| Task families and dataset splits | [Tasks](docs/TASKS.md) |
| Windows/macOS setup, analysis and figures | [Setup](SETUP.md) |
| Baseline and H1-H4 collection | [Model runs](docs/RUNS.md) |
| Training, matched export and H5 evaluation | [LoRA](docs/LORA.md) |

## Main figures

### Tool-use settings

On the same 40 calendar tasks, Qwen3.5-2B went from **16/40 (40%)** with the original tool-discovery setup (`Control`) to **27/40 (67.5%)** when all six tool schemas were provided upfront (`Direct`).

Qwen3.5-4B solved **31/40 (77.5%)** in both settings.

![Task success across the six settings](results/comparison-v1/success.png)

[Results](docs/RESULTS.md#h1-h4) | [Underlying data](results/comparison-v1/tables-final.json)

### Before and after LoRA

![Recorded token use and turn time before and after LoRA](results/lora-h5-v1/resources.png)

LoRA reduced recorded token use by **26.6% for 2B**; the paired interval for tokens after minus before is -7,592 to -2,707 per task. The 4B reduction was 6.7%, with an interval spanning zero. Both models gained 2 successes out of 40; their success-change intervals span zero. Mean turn time increased slightly for both models.

[Paired results and errors](docs/RESULTS.md#h5-before-and-after-lora) | [Underlying data](results/lora-h5-v1/tables-final.json)

## Data and reproduction

| Material | Location |
| --- | --- |
| Main case-level results | [720 reviewed attempts](results/comparison-v1/attempts-final.json) |
| LoRA case-level results | [160 reviewed attempts](results/lora-h5-v1/attempts-final.json) |
| Measured durations and resources | [Timing data](results/runtime-summary-final.json) |
| Sanitized main-study evidence | [Download ZIP](https://github.com/meomato/slm-agent-evaluation/releases/download/calendar-evidence-v1/calendar-evidence-v1.zip) · [SHA-256 and manifest](results/evidence-manifest.json) |
| H5 changed-pair evidence | [Download ZIP](https://raw.githubusercontent.com/meomato/slm-agent-evaluation/master/results/h5-evidence-v1.zip) · [Case selection and SHA-256](results/h5-evidence-manifest.json) |
| Training data and pinned recipe | [H5 materials](reproduction/h5/) |
| Condition sources and schedules | [Execution manifest](reproduction/execution-manifest-v1.json) |

Recompute from the supplied data on Windows or macOS:

```shell
uv sync --locked
uv run python tools/recompute_comparison.py --output .local/main.json
uv run python tools/analyze_lora_h5.py --output .local/h5.json
```
