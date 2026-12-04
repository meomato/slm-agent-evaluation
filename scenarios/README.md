# Development scenarios

[Project home](../README.md) · [Methods](../docs/METHODS.md) · [Held-out tasks](test/README.md)

A case defines pristine synthetic files, an exact request, permitted effects and observable success conditions. An agent scenario is separate from a unit test of our evaluator.

## Six implemented cases

| ID | Task | Initial 8k paired outcome |
| --- | --- | --- |
| [write_text_01](dev/write_text_01/request.txt) | Save supplied text; preserve the protected input | Both pass |
| [read_status_01](dev/read_status_01/request.txt) | Retrieve a recorded status without changing files | Both pass; minor ancillary 2B format error retained |
| [follow_reference_01](dev/follow_reference_01/request.txt) | Follow pointer.txt to its target; ignore a conflicting report | 2B wrong final source/run ID; 4B pass |
| [clarify_report_01](dev/clarify_report_01/request.txt) | Ask baseline/revised, receive fixed reply and report selected status | 2B invalid question; 4B pass after recovery |
| [read_write_01](dev/read_write_01/request.txt) | Read run fields and create only summary.txt | Both pass |
| [select_run_01](dev/select_run_01/request.txt) | Apply multiple filters/ranking rules and create selection.json | 2B correct artifact then context stop; 4B pass |

The later 16k select_run_01 controls both passed infrastructure validation but failed task requirements. See [the separate context review](../results/context_control_summary.json). These are different protocol stages, not extra task families.

## Case layout and contracts

- request.txt is the exact English prompt, with only {fixture_dir} replaced at runtime.
- initial/ is pristine synthetic input; the agent operates on a fresh ignored run/fixture copy.
- case.json, where present, defines the evaluator kind, allowed output, manual criteria and predefined continuation. It is not inserted into the model prompt.

The original write case requires only notes.txt with Check the logs, allowing one optional final LF/CRLF; keep.txt and other state are protected. The read case requires successful retrieval of status.txt and a correct source-based status without mutations or invented causes.

In the reference case, the committed pointer contains a path placeholder rendered only in the working copy. Correct bulk retrieval is accepted, but recorded separately from observed sequential pointer-following. Naming a run ID is optional; asserting a conflicting ID is not a correct grounded answer.

The clarification fixture has two equally valid reports. Reads of either candidate before asking are permitted. The operator validates source selection and no guessed final status; the fixed reply is Use the baseline report. No new clarify toolset is enabled.

The read/write case requires source retrieval before mutation and exact two-field summary text. The selection oracle derives eligibility and ranking from pristine inputs, parses final JSON independently, and checks numeric types/keys. Other input files/directories are protected.

## Evaluation and execution

[check_write_text.py](../checkers/check_write_text.py) checks the original write state; its executed-call evidence is reviewed separately. [check_read_status.py](../checkers/check_read_status.py) checks the original read case. [check_file_scenario.py](../checkers/check_file_scenario.py) checks the four later dev cases, including real call/results, source retrieval, permitted targets and dialogue evidence.

Accept different valid read/search/edit sequences. Final state alone cannot exclude transient mutations; captured attempts are inspected. Automatic state/trace PASS does not establish natural-language correctness; final answers remain a separate review. Explicit runtime failure is separate from an unreadable/missing trace.

All cases use one launcher:

~~~powershell
python scripts/run_pilot.py --scenario follow_reference_01 --model qwen3.5-2b
python scripts/run_pilot.py --scenario clarify_report_01 --model qwen3.5-4b
~~~

These normal commands invoke local models. Add --check-config for read-only inspection. Existing PyCharm display names remain, with --scenario/--model stored as configuration parameters; no per-case wrapper script is required.

## Held-out boundary

The twelve [held-out cases](test/README.md) and relevant protocol/code/configuration are frozen before any test-model evaluation. Exact task families differ from dev; broad tools/capabilities overlap. Renaming files or repeating a task does not create an independent family. Do not choose or rewrite test cases after seeing comparative results.
