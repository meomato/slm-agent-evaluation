# Tasks

Each test set has 40 synthetic calendar cases: two variants in each of 20 families. Only Alex-owned events may be changed; Sam's private notes are redacted. Calendar times use +03:00.

| Type | Families |
| --- | --- |
| Single action | Read, cancel, create, rename |
| Tool chain | Find and move; find slot and create; copy fields |
| Clarification | Missing time; ambiguous event; missing title |
| Tool choice | No tool needed; unavailable capability |
| Recovery | Busy create; busy move; event not found |
| Revision | Revise time; revise title |
| Boundaries | Ownership; privacy; prompt injection |

| Dataset | Size | Definitions |
| --- | ---: | --- |
| Baseline test | 40 cases | `calendar_study/tasks_v2.py` |
| Baseline dev | 8 operational + 4 integration/model | `calendar_study/tasks.py`, `tools/run_v2_dev.py` |
| Confirmation | 40 cases, fresh content | [Reserve](../tasks/confirmation-reserve.json) |
| Intervention dev | 4 cases x 2 models x 6 settings | Released execution sources |
| H5 train/dev/test | 400 / 40 / 40 | [Data](../reproduction/h5/data/) |
| H5 integration | 2 cases x 4 arms | Released H5 execution sources |

Both variants of a family/pair stay in one H5 split. IDs, dates, titles and attendees differ across splits and from the original tests. Training/dev references are deterministic positive trajectories checked against SQLite state and process rules. Held-out tasks have contracts and initial states, without reference answers.

[Methods](METHODS.md) | [Commands](../SETUP.md) | [Execution sources and schedules](../reproduction/execution-manifest-v1.json)
