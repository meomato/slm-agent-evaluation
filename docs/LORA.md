# LoRA training and evaluation

Train 2B/direct and 4B/closed-direct on Linux/NVIDIA; evaluate matched before/after GGUFs through the same Hermes protocol. [Results](RESULTS.md) | [Resources](RESOURCES.md).

## Recipe

| Parameter | Value |
| --- | --- |
| Method | BF16 LoRA; language attention/MLP; vision frozen |
| Rank / alpha / dropout | 16 / 32 / 0 |
| Epochs / learning rate | 2 / 1e-4 |
| Microbatch / accumulation | 1 / 8 |
| Sequence limit / seed | 8192 / 20261210 |
| Data | 400 train, 40 dev, 40 held-out cases |
| Loss | Assistant text and tool-call tokens only |
| Checkpoint | Final completed; no held-out tuning |

## Train both models: Linux, one BF16-capable NVIDIA GPU

Run from a clone on the GPU machine. On a cluster, weight loading and training require an allocated GPU job.

```bash
python3 tools/h5_workflow.py stage --workspace .local/h5-replica
export LORA_ROOT="$PWD/.local/h5-replica"
export HF_HOME="$LORA_ROOT/cache/huggingface"
export XDG_CACHE_HOME="$LORA_ROOT/cache"
export TMPDIR="$LORA_ROOT/tmp"
python3.13 -m venv "$LORA_ROOT/env"
source "$LORA_ROOT/env/bin/activate"
python -m pip install torch==2.10.0 torchvision==0.25.0 --index-url https://download.pytorch.org/whl/cu128
python -m pip install -c "$LORA_ROOT/constraints.txt" unsloth==2026.12.5 unsloth_zoo==2026.12.4 transformers==5.17.0 peft==0.22.0 datasets==4.8.5 accelerate bitsandbytes safetensors huggingface_hub
python -m pip freeze > "$LORA_ROOT/logs/requirements-replica.txt"
python tools/h5_workflow.py download --workspace "$LORA_ROOT"
cd "$LORA_ROOT"
python verify_data.py
python h5_runtime_v2.py
python train_lora_v2.py --size 2B --resume auto
python train_lora_v2.py --size 4B --resume auto
```

`TRAINING_COMPLETE.json` must show 100/100 steps. Source revisions and captured package versions are supplied; a complete transitive environment lock is unavailable. Use the same recipe without held-out tuning. Adapt Slurm account, resources, workspace and module commands to the cluster; the recorded recipe uses one GPU and four CPU cores.



## Export matched before/after GGUFs

Return to the repository root. Git, CMake, a C++ compiler, an allocated GPU and at least 45 GiB free space are required.

```bash
python tools/h5_workflow.py register-export --workspace "$LORA_ROOT"
git clone https://github.com/ggml-org/llama.cpp.git "$LORA_ROOT/vendor/llama-cpp-h5-v1"
git -C "$LORA_ROOT/vendor/llama-cpp-h5-v1" checkout 7de1119facdc7d8184594929e9182774beaf16c4
python -m pip install -c "$LORA_ROOT/constraints.txt" -r "$LORA_ROOT/vendor/llama-cpp-h5-v1/requirements.txt"
python "$LORA_ROOT/h5_export_v1.py" --check-only
python "$LORA_ROOT/h5_export_v1.py" --size 2B
python "$LORA_ROOT/h5_export_v1.py" --size 4B
python tools/h5_workflow.py repair --workspace "$LORA_ROOT"
```

Both arms share conversion and Q4_K_M quantization. The separate header repair retains tensor payloads and original exports.



## Evaluate H5: 160 matched test attempts

Transfer corrected GGUFs and `artifacts.json` to the evaluation machine. Import into Bionic under `nlp-h5/qwen3.5-SIZE-ARM-h5v3-GGUF/ARM-Q4_K_M.gguf` (`SIZE`: `2b`/`4b`; `ARM`: `before`/`after`). Verify all four load with identical context/sampler settings and add their IDs to private settings.

```shell
uv run python tools/reproduce_study.py stage --phase h5 --condition direct --name h5-replica --artifacts .local/h5-artifacts.json
uv run python tools/reproduce_study.py stage --phase h5 --condition closed-direct --name h5-replica --artifacts .local/h5-artifacts.json
uv run python tools/reproduce_study.py dev --phase h5 --condition direct --name h5-replica
uv run python tools/reproduce_study.py dev --phase h5 --condition closed-direct --name h5-replica
```

Review each technical probe and complete a checklist for each setting. Example for `direct`; repeat for `closed-direct`:

```shell
uv run python tools/reproduce_study.py review --phase h5 --condition direct --name h5-replica --run RUN_DIRECTORY
uv run python tools/reproduce_study.py freeze --phase h5 --condition direct --name h5-replica --review .local/h5-direct-review.json
uv run python tools/reproduce_study.py run --phase h5 --condition direct --name h5-replica
```
 The two settings are 2B/direct and 4B/closed-direct. Use schedule rows with `--model`/`--task` to alternate before/after. Eight integration attempts are excluded from test scores.

## Evidence

The [H5 evidence archive](../results/h5-evidence-v1.zip) contains all eight before/after pairs with changed task outcomes, including regressions, and the H122 wording-limitation pair: 18 attempts in total. Extract it and open `index.html` to inspect tasks, answers, calls, observations, intermediate states and final assessments. Individual reviewer records are excluded. [Selection and checksum](../results/h5-evidence-manifest.json).

```shell
uv run python tools/export_h5_evidence.py --verify
```
