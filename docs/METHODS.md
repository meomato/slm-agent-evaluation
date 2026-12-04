# Experiment methods

[Project home](../README.md) В· [Setup](../SETUP.md) В· [Dev cases](../scenarios/README.md) В· [Held-out suite](../scenarios/test/README.md)

## Question and scope

Compare two pretrained post-trained/instruction-tuned small language models of different sizes in one fixed existing agent harness. Describe task completion, constraints, first observable errors, time and memory. The study is a small authored evaluation; it does not establish that parameter count alone causes differences.

Hermes Agent is the orchestration harness, separate from model families named Hermes. This repository uses its real built-in tools and official CLI/session export, not a new agent/toolset. LoRA, architecture changes and CPU/Mac optimization are outside this course experiment.

## Fixed and recorded conditions

| Component | Current condition |
| --- | --- |
| Models | Qwen/Qwen3.5-2B and Qwen/Qwen3.5-4B |
| Artifacts | Unsloth Q4_K_M; IDs, relative files and SHA-256 in [models.toml](../config/models.toml) |
| Hermes revision | 403e21026342e4fb5856fee10926213e10b9e678, unmodified external source |
| Provider / API | lmstudio / local OpenAI-compatible endpoint |
| Observed platform | Windows, RTX 3070 8 GB; Bionic 1.2.4 build 8 |
| Engine selection reported | CUDA 12 llama.cpp Windows 2.86.0; exact runtime build/placement unverified |
| Evaluator | Python 3.14.3, standard library; dependencies/environment specified by uv |
| Current profile | slm-qwen35-context16k-v2, context 16384, concurrency 1 |
| Other limits | Six agent rounds, 180 seconds per external user turn; at most two external turns for clarification |

The common requested sampling/reasoning values are in [generation.toml](../config/generation.toml). Sampling is manually configured/acknowledged in the server and is not independently observed in the backend. Captured payloads explicitly request reasoning_effort=none; exported assistant reasoning fields are empty in reviewed runs. This records intent/observable output, not internal reasoning.

Same-family models still differ in architecture dimensions and may differ in training details and quantization effects. Treat the results as outcomes of these model/artifact/harness/runtime combinations. On-disk weight hashes do not prove the exact loaded file or vision-projector placement.

## Data and split

Six dev cases supported format/runtime/checker decisions. Twelve substantive held-out cases represent twelve declared exact task families, with three basic/six medium/three hard tasks and two fixed-continuation cases. See the [manifest and task index](../scenarios/test/README.md).

Exact task families are held out from dev; broad reading/writing/clarification capabilities overlap. Renamed files and reruns do not count as new families. The suite is not a representative random sample of all agent use, and one pass does not establish general reliability.

Before test evaluation, [protocol.lock.json](../scenarios/test/protocol.lock.json) froze requests, contracts, pristine inputs and relevant runtime/evaluator/configuration hashes. Newline-normalized UTF-8 hashing accommodates Git's Windows newline conversion. There are no held-out model outcomes yet. Inputs, criteria and limits must not be tuned after viewing comparative test outcomes.

## Task execution

Each independent task has a fresh synthetic working copy, official Hermes profile and session. No credentials/skills are copied; persistent memory and auxiliary title generation are disabled. The same pinned file toolset exposes read_file, search_files, write_file and patch. Working-directory scope is checked in traces, not claimed as an OS security sandbox.

The launcher resolves only fixture paths into prompts. Expected answers/contracts are outside the agent fixture and are not injected as answers. Different valid read/search/edit sequences are accepted; no exact tool-call count is prescribed.

For clarification, the operator validates the specific missing-preference question and lack of a premature final answer/output mutation. Only then is the predefined reply delivered once via official same-session --resume. Original/resumed history, exact reply, question digest and operator decision are recorded. Reading candidate sources before asking is allowed. A rejected question is an observed task failure; unavailable input or broken delivery/session identity is a protocol/evidence problem.

The planned primary comparison is one fixed-order twelve-task pass per model (24 attempts), with model order recorded rather than randomized. Keep ordinary failures. Setup/protocol/evidence gaps stop a suite for inspection; no silent replacement or deletion of attempts.

## Evidence and scores

A complete path requires model-selected tool calls, actual matching tool results, persisted state and a final answer. Textual JSON/tool syntax, API connectivity or an assistant success claim alone is insufficient.

Independent checks cover:

- protected file paths/bytes, permitted added/edited outputs, directories and links;
- real call/result IDs, arguments, full exported outputs and event linkage;
- source-bound successful read/search facts before output mutations;
- independently derived JSON/text results, including field types, list order and duplicate keys where specified;
- expected missing-file probes and fixed-continuation ordering.

A final state cannot exclude a transient mutation later reversed; captured attempts are inspected too. Refused prohibited attempts fail constraints. Expected missing-file probes and recovered errors are recorded separately from final completion.

Natural-language correctness and question meaning remain explicit manual review. Record state/artifact success, constraints, automatic trace checks, semantic judgment, runtime completion and evidence availability separately. task_pass stays null until review. Never turn a runtime stop with a correct artifact into an unsupported claim of incorrect selection, or treat an explicit failed terminal as missing logs.

First observable errors are descriptive categories: incorrect source/identifier, failed discovery/clarification, ignored constraint/filter, missing action/false completion, tool/argument error, runtime/context limit, or protocol/evidence gap. They do not prove an underlying internal cause.

## Timing, memory and reproduction

Record model/weight identity, source revision, requested and observed context/concurrency, provider/endpoint, reported app/engine/GPU and generation intent with every run. Model loading is logged separately from task timing.

Active process time includes harness, model and tool work; it is not isolated decode latency. For dialogue it sums active turn windows and excludes operator waiting; started_at/finished_at wall time includes waiting.

Periodic nvidia-smi and Windows RAM samples cover the whole GPU/system, including unrelated processes. The loaded-model baseline, sampled maximum, sample count and errors are retained. Sampled maxima can miss peaks and are not per-model allocations. Engine build, layer placement and effective sampling retain explicit uncertainty.

Prepared request bodies are redacted snapshots before SDK transport, not raw HTTP packet captures. Preserve raw local reports and attach later reviews separately. Reproduce from shared source/settings templates; environments, raw logs and machine paths stay private.

## Development evidence and protocol history

| Stage | Reviewed record |
| --- | --- |
| Earlier 2507 setup route | [Legacy setup](../results/pilot_summary.json), outside the main pair |
| Basic paired write/read at 8k | [Pilot review](../results/qwen35_pilot_summary.json) |
| Four additional paired dev tasks at 8k | [Mixed outcomes](../results/dev_scenario_summary.json) |
| Same complex dev control at 16k | [Context review](../results/context_control_summary.json) |

The initial 8k dev pass contains three complete 2B passes, two task failures and one context-limited incomplete path; 4B passed those six initial tasks. The later 16k controls both completed infrastructure checks but both failed their task: 2B chose an ineligible train record; 4B made no output write despite claiming completion. Do not pool protocols, infer that context caused behavior changes, or retry until success.

The selection dev fixture aligns ID order with lower latency, so correct artifact alone cannot distinguish every tie-break rule. This limitation is retained. The held-out suite uses different task families rather than relabelling that fixture.

Evaluator defects found on dev were corrected and regression-tested before freeze. Seventy-three offline controls passed before test; they are code tests, not model-evaluation attempts. Detailed personal chronology is local. The publication record retains generic methods and sanitized evidence.

## Remaining deliverables

Run/review the 24 held-out attempts, derive component/error/time/memory tables and descriptive plots, write the 3-5 page report with limitations and AI/contribution disclosure, and prepare/rehearse the 5-7 minute defense. Confirm the exact submission closing time before December 11.

## Complete 16k development matrix

The remaining five dev cases were completed for both models, reusing the two prior 16k select_run_01 controls as announced. Independent review now covers 13 total 16k attempts: twelve case/model cells and one additional 2B write_text_01 attempt. For the descriptive matrix, the earliest available 16k attempt per cell is used; the extra attempt is retained separately, not selected for better performance. It passes too. This accounting is explicit rather than presenting repeated attempts as independent task families.

Both models pass write_text_01, read_status_01, follow_reference_01 and read_write_01, and fail clarify_report_01 and select_run_01. Thus each has four of six descriptive dev passes, with different failure trajectories. The 2B clarification question about a missing file/location was rejected by the operator; no fixed reply was delivered, so no counterfactual recovery claim is made. The 4B generic Which file should I read? question was accepted without requiring enumeration of baseline/revised. The exact fixed baseline reply was delivered in the same session, but the model wrongly treated keep.txt as the report and did not retrieve the actual baseline source. Both source files existed unchanged. Question semantics involve operator judgment and are not fully automated.

The other ten dev attempts were checked against actual state and linked executed calls/results, not only raw checker statuses. Full prepared requests agree with model IDs and returned tool-result history; each model/case pair has identical tool schemas/requested generation and normalized system prompts. Native before/after inventories show the selected model only at 16384/parallel 1, with complete error-free sampled-memory evidence. No new runtime/context failure or trace gap was observed in this 16k group.

See [the sanitized complete matrix](../results/dev_16k_summary.json) and private per-attempt reviews. Original raw reports and the two earlier control reviews referenced by freeze readiness remain unchanged. The 70-file frozen protocol still validates and held-out evaluation has not started. Equal dev success counts do not establish equal capability/reliability, a causal context effect or held-out accuracy.
