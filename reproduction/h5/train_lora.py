"""Train one registered H5 LoRA. Reads train/dev only; no held-out evaluation."""
import argparse
from datetime import datetime, timezone
import hashlib
import importlib.metadata as md
import json
import math
import os
from pathlib import Path
import signal
import sys
import time


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def save(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix+'.tmp')
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False)+'\n', encoding='utf-8')
    tmp.replace(path)


STOP_REQUESTED = False


def request_stop(signum, frame):
    global STOP_REQUESTED
    STOP_REQUESTED = True
    print('Slurm time warning: will checkpoint at the next optimizer step.', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--size', required=True, choices=['2B', '4B'])
    parser.add_argument('--resume', choices=['auto', 'never'], default='auto')
    args = parser.parse_args()
    started = time.monotonic()
    root = Path(os.environ['LORA_ROOT']).resolve()
    os.chdir(root)
    release = read(root/'H5_RELEASE_MANIFEST.json')
    for name, digest in release['files_sha256'].items():
        assert sha(root/name) == digest, ('H5 release file changed', name)
    plan = read(root/'H5_PLAN-v1.json')
    recipe = plan['training']
    source = read(root/'models/sources.json')[args.size]
    model_path = root/'models'/('qwen3.5-'+args.size.lower())
    assert source['download_complete'] and sha(model_path/'config.json') == source['config_sha256']
    out = root/'outputs'/('qwen3.5-'+args.size.lower()+'-lora-v1')
    out.mkdir(parents=True, exist_ok=True)
    condition = 'direct' if args.size == '2B' else 'closed-direct'
    run_identity = {'model_source': source, 'condition': condition,
                    'plan_sha256': sha(root/'H5_PLAN-v1.json'),
                    'release_sha256': sha(root/'H5_RELEASE_MANIFEST.json')}
    identity_file = out/'RUN_IDENTITY.json'
    if identity_file.exists():
        assert read(identity_file) == run_identity, 'Changed recipe/source must use a separate run version'
    else:
        save(identity_file, run_identity)
    if (out/'TRAINING_COMPLETE.json').exists():
        print('Already completed; existing adapter and run preserved.', flush=True)
        return
    for sig in (signal.SIGUSR1, signal.SIGTERM):
        signal.signal(sig, request_stop)

    # Import Unsloth before Transformers/PEFT so its training patches apply.
    from unsloth import FastVisionModel
    import torch
    from datasets import Dataset
    from transformers import AutoTokenizer, Trainer, TrainerCallback, TrainingArguments, set_seed
    from transformers.trainer_utils import get_last_checkpoint
    from h5_data import AssistantCollator, encode_example

    assert torch.cuda.is_available(), 'Run through Slurm with one allocated GPU'
    assert torch.cuda.is_bf16_supported(), 'Use type_e/type_f/type_h, not V100'
    assert torch.cuda.device_count() == 1, 'This registered recipe uses exactly one visible GPU'
    set_seed(recipe['seed'])
    tokenizer = AutoTokenizer.from_pretrained(model_path, local_files_only=True, trust_remote_code=False)
    assert tokenizer.is_fast and tokenizer.chat_template
    if tokenizer.pad_token_id is None:
        tokenizer.pad_token = tokenizer.eos_token
    tokenizer.padding_side = 'right'
    tools = read(root/'data/tool_schemas.json')[condition]
    prepared = {}; token_summary = {}
    for split in ('train', 'dev'):
        rows = [json.loads(line) for line in (root/'data'/(split+'.jsonl')).read_text(encoding='utf-8').splitlines() if line.strip()]
        assert len(rows) == plan[split+'_cases']
        records = [encode_example(tokenizer, row, tools, recipe['max_sequence_length']) for row in rows]
        prepared[split] = Dataset.from_list(records)
        token_summary[split] = {'examples': len(records), 'input_tokens': sum(len(r['input_ids']) for r in records),
                                'supervised_assistant_tokens': sum(sum(t != -100 for t in r['labels']) for r in records),
                                'max_length': max(len(r['input_ids']) for r in records),
                                'user_system_tool_result_loss': 'masked out', 'truncation': 'none'}
    save(out/'TOKENIZATION.json', token_summary)
    print('TOKENIZATION', json.dumps(token_summary), flush=True)
    model, processor = FastVisionModel.from_pretrained(
        model_name=str(model_path), dtype=torch.bfloat16, load_in_4bit=False,
        full_finetuning=False, use_gradient_checkpointing='unsloth',
        max_seq_length=recipe['max_sequence_length'], trust_remote_code=False, local_files_only=True)
    model = FastVisionModel.get_peft_model(
        model, finetune_vision_layers=False, finetune_language_layers=True,
        finetune_attention_modules=True, finetune_mlp_modules=True,
        r=recipe['rank'], lora_alpha=recipe['alpha'], lora_dropout=recipe['dropout'],
        bias=recipe['bias'], random_state=recipe['seed'],
        use_gradient_checkpointing='unsloth', use_rslora=False)
    model.config.use_cache = False
    trained = [(name, p) for name, p in model.named_parameters() if p.requires_grad]
    assert trained and all('lora_' in name for name, _ in trained), 'Unexpected non-LoRA trainable parameter'
    assert not any('visual' in name or 'vision' in name for name, _ in trained), 'Vision must remain frozen'
    save(out/'TRAINABLE_PARAMETERS.json', {'names': [name for name, _ in trained],
        'count': sum(p.numel() for _, p in trained), 'base_total': sum(p.numel() for p in model.parameters()),
        'gpu': torch.cuda.get_device_name(0), 'cuda_runtime': torch.version.cuda,
        'packages': {p: md.version(p) for p in ['torch', 'unsloth', 'unsloth_zoo', 'transformers', 'peft', 'datasets']}})
    FastVisionModel.for_training(model)
    expected_steps = math.ceil(plan['train_cases']/recipe['gradient_accumulation'])*recipe['epochs']

    class Progress(TrainerCallback):
        def on_step_end(self, args_, state, control, **kwargs):
            if STOP_REQUESTED:
                control.should_save = True
                control.should_training_stop = True
            save(out/'PROGRESS.json', {'step': state.global_step, 'expected_steps': expected_steps,
                'epoch': state.epoch, 'elapsed_seconds_in_this_process': time.monotonic()-started,
                'stop_requested': STOP_REQUESTED})
            return control

        def on_log(self, args_, state, control, logs=None, **kwargs):
            if logs and any(isinstance(v, float) and not math.isfinite(v) for v in logs.values()):
                raise FloatingPointError('Non-finite training log; preserve failure instead of silently continuing')

    training_args = TrainingArguments(
        output_dir=str(out), per_device_train_batch_size=recipe['per_device_batch_size'],
        per_device_eval_batch_size=1, gradient_accumulation_steps=recipe['gradient_accumulation'],
        num_train_epochs=recipe['epochs'], learning_rate=recipe['learning_rate'],
        bf16=True, fp16=False, optim=recipe['optimizer'],
        gradient_checkpointing=True, gradient_checkpointing_kwargs={'use_reentrant': False},
        logging_steps=5, logging_nan_inf_filter=False,
        save_strategy='steps', save_steps=recipe['checkpoint_steps'],
        save_total_limit=recipe['keep_checkpoints'], eval_strategy='epoch',
        prediction_loss_only=True, remove_unused_columns=False,
        dataloader_num_workers=0, seed=recipe['seed'], data_seed=recipe['seed'],
        report_to=[], push_to_hub=False, save_safetensors=True)
    save(out/'TRAINING_ARGUMENTS.json', training_args.to_dict())
    trainer = Trainer(model=model, args=training_args,
        train_dataset=prepared['train'], eval_dataset=prepared['dev'],
        data_collator=AssistantCollator(tokenizer.pad_token_id),
        processing_class=tokenizer, callbacks=[Progress()])
    previous = get_last_checkpoint(str(out))
    if previous and args.resume == 'never':
        raise FileExistsError('Existing checkpoint; use --resume auto to preserve optimizer/RNG state')
    torch.cuda.reset_peak_memory_stats()
    result = trainer.train(resume_from_checkpoint=previous if args.resume == 'auto' else None)
    trainer.save_state()
    receipt = {'size': args.size, 'condition': condition, 'global_step': trainer.state.global_step,
               'expected_steps': expected_steps, 'resume_checkpoint': previous,
               'completed': trainer.state.global_step >= expected_steps,
               'metrics': result.metrics, 'tokenization': token_summary,
               'elapsed_seconds_in_this_process': time.monotonic()-started,
               'torch_max_allocated_gib': torch.cuda.max_memory_allocated()/2**30,
               'torch_max_reserved_gib': torch.cuda.max_memory_reserved()/2**30,
               'memory_scope': 'This PyTorch process, not all GPU processes or model-only memory.',
               'gpu': torch.cuda.get_device_name(0), 'job_id': os.environ.get('SLURM_JOB_ID'),
               'finished_at': datetime.now(timezone.utc).isoformat(),
               'heldout_evaluation_performed': False}
    if not receipt['completed']:
        save(out/('INTERRUPTED-'+str(os.environ.get('SLURM_JOB_ID', 'local'))+'.json'), receipt)
        print('Interrupted with checkpoint; rerun the same array task to resume.', flush=True)
        raise SystemExit(75)
    adapter = out/'adapter'
    trainer.save_model(str(adapter))
    tokenizer.save_pretrained(adapter)
    save(adapter/'H5_SOURCE.json', run_identity)
    save(out/'TRAINING_COMPLETE.json', receipt)
    print('TRAINING COMPLETE:', args.size, str(adapter), flush=True)
    print('This is training completion, not a held-out quality improvement claim.', flush=True)


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        folder = Path(os.environ.get('LORA_ROOT', '.'))/'logs'
        folder.mkdir(parents=True, exist_ok=True)
        save(folder/('training-error-'+str(os.environ.get('SLURM_JOB_ID', 'local'))+'.json'), {
            'time': datetime.now(timezone.utc).isoformat(), 'type': type(error).__name__,
            'error': str(error), 'training_success_claimed': False})
        raise
