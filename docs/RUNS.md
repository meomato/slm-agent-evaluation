# Model runs

Run from the repository root after [project installation](../SETUP.md). These commands perform inference and create separate local evidence.

## Runtime installation: Windows and macOS

Install Bionic and enable its local server at `http://localhost:1235/v1`. Import the GGUFs in [config/models.toml](../config/models.toml), matching IDs, file paths and SHA-256. Native model-management endpoints are required.

```shell
git clone https://github.com/NousResearch/hermes-agent.git .cache/hermes-agent
git -C .cache/hermes-agent checkout 403e21026342e4fb5856fee10926213e10b9e678
```

Windows:

```powershell
$env:UV_TOOL_DIR = Join-Path (Get-Location) '.cache/hermes-tools'
$env:UV_TOOL_BIN_DIR = Join-Path (Get-Location) '.cache/hermes-home/bin'
uv tool install --python 3.14 .cache/hermes-agent
```

macOS:

```bash
UV_TOOL_DIR="$PWD/.cache/hermes-tools" UV_TOOL_BIN_DIR="$PWD/.cache/hermes-home/bin" uv tool install --python 3.14 .cache/hermes-agent
```

Set paths in `.local/settings.toml`. Apply [study.toml](../config/study.toml) in Bionic and acknowledge each model in `server_generation_profiles`.

```shell
uv run python -m calendar_study doctor
uv run python -m calendar_study validate
uv run python -m calendar_study probe
```

Recorded inference used Windows. macOS inference is unvalidated; Windows RAM and NVIDIA measurements do not transfer to Apple hardware.



## Fixed settings

| Setting | Value |
| --- | --- |
| Context / concurrency | 16384 / 1 |
| Turn budget | 8 steps, configured 240 seconds; separate 360-second client guard |
| Reasoning / compaction | Off |
| Temperature / top_p / top_k | .7 / .8 / 20 |
| min_p / repetition penalty / seed | 0 / 1 / 42 |
| Declared output cap | 1024 |

## Baseline: dev, review and 240 test attempts

```shell
uv run python scripts/run_dev.py --model qwen3.5-2b
uv run python scripts/run_dev.py --model qwen3.5-4b
```

Fill the generated `review.json` for each attempt, then apply it:

```shell
uv run python -m calendar_study review --run RUN_DIRECTORY
```

Complete `.local/baseline-review.json` from [the checklist](../config/freeze-review.example.json). Freeze the protocol before the integration launcher:

```shell
uv run python -m calendar_study freeze --review .local/baseline-review.json
uv run python tools/run_v2_dev.py --model qwen3.5-2b
uv run python tools/run_v2_dev.py --model qwen3.5-4b
```

Review all four integration probes per model, then:

```shell
uv run python scripts/run_test.py --model qwen3.5-2b --repeat 1
uv run python scripts/run_test.py --model qwen3.5-4b --repeat 1
```

Repeat with `--repeat 2` and `--repeat 3`. Keep completed failures; unfinished/duplicate attempts require inspection.



## H1-H4: six settings, 480 test attempts

Example for `direct`; repeat for `control`, `closed-control`, `closed-direct`, `state`, `report`:

```shell
uv run python tools/reproduce_study.py stage --phase confirmation --condition direct --name replica
uv run python tools/reproduce_study.py dev --phase confirmation --condition direct --name replica
uv run python tools/reproduce_study.py review --phase confirmation --condition direct --name replica --run RUN_DIRECTORY
uv run python tools/reproduce_study.py freeze --phase confirmation --condition direct --name replica --review .local/direct-review.json
uv run python tools/reproduce_study.py run --phase confirmation --condition direct --name replica
```

Review every dev attempt and complete a separate checklist for each setting. Add `question_pass` and `question_evidence` before each conditional reply; a wrong/missing question fails the step.

The launcher stages separate projects without overwriting prior evidence. A condition command runs a block. To reproduce the [paired schedule](../reproduction/execution-manifest-v1.json), invoke each row with `--model MODEL --task TASK`. Fixed replies follow state/completion gates; question correctness remains an offline review. Setup waits are separate from model-turn budgets.
