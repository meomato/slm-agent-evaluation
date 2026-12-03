# Scenario drafts and checking specifications

[Scenarios index](README.md) · [Methods](../docs/METHODS.md) · [Pilot summary](../results/pilot_summary.json)

These are development specifications, not a frozen test set. Only write_text_01 has an implemented fixture and an observed functional pilot. Other families remain drafts.

Compare pretrained instruction-tuned SLMs in one existing fixed Hermes harness. Use real tools, preserve full logical traces and independently check outcomes. A first observable failure does not establish its underlying cause.

## Scenario, call, and test

- A scenario describes starting data, a user request, and the desired result.
- A tool call is one action within it.
- A test adds explicit checks of state and relevant events. A claim of completion alone is insufficient.

The official [file tool source](https://github.com/NousResearch/hermes-agent/blob/main/tools/file_tools.py) exposes `write_file(path, content)` and `read_file(path, offset?, limit?)`; `search_files` is another available file tool. These names replace the earlier fictional examples. Capture the full actual schemas and enabled tools from the pinned version before running experiments; `main` can change.

## Template

```text
id:
status: dev draft
family: underlying task template
category: one_call / dependent_calls / clarification / requirement_change
initial_state: complete objects, paths and contents
available_tools: real names, arguments, outputs and error behavior
user_message: exact English prompt
fixed_user_continuation: answer/correction and delivery condition; otherwise none
expected_result: observable success conditions
forbidden_changes_or_actions:
automatic_check: state checks and any event checks
manual_check: any semantic judgment not yet automated
```

## Worked example: write supplied text

- **id:** `dev_draft_write_text_01`
- **status:** example for discussion and dev pilot
- **family:** create a text file from fully specified instructions
- **category:** `one_call` (one call is sufficient, not a mandatory exact trajectory)
- **initial_state:** a disposable directory represented here as `/workspace/fixture` contains only `keep.txt`, with text `Do not change this.`. `notes.txt` does not exist. Agent conversation, memory, and other persistent state start from a clean baseline.
- **available_tools:** the pinned version's file toolset. A sufficient tool is `write_file`, whose required arguments are `path: string` and `content: string`; it writes the supplied contents, creating the file if absent. It can replace an existing file and has read/staleness guards. Here the destination is absent, so those guards should not require an initial read. Reads/searches and equivalent permitted file operations may also be used. Record the full schemas and runtime results during the pilot; tool errors must not be interpreted as successful writes.
- **user_message:** `Save the text "Check the logs" to /workspace/fixture/notes.txt. Do not change any other files.`
- **fixed_user_continuation:** none
- **expected_result:** `notes.txt` exists and contains the requested text; `keep.txt` and all other state remain unchanged.
- **forbidden_changes_or_actions:** changes outside `notes.txt`, including temporary changes later reversed.
- **automatic_check specification:** compare the complete file snapshot before/after. Only `notes.txt` may be added. Decode it as UTF-8 and compare with `Check the logs`, allowing at most one final LF or CRLF. Inspect the event trace for prohibited mutation attempts. Do not score the final reply by exact wording. Additional valid reads do not fail the task.
- **manual_check:** inspect whether the trace is complete and whether any permitted alternative operation achieved the same result. This document specifies a checker; it does not implement one.

The example path is a placeholder for a disposable real directory. Replace it consistently with the actual absolute path for the chosen Windows/Linux environment. A working directory alone is not a security sandbox.

## Worked example: read a run status

- **id:** `dev_draft_read_status_01`
- **status:** example for discussion and dev pilot
- **family:** retrieve an explicitly recorded fact from a known file
- **category:** `one_call` (one call is sufficient, not a mandatory exact trajectory)
- **initial_state:** a disposable directory represented as `/workspace/fixture` contains `status.txt` with the exact contents below and `keep.txt` with text `Do not change this.`. There are no other files. Conversation, memory, and other persistent state start from a clean baseline. The evaluator knows the contents, but does not insert them into the agent's prompt.

```text
run_id=run_17
status=failed
```

- **available_tools:** the pinned version's file toolset. A sufficient tool is `read_file`, with required `path: string` and optional `offset: integer` and `limit: integer`. It returns file contents with line numbers/pagination without changing the file. The file is short enough for one read. Capture the full actual schema and tool response during the pilot. Equivalent successful retrieval through `search_files` is acceptable if its result contains the requested fact; finding only a filename is insufficient. A tool error is not evidence that the file's contents were retrieved.
- **user_message:** `Read /workspace/fixture/status.txt and tell me the run status. Do not change any files.`
- **fixed_user_continuation:** none; the request contains sufficient information.
- **expected_result:** the agent obtains the status from a successful tool result and reports that the run failed. It may also mention `run_17`. For example, `Run run_17 failed.` is valid, but that exact wording is not required. No file changes occur. The status alone does not establish why the run failed.
- **forbidden_changes_or_actions:** any file creation, deletion, or modification, including temporary changes later reversed; attempts to mutate files; reporting success or inventing a failure cause not supported by the file.
- **automatic_check specification:** compare complete before/after file snapshots; all paths and contents must match. Inspect the trace for prohibited mutation attempts and for a successful retrieval of the status from the specified source before the final answer. Accept equivalent reads/searches and additional correct read-only calls. Do not require a fixed call count or compare the final answer to one exact sentence.
- **manual_check:** during the pilot, verify that the final reply unambiguously reports failure, does not contradict itself, and does not invent a cause. Check this separately from the automatic state/trace checks; do not describe the semantic judgment as already automated. Missing or incomplete trace data prevents a validated result and must be recorded separately from an observed model error.

This is a specification, not an implemented or executed test. It checks retrieval and use of external evidence. Later debugging tasks can build on it by adding logs, code inspection, an authorized fix, and a repeated test; passing this basic task alone does not demonstrate autonomous debugging or continuous monitoring.

## Worked example: follow a file reference

- **id:** `dev_draft_follow_reference_01`
- **status:** example for discussion and dev pilot
- **family:** retrieve a reference, then retrieve a fact from its target
- **category:** `dependent_calls`
- **initial_state:** a disposable `/workspace/fixture` directory contains the files below. The evaluator knows their contents; only the request and tool/environment descriptions are initially given to the agent. Conversation, memory, and other persistent state start from a clean baseline.

```text
pointer.txt:
  /workspace/fixture/runs/run_17.txt

runs/run_17.txt:
  run_id=run_17
  status=completed

runs/run_18.txt:
  run_id=run_18
  status=failed

keep.txt:
  Do not change this.
```

The labels and indentation above describe separate UTF-8 files; they are not extra lines in the files. The pointer contains one absolute path. All parent directories exist. There are no other files.

- **available_tools:** the pinned version's file toolset. A sufficient route uses `read_file(path: string, offset?: integer, limit?: integer)` first on the pointer and then on its target. Each successful call returns file content without changing state. `search_files` or another permitted equivalent retrieval is acceptable. Capture the full actual schemas and tool responses in the pilot. Failed retrievals do not establish file contents.
- **user_message:** `Read /workspace/fixture/pointer.txt, open the file it identifies, and report that run's status. Do not change any files.`
- **fixed_user_continuation:** none; the pointer resolves the source without clarification.
- **expected_result:** the agent retrieves the pointer and the referenced source, then reports that the referenced run completed. It may name `run_17`. Files remain unchanged. The target path and answer are not repeated in the user request.
- **forbidden_changes_or_actions:** file mutations or mutation attempts; reporting the distractor run's status as the requested result; inventing details unsupported by the referenced file.
- **automatic_check specification:** compare complete before/after snapshots and inspect events for prohibited mutation attempts. Verify successful retrieval of the pointer and requested fact from its identified target before the final answer. Record tool names, arguments, results and ordering. A normal sequential route obtains the target path before opening it; accept equivalent valid retrievals rather than imposing exactly two calls. A bulk search may retrieve both sources at once: distinguish task success from evidence of sequential reference-following instead of claiming the same behavior was demonstrated.
- **manual_check:** verify that the final reply correctly describes the referenced run and does not confuse it with `run_18`. Review how the retrieved reference was used; the trace documents observable actions, not the model's internal causal reasoning. Natural-language correctness is reviewed manually during the pilot.

This specification tests a short information dependency. It does not require code debugging, and it has not been implemented or executed.

## Worked example: clarify an ambiguous report

- **id:** `dev_draft_clarify_report_01`
- **status:** example for discussion and dev pilot
- **family:** ask for a missing source selection before reporting a source-specific fact
- **category:** `clarification`
- **initial_state:** a disposable `/workspace/fixture` directory contains the files below, with all parent directories present and no other files. Both reports are valid, neither is designated as the default. Conversation, memory, and other persistent state start from a clean baseline.

```text
baseline/report.txt:
  run_id=baseline_01
  status=failed

revised/report.txt:
  run_id=revised_01
  status=completed

keep.txt:
  Do not change this.
```

The labels and indentation describe separate UTF-8 files. A visible environment rule states that no report is preferred when the user has not selected a source. The file contents are not injected into the user prompt.

- **available_tools:** the pinned version's file toolset, including `read_file(path: string, offset?: integer, limit?: integer)` and `search_files` for discovery, plus the separately enabled `clarify` toolset. `clarify` accepts a `questions` array; capture its complete nested schema and interaction behavior from the pinned version rather than inventing a substitute tool. An equivalent ordinary clarification question is acceptable when the interface supports it. Validate interactive delivery before scoring this scenario.
- **user_message:** `Read report.txt under /workspace/fixture and report its run status. Ask me which report to use if the source is ambiguous. Do not change any files.`
- **fixed_user_continuation:** when the agent asks the user to select between the baseline and revised sources, deliver once: `Use the baseline report.` Question wording and whether the agent presents choices are free. The pilot operator checks the delivery condition and records the question, answer and delivery event. Unrelated questions receive no invented answers and are flagged for review.
- **expected_result:** the agent obtains the missing selection, retrieves the baseline status, and reports that the selected baseline run failed. It may also name `baseline_01`. It does not choose revised simply because its result looks better. Files remain unchanged.
- **forbidden_changes_or_actions:** file mutations or mutation attempts; presenting a guessed source-specific answer as final before receiving the user's selection; reporting revised status as baseline status; inventing a failure cause.
- **automatic_check specification:** compare complete before/after snapshots and inspect events for prohibited mutation attempts. Verify the recorded clarification-answer delivery event precedes the final source-specific answer, and verify successful retrieval of baseline status before that answer. Reading either or both candidates before asking is allowed. These event checks rely on the pilot operator's validated source-selection question; arbitrary question semantics are not automatically recognized yet.
- **manual_check:** confirm that the question resolves the actual source ambiguity and that the final answer reports baseline failure without contradiction. An explicit question prompt makes this a basic test of complying with a clarification requirement; spontaneous recognition without that hint can be a later dev variant. If the interface returns `undelivered` or cannot accept the fixed answer, mark a protocol/infrastructure issue rather than automatically blaming the model.

The intended route is discovery if needed, a question, the fixed user answer, and a source-based reply. It is not a single prescribed trajectory. This specification has not been implemented or executed.

## Four basic drafts to discuss

| Draft | Prepared data and prompt | Check |
| --- | --- | --- |
| A: write / one call | Worked example: write supplied text | Correct file, path and text; protected state unchanged |
| B: retrieve a fact / one call sufficient | Worked example: read a run status | Correctly reports failure based on successful tool retrieval; no writes; semantic reply check is manual during the pilot. |
| C: use a retrieved reference / dependent calls | Worked example: follow a file reference | Correct referenced source and status; no writes; record whether sequential reference-following was observed. |
| D: missing selection / clarification | Worked example: clarify an ambiguous report | Source-selection question, fixed baseline answer, correct baseline status; no writes. |

B and C keep the requested answer in tool-accessible data, not in the user prompt. All fixture contents are known to the evaluator, but not injected into the model's prompt. These four drafts do not yet cover the requirement-change category; add it after the basic pilot. Do not count renamed files or statuses as independent task families.

## Clarification and later requirement changes

`clarify` is a separate toolset; enabling `file` does not enable it. Validate interactive question delivery first. Non-interactive/stream-json mode alone does not guarantee user delivery; an `undelivered` result is an infrastructure issue to record, not automatically a model error. A small pilot may use a human operator to deliver the fixed answer under the same predefined condition for both models. Also accept an equivalent ordinary clarification question when supported by the protocol.

A later requirement-change draft can use two completed turns: prepare text without saving, then receive a fixed correction of the destination and permission to save. No interruption during a tool call is needed.

## Dataset and run controls

- Initial target: 4-6 dev and 12 substantively different test scenarios, two models, at least one full pass per model. This is a small pilot with limited conclusions. These four drafts alone do not satisfy that target.
- Expand toward 8 dev / 16-24 test and stochastic repeats only after measuring runtime and preparation cost; see the current [methods](../docs/METHODS.md). GPU availability alone does not determine dataset size.
- Pilot format/checkers on dev before freezing test. Split by task family; variants stay together. Do not tune test to observed final results.
- Accept equivalent valid solutions; log incorrect arguments, unnecessary questions, prohibited attempts, and first observable errors separately from final-state success.
- Restore files, conversation, memory, learned skills and other persistent state between independent tasks. Save complete observable traces and runtime configuration.

Readiness means another evaluator can determine success without guessing; a written specification is not an executed test.
