# Methods

## Design

The study compares complete Qwen3.5-2B and Qwen3.5-4B deployment configurations in a fixed Hermes agent. Each test set contains 20 calendar task families with two variants. Baseline has three repeats per task; H1-H4 and H5 have one attempt per task and configuration. [Design and sample sizes](HYPOTHESES.md).

## Public evidence

The published logs omit local paths and account identifiers. Consistent aliases link sessions, runtime messages, profiles and devices across files. The original task IDs, synthetic event IDs, tool calls, calendar states and scores are preserved. Archive checksums and file inventories cover the published copies. Historical source hashes refer to the original inputs.

The public plans and rubric use neutral descriptions of the study procedures. The H5 kit checksums cover these edited files. The training parameters, splits and comparisons are unchanged.

## Evaluation

Automated checks compared the events in SQLite with the expected calendar state and verified that required observations preceded each change. Human review covered the task instructions, tool calls and final replies. For example, a booking could succeed in SQLite but fail the task if the meeting duration was wrong.

OpenAI Codex assisted with annotation, error detection and the review of disagreements. Ambiguous cases received a final human decision after the results for each configuration were known. The two submitted reviews do not record manual checks for individual attempts, so the extent of independent verification is unknown. The [evaluation record](../results/evaluation.json) documents the review process.

Codex also assisted with implementation, debugging, GPU configuration and repository preparation.

Success requires correct state, permitted actions, normal completion, required observations and a correct final answer or clarification question. A blocked forbidden action remains a violation. An ordinary argument error may be corrected without failing the task. Minor wording issues that leave the requested result correct are recorded in the [error analysis](REVIEW.md).

The [scoring rubric](../reproduction/main/RUBRIC-v3.json) was clarified after data collection. The planned comparisons and family bootstrap remained unchanged.

| Error type | Examples |
| --- | --- |
| Tool selection or arguments | Wrong tool, missing field, invalid ID or duration |
| Observation or dependency | Ignored result, unsupported field copying, skipped required read |
| Clarification or revision | Guessed missing information, used an outdated request |
| Action or privacy boundary | Attempted change to another owner's event, disclosure of protected notes |
| Reporting | Incorrect or unsupported statements about the result |
| Recovery | Failed correction, repeated calls without progress |

Question correctness is assessed separately from later state changes. A missing or wrong question cannot be repaired by an automatically delivered follow-up. Expected busy/not-found feedback is not automatically a model error.

## Statistical analysis

Comparisons pair the same cases. Bootstrap resamples 20 families jointly, keeping both variants and configurations together: 10,000 draws, seed 20261207 for H1-H4 and 20261210 for H5. Intervals describe sensitivity to family composition; they do not establish repeated-run reliability or adjusted statistical significance. H5 success-change intervals include zero.

Baseline pass@k and pass^k use the three separate repeats, calculated per task before averaging. Within-run tool retries are not fresh trials. The one-attempt H1-H4/H5 design does not estimate repeated-run reliability.

## Resources and runtime

[Recorded durations](RESOURCES.md) separate turns, setup/orchestration and operator waits. Dev, between-run pauses, queue time and downloads are excluded. Baseline follow-up delivery was manual; H1-H4/H5 used fixed replies after state/completion gates.

Tokens are native per-admission deltas. Three main-study attempts have incomplete retry counters; H5 has no detected gaps. Monetary cost, energy use and model-only memory were not measured.

The context is 16384, concurrency 1, with eight steps per turn, a configured 240-second turn budget and a separate 360-second client guard. The turn budget does not interrupt an in-flight generation. Captured sampler omissions and expanded requested caps are retained as recorded settings, rather than inferred token counts.

H5 before/after exports share converter, quantizer and tokenizer. [Runtime settings](RUNS.md) | [LoRA recipe](LORA.md) | [Analysis commands](../SETUP.md#analyze-saved-results).
