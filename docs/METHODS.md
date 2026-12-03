# Experimental design and current limits

[Project home](../README.md) · [Scenarios](../scenarios/README.md) · [Pilot summary](../results/pilot_summary.json)

## Scope

Compare two pretrained instruction-tuned SLMs of different sizes inside one fixed existing harness. The current baseline is Hermes Agent. The first implemented dev case uses one model; the second model and full comparison are not completed.

Use identical task inputs, tool availability, limits and measurement conditions for the comparison. Record checkpoint/artifact, harness revision, runtime build, effective generation settings, context, execution placement and memory conditions. Different releases or quantizations are not a pure parameter-count intervention.

The planned small study has 4-6 dev and 12 test scenarios. These counts describe the intended design; the test set is not frozen and the matrix has not been run.

## Functional success

Require an observable task outcome and evidence of real tool execution:

1. Preserve the exact request and initial reference fixture.
2. Record structured model calls, arguments, executed tool results and final response.
3. Match tool-call IDs across the exported conversation and events.
4. Independently inspect files/state rather than score a success claim.
5. Distinguish task outcome, constraint violations, intermediate recoverable mistakes and evidence gaps.

Accept different correct tool sequences. The simple write case can succeed in one call; that is not a required exact trajectory.

## Metrics

Report success, constraint violations, first observable error categories, end-to-end task time and memory under recorded conditions. A whole harness process time is not isolated model decode latency. Node-wide available memory is not a per-job reservation or a process peak.

An error belongs initially to the observed model/harness/runtime/tool combination. A first observable failure does not establish which component caused it.

## Current evidence

One dev run emitted a real write_file call, obtained a matching successful tool result and passed all four independent file checks. A later review confirmed call/result linkage and full tool schemas. See the [sanitized summary](../results/pilot_summary.json).

Exact serialized HTTP request/effective sampling capture, runtime-confirmed loaded artifact/engine/placement, memory instrumentation, further validator controls and clean personal/evaluation-state separation remain open.

The current snapshot helper checks regular-file paths/contents. Trace review supplies additional evidence of attempted actions; final state alone cannot exclude a temporary mutation later reversed.
