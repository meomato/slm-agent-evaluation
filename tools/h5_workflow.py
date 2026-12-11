"""Portable H5 preparation. Training/export remain explicit separate commands."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT/'reproduction/h5'
REVISION = '7de1119facdc7d8184594929e9182774beaf16c4'


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def sha(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(8*1024*1024), b''):
            digest.update(block)
    return digest.hexdigest()


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('x', encoding='utf-8') as stream:
        json.dump(value, stream, indent=2)
        stream.write('\n')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['stage', 'download', 'register-export', 'repair'])
    parser.add_argument('--workspace', type=Path, required=True)
    args = parser.parse_args()
    workspace = args.workspace.resolve()
    if args.command == 'stage':
        if workspace.exists():
            raise FileExistsError('Choose a new, empty workspace path')
        shutil.copytree(KIT, workspace)
        for folder in ('cache', 'tmp', 'logs', 'models', 'outputs', 'exports'):
            (workspace/folder).mkdir(exist_ok=True)
        release = read(workspace/'H5_RELEASE_MANIFEST-v2.json')
        for name, digest in release['files_sha256'].items():
            if sha(workspace/name) != digest:
                raise ValueError('Historical training release bytes differ: '+name)
        print('Training kit copied and verified; no download or training performed.')
    elif args.command == 'download':
        from huggingface_hub import snapshot_download
        sources = read(workspace/'sources.json')
        for size, source in sources.items():
            target = workspace/'models'/('qwen3.5-'+size.lower())
            snapshot_download(repo_id=source['repo_id'], revision=source['revision'], local_dir=target,
                              allow_patterns=['*.json', '*.jinja', '*.txt', '*.model', '*.tiktoken', '*.safetensors'])
            if sha(target/'config.json') != source['config_sha256']:
                raise ValueError('Downloaded config differs from the pinned source')
            for name, info in source['weight_files'].items():
                if (target/name).stat().st_size != info['bytes']:
                    raise ValueError('Incomplete model weight: '+name)
        save(workspace/'models/sources.json', sources)
        print('Pinned checkpoints downloaded; training has not started.')
    elif args.command == 'register-export':
        sources = read(workspace/'models/sources.json')
        files = ['models/sources.json', 'H5_PLAN-v1.json', 'H5_RELEASE_MANIFEST-v2.json']
        models = {}
        for size in ('2B', '4B'):
            folder = 'outputs/qwen3.5-'+size.lower()+'-lora-v2'
            done = read(workspace/folder/'TRAINING_COMPLETE.json')
            if not done['completed'] or done['global_step'] != done['expected_steps']:
                raise ValueError('Training is not complete: '+size)
            for path in (workspace/folder/'adapter').rglob('*'):
                if path.is_file():
                    files.append(path.relative_to(workspace).as_posix())
            files += [folder+'/'+name for name in ('RUN_IDENTITY.json', 'TRAINING_COMPLETE.json', 'TRAINING_ARGUMENTS.json', 'TRAINABLE_PARAMETERS.json')]
            models[size] = {'source': sources[size], 'condition': 'direct' if size == '2B' else 'closed-direct',
                            'adapter_sha256': sha(workspace/folder/'adapter/adapter_model.safetensors')}
        save(workspace/'H5_EXPORT_INPUTS-v1.json', {'id': 'new-reproduction-export',
             'converter_revision': REVISION, 'models': models,
             'files_sha256': {name: sha(workspace/name) for name in files}})
        save(workspace/'H5_EXPORT_MANIFEST-v1.json', {'id': 'new-reproduction-export-release',
             'files_sha256': {name: sha(workspace/name) for name in ('h5_export_v1.py', 'H5_EXPORT_INPUTS-v1.json')}})
        print('Fresh export inputs registered; no model loaded or converted.')
    else:
        sys.path.insert(0, str(workspace))
        from gguf_mtp_v3 import copy_corrected
        result = {'status': 'complete', 'models': {}}
        for size, layers in (('2b', 24), ('4b', 32)):
            folder = workspace/'exports/h5-matched-v1'/size
            done = read(folder/'EXPORT_COMPLETE.json')
            if not done['same_converter_quantizer_tokenizer_and_layout']:
                raise ValueError('Matched export checks failed')
            outputs = {}
            for arm in ('before', 'after'):
                name = arm+'-Q4_K_M.gguf'
                source, target = folder/name, workspace/'exports/h5-matched-v3'/size/name
                target.parent.mkdir(parents=True, exist_ok=True)
                outputs[name] = copy_corrected(source, target, layers, done['files_sha256'][name])
            result['models'][size] = {'files': outputs}
        save(workspace/'artifacts.json', result)
        print('Separate corrected-header copies saved; original exports retained.')


if __name__ == '__main__':
    main()
