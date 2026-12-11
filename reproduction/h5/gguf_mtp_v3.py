"""Remove all stale MTP-header declarations; retain original tensor payload exactly."""
import hashlib
import json
from pathlib import Path
import re
import struct
from gguf_mtp_v2 import FORMATS, number, text, value, planned_edits


def header_plan(source, layers):
    edits, names, old_payload = planned_edits(source, layers)
    arrays = {}; alignment = 32
    with Path(source).open('rb') as f:
        f.seek(8); nt, nk = number(f, 'Q'), number(f, 'Q')
        for _ in range(nk):
            key, kind = text(f), number(f, 'I')
            if kind == 9:
                subtype = number(f, 'I'); count_position = f.tell(); count = number(f, 'Q'); start = f.tell()
                if key == 'qwen35.attention.recurrent_layers':
                    if subtype != 7 or count != layers+1:
                        raise ValueError('Unexpected recurrent-layer array')
                    flags = f.read(count)
                    if len(flags) != count or any(x not in (0, 1) for x in flags):
                        raise ValueError('Invalid recurrent-layer flags')
                    arrays[key] = {'count_offset': count_position, 'data_offset': start,
                                   'count': count, 'flags': list(flags)}
                else:
                    if key.startswith('qwen35.') and count == layers+1:
                        raise ValueError('Additional per-layer array needs explicit review: '+key)
                    if subtype in FORMATS:
                        f.seek(count*struct.calcsize(FORMATS[subtype]), 1)
                    else:
                        for _ in range(count):
                            value(f, subtype)
            elif key == 'general.alignment':
                alignment = value(f, kind, True)
            else:
                value(f, kind)
        directory_start = f.tell()
        for _ in range(nt):
            text(f); nd = number(f, 'I')
            for _ in range(nd):
                number(f, 'Q')
            number(f, 'I'); number(f, 'Q')
        header_end = f.tell()
        if old_payload != ((header_end+alignment-1)//alignment)*alignment:
            raise ValueError('Header alignment disagreement')
        f.seek(0); original = f.read(old_payload)
    if set(arrays) != {'qwen35.attention.recurrent_layers'}:
        raise ValueError('Missing recurrent-layer metadata array')
    array = arrays['qwen35.attention.recurrent_layers']
    if any(original[header_end:]):
        raise ValueError('Unexpected nonzero header padding')
    modified = bytearray(original[:header_end])
    for edit in edits:
        struct.pack_into('<I', modified, edit['offset'], edit['after'])
    struct.pack_into('<Q', modified, array['count_offset'], layers)
    del modified[array['data_offset']+layers]
    modified.extend(b'\0'*((-len(modified)) % alignment))
    # Tensor descriptors after the shortened array must remain byte-identical.
    if modified[directory_start-1:header_end-1] != original[directory_start:header_end]:
        raise ValueError('Tensor directory changed')
    return original, bytes(modified), {'scalar_edits': edits,
        'recurrent_layers_before': array['flags'], 'recurrent_layers_after': array['flags'][:layers],
        'original_payload_offset': old_payload, 'new_payload_offset': len(modified),
        'tensor_count': len(names), 'tensor_directory_unchanged': True}


def copy_corrected(source, target, layers, expected_sha):
    source, target = Path(source), Path(target)
    old_header, new_header, plan = header_plan(source, layers)
    partial = target.with_suffix(target.suffix+'.partial')
    if target.exists() or partial.exists():
        raise FileExistsError('Existing metadata correction output must be preserved')
    target.parent.mkdir(parents=True, exist_ok=True)
    incoming_hash, outgoing_hash, payload_hash = hashlib.sha256(), hashlib.sha256(), hashlib.sha256()
    incoming_hash.update(old_header); outgoing_hash.update(new_header)
    with source.open('rb') as incoming, partial.open('xb') as outgoing:
        if incoming.read(len(old_header)) != old_header:
            raise ValueError('Source header changed')
        outgoing.write(new_header)
        for block in iter(lambda: incoming.read(8*1024*1024), b''):
            incoming_hash.update(block); outgoing_hash.update(block); payload_hash.update(block)
            outgoing.write(block)
        outgoing.flush()
    if incoming_hash.hexdigest() != expected_sha:
        raise ValueError('Source hash mismatch; partial output retained')
    # Verify structural invariants in the actual written file.
    from gguf_mtp_v2 import inspect_header
    fields, names, offset = inspect_header(partial)
    with partial.open('rb') as written:
        if written.read(len(new_header)) != new_header:
            raise ValueError('Written header differs from the planned complete correction')
    if fields['qwen35.block_count']['value'] != layers or fields['qwen35.nextn_predict_layers']['value'] != 0:
        raise ValueError('Scalar metadata correction failed')
    if offset != len(new_header) or len(names) != plan['tensor_count']:
        raise ValueError('Written directory/payload offset mismatch')
    expected_size = source.stat().st_size+len(new_header)-len(old_header)
    if partial.stat().st_size != expected_size:
        raise ValueError('Unexpected output size')
    partial.rename(target)
    return {'path': str(target.resolve()), 'source': str(source.resolve()),
        'source_sha256': incoming_hash.hexdigest(), 'sha256': outgoing_hash.hexdigest(),
        'bytes': target.stat().st_size, 'tensor_payload_sha256': payload_hash.hexdigest(),
        'tensor_payload_copied_byte_for_byte': True, 'header_plan': plan}


def main():
    root = Path(__file__).resolve().parent
    original = json.loads((root/'GGUF_ARTIFACT_VALIDATION-v1.json').read_text(encoding='utf-8'))
    out = root/'models-gguf-v3'; out.mkdir(exist_ok=False)
    report = {'status': 'in_progress', 'models': {}, 'runtime_compatibility_checked': False, 'heldout_evaluation_performed': False}
    for size, layers in [('2b', 24), ('4b', 32)]:
        files = {}
        for arm in ('before', 'after'):
            name = arm+'-Q4_K_M.gguf'
            source = original['models'][size]['files'][name]
            result = copy_corrected(source['path'], out/size/name, layers, source['sha256'])
            files[name] = result
            (out/size/(name+'.REPAIR.json')).write_text(json.dumps(result, indent=2)+'\n')
            print('CONSISTENT HEADER COPY COMPLETE', size, arm, result['sha256'], flush=True)
        report['models'][size] = {'files': files, 'decoder_layers': layers}
    report['status'] = 'complete'
    with (root/'GGUF_ARTIFACT_VALIDATION-v3.json').open('x', encoding='utf-8') as f:
        f.write(json.dumps(report, indent=2)+'\n')


if __name__ == '__main__':
    main()
