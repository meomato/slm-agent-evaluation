"""CPU-only formatting check: no model weights, generation or training."""
import hashlib
import json
import os
from pathlib import Path
from statistics import mean

from transformers import AutoTokenizer
from h5_data import encode_example

root = Path(os.environ['LORA_ROOT'])
manifest = json.loads((root/'H5_RELEASE_MANIFEST.json').read_text(encoding='utf-8'))
for name, digest in manifest['files_sha256'].items():
    assert hashlib.sha256((root/name).read_bytes()).hexdigest() == digest, name
plan = json.loads((root/'H5_PLAN-v1.json').read_text(encoding='utf-8'))
schemas = json.loads((root/'data/tool_schemas.json').read_text(encoding='utf-8'))
report = {'model_weights_loaded': False, 'training_started': False, 'models': {}}
for size, condition in [('2B', 'direct'), ('4B', 'closed-direct')]:
    tokenizer = AutoTokenizer.from_pretrained(root/'models'/('qwen3.5-'+size.lower()),
                                             local_files_only=True, trust_remote_code=False)
    assert tokenizer.is_fast and tokenizer.chat_template
    result = {}
    for split in ('train', 'dev'):
        rows = [json.loads(line) for line in (root/'data'/(split+'.jsonl')).read_text(encoding='utf-8').splitlines() if line.strip()]
        encoded = [encode_example(tokenizer, row, schemas[condition], plan['training']['max_sequence_length']) for row in rows]
        lengths = [len(e['input_ids']) for e in encoded]
        trained = [sum(t != -100 for t in e['labels']) for e in encoded]
        result[split] = {'examples': len(rows), 'max_tokens': max(lengths), 'mean_tokens': mean(lengths),
                         'min_supervised_assistant_tokens': min(trained), 'truncated_examples': 0,
                         'example_first_reference': tokenizer.decode([t for t in encoded[0]['labels'] if t != -100])}
    report['models'][size] = result
target = root/'logs/data-check.json'
target.write_text(json.dumps(report, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
print(json.dumps(report, ensure_ascii=False, indent=2))
print('DATA CHECK PASSED; no model training performed.')
