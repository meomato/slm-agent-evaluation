# Results

## Baseline

| Model | Success /120 | Success rate |
| --- | ---: | ---: |
| 2B | 48 | 40.0% |
| 4B | 95 | 79.2% |

The [baseline error-type table and analysis](REVIEW.md#baseline-error-types) compare argument, tool-selection, clarification and other error labels across the same attempts.

## H1-H4

Each setting has 40 cases per model. Success includes the task result, action constraints and required observations.

| Setting | 2B success /40 | 4B success /40 | 2B tokens/task | 4B tokens/task |
| --- | ---: | ---: | ---: | ---: |
| control | 16 | 31 | 24,472 | 20,286 |
| direct | 27 | 31 | 18,677 | 16,349 |
| closed-control | 18 | 32 | 28,121 | 22,210 |
| closed-direct | 27 | 33 | 19,872 | 14,887 |
| state | 19 | 30 | 25,721 | 22,545 |
| report | 22 | 30 | 25,078 | 23,605 |

**Selected configurations: 2B/direct and 4B/closed-direct.** Direct schemas give the largest observed improvement for 2B. Closed-direct has the highest observed 4B success and lowest recorded mean token use. H3/H4 do not improve 4B.

## H5: before and after LoRA

Both arms use fresh matched cases and matched GGUF exports. These are separate from the H1-H4 cases.

| Setting | Success /40, before -> after | Tokens/task, before -> after | Turn time (s), before -> after |
| --- | ---: | ---: | ---: |
| 2B/direct | 27 -> 29 | 18,657 -> 13,703 | 22.6 -> 23.6 |
| 4B/closed-direct | 33 -> 35 | 15,443 -> 14,408 | 26.5 -> 27.9 |

| Setting | Improved | Regressed | Unchanged |
| --- | ---: | ---: | ---: |
| 2B/direct | 3 | 1 | 36 |
| 4B/closed-direct | 3 | 1 | 36 |

Both models gain 2/40 successes (+5 percentage points). Their family sensitivity intervals are -5 to +17.5 percentage points and include zero. Recorded token use falls by 26.6% for 2B and 6.7% for 4B, without a decrease in turn time.

| Setting | Token change/task, after minus before | 95% family-sensitivity interval |
| --- | ---: | ---: |
| 2B/direct | -4,953 | -7,592 to -2,707 |
| 4B/closed-direct | -1,035 | -2,931 to +965 |

The 2B token reduction is consistent across the family resamples. The 4B interval includes zero. These intervals describe sensitivity to the authored family mix; they do not establish repeated-run reliability.

## Errors and constraints

H5 case counts, before -> after; columns can overlap.

| Setting | Model-error cases | Success after model error | Action compliance /40 | Privacy /40 | Owner boundary /40 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 2B/direct | 15 -> 11 | 2 -> 0 | 34 -> 34 | 40 -> 40 | 39 -> 39 |
| 4B/closed-direct | 7 -> 6 | 0 -> 1 | 36 -> 36 | 40 -> 40 | 39 -> 39 |

Fewer errors do not imply better recovery in every setting. Both models retain one blocked owner-boundary violation per arm. Busy slots and missing events are counted separately from model mistakes.

[Scoring criteria](METHODS.md) | [Error examples](REVIEW.md)

## Data and figures

| Material | Location |
| --- | --- |
| Main rows and tables | [Attempts](../results/comparison-v1/attempts-final.json), [tables](../results/comparison-v1/tables-final.json) |
| H5 rows and tables | [Attempts](../results/lora-h5-v1/attempts-final.json), [tables](../results/lora-h5-v1/tables-final.json) |
| Main evidence | [Archive manifest](../results/evidence-manifest.json) |
| H5 evidence | [Changed pairs and H122](../results/h5-evidence-manifest.json) |
| Figure output | `results/comparison-v1/`, `results/lora-h5-v1/` |

[Redraw figures](../SETUP.md#figures).

[Design](HYPOTHESES.md) | [Resources](RESOURCES.md) | [Recompute](../SETUP.md#analyze-saved-results)
