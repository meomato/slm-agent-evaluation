"""H5 argument compatibility check; CLI reads no weights and starts no training."""
import hashlib
import inspect
import json
import os
from pathlib import Path


def training_kwargs(recipe, out):
    # Same settings as v1, except the removed Transformers save_safetensors flag.
    # Transformers 5 Trainer uses save_pretrained / safetensors by default.
    return dict(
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
        report_to=[], push_to_hub=False)


TRAINER_KEYS = ('model', 'args', 'train_dataset', 'eval_dataset',
                'data_collator', 'processing_class', 'callbacks')


def check_signatures(arguments_class, trainer_class, kwargs):
    # Fail on unsupported fields; never silently drop recipe settings.
    inspect.signature(arguments_class).bind(**kwargs)
    inspect.signature(trainer_class).bind_partial(**dict.fromkeys(TRAINER_KEYS))
    return {'training_arguments_keywords': list(kwargs), 'trainer_keywords': list(TRAINER_KEYS),
            'unsupported_arguments': [], 'check': 'constructor signature binding only'}


def verify_release(root):
    release = json.loads((root/'H5_RELEASE_MANIFEST-v2.json').read_text(encoding='utf-8'))
    for name, digest in release['files_sha256'].items():
        actual = hashlib.sha256((root/name).read_bytes()).hexdigest()
        if actual != digest:
            raise ValueError(('H5 release file changed', name))
    return release


def main():
    # Separate CPU process: no Unsloth imports or CUDA probing required.
    root = Path(os.environ['LORA_ROOT']).resolve()
    verify_release(root)
    from transformers import TrainingArguments, Trainer, __version__
    plan = json.loads((root/'H5_PLAN-v1.json').read_text(encoding='utf-8'))
    checks = {}
    for size in ('2B', '4B'):
        out = root/'outputs'/('qwen3.5-'+size.lower()+'-lora-v2')
        checks[size] = check_signatures(TrainingArguments, Trainer, training_kwargs(plan['training'], out))
    report = {'transformers': __version__, 'checks': checks,
              'model_weights_loaded': False, 'training_started': False,
              'gpu_forward_backward_checked': False,
              'scope': 'Release hashes and installed Trainer/TrainingArguments signatures; GPU construction is checked in Slurm before model loading.'}
    print(json.dumps(report, indent=2))
    print('RUNTIME SIGNATURE CHECK PASSED; no training performed.')


if __name__ == '__main__':
    main()
