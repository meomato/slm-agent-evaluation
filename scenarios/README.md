# Scenarios

[Project home](../README.md) · [Pilot summary](../results/pilot_summary.json) · [Independent checker](../checkers/check_write_text.py)

A scenario defines the initial files, exact user request, allowed changes and expected observable result. These are English project materials.

## Current implementation

| Case family | Status | Open |
| --- | --- | --- |
| Write supplied text | One implemented dev fixture; first functional pilot passed | [write_text_01 request](dev/write_text_01/request.txt) |
| Read a run status | Specification only | [Scenario drafts](SCENARIO_DRAFTS.md) |
| Follow a file reference | Specification only | [Scenario drafts](SCENARIO_DRAFTS.md) |
| Clarify an ambiguous report | Specification only | [Scenario drafts](SCENARIO_DRAFTS.md) |

The other three families have not been implemented or executed. The planned requirement-change family is also deferred. The test set is not frozen.

## Files for the implemented case

```text
dev/write_text_01/
  README.md          case contract and links
  request.txt        English request with {fixture_dir} placeholder
  initial/
    keep.txt         protected reference file
```

The launcher fills in `{fixture_dir}` with the absolute path of a fresh disposable working copy. The agent's generated `notes.txt` belongs in that copy, not in `initial/`.

## Implemented write case

Reference: [initial/keep.txt](dev/write_text_01/initial/keep.txt). The target notes.txt is absent. The [request template](dev/write_text_01/request.txt) supplies the exact text and a fixture-directory placeholder.

The launcher copies the reference into a new run's fixture and resolves the placeholder. A correct result adds only notes.txt with the supplied text, allowing at most one final LF/CRLF, and preserves every reference file's bytes.

The [snapshot helper](../checkers/snapshot.py) reads file paths/bytes. The [checker](../checkers/check_write_text.py) compares added/removed paths, changed common files and target contents. Valid extra reads are allowed; no exact tool-call sequence is required.

State PASS alone does not establish a real executed tool call. Review the emitted call, matching executed result and final response as described in [methods](../docs/METHODS.md).

## Detailed specifications

[SCENARIO_DRAFTS.md](SCENARIO_DRAFTS.md) preserves the four complete draft specifications, the scenario template, automatic/manual checking rules and methodological notes. It was moved out of this README so this page can serve as navigation.

The study direction remains two pretrained instruction-tuned SLMs of different sizes in one fixed existing Hermes harness. Real tools and independent evidence are required; a final success claim is insufficient.
