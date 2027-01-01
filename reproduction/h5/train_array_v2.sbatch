#!/bin/bash -l
# Account, partition and GPU feature constraint are supplied explicitly at submit.
# No --mem: this cluster registers RealMemory=1 for its nodes.
#SBATCH --job-name=nlp-h5-lora-v2
#SBATCH --array=0-1%1
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=4
#SBATCH --gpus=1
#SBATCH --time=03:00:00
#SBATCH --signal=B:USR1@120
#SBATCH --output=logs/train-v2-%A_%a.log
#SBATCH --error=logs/train-v2-%A_%a.err
module load python/miniconda || exit 1
set -Eeuo pipefail
LORA_ROOT="$(ws_find nlp_lora_h5)"
case "$LORA_ROOT" in /scratch/*) ;; *) exit 1 ;; esac
cd -- "$LORA_ROOT"
source env.sh
source env/bin/activate
export TOKENIZERS_PARALLELISM=false
export OMP_NUM_THREADS="${SLURM_CPUS_PER_TASK:-4}"
unset HF_HUB_OFFLINE
case "${SLURM_ARRAY_TASK_ID:?Run as the registered Slurm array}" in
  0) MODEL_SIZE=2B ;;
  1) MODEL_SIZE=4B ;;
  *) exit 2 ;;
esac
printf 'Model: %s; job: %s; host: %s\n' "$MODEL_SIZE" "$SLURM_JOB_ID" "$(hostname)"
nvidia-smi --query-gpu=name,memory.total,memory.used,driver_version --format=csv
# exec lets the Python checkpoint handler receive the Slurm time-warning signal.
exec python -u train_lora_v2.py --size "$MODEL_SIZE" --resume auto
