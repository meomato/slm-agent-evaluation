# SLM agent evaluation

A small reproducible study of pretrained instruction-tuned language models inside one fixed existing agent harness.

The current dev pilot uses Qwen3-4B-Instruct-2507 GGUF Q4_K_M. One real file-tool task has passed independent state and call-linkage checks. Full experiment instrumentation and the two-model comparison remain incomplete.

## What Hermes Agent does

Hermes Agent is the existing orchestration program: it sends instructions and tool schemas to a model, executes structured tool calls using its built-in tools, passes results back to the model and stores the conversation.

Qwen is the model. Bionic serves it through a local API. Our Python launcher prepares inputs, invokes the installed Hermes executable and saves/checks results. The source does not implement a replacement agent loop.

```text
launcher -> Hermes Agent -> local API -> Qwen
                |
         built-in file tool
                |
         disposable fixture -> independent checker
```

## Navigate

| Task | Open |
| --- | --- |
| Install/configure, run, or inspect basic Hermes commands | [SETUP.md](SETUP.md) |
| Read experiment design, metrics and current limits | [Methods](docs/METHODS.md) |
| Read tasks and reset inputs | [Scenarios](scenarios/README.md) |
| Read full draft scenario contracts | [Scenario specifications](scenarios/SCENARIO_DRAFTS.md) |
| Inspect the reviewed functional finding | [Sanitized pilot summary](results/pilot_summary.json) |

## Repository layout

| Location | Role |
| --- | --- |
| [scripts/run_write_text_pilot.py](scripts/run_write_text_pilot.py) | Prepare a unique working copy, invoke Hermes, save evidence, run checker and export session |
| [checkers/snapshot.py](checkers/snapshot.py) | Read relative file paths and their bytes into a dictionary |
| [checkers/check_write_text.py](checkers/check_write_text.py) | Compare reference/result files against the write-task conditions |
| `scenarios/` | Requests, small initial fixtures and contracts |
| `results/` | Small sanitized summaries |
| [config/local.example.toml](config/local.example.toml) | Portable machine-settings template |
| `pyproject.toml`, `.python-version`, `uv.lock` | Evaluator environment specification |

## Shared and local files

**Intended for Git:** source, fixtures, generic docs, dependency specifications, the settings template and sanitized summaries.

**Ignored:** `.local/` (actual settings, personal plans/learning/history), `.venv/`, `.cache/`, IDE state, credentials, weights and raw traces. The actual machine configuration is `.local/settings.toml`; relative paths resolve from the checkout root.

Versions and lock files belong in Git so another machine can recreate the evaluator. Installed environments and absolute machine paths stay local. Ignore rules are in [.gitignore](.gitignore); explanatory Markdown files do not control Git.

Before committing, inspect `git status --short` and `git diff --cached --stat`. Ignore rules do not remove files already in the index. Raw sessions can contain machine paths and inputs; only reviewed summaries are shared here.

Opening an existing result does not run inference. Running the Python launcher without `--check-config` sends requests to the configured model. Project code and shared documentation are in English.
