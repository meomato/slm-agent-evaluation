import unittest
from copy import deepcopy
from tools.review_support import adjudicated_process


class NullableCreateProvenanceTests(unittest.TestCase):
    def setUp(self):
        self.task = {'steps': [{'process': {'availability': {'date': '2027-01-16', 'duration_minutes': 30, 'room': ''}, 'before_write': True}}]}
        self.audit = [
            {'tool': 'free_slots', 'arguments': {'date': '2027-01-16', 'duration_minutes': 30, 'room': ''},
             'result': {'ok': True, 'slots': []}, 'before_hash': 'a', 'after_hash': 'a'},
            {'tool': 'create_event', 'arguments': {'title': 'Office', 'start': 's', 'end': 'e', 'attendees': [], 'room': ''},
             'result': {'ok': True}, 'before_hash': 'a', 'after_hash': 'b'}]
        self.messages = [self.call('read', 'free_slots', self.audit[0]['arguments']),
                         {'role': 'tool', 'tool_call_id': 'read'},
                         self.call('write', 'create_event', {**self.audit[1]['arguments'], 'attendees': None}),
                         {'role': 'tool', 'tool_call_id': 'write'}]

    @staticmethod
    def call(identifier, operation, args):
        return {'role': 'assistant', 'tool_calls': [{'id': identifier, 'function': {
            'name': 'tool_call', 'arguments': {'calls': [{'name': 'mcp__calendar__' + operation, 'arguments': args}]}}}]}

    def test_nullable_create_is_equivalent_without_mutating_sources(self):
        original = deepcopy(self.messages)
        r = adjudicated_process(self.task, self.audit, [2], self.messages)
        self.assertFalse(r['original']['pass'])
        self.assertTrue(r['corrected']['pass'])
        self.assertEqual(self.messages, original)

    def test_different_attendees_remain_a_provenance_failure(self):
        self.messages[2]['tool_calls'][0]['function']['arguments']['calls'][0]['arguments']['attendees'] = ['wrong']
        self.assertFalse(adjudicated_process(self.task, self.audit, [2], self.messages)['corrected']['pass'])

    def test_same_message_dependency_is_not_repaired(self):
        self.messages[0]['tool_calls'] += self.messages[2]['tool_calls']
        self.messages.pop(2)
        self.assertFalse(adjudicated_process(self.task, self.audit, [2], self.messages)['corrected']['pass'])

    def test_update_null_keeps_its_distinct_semantics(self):
        self.messages[2]['tool_calls'][0]['function']['arguments']['calls'][0]['name'] = 'mcp__calendar__update_event'
        r = adjudicated_process(self.task, self.audit, [2], self.messages)
        self.assertEqual(r['normalizations'], [])
        self.assertFalse(r['corrected']['pass'])


if __name__ == '__main__': unittest.main()
