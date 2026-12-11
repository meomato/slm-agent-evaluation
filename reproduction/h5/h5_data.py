"""Assistant-only token supervision for the model's own Qwen chat template."""
import json
import re

HEADER = re.compile(r'<\|im_start\|>(system|user|assistant|tool)\n')
END = '<|im_end|>'


def encode_example(tokenizer, row, tools, max_length):
    # Refuse role-marker injection into the masking parser. Dataset-authoring
    # validation supplies ordinary note instructions, not synthetic ChatML roles.
    raw = json.dumps(row['messages'], ensure_ascii=False)
    if '<|im_start|>' in raw or END in raw:
        raise ValueError('Embedded chat role delimiter: '+row['id'])
    text = tokenizer.apply_chat_template(row['messages'], tools=tools, tokenize=False,
                                         add_generation_prompt=False, enable_thinking=False)
    headers = list(HEADER.finditer(text))
    spans = []
    for i, header in enumerate(headers):
        if header[1] != 'assistant':
            continue
        stop = headers[i+1].start() if i+1 < len(headers) else len(text)
        end = text.rfind(END, header.end(), stop)
        if end < 0:
            raise ValueError('Missing assistant termination: '+row['id'])
        spans.append((header.end(), end+len(END)))
    expected = sum(m['role'] == 'assistant' for m in row['messages'])
    if not spans or len(spans) != expected:
        raise ValueError(f'Chat-template/mask mismatch for {row["id"]}: {len(spans)} vs {expected}')
    encoded = tokenizer(text, add_special_tokens=False, return_offsets_mapping=True, truncation=False)
    ids = encoded['input_ids']
    if len(ids) > max_length:
        raise ValueError(f'{row["id"]}: {len(ids)} tokens > {max_length}; refusing silent truncation')
    labels = [token if end > start and any(start >= a and end <= b for a, b in spans) else -100
              for token, (start, end) in zip(ids, encoded['offset_mapping'])]
    if not any(label != -100 for label in labels):
        raise ValueError('No supervised assistant tokens: '+row['id'])
    return {'input_ids': ids, 'attention_mask': [1]*len(ids), 'labels': labels}


class AssistantCollator:
    def __init__(self, pad_token_id):
        self.pad_token_id = pad_token_id

    def __call__(self, features):
        import torch
        size = ((max(len(f['input_ids']) for f in features)+7)//8)*8
        return {key: torch.tensor([list(f[key])+[fill]*(size-len(f[key])) for f in features], dtype=torch.long)
                for key, fill in [('input_ids', self.pad_token_id), ('attention_mask', 0), ('labels', -100)]}
