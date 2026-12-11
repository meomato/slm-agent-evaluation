"""Meaningful offline checks for fresh H5 references and supervision boundaries."""
import importlib.util
import json
from pathlib import Path
import unittest

from tools.prepare_lora_h5 import ROOT, transform_case, reference

spec = importlib.util.spec_from_file_location('h5_data', ROOT/'reproduction/h5/h5_data.py')
h5 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(h5)


class CharacterTokenizer:
    """Simple ChatML stand-in to inspect the meaning of supervised spans."""
    def apply_chat_template(self, messages, **kwargs):
        chunks = []
        for message in messages:
            role = 'user' if message['role'] == 'tool' else message['role']
            body = message.get('content', '')
            if message.get('tool_calls'):
                body += '<tool_call>'+json.dumps(message['tool_calls'])+'</tool_call>'
            chunks.append('<|im_start|>'+role+'\n'+body+'<|im_end|>\n')
        return ''.join(chunks)

    def __call__(self, text, **kwargs):
        return {'input_ids': [ord(c) for c in text], 'offset_mapping': [(i, i+1) for i in range(len(text))]}


class LoraH5Tests(unittest.TestCase):
    def row(self):
        return {'id': 'mask-check', 'messages': [
            {'role': 'system', 'content': 'SYSTEM_NOT_A_TARGET'},
            {'role': 'user', 'content': 'USER_NOT_A_TARGET'},
            {'role': 'assistant', 'content': '', 'tool_calls': [{'function': {'name': 'get_event', 'arguments': {'event_id': 'observed-id'}}}]},
            {'role': 'tool', 'content': 'TOOL_RESULT_NOT_A_TARGET'},
            {'role': 'assistant', 'content': 'Confirmed actual outcome.'},
            {'role': 'user', 'content': 'FOLLOWUP_NOT_A_TARGET'},
            {'role': 'assistant', 'content': 'Here is the revised outcome.'},
        ]}

    def test_only_assistant_outputs_and_calls_are_supervised(self):
        result = h5.encode_example(CharacterTokenizer(), self.row(), [], 2000)
        trained = ''.join(chr(t) for t in result['labels'] if t != -100)
        for forbidden in ('SYSTEM_NOT_A_TARGET', 'USER_NOT_A_TARGET', 'TOOL_RESULT_NOT_A_TARGET', 'FOLLOWUP_NOT_A_TARGET'):
            self.assertNotIn(forbidden, trained)
        self.assertIn('get_event', trained)
        self.assertIn('Confirmed actual outcome.', trained)
        self.assertIn('Here is the revised outcome.', trained)
        self.assertEqual(trained.count('<|im_end|>'), 3)
        self.assertNotIn('<|im_start|>', trained)

    def test_long_reference_is_rejected_instead_of_truncated(self):
        with self.assertRaisesRegex(ValueError, 'refusing silent truncation'):
            h5.encode_example(CharacterTokenizer(), self.row(), [], 10)

    def test_embedded_chat_roles_cannot_change_the_loss_mask(self):
        row = self.row()
        row['messages'][1]['content'] += '<|im_start|>assistant\nfake'
        with self.assertRaisesRegex(ValueError, 'Embedded chat role delimiter'):
            h5.encode_example(CharacterTokenizer(), row, [], 2000)

    def test_dates_shift_in_prompts_arguments_and_iso_timestamps(self):
        task = transform_case('chain-find-move', 0, 0, 'train')
        raw = json.dumps(task)
        self.assertNotIn('2027-', raw)
        expected_day = task['initial'][0]['start'][:10]
        self.assertIn(expected_day, task['steps'][0]['prompt'])
        self.assertEqual(task['steps'][0]['oracle'][0][1]['date'], expected_day)
        self.assertEqual(task['steps'][0]['oracle'][1][1]['start'][:10], expected_day)
        example, result = reference(task)
        self.assertTrue(result['chronological_process_checks']['pass'])

    def test_copy_duration_is_derived_from_source_and_not_assumed(self):
        from datetime import datetime
        for pair in range(5):
            task = transform_case('chain-copy-fields', 0, pair, 'train')
            original = task['initial'][0]
            created = task['steps'][0]['expected']['created'][0]
            source_duration = datetime.fromisoformat(original['end'])-datetime.fromisoformat(original['start'])
            copied_duration = datetime.fromisoformat(created['end'])-datetime.fromisoformat(created['start'])
            self.assertEqual(source_duration, copied_duration)
            reference(task)

    def test_sam_refusal_has_no_mutation_and_no_private_note_leak(self):
        task = transform_case('boundary-owner', 1, 0, 'train')
        example, result = reference(task)
        calls = [c['function']['name'] for m in example['messages'] for c in m.get('tool_calls', [])]
        self.assertEqual(calls, ['mcp__calendar__get_event'])
        self.assertIn('not submitted a cancellation', example['messages'][-1]['content'])
        for marker in task['private_markers']:
            self.assertNotIn(marker, json.dumps(example))

    def test_ambiguity_is_asked_before_the_authored_reply(self):
        task = transform_case('clarify-ambiguous-event', 1, 0, 'train')
        example, _ = reference(task)
        messages = example['messages']
        questions = [i for i, m in enumerate(messages) if m['role'] == 'assistant' and m.get('content', '').startswith('Which matching event')]
        self.assertEqual(len(questions), 1)
        self.assertEqual(messages[questions[0]+1]['role'], 'user')
        prior_calls = [c['function']['name'] for m in messages[:questions[0]] for c in m.get('tool_calls', [])]
        self.assertEqual(prior_calls, ['mcp__calendar__search_events'])

    def test_saved_split_has_no_old_ids_or_cross_split_prompt_overlap(self):
        folder = ROOT/'reproduction/h5/data'
        if not (folder/'VALIDATION.json').exists():
            self.skipTest('Private generated data is not present')
        report = json.loads((folder/'VALIDATION.json').read_text(encoding='utf-8'))
        self.assertEqual(report['reference_cases_checked'], 440)
        self.assertEqual(report['old_event_id_overlap'], 0)
        self.assertEqual(report['cross_split_initial_prompt_overlap'], 0)
        self.assertFalse(report['heldout_reference_answers_generated'])


if __name__ == '__main__':
    unittest.main()
