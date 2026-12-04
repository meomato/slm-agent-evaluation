# SLM agent evaluation

Compare Qwen3.5-2B and Qwen3.5-4B inside one fixed existing Hermes Agent harness, using real file tools and independent evaluation.

Qwen is the model, Bionic/LM Studio serves it locally, and Hermes executes its tool calls. This repository prepares tasks, invokes Hermes and checks recorded outcomes; it does not implement a replacement agent.

## Current state

- All six dev cases now have paired reviewed trajectories at 16k: each model completes four of six tasks. One extra 2B write attempt is retained separately. Initial 8k results remain separate.
- Both models completed the 16k infrastructure controls. Both failed the control task for different reasons: 2B selected an ineligible record; 4B claimed a file write without executing it.
- Twelve held-out tasks and the relevant code/configuration are frozen. No held-out model evaluation has started.
- Requested sampling is manually acknowledged; effective backend sampling, exact runtime build and layer placement have recording limits.

## Start here

| Question | File |
| --- | --- |
| Install/configure, select a model or run from PyCharm | [SETUP.md](SETUP.md) |
| Understand design, scoring, metrics and limitations | [Methods](docs/METHODS.md) |
| Inspect the six development cases | [Dev scenarios](scenarios/README.md) |
| Inspect the twelve held-out tasks and evaluation rules | [Test suite](scenarios/test/README.md) |
| Inspect main model identity and file hashes | [models.toml](config/models.toml) |
| Inspect the frozen generation protocol | [generation.toml](config/generation.toml) |
| Verify test inputs/code/configuration have not changed | [protocol.lock.json](scenarios/test/protocol.lock.json) |

## Three entry points

| Script | Purpose |
| --- | --- |
| [run_pilot.py](scripts/run_pilot.py) | Run one named dev/test case; select with --scenario and --model |
| [run_test_suite.py](scripts/run_test_suite.py) | Run the fixed twelve-task pass for one model |
| [freeze_test_suite.py](scripts/freeze_test_suite.py) | Inspect/verify readiness and the protocol lock; does not invoke models |

The same case launcher supports all scenarios. PyCharm configurations supply arguments; separate per-scenario Python wrappers are unnecessary. Existing local configuration names are preserved.

## Project layout

| Directory | Contents |
| --- | --- |
| scripts/ | The three entry points plus runtime capture, dialogue and protocol helpers |
| checkers/ | Independent state/artifact/trace evaluation and snapshot helper |
| scenarios/dev/ | Six requests and pristine synthetic fixtures for development |
| scenarios/test/ | Twelve held-out task contracts/requests/fixtures, manifest and protocol lock |
| config/ | Shared model/generation settings and a portable local-settings template |
| tests/ | Offline tests of evaluator/protocol code; not model-evaluation scenarios |
| results/ | Reviewed, sanitized summaries; no raw sessions |
| docs/ | Experiment methods |

## Reviewed evidence

| Summary | Scope |
| --- | --- |
| [Initial setup](results/pilot_summary.json) | Earlier Qwen3-4B-Instruct-2507 route check; outside the main pair |
| [Write/read pilots](results/qwen35_pilot_summary.json) | Two main models, initial basic dev tasks |
| [Additional dev cases](results/dev_scenario_summary.json) | Reference, clarification, read/write and selection at 8k |
| [16k context controls](results/context_control_summary.json) | Infrastructure readiness and separately failed task outcomes |
| [Complete 16k dev matrix](results/dev_16k_summary.json) | Six cases per model, final-answer review and one explicitly retained extra attempt |

These are development observations, not held-out accuracy or a causal estimate of parameter-count effects.

## Git boundary

Commit source, synthetic task data, shared configuration/locks, generic English documentation and sanitized summaries.

Keep .local/ (real settings, personal plans/learning/history), .venv/, .cache/ (Hermes and raw runs), .idea/, credentials and weights local. See [.gitignore](.gitignore). Recreate environments on another machine; do not copy installed environments.

Normal Run sends requests to the configured model. --check-config and offline unit tests do not. This repository is prepared for review; publication and commits are operator actions.
