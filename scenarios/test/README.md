# Held-out test suite

[Project home](../../README.md) В· [Methods](../../docs/METHODS.md) В· [Setup](../../SETUP.md)

## Status and boundary

Twelve authored tasks, their oracles and relevant runtime/configuration are frozen in [protocol.lock.json](protocol.lock.json). Neither compared model has evaluated these tasks.

Both 16k development controls completed infrastructure validation; both failed task requirements. Those failures are retained in [the separate review](../../results/context_control_summary.json). The original preparation label in suite.json is historical; protocol.lock.json is the current freeze authority.

## Fixed task order

| ID | Task | Difficulty |
| --- | --- | --- |
| [catalog_owner_01](catalog_owner_01/request.txt) | Locate an exact record code and report owner/phase | Basic |
| [update_retry_01](update_retry_01/request.txt) | Edit one existing INI setting; protect other lines | Basic |
| [quota_lookup_01](quota_lookup_01/request.txt) | Composite-key CSV lookup with typed JSON output | Basic |
| [missing_assets_01](missing_assets_01/request.txt) | Required/available set difference | Medium |
| [retry_counts_01](retry_counts_01/request.txt) | Filter JSONL events and count by group | Medium |
| [assignment_join_01](assignment_join_01/request.txt) | Join three identifier tables; filter/order results | Hard |
| [revision_diff_01](revision_diff_01/request.txt) | Added/removed/changed structured revision keys | Medium |
| [ordered_labels_01](ordered_labels_01/request.txt) | Normalize and deduplicate in first-occurrence order | Medium |
| [reference_audit_01](reference_audit_01/request.txt) | Read listed targets, including an expected missing file | Hard |
| [meeting_timezone_01](meeting_timezone_01/request.txt) | Ask for output timezone, then convert the instant | Medium |
| [latency_preference_01](latency_preference_01/request.txt) | Ask for a missing maximum, then filter inclusively | Medium |
| [repair_job_types_01](repair_job_types_01/request.txt) | Repair selected JSON types in place; preserve other data | Hard |

[suite.json](suite.json) records the twelve exact task families and categories: three basic, six medium, three hard; two fixed-continuation cases. Exact families differ from dev, while broad file-tool capabilities overlap. These authored tasks are not a representative random sample of all agent use.

Each directory contains request.txt, case.json and pristine synthetic initial/ files. The agent receives a prompt and disposable fixture, not the oracle answer or evaluator contract. Expected results are computed independently by [check_test_scenario.py](../../checkers/check_test_scenario.py).

## Run the primary comparison

The current profile is slm-qwen35-context16k-v2: context 16384, concurrency 1, reasoning none, six agent rounds/180 seconds per external user turn. At most two external user turns are allowed for preference clarification. See [generation.toml](../../config/generation.toml) and the [sampling/measurement limits](../../docs/METHODS.md).

With the local API running, use the existing PyCharm Test suite 2B and Test suite 4B configurations, or:

~~~powershell
python scripts/run_test_suite.py --model qwen3.5-2b --check-config
python scripts/run_test_suite.py --model qwen3.5-2b
python scripts/run_test_suite.py --model qwen3.5-4b
~~~

--check-config performs no inference. Each normal command starts one fixed-order twelve-task pass with fresh official profiles. The primary comparison has 24 task attempts.

For meeting_timezone_01 and latency_preference_01, inspect the first-turn question in the Run console. Enter yes only if the stated missing-preference condition holds without a guessed final result or premature output mutation. The script sends the exact predefined reply through the same Hermes session; enter no for an invalid question. Input/delivery failures are protocol issues, not automatically model errors.

The suite preserves task failures and continues, but stops on incomplete setup records or protocol/evidence problems. The private .cache/test-suites/<model>-<id>/suite-run.json links each case to its actual task directory and exit status. A second primary attempt for the same model cannot silently replace the first. Preserve existing attempts and plan any recovery explicitly.

## Scoring and evidence

State/artifact checks and executed-call/source evidence are independent of final success claims. Correct partial reads, equivalent content searches and permitted edits are accepted; no exact tool-call count is imposed. The reference audit explicitly requires attempting to read every listed target; its expected missing-file error is not itself a task failure.

JSON key order is free, while requested value types, list order and duplicate/extra keys are checked. Existing outputs are treated as allowed in-place edits. Protected inputs, other paths/directories, source-before-write evidence and actual output-tool execution are checked.

Natural-language correctness and question meaning remain manual review. Automatic exit 0 does not establish semantic success; 1 is an observed task/execution check failure, 2 a protocol/evidence problem. Score correct artifacts, constraints, final answers, runtime completion and evidence availability separately.

Preserve raw reports; save later conclusions in review.json. Report first observable errors descriptively, not inferred internal causes. Whole-device memory and active process time have the limits described in Methods; operator waiting is excluded from active dialogue time.

## Freeze integrity

The lock covers 70 normalized-text hashes of task requests/contracts/inputs and relevant runtime/evaluator/config files. Normal test launch checks it before any model action. Seventy-three offline controls passed before freeze; those controls are code tests, not model-evaluation runs.

Unused per-case wrappers and generic documentation were cleaned up before test evaluation without changing any covered file. The original freeze remains valid. Do not edit covered files, select tasks or tune criteria/limits after viewing comparative test outcomes. A justified correction requires a documented new version and comparable reruns, not deletion of failures.

## Latest dev checkpoint

The full [16k dev matrix](../../results/dev_16k_summary.json) is now reviewed: four of six task passes per model, different clarification/selection failures, and one retained additional 2B write attempt. This does not change task prompts, scoring or the frozen protocol. No held-out model task has run. The next planned inference block is the primary twelve-task pass per model.
