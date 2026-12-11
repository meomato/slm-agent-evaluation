# Errors and recovery

Errors include wrong arguments, incorrect field copying, missed clarification, missing observations and forbidden actions. A correct final result can follow an argument error; a blocked forbidden action still violates the task constraints.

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
