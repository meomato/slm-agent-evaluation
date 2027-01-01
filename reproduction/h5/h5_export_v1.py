"""Matched H5 before/after export. No training, generation or held-out reads."""
import argparse
from datetime import datetime, timezone
import gc
import hashlib
import inspect
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

REVISION = '7de1119facdc7d8184594929e9182774beaf16c4'


def sha(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for block in iter(lambda: f.read(8*1024*1024), b''):
            h.update(block)
    return h.hexdigest()


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def save(path, data):
    path = Path(path)
    temp = path.with_suffix(path.suffix+'.tmp')
    temp.write_text(json.dumps(data, indent=2, allow_nan=False)+'\n', encoding='utf-8')
    temp.replace(path)


def check_files(root, expected):
    for name, digest in expected.items():
        if sha(root/name) != digest:
            raise ValueError(('Artifact hash mismatch', name))


def tokenizer_match(base, adapted, rows, tools):
    if base.get_vocab() != adapted.get_vocab() or base.special_tokens_map != adapted.special_tokens_map:
        raise ValueError('Base and adapter tokenizer vocabulary/special tokens differ')
    for row in rows:
        opts = dict(tools=tools, tokenize=False, add_generation_prompt=False, enable_thinking=False)
        if base.apply_chat_template(row['messages'], **opts) != adapted.apply_chat_template(row['messages'], **opts):
            raise ValueError('Training/base chat-template rendering mismatch')
    probe = [{'role': 'user', 'content': 'Look up event example-observed-id.'}]
    opts = dict(tools=tools, tokenize=False, add_generation_prompt=True, enable_thinking=False)
    if base.apply_chat_template(probe, **opts) != adapted.apply_chat_template(probe, **opts):
        raise ValueError('Base and adapter generation prefixes differ')


def preflight(root):
    release = read(root/'H5_EXPORT_MANIFEST-v1.json')
    check_files(root, release['files_sha256'])
    inputs = read(root/'H5_EXPORT_INPUTS-v1.json')
    check_files(root, inputs['files_sha256'])
    vendor = root/'vendor/llama-cpp-h5-v1'
    actual = subprocess.check_output(['git', '-C', str(vendor), 'rev-parse', 'HEAD'], text=True).strip()
    if actual != REVISION or subprocess.check_output(['git', '-C', str(vendor), 'status', '--porcelain', '--untracked-files=no'], text=True).strip():
        raise ValueError('Converter revision/working tree differs from the export plan')
    # Imports and signature binding only. Do not initialize any model here.
    import torch
    from transformers import AutoConfig, AutoTokenizer, AutoModelForImageTextToText
    from peft import PeftModel
    from peft.tuners.lora import LoraModel
    inspect.signature(PeftModel.from_pretrained).bind_partial(None, 'adapter', is_trainable=False)
    inspect.signature(LoraModel.merge_and_unload).bind_partial(None, safe_merge=True)
    schemas = read(root/'data/tool_schemas.json')
    rows = [json.loads(s) for s in (root/'data/train.jsonl').read_text(encoding='utf-8').splitlines()[:2]]
    for size, condition in [('2B', 'direct'), ('4B', 'closed-direct')]:
        base = root/'models'/('qwen3.5-'+size.lower())
        source = inputs['models'][size]['source']
        if sha(base/'config.json') != source['config_sha256']:
            raise ValueError(('Base config changed', size))
        for name, info in source['weight_files'].items():
            if (base/name).stat().st_size != info['bytes']:
                raise ValueError(('Base weight size changed', size, name))
        config = AutoConfig.from_pretrained(base, local_files_only=True, trust_remote_code=False)
        if config.model_type != 'qwen3_5':
            raise ValueError(('Unexpected architecture', size))
        adapter = root/'outputs'/('qwen3.5-'+size.lower()+'-lora-v2')/'adapter'
        base_tok = AutoTokenizer.from_pretrained(base, local_files_only=True, trust_remote_code=False)
        adapter_tok = AutoTokenizer.from_pretrained(adapter, local_files_only=True, trust_remote_code=False)
        tokenizer_match(base_tok, adapter_tok, rows, schemas[condition])
    subprocess.run([sys.executable, str(vendor/'convert_hf_to_gguf.py'), '--help'], check=True, stdout=subprocess.DEVNULL)
    for executable in ('cmake', 'c++', 'git'):
        if not shutil.which(executable):
            raise RuntimeError('Missing export build tool: '+executable)
    print('EXPORT PREFLIGHT PASSED: hashes, pinned converter, imports, tokenizers; no weights loaded.', flush=True)
    return inputs, vendor


def verify_stage(receipt, identity, folder):
    data = read(receipt)
    if data['identity'] != identity:
        raise ValueError('Export identity changed; use a separate export version')
    check_files(folder, data['files_sha256'])


def command_artifact(path, command, identity):
    receipt = path.with_suffix(path.suffix+'.receipt.json')
    if receipt.exists():
        verify_stage(receipt, identity, path.parent)
        return
    if path.exists():
        raise FileExistsError('Partial unreceipted output preserved: '+str(path))
    subprocess.run([str(s) for s in command], check=True)
    with path.open('rb') as f:
        if f.read(4) != b'GGUF':
            raise ValueError('Exporter did not create a GGUF')
    save(receipt, {'identity': identity, 'files_sha256': {path.name: sha(path)},
                   'command': [str(s) for s in command], 'bytes': path.stat().st_size})


def merge(root, base, adapter, destination, identity):
    receipt = destination/'PAIR_COMPLETE.json'
    if receipt.exists():
        verify_stage(receipt, identity, destination)
        return
    if destination.exists():
        raise FileExistsError('Partial before/after checkpoints preserved: '+str(destination))
    import torch
    from transformers import AutoModelForImageTextToText
    from peft import PeftModel, get_peft_model_state_dict
    from safetensors.torch import load_file
    from safetensors import safe_open
    if not torch.cuda.is_available() or torch.cuda.device_count() != 1:
        raise RuntimeError('Merge requires this recipe\'s single allocated Slurm GPU')
    model = AutoModelForImageTextToText.from_pretrained(
        base, dtype=torch.bfloat16, device_map={'': 0}, attn_implementation='eager',
        local_files_only=True, trust_remote_code=False)
    # Both arms pass through the same BF16 load/save path. This avoids attributing
    # any original-checkpoint dtype conversion to the adapter's learned update.
    destination.mkdir()
    before_hf = destination/'before'
    after_hf = destination/'after'
    model.save_pretrained(before_hf, safe_serialization=True, max_shard_size='4GB')
    model = PeftModel.from_pretrained(model, adapter, is_trainable=False, local_files_only=True)
    expected = load_file(str(adapter/'adapter_model.safetensors'), device='cpu')
    actual = get_peft_model_state_dict(model)
    if set(expected) != set(actual):
        raise ValueError('Loaded adapter tensor set differs from saved adapter')
    for name, tensor in actual.items():
        if not torch.equal(tensor.detach().cpu(), expected[name].to(tensor.dtype)):
            raise ValueError(('Adapter tensor changed while loading', name))
    # A concrete merge witness, in addition to PEFT safe_merge's finite checks.
    witness = next((module.get_base_layer() for module in model.modules()
                    if hasattr(module, 'lora_B') and 'default' in module.lora_B
                    and torch.count_nonzero(module.lora_B['default'].weight).item()), None)
    if witness is None:
        raise ValueError('No nonzero LoRA update found')
    before = witness.weight.detach().cpu().clone()
    merged = model.merge_and_unload(safe_merge=True)
    if torch.equal(before, witness.weight.detach().cpu()):
        raise ValueError('Merge witness did not change base weights')
    if any('lora_' in name for name, _ in merged.named_parameters()):
        raise ValueError('Unmerged LoRA parameter remains')
    merged.save_pretrained(after_hf, safe_serialization=True, max_shard_size='4GB')
    # Use the same original tokenizer assets for before and after exports.
    copied = []
    for p in base.iterdir():
        if p.is_file() and (p.name.startswith(('tokenizer', 'vocab', 'merges', 'special_tokens', 'added_tokens', 'chat_template'))):
            shutil.copyfile(p, before_hf/p.name)
            shutil.copyfile(p, after_hf/p.name)
            copied.append(p.name)
    # Check every saved parameter: dtype/shape match and untouched weights stay
    # exactly equal. No forward pass or task outcome is consulted.
    indices = []
    for folder in (before_hf, after_hf):
        index = {}
        for shard in folder.glob('*.safetensors'):
            with safe_open(shard, framework='pt', device='cpu') as f:
                for name in f.keys():
                    if name in index:
                        raise ValueError('Duplicate saved tensor: '+name)
                    index[name] = shard
        indices.append(index)
    if set(indices[0]) != set(indices[1]):
        raise ValueError('Before/after HF tensor sets differ')
    targets = {name.removeprefix('base_model.model.').replace('.lora_A.weight', '.weight')
               for name in expected if '.lora_A.weight' in name}
    if not targets <= set(indices[0]):
        raise ValueError('Adapter targets missing from saved base checkpoint')
    changed = []
    for name in indices[0]:
        with safe_open(indices[0][name], framework='pt', device='cpu') as left, safe_open(indices[1][name], framework='pt', device='cpu') as right:
            a, b = left.get_tensor(name), right.get_tensor(name)
            if a.dtype != b.dtype or a.shape != b.shape:
                raise ValueError('Before/after tensor dtype or shape differs: '+name)
            if not torch.equal(a, b):
                if name not in targets:
                    raise ValueError('An unadapted weight changed: '+name)
                changed.append(name)
            del a, b
    if not changed:
        raise ValueError('No saved model weights changed after merging')
    files = {p.relative_to(destination).as_posix(): sha(p) for p in destination.rglob('*') if p.is_file()}
    save(receipt, {'identity': identity, 'files_sha256': files, 'all_adapter_tensors_match': True,
                   'merge_witness_changed': True, 'same_original_tokenizer_assets': copied,
                   'identical_bf16_load_save_path_for_both_arms': True,
                   'all_unadapted_saved_weights_byte_equal': True,
                   'changed_target_weights': changed,
                   'training_or_generation_performed': False})
    del merged, model, actual, expected, before, witness
    gc.collect()
    torch.cuda.empty_cache()


def gguf_summary(path, vendor):
    sys.path.insert(0, str(vendor/'gguf-py'))
    from gguf import GGUFReader, LlamaFileType
    reader = GGUFReader(path)
    fields = {k: v.contents() for k, v in reader.fields.items()
              if k.startswith(('tokenizer.', 'qwen35.')) or k in ('general.architecture', 'general.file_type')}
    if fields['general.architecture'] != 'qwen35' or fields['general.file_type'] != int(LlamaFileType.MOSTLY_Q4_K_M):
        raise ValueError('Unexpected GGUF architecture/quantization')
    layout = [(t.name, t.shape.tolist(), int(t.tensor_type)) for t in reader.tensors]
    return {'metadata_sha256': hashlib.sha256(json.dumps(fields, sort_keys=True).encode()).hexdigest(),
            'tensor_layout_sha256': hashlib.sha256(json.dumps(layout).encode()).hexdigest(),
            'tensor_count': len(layout), 'bytes': path.stat().st_size, 'sha256': sha(path)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check-only', action='store_true')
    parser.add_argument('--size', choices=['2B', '4B'])
    args = parser.parse_args()
    root = Path(os.environ['LORA_ROOT']).resolve()
    os.chdir(root)
    inputs, vendor = preflight(root)
    if args.check_only:
        return
    if not args.size:
        parser.error('--size required for export')
    started = time.monotonic()
    out = root/'exports/h5-matched-v1'/args.size.lower()
    out.mkdir(parents=True, exist_ok=True)
    identity = {'inputs_sha256': sha(root/'H5_EXPORT_INPUTS-v1.json'),
                'export_release_sha256': sha(root/'H5_EXPORT_MANIFEST-v1.json'),
                'converter_revision': REVISION, 'size': args.size}
    done = out/'EXPORT_COMPLETE.json'
    if done.exists():
        verify_stage(done, identity, out)
        print('Existing matched export verified; no repeated work.', flush=True)
        return
    if shutil.disk_usage(root).free < 45*2**30:
        raise RuntimeError('Need at least45GiB free in scratch for preserved intermediate exports')
    build = root/'exports/h5-matched-v1/build'
    subprocess.run(['cmake', '-S', str(vendor), '-B', str(build),
                    '-DCMAKE_BUILD_TYPE=Release', '-DGGML_CUDA=OFF', '-DGGML_NATIVE=OFF',
                    '-DLLAMA_OPENSSL=OFF', '-DLLAMA_BUILD_TESTS=OFF', '-DLLAMA_BUILD_EXAMPLES=OFF',
                    '-DLLAMA_BUILD_SERVER=OFF', '-DLLAMA_BUILD_APP=OFF'], check=True)
    subprocess.run(['cmake', '--build', str(build), '--target', 'llama-quantize', '-j', '4'], check=True)
    quantizer = build/'bin/llama-quantize'
    base = root/'models'/('qwen3.5-'+args.size.lower())
    adapter = root/'outputs'/('qwen3.5-'+args.size.lower()+'-lora-v2')/'adapter'
    weights = inputs['models'][args.size]['source']['weight_files']
    source_hashes = {name: sha(base/name) for name in weights}
    save(out/'SOURCE_WEIGHT_HASHES.json', source_hashes)
    pair = out/'hf-pair'
    merge(root, base, adapter, pair, identity)
    summaries = {}
    for label, source in [('before', pair/'before'), ('after', pair/'after')]:
        f16 = out/(label+'-F16.gguf')
        q4 = out/(label+'-Q4_K_M.gguf')
        command_artifact(f16, [sys.executable, vendor/'convert_hf_to_gguf.py', source,
                              '--outtype', 'f16', '--outfile', f16], identity)
        command_artifact(q4, [quantizer, f16, q4, 'Q4_K_M', '4'], identity)
        summaries[label] = gguf_summary(q4, vendor)
    if summaries['before']['metadata_sha256'] != summaries['after']['metadata_sha256']:
        raise ValueError('Before/after tokenizer or architecture metadata differs')
    if summaries['before']['tensor_layout_sha256'] != summaries['after']['tensor_layout_sha256']:
        raise ValueError('Before/after quantized tensor layouts differ')
    if summaries['before']['sha256'] == summaries['after']['sha256']:
        raise ValueError('Before/after exports are byte-identical; investigate merge')
    for name, digest in source_hashes.items():
        if sha(base/name) != digest:
            raise ValueError('Original source weights changed during export')
    save(done, {'identity': identity,
                'files_sha256': {label+'-Q4_K_M.gguf': s['sha256'] for label, s in summaries.items()},
                'summaries': summaries, 'same_converter_quantizer_tokenizer_and_layout': True,
                'source_weight_sha256': source_hashes, 'quantizer_sha256': sha(quantizer),
                'elapsed_export_seconds': time.monotonic()-started,
                'finished_at': datetime.now(timezone.utc).isoformat(), 'job_id': os.environ.get('SLURM_JOB_ID'),
                'training_or_generation_performed': False, 'heldout_evaluation_performed': False,
                'runtime_loading_and_tool_call_compatibility': 'Not checked by export; requires a separate pre-evaluation smoke check.'})
    print('MATCHED EXPORT COMPLETE', args.size, flush=True)
    print('No training, generation or held-out evaluation performed.', flush=True)


if __name__ == '__main__':
    main()
