# Time and resources

## Test collection

| Phase | Attempts | Turns (h) | Setup/orchestration (h) | Reply wait (h) | Recorded total (h) |
| --- | ---: | ---: | ---: | ---: | ---: |
| Baseline | 240 | 1.36 | 3.30 | 0.25 | 4.91 |
| H1-H4 | 480 | 2.94 | 10.63 | 0.00 | 13.57 |
| H5 before/after | 160 | 1.12 | 2.73 | 0.00 | 3.85 |
| Total | 880 | 5.42 | 16.66 | 0.25 | 22.34 |

The recorded test attempts sum to **22.34 hours**, including **5.42 hours of CLI turns with tools**. This excludes dev, downloads, cluster queues and pauses between attempts. Setup/orchestration includes work within an attempt; it is not model-only computation.

## By model and arm

| Phase | Model | Attempts | Turns (h) | Recorded total (h) | Tokens/task | Token coverage* |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Baseline | 2B | 120 | 0.65 | 2.34 | 26,124 | 120/120 |
| Baseline | 4B | 120 | 0.71 | 2.57 | 22,051 | 119/120 |
| H1-H4 | 2B | 240 | 1.39 | 5.58 | 23,657 | 239/240 |
| H1-H4 | 4B | 240 | 1.55 | 8.00 | 19,980 | 239/240 |
| H5 before | 2B | 40 | 0.25 | 0.95 | 18,657 | 40/40 |
| H5 after | 2B | 40 | 0.26 | 0.95 | 13,703 | 40/40 |
| H5 before | 4B | 40 | 0.29 | 0.95 | 15,443 | 40/40 |
| H5 after | 4B | 40 | 0.31 | 1.01 | 14,408 | 40/40 |

*Runs with no detected missing token usage. For example, 119/120 means one run has incomplete counters. Some generation retries are not counted in three main-study runs, so recorded tokens can underestimate usage. Affected cases: E0114, E0640 and E0563.

## LoRA training and export

| Model | Optimizer steps | Trainer loop (min) | Training process (min) | Training job (min) | Export job (min) | Peak allocated VRAM (GiB) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 2B | 100 | 2.42 | 3.30 | 3.42 | 8.12 | 12.26 |
| 4B | 100 | 2.74 | 3.31 | 3.40 | 7.58 | 25.12 |

Trainer time includes training and development-loss evaluation. Process/job time also includes setup and saving. Slurm durations cover completed jobs, are operator-reported, and exclude queue time and failed setup jobs. Training VRAM is the PyTorch process allocation, not isolated base-model memory.

## Hardware and measurement

| Workload | Platform | GPU |
| --- | --- | --- |
| Recorded calendar inference | Windows / Bionic | GeForce RTX 3070, 8 GiB |
| LoRA training | Linux / CUDA 12.8 | H200 NVL |

Inference memory samples cover the whole GPU and system, including other processes. Baseline manual reply delivery differs from automated H1-H4/H5, so phase costs are reported separately. macOS inference has not been measured.

[Timing data](../results/runtime-summary-final.json) | [Training receipts](../reproduction/h5/) | [Results](RESULTS.md)

Recompute:

```shell
uv run python tools/summarize_runtime.py --output .local/runtime.json
```
