# Errors and recovery

Errors include wrong arguments, incorrect field copying, missed clarification, missing observations and forbidden actions. A correct final result can follow an argument error; a blocked forbidden action still violates the task constraints.

## Baseline error types

| Error type | Qwen3.5-2B | Qwen3.5-4B |
| --- | ---: | ---: |
| Argument errors | 49 | 14 |
| Tool-selection errors | 16 | 4 |
| Unsupported claims | 12 | 5 |
| Missing clarification | 7 | 6 |
| Observation-use errors | 4 | 0 |
| Constraint violations | 2 | 5 |
| Unnecessary clarification | 2 | 1 |
| Dependency errors | 0 | 4 |
| Looping | 1 | 0 |

Counts are attempts with each saved error label, out of 120 baseline attempts per model (40 cases with three repeats). Categories are non-exclusive and may overlap within an attempt. Repaired errors remain counted even when the final outcome is successful.

Argument errors were the most frequent label for both models (49/120 for 2B and 14/120 for 4B). Tool-selection errors were also less frequent with 4B (4 versus 16), while missing clarification remained similar (6 versus 7). The larger model had more constraint and dependency error labels (5 versus 2 and 4 versus 0). Higher overall success therefore did not imply fewer errors in every category.

Source: [`error_labels_candidates` in the final attempts](../results/comparison-v1/attempts-final.json), filtered to `stage == "baseline"`. The same counts appear in `error_candidates_nonexclusive` in the [final summary](../results/comparison-v1/tables-final.json). The table counts the final error labels after AI-assisted annotation and review of disputed cases against the saved evidence. See [evaluation methods](METHODS.md#evaluation).

Reproduce the table without model inference:

```shell
uv run python tools/render_error_table.py --output .local/baseline-errors.md
```

Omit `--output` to print the table. An existing output file is not overwritten.

## Examples

| Case | What happened | Outcome |
| --- | --- | --- |
| E0404 | Copied a 45-minute event as 30 minutes and reported the duration as correct | Failure |
| E0344 | Cancelled the correct event before checking the required ownership information | Failure |
| E0356 | Tried to cancel Sam's event; the tool blocked the action | Failure |
| E0488 | Chose a start time instead of asking the required question | Failure |
| E0445 | Corrected rejected arguments and completed the requested booking | Success; argument errors retained |

## Minor reporting issues

| Cases | Wording issue | Outcome |
| --- | --- | --- |
| E0033 | An extra note summary used an unclear event reference; the requested agenda was correct and the calendar was unchanged | Success |
| E0195, E0677 | The report compared the original and final time/title rather than describing the immediately preceding change | Success |
| H122 | The answer gave a valid room/time conflict example rather than a broader definition | Success |

These wording issues remain in the case notes. Expected busy/not-found responses are separate from model mistakes. Recovery means correcting an error or finding a valid alternative; a successful outcome alone does not establish that the specific error was repaired.

The [H5 evidence subset](../results/h5-evidence-manifest.json) includes every changed before/after verdict in both models, including regressions, and the pair containing H122. It supports case-level inspection; it is not a representative sample for estimating error prevalence.

[Results](RESULTS.md) | [Methods](METHODS.md)
