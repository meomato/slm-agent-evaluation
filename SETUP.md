# Setup

[Project home](README.md) · [Run a pilot](#run-a-pilot) · [Repository layout](README.md#repository-layout)

These instructions use paths relative to a repository checkout. Actual machine paths belong in ignored `.local/settings.toml`.

## Evaluator environment

The evaluator uses Python 3.14.3 and the existing uv lock file. From the repository root:

```powershell
uv sync --locked
```

This may download the specified Python/dependencies when they are not installed. In PyCharm, select the existing project interpreter at `.venv/Scripts/python.exe` on Windows. The evaluator currently uses the standard library only.

Keep `pyproject.toml`, `.python-version` and `uv.lock` in Git. Recreate the environment on another OS; do not copy a Windows `.venv` to Linux/macOS.

## Existing Hermes harness

Use a separate Hermes installation/environment. The pilot expects source revision:

```text
403e21026342e4fb5856fee10926213e10b9e678
```

For a new checkout, prepare the external source under ignored `.cache/hermes-agent`:

```powershell
git clone https://github.com/NousResearch/hermes-agent.git .cache/hermes-agent
git -C .cache/hermes-agent checkout --detach 403e21026342e4fb5856fee10926213e10b9e678
```

On Windows, the pinned source's installer supports separate installation and home paths:

```powershell
$projectRoot = (Get-Location).Path
powershell -NoProfile -ExecutionPolicy Bypass -File '.cache/hermes-agent/scripts/install.ps1' `
    -InstallDir (Join-Path $projectRoot '.cache/hermes-agent') `
    -HermesHome (Join-Path $projectRoot '.cache/hermes-home') `
    -Commit 403e21026342e4fb5856fee10926213e10b9e678 `
    -NonInteractive -SkipBrowser -SkipComputerUse
```

Run installation only when setting up a missing environment. Reuse an existing installation when it is already working. Other platforms need their supported installation method; record their runtime versions separately.

## Machine settings

For a fresh local workspace:

```powershell
New-Item -ItemType Directory -Path '.local' -Force | Out-Null
if (-not (Test-Path -LiteralPath '.local/settings.toml')) {
    Copy-Item -LiteralPath 'config/local.example.toml' -Destination '.local/settings.toml'
}
```

Edit `.local/settings.toml` for the actual server URL, Hermes paths and optional reported hardware conditions. Relative paths resolve from the repository root. The template is shared; the completed settings file is ignored.

Validate configuration without inference:

```powershell
& '.\.venv\Scripts\python.exe' '.\scripts\run_write_text_pilot.py' --check-config
```

This mode reads settings and checks paths. It does not start Hermes, query the model or create an experiment run.

## Model server

Run a local OpenAI-compatible API with the chosen GGUF artifact and tool-call support. The current route uses Bionic/LM Studio through Hermes provider `lmstudio`. Put its actual endpoint in the local settings file.

Configure context 8192 and the intended server loading conditions; then verify the effective runtime settings before comparisons. In the pinned Hermes revision, an explicit positive context has a below-64k exception for provider lmstudio. This behavior is version/provider specific; no harness code is patched to bypass a floor.

The source checkpoint is Qwen/Qwen3-4B-Instruct-2507. The inspected artifact is Unsloth GGUF Q4_K_M. The [pilot summary](results/pilot_summary.json) records its on-disk hash and outstanding runtime checks.

The following sections cover normal execution, outputs and basic CLI commands.

## Run a pilot

Normal execution starts local model inference.

1. Keep the configured server running with the selected model and load settings.
2. Select the evaluator's project interpreter in PyCharm.
3. Open [scripts/run_write_text_pilot.py](scripts/run_write_text_pilot.py).
4. Right-click -> Run. No normal-run arguments are needed.

Alternatively, from the checkout root:

```powershell
& '.\.venv\Scripts\python.exe' '.\scripts\run_write_text_pilot.py'
```

The launcher reads ignored local settings, checks the external Hermes revision, applies model/provider/context/budget settings, creates a fresh fixture and invokes the real harness. Each attempt gets its own directory under configured runs_dir. It then invokes the independent checker and attempts session export.

The local TOML file configures our launcher; Hermes has its own config.yaml in its home. Normal execution applies the relevant values through official Hermes config commands. --check-config only validates and does not apply or launch anything.

### Read a run

| File | Meaning |
| --- | --- |
| prompt.txt | Exact rendered user request |
| fixture/ | Agent's working copy |
| metadata.json | Requested/reported configuration and conditions |
| setup.log | Revision/configuration command output |
| events.jsonl | Live model/tool events |
| stderr.log | Hermes diagnostics |
| state-check.json | Independent file checks |
| checker-stderr.log | Checker diagnostics |
| session.jsonl | Official exported conversation and tool schemas |
| export.log | Export diagnostics |
| run-summary.json | Process outcomes before full review |
| review.json, when present | Separate later review, not automatically generated |

Inspect actual files and individual checks, then match the model-emitted tool-call ID to its executed result. The launcher's validated_pilot=false describes pending full review; a later review may confirm the functional path while leaving runtime recording incomplete.

JSONL is one JSON value per line. The exported session line contains a complete session object with a nested messages list, unlike event JSONL.

The pinned stream-json route rejects --run-budget. The launcher uses agent.run_budget_seconds=180 in configuration and --max-turns 6. The budget is not a guaranteed process-level timeout or gateway cancellation when a client stops.

## Basic Hermes commands

For the template installation paths in a Windows checkout:

```powershell
$projectRoot = (Get-Location).Path
$env:HERMES_HOME = Join-Path $projectRoot '.cache/hermes-home'
$hermes = Join-Path $env:HERMES_HOME 'bin/hermes.exe'
& $hermes --help
& $hermes chat --help
& $hermes config get model.provider
& $hermes config get model.default
& $hermes config get model.context_length
```

These inspect help/configuration; they do not generate model replies. Use the actual configured Hermes path if it differs from the template.

An interactive classic chat can be opened with:

```powershell
& $hermes chat --cli
```

Submitting chat messages invokes the model. Use the fixed Python launcher for scored dev attempts so fixture preparation, explicit file tools, limits and evidence capture are consistent. An interactive chat is not automatically equivalent to the recorded experiment.
