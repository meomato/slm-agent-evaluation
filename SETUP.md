# Setup and execution

[Project home](README.md) · [Methods](docs/METHODS.md) · [Dev cases](scenarios/README.md) · [Test suite](scenarios/test/README.md)

Paths below are relative to the checkout. Actual machine paths belong only in ignored .local/settings.toml. Reuse an existing working installation.

## 1. Evaluator environment

The evaluator uses Python 3.14.3, uv and the standard library. On a new machine:

~~~powershell
uv sync --locked
~~~

This can download missing Python/dependencies. In PyCharm select .venv/Scripts/python.exe on Windows. Keep pyproject.toml, .python-version and uv.lock in Git; recreate the environment on another OS.

## 2. External Hermes installation

Hermes Agent is a separate third-party runtime, not this evaluator's .venv. The required revision is 403e21026342e4fb5856fee10926213e10b9e678. For a missing installation only:

~~~powershell
git clone https://github.com/NousResearch/hermes-agent.git .cache/hermes-agent
git -C .cache/hermes-agent checkout --detach 403e21026342e4fb5856fee10926213e10b9e678

$projectRoot = (Get-Location).Path
powershell -NoProfile -ExecutionPolicy Bypass -File '.cache/hermes-agent/scripts/install.ps1' `
    -InstallDir (Join-Path $projectRoot '.cache/hermes-agent') `
    -HermesHome (Join-Path $projectRoot '.cache/hermes-home') `
    -Commit 403e21026342e4fb5856fee10926213e10b9e678 `
    -NonInteractive -SkipBrowser -SkipComputerUse
~~~

Other platforms require the pin's supported installation method and a separately validated runtime. A Windows installation or .venv is not portable by copying directories. Personal installation troubleshooting/history stays in .local/.

## 3. Local settings and models

For a fresh workspace, copy the template without replacing an existing configuration:

~~~powershell
New-Item -ItemType Directory -Path '.local' -Force | Out-Null
if (-not (Test-Path -LiteralPath '.local/settings.toml')) {
    Copy-Item -LiteralPath 'config/local.example.toml' -Destination '.local/settings.toml'
}
~~~

Set the actual server URL, models directory, Hermes paths and runs directory there. Relative paths resolve from the project root.

The main pair is Qwen/Qwen3.5-2B and Qwen/Qwen3.5-4B, Unsloth GGUF Q4_K_M. [models.toml](config/models.toml) records API IDs, relative artifact paths, sizes and on-disk hashes. Downloaded weights stay outside Git. The earlier 2507 checkpoint is setup evidence, not a third main model.

Start Bionic/LM Studio's local API and use Hermes provider lmstudio. The observed local endpoint is http://localhost:1235/v1. In this exact Hermes pin/provider an explicit positive context has a below-64k exception; this is not a universal llama.cpp rule and no harness code is patched.

## 4. Shared protocol

[config/generation.toml](config/generation.toml) defines slm-qwen35-context16k-v2:

| Setting | Requested value |
| --- | --- |
| Context / concurrent predictions | 16384 / 1 |
| Reasoning | none |
| Temperature / top_p / top_k | 0.7 / 0.8 / 20 |
| min_p / repeat penalty / seed | 0 / 1 / 42 |
| Server response cap | 1024 |
| Agent rounds / runtime budget per user turn | 6 / 180 seconds |
| External user turns | One normally; at most two for fixed clarification |

Apply sampling values to each model's Bionic defaults before acknowledging them:

~~~toml
[server_generation_profiles]
"qwen3.5-2b" = "slm-qwen35-context16k-v2"
"qwen3.5-4b" = "slm-qwen35-context16k-v2"
~~~

Do not acknowledge unapplied settings. The existing workstation acknowledgements were carried forward from v1 only because sampling did not change. Sampling is not injected by this Hermes route and effective backend sampling remains unverified. Reasoning is explicitly requested as none in captured payloads; a reasoning-budget widget alone does not establish that.

With auto_switch_model=true, normal Run hashes the selected GGUF, reuses a matching instance or unloads/reloads only project models, requests the configured context and verifies native context/concurrency. Unrelated loaded LLMs cause a refusal before unload. Loading is separate from task timing; no weights are downloaded and no fallback model is chosen. See the [official load API](https://lmstudio.ai/docs/developer/rest/load).

Both models completed observed 16k infrastructure controls on the local RTX 3070. Their task failures are retained in [the review](results/context_control_summary.json). This does not guarantee every possible history fits. A different measurement platform requires documented dev validation before comparable test measurements.

## 5. Capture prepared requests

The pin reads dump flags from the shared gateway process, so a fresh profile's flag alone is insufficient. For a new installation, enable private file logging in the project default home, then restart its owner once while no task is active:

~~~powershell
$env:HERMES_HOME = Join-Path (Get-Location).Path '.cache/hermes-home'
$hermes = Join-Path $env:HERMES_HOME 'bin/hermes.exe'
& $hermes config set HERMES_DUMP_REQUESTS true
& $hermes config set HERMES_DUMP_REQUEST_STDOUT false
& $hermes gateway restart
~~~

These dumps cover profiles served by that project gateway and remain private. They are redacted prepared bodies before SDK transport, not raw HTTP packets. Keep the existing multiplex topology; do not replace it with a deprecated standalone route.

## 6. Run from PyCharm or the CLI

Local PyCharm configurations are ignored by Git. Each dev configuration now uses scripts/run_pilot.py with explicit scenario/model arguments; familiar display names remain. On a new checkout create a Python configuration with:

- script: scripts/run_pilot.py;
- working directory: the project root;
- interpreter: the evaluator .venv;
- parameters such as --scenario read_status_01 --model qwen3.5-2b.

Equivalent commands from an activated environment:

~~~powershell
python scripts/run_pilot.py --scenario read_status_01 --model qwen3.5-2b --check-config
python scripts/run_pilot.py --scenario read_status_01 --model qwen3.5-4b --check-server
python scripts/run_pilot.py --scenario read_status_01 --model qwen3.5-2b
~~~

--check-config performs no network request/subprocess/model action. --check-server only reads native metadata. A normal call sends model requests. --prepare-model loads/switches the selected model only, without creating a fixture/profile or task.

Each task uses a fresh official profile, new session and disposable fixture; memory and auxiliary title generation are disabled. The same pinned file tools remain enabled. The launcher exports the complete session before running its checker.

The pinned stream-json route rejects --run-budget; the launcher sets agent.run_budget_seconds in configuration. This budget is not a guaranteed process-level timeout or gateway cancellation when a client stops.

## 7. Frozen test pass

The twelve tasks and relevant runtime/evaluator/config files are already frozen in [protocol.lock.json](scenarios/test/protocol.lock.json). No test model evaluation has started. The infrastructure gate accepts a complete independently reviewed control even if the model's task answer is wrong.

The current lock is still valid after entry-point/document cleanup: only unused wrappers and non-scoring documentation were reorganized. Frozen requests, inputs, scoring code, harness and protocol are unchanged.

Use Test suite 2B and Test suite 4B, or:

~~~powershell
python scripts/run_test_suite.py --model qwen3.5-2b --check-config
python scripts/run_test_suite.py --model qwen3.5-2b
python scripts/run_test_suite.py --model qwen3.5-4b
~~~

Each normal command starts one twelve-task pass. The two preference questions pause for operator yes/no; the script sends only the predefined reply via the same session's official --resume. A first-turn output mutation in those test cases fails the delivery condition. Read [the test instructions](scenarios/test/README.md) before running.

The suite retains task failures and stops on setup/protocol/evidence gaps. Existing primary attempts cannot be silently replaced. Preserve logs and plan recovery if necessary.

To inspect the already frozen protocol without inference:

~~~powershell
python scripts/freeze_test_suite.py
~~~

Do not edit covered files after observing test results. A justified correction requires a documented new version and comparable reruns, not deletion of failures.

## 8. Read outputs and run offline checks

Full private task directories contain:

| Artifact | Meaning |
| --- | --- |
| prompt.txt, fixture/ | Actual request and agent's working files |
| metadata.json, generation-profile.json | Requested/reported conditions and frozen protocol identity |
| events.jsonl, session.jsonl | Live events and official complete exported session |
| requests/, request-capture.json | Prepared request bodies, schemas and explicit fields |
| server-before.json, server-after.json | Native loaded-model metadata |
| memory-samples.jsonl, memory-summary.json | Whole-device/system sampled usage, including other processes |
| state-check.json, run-summary.json | Automatic checks and process outcomes |
| review.json, when present | Separate later independent and semantic review |
| turn-01/, turn-02/, continuation.json | Dialogue turns, operator decision and delivery evidence |

JSONL contains one JSON value per line. A session export line contains the nested complete messages list. Raw validated_pilot=false or manual_review=pending is not rewritten when a later review is saved.

Automatic exit 0 does not establish semantic success; 1 is an observed check/execution failure, 2 a protocol/evidence problem. Inspect the emitted call, matching executed result, actual state and final answer. A correct artifact can coexist with runtime failure; a success claim can lack a real write.

Offline evaluator controls send no model requests:

~~~powershell
python -m unittest discover -s tests -v
~~~

For help/config inspection of the installed Hermes, use the $hermes variable above with --help, chat --help or config get model.provider/model.default/model.context_length. An interactive chat ($hermes chat --cli) uses inference when messages are submitted and is not automatically equivalent to a scored task.
