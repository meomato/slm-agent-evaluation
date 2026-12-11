# Design and hypotheses

The study compares complete Qwen3.5-2B/4B configurations in one Hermes agent. The environment is a synthetic SQLite calendar with six tools. Tasks require single actions, dependent tool chains, clarification, revision, recovery and respect for access boundaries.

## Hypotheses

| Hypothesis | Intervention | Expected effect |
| --- | --- | --- |
| H1 | Supply all six schemas upfront | Fewer discovery/schema errors and wasted calls |
| H2 | Reject unsupported argument keys before execution | Clearer feedback and better argument repair |
| H3 | Cache observed facts | Fewer missing observations and incorrect dependencies |
| H4 | Add operation receipts and a reporting contract | Fewer unsupported completion claims |
| H5 | Train LoRA on separate reference conversations | Better task success with fewer errors or lower token use |

## Conditions

| Condition | Schemas | Argument contract | Added context |
| --- | --- | --- | --- |
| `control` | Search/describe | Original | None |
| `direct` | All upfront | Original | None |
| `closed-control` | Search/describe | Reject extra keys | None |
| `closed-direct` | All upfront | Reject extra keys | None |
| `state` | Search/describe | Original | Observed-fact cache |
| `report` | Search/describe | Original | Receipts and reporting contract |

H1/H2 form a 2 x 2 comparison. H3 and H4 are separate comparisons with control; all 16 combinations are not tested. Their implementations combine several changes, so they do not isolate memory from formatting.

## Samples

| Phase | Design | Test attempts |
| --- | --- | ---: |
| Baseline | 40 cases x 2 models x 3 repeats | 240 |
| H1-H4 | 40 fresh cases x 2 models x 6 settings | 480 |
| H5 | 40 fresh cases x 2 selected settings x before/after | 160 |

Cases contain two variants from each of 20 task families. Baseline dev has 12 probes per model; intervention dev has 48 attempts. H5 has 400 training and 40 development examples, with eight additional integration attempts. New H5 instances belong to the same families; unseen-family generalization is not tested.

H5 asks whether LoRA improves execution of the same kinds of calendar commands on new instances, using the same tools and agent settings. Holding task families fixed serves that comparison. Transfer to new task families is a separate research question.

Comparisons use the same cases across settings. Baseline repeats are separate attempts; internal tool retries are not repeats. Confirmation/H5 have one attempt per case and arm.

[Tasks](TASKS.md) | [Scoring](METHODS.md) | [Results](RESULTS.md)
