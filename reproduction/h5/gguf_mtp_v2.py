"""Correct stale no-weight MTP metadata in separate copies; never edit input GGUFs."""
import hashlib
import json
from pathlib import Path
import re
import struct
import time

FORMATS = {0: 'B', 1: 'b', 2: 'H', 3: 'h', 4: 'I', 5: 'i', 6: 'f', 7: '?', 10: 'Q', 11: 'q', 12: 'd'}


def number(stream, fmt):
    length = struct.calcsize(fmt)
    data = stream.read(length)
    if len(data) != length:
        raise ValueError('Truncated GGUF header')
    return struct.unpack('<'+fmt, data)[0]


def text(stream):
    length = number(stream, 'Q')
    if length > 1024**3:
        raise ValueError('Invalid GGUF string length')
    data = stream.read(length)
    if len(data) != length:
        raise ValueError('Truncated GGUF string')
    return data.decode('utf-8')


def value(stream, kind, keep=False):
    if kind in FORMATS:
        result = number(stream, FORMATS[kind])
        return result if keep else None
    if kind == 8:
        if keep:
            return text(stream)
        stream.seek(number(stream, 'Q'), 1)
    elif kind == 9:
        subtype, count = number(stream, 'I'), number(stream, 'Q')
        if count > 1024**3:
            raise ValueError('Invalid GGUF array length')
        if subtype in FORMATS:
            stream.seek(count*struct.calcsize(FORMATS[subtype]), 1)
        else:
            for _ in range(count):
                value(stream, subtype)
    else:
        raise ValueError('Unsupported GGUF metadata type')


def inspect_header(path):
    with Path(path).open('rb') as stream:
        if stream.read(4) != b'GGUF' or number(stream, 'I') != 3:
            raise ValueError('Expected little-endian GGUFv3')
        tensor_count, key_count = number(stream, 'Q'), number(stream, 'Q')
        fields = {}
        wanted = {'general.architecture', 'general.alignment', 'qwen35.block_count', 'qwen35.nextn_predict_layers'}
        for _ in range(key_count):
            key, kind = text(stream), number(stream, 'I')
            position = stream.tell()
            result = value(stream, kind, key in wanted)
            if key in wanted:
                if key in fields:
                    raise ValueError('Duplicate metadata key: '+key)
                fields[key] = {'value': result, 'kind': kind, 'offset': position}
        names = []
        for _ in range(tensor_count):
            name, dimensions = text(stream), number(stream, 'I')
            if dimensions > 8:
                raise ValueError('Unexpected tensor dimensions')
            for _ in range(dimensions):
                number(stream, 'Q')
            number(stream, 'I'); number(stream, 'Q')
            names.append(name)
        alignment = fields.get('general.alignment', {}).get('value', 32)
        if not isinstance(alignment, int) or alignment <= 0 or alignment > 4096:
            raise ValueError('Invalid tensor alignment')
        payload_offset = ((stream.tell()+alignment-1)//alignment)*alignment
    return fields, names, payload_offset


def planned_edits(path, layers):
    fields, names, payload_offset = inspect_header(path)
    if fields.get('general.architecture', {}).get('value') != 'qwen35':
        raise ValueError('Only the inspected dense qwen35 exports are eligible')
    if any('nextn' in name.lower() or 'mtp' in name.lower() for name in names):
        raise ValueError('Real MTP tensors present; refusing metadata-only correction')
    observed_layers = {int(m[1]) for name in names if (m := re.search(r'blk\.(\d+)\.', name))}
    if observed_layers != set(range(layers)):
        raise ValueError('Unexpected or incomplete decoder layer set')
    expected = {'qwen35.block_count': (layers+1, layers), 'qwen35.nextn_predict_layers': (1, 0)}
    edits = []
    for key, (old, new) in expected.items():
        field = fields.get(key, {})
        if field.get('kind') != 4 or field.get('value') != old:
            raise ValueError('Not the expected stale MTP metadata: '+key)
        edits.append({'key': key, 'offset': field['offset'], 'before': old, 'after': new})
    return edits, names, payload_offset


def copy_corrected(source, target, layers, expected_sha):
    source, target = Path(source), Path(target)
    edits, names, payload_offset = planned_edits(source, layers)
    if target.exists() or target.with_suffix(target.suffix+'.partial').exists():
        raise FileExistsError('Preserve existing correction output')
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_suffix(target.suffix+'.partial')
    original_hash, output_hash, payload_hash = hashlib.sha256(), hashlib.sha256(), hashlib.sha256()
    prefix_size = max(row['offset']+4 for row in edits)
    with source.open('rb') as incoming, partial.open('xb') as outgoing:
        prefix = incoming.read(prefix_size)
        original_hash.update(prefix)
        modified = bytearray(prefix)
        for row in edits:
            struct.pack_into('<I', modified, row['offset'], row['after'])
        outgoing.write(modified); output_hash.update(modified)
        position = prefix_size
        for block in iter(lambda: incoming.read(8*1024*1024), b''):
            original_hash.update(block); output_hash.update(block); outgoing.write(block)
            # The entire tensor directory, alignment and payload are copied exactly.
            if position+len(block) > payload_offset:
                payload_hash.update(block[max(0, payload_offset-position):])
            position += len(block)
        outgoing.flush()
    if original_hash.hexdigest() != expected_sha:
        raise ValueError('Original GGUF changed after its export validation; partial output retained')
    after_fields, after_names, after_payload = inspect_header(partial)
    if after_names != names or after_payload != payload_offset:
        raise ValueError('Tensor directory or offsets changed')
    for row in edits:
        if after_fields[row['key']]['value'] != row['after']:
            raise ValueError('Correction not written')
    if source.stat().st_size != partial.stat().st_size:
        raise ValueError('File length changed')
    partial.rename(target)
    return {'source': str(source.resolve()), 'target': str(target.resolve()),
            'source_sha256': original_hash.hexdigest(), 'sha256': output_hash.hexdigest(),
            'bytes': target.stat().st_size, 'edits': edits, 'tensor_count': len(names),
            'tensor_payload_sha256': payload_hash.hexdigest(),
            'tensor_payload_copied_byte_for_byte': True, 'tensor_payload_offset': payload_offset}


def main():
    root = Path(__file__).resolve().parent
    original = json.loads((root/'GGUF_ARTIFACT_VALIDATION-v1.json').read_text(encoding='utf-8'))
    target = root/'models-gguf-v2'
    target.mkdir(exist_ok=False)
    report = {'status': 'in_progress', 'amendment': 'MTP_METADATA_AMENDMENT-v1.json',
              'models': {}, 'runtime_compatibility_checked': False, 'heldout_evaluation_performed': False}
    for size, layers in [('2b', 24), ('4b', 32)]:
        files = {}
        for arm in ('before', 'after'):
            name = arm+'-Q4_K_M.gguf'
            source = original['models'][size]['files'][name]
            result = copy_corrected(source['path'], target/size/name, layers, source['sha256'])
            files[name] = {**result, 'path': result['target']}
            print('MTP METADATA COPY COMPLETE', size, arm, result['sha256'], flush=True)
            (target/'PROGRESS.json').write_text(json.dumps({'size': size, 'arm': arm, 'completed_at': time.time()}, indent=2)+'\n')
        report['models'][size] = {'files': files, 'decoder_layers': layers}
    report['status'] = 'complete'
    with (root/'GGUF_ARTIFACT_VALIDATION-v2.json').open('x', encoding='utf-8') as f:
        f.write(json.dumps(report, indent=2)+'\n')


if __name__ == '__main__':
    main()
