# Methods

## Design

The study compares complete Qwen3.5-2B and Qwen3.5-4B deployment configurations in a fixed Hermes agent. Each test set contains 20 calendar task families with two variants. Baseline has three repeats per task; H1-H4 and H5 have one attempt per task and configuration. [Design and sample sizes](HYPOTHESES.md).

## Evaluation

Three reviewers analyzed the attempts and were responsible for the final interpretation. AI assistance helped them look for overlooked evidence, missed errors and inconsistencies. Assessment used the task requirements, delivered answers, tool calls and SQLite state.

The saved evaluation material includes AI-assisted annotations and adjudication. The two submitted reviews do not document case-level manual verification, so these labels are not treated as three independent human annotations of every attempt. The project author clarified the criteria and resolved ambiguous outcomes after configuration results were known; reporting imprecisions remain in the case notes.

OpenAI Codex also assisted implementation, debugging, GPU configuration and repository preparation. The authors are responsible for validating the submitted code and conclusions.

Success requires correct state, permitted actions, normal completion, required observations and a correct final answer or clarification question. A blocked forbidden action remains a violation. An ordinary argument error may be corrected without failing the task. Minor wording issues that leave the requested result correct are recorded in the [error analysis](REVIEW.md).

Full-instruction scoring criteria were clarified after collection; the registered contrasts and family bootstrap were retained. [Scoring rubric](../reproduction/main/RUBRIC-v3.json).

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
