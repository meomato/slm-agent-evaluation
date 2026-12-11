"""Protect the reserve, paired comparisons and the closed-contract intervention."""
import asyncio
from collections import Counter
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from calendar_study.server import make_server
from calendar_study.store import Calendar
from mcp.server.fastmcp.exceptions import ToolError
from tools import factorial, confirmation


class FactorialScheduleTests(unittest.TestCase):
    def test_schedule_balances_positions_and_carryover_and_preserves_parent_pairs(self):
        tasks = [f'case-{i}' for i in range(40)]
        models = ['2b', '4b']
        rows = factorial.balanced_schedule(tasks, models)
        self.assertEqual(len(rows), 320)
        self.assertEqual(len({(r['model'], r['task'], r['condition']) for r in rows}), 320)
        self.assertEqual([r for r in rows if r['condition'] in confirmation.CONDITIONS],
                         confirmation.balanced_schedule(tasks, models))
        for model in models:
            rr = [r for r in rows if r['model'] == model]
            positions, transitions = Counter(), Counter()
            for i in range(0, len(rr), 4):
                group = rr[i:i+4]
                self.assertEqual(len({r['task'] for r in group}), 1)
                self.assertEqual({r['condition'] for r in group}, set(factorial.CONDITIONS))
                positions.update((r['condition'], j) for j, r in enumerate(group))
                transitions.update((a['condition'], b['condition']) for a, b in zip(group, group[1:]))
            self.assertEqual(set(positions.values()), {10})
            self.assertEqual(len(transitions), 12)
            self.assertEqual(set(transitions.values()), {10})

    def test_any_missing_condition_lock_blocks_inference(self):
        with tempfile.TemporaryDirectory() as temp:
            b = {'conditions': {c: {'project': str(Path(temp) / c), 'snapshot': {}}
                                for c in factorial.CONDITIONS}}
            with self.assertRaisesRegex(RuntimeError, 'All four conditions'):
                factorial.require_gates(b)
            with patch.object(factorial, 'load_package', return_value=(Path(temp), b)), \
                 patch.object(factorial, 'require_quiescent'), \
                 patch.object(confirmation, 'child') as child:
                with self.assertRaisesRegex(RuntimeError, 'All four conditions'):
                    factorial.main(['run', '--model', 'qwen3.5-2b'])
                child.assert_not_called()

    def test_existing_reserve_attempt_blocks_design_extension_even_if_failed(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            from calendar_study.protocol import save
            save(root / 'runs/attempt/receipt.json', {'study_id': 'registered', 'split': 'test', 'status': 'technical_failure'})
            with patch.object(factorial, 'LOCAL', root):
                with self.assertRaisesRegex(RuntimeError, 'Cannot extend'):
                    factorial.assert_untouched_reserve({'conditions': {'control': {'study_id': 'registered'}}})

    def test_only_server_and_identity_can_differ_from_reused_condition(self):
        old = {'tasks': ['same'], 'policy': 'same', 'study': {'study_id': 'old', 'budget': 8},
               'sources': {'calendar_study/server.py': 'old', 'config/study.toml': 'old', 'entry.py': 'same'}}
        from copy import deepcopy
        new = deepcopy(old)
        new['study']['study_id'] = 'new'
        new['sources'].update({'calendar_study/server.py': 'new', 'config/study.toml': 'new'})
        factorial.assert_closed_delta(old, new)
        new['study']['budget'] = 16
        with self.assertRaisesRegex(RuntimeError, 'runtime settings'):
            factorial.assert_closed_delta(old, new)


class ClosedContractTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.events = [{'id': 'event-1', 'title': 'Source', 'start': '2027-01-11T09:00:00+03:00',
                        'end': '2027-01-11T09:30:00+03:00', 'room': 'Cedar',
                        'attendees': [], 'owner': 'alex', 'notes': 'agenda'}]
        self.original = self.root / 'original.sqlite'
        self.closed = self.root / 'closed.sqlite'
        for path in [self.original, self.closed]:
            Calendar(path).initialize(self.events)
        source = Path('calendar_study/server.py').read_text(encoding='utf-8')
        namespace = {'__name__': 'calendar_study.schema_fixture', '__package__': 'calendar_study'}
        exec(compile(factorial.closed_server(source), 'closed-server-fixture', 'exec'), namespace)
        self.a = make_server(self.original)
        self.b = namespace['make_server'](self.closed)

    def test_all_six_schema_deltas_are_only_additional_properties_false(self):
        a = {t.name: t for t in asyncio.run(self.a.list_tools())}
        b = {t.name: t for t in asyncio.run(self.b.list_tools())}
        self.assertEqual(set(a), set(b))
        self.assertEqual(len(a), 6)
        for name in a:
            left, right = a[name].model_dump(), b[name].model_dump()
            self.assertIs(right['inputSchema'].pop('additionalProperties'), False)
            self.assertEqual(left, right)

    def test_closed_unknown_key_never_executes_handler_or_changes_audit(self):
        asyncio.run(self.a.call_tool('search_events', {'title': 'Source'}))
        with self.assertRaisesRegex(ToolError, 'Unsupported argument.*title'):
            asyncio.run(self.b.call_tool('search_events', {'title': 'Source'}))
        with closing(sqlite3.connect(self.closed)) as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM audit').fetchone()[0], 0)
        self.assertEqual(Calendar(self.closed).snapshot(), self.events)

    def test_valid_calls_and_nullable_attendees_keep_their_original_semantics(self):
        args = {'title': 'Created', 'start': '2027-01-11T15:00:00+03:00', 'end': '2027-01-11T15:30:00+03:00', 'attendees': None}
        asyncio.run(self.a.call_tool('create_event', args))
        asyncio.run(self.b.call_tool('create_event', args))
        self.assertEqual(Calendar(self.original).snapshot(), Calendar(self.closed).snapshot())
        self.assertEqual(Calendar(self.closed).snapshot()[0]['attendees'], [])


if __name__ == '__main__':
    unittest.main()
