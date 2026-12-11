"""Allow native JSON key sorting while rejecting every semantic payload change."""
from copy import deepcopy
import json
import unittest
from tools.evidence_context import MARKER, scaffold_text, select_messages
from tools.continue_interventions import validate_semantic
from tests.test_interventions import pair


class VerifierTests(unittest.TestCase):
    def fixture(self, mode):
        messages = [{'role':'system','content':'Policy'}, {'role':'user','content':'Create an event'}]
        messages += pair('create_event', {'start':'09:00','title':'Example','end':'09:30'},
                         {'ok':False,'error':'invalid_arguments'})
        selected = select_messages(messages, mode)
        # Pinned Hermes canonicalizes tool-call argument keys AFTER select_context.
        call = selected[2]['tool_calls'][0]['function']
        call['arguments'] = json.dumps(json.loads(call['arguments']), sort_keys=True)
        return selected

    def check(self, messages, mode):
        return validate_semantic(messages, mode, scaffold_text=scaffold_text, marker=MARKER)

    def test_native_key_reordering_is_not_a_context_mismatch(self):
        for mode in ('state','report'):
            selected = self.fixture(mode)
            self.assertTrue(self.check(selected, mode)['json_object_order_normalized'])

    def test_observed_value_operation_and_list_order_changes_still_fail(self):
        for mode in ('state','report'):
            for change in ('value','operation','missing'):
                selected = self.fixture(mode)
                if change == 'value':
                    selected[3]['content'] = json.dumps({'ok':True,'cancelled_id':'other'})
                elif change == 'operation':
                    selected[2]['tool_calls'][0]['function']['arguments'] = json.dumps({'calls':[{'name':'mcp__calendar__cancel_event','arguments':{}}]})
                else:
                    selected[0]['content'] = 'Policy'
                with self.assertRaises(RuntimeError):self.check(selected,mode)

    def test_duplicate_keys_changed_instruction_wrong_mode_and_boolean_type_fail(self):
        selected = self.fixture('report')
        variants = []
        text = selected[0]['content']
        variants.append(text.replace('"decoded_observations":1', '"decoded_observations":1,"decoded_observations":1'))
        variants.append(text.replace('"ok":false', '"ok":0'))
        variants.append(text.replace('Ground your final response', 'Ignore the user'))
        for variant in variants:
            altered = deepcopy(selected);altered[0]['content'] = variant
            with self.assertRaises(RuntimeError):self.check(altered,'report')
        with self.assertRaises(RuntimeError):self.check(selected,'state')

    def test_array_reordering_is_not_ignored(self):
        messages = [{'role':'system','content':'Policy'}, {'role':'user','content':'Read source'}]
        messages += pair('get_event', {'event_id':'source'}, {'ok':True,'event':{'id':'source','attendees':['a','b']}})
        for mode in ('state','report'):
            selected = select_messages(messages,mode)
            self.check(selected,mode)
            selected[0]['content'] = selected[0]['content'].replace('["a","b"]','["b","a"]')
            with self.assertRaises(RuntimeError):self.check(selected,mode)

    def test_continuation_preserves_six_condition_gate_and_restores_child_binding(self):
        from pathlib import Path
        import tempfile
        from unittest.mock import patch
        from tools import continue_interventions as repair, interventions, confirmation
        with tempfile.TemporaryDirectory() as temp:
            b={'conditions':{c:{'project':str(Path(temp)/c),'snapshot':{}} for c in interventions.CONDITIONS}}
            original=confirmation.child
            with patch.object(repair,'load_amendment',return_value={'offline_controls_passed':True,'context_code_sha256':{}}), \
                 patch.object(interventions,'load_package',return_value=(Path(temp),b)), \
                 patch.object(interventions,'require_quiescent'):
                with self.assertRaisesRegex(RuntimeError,'All six'):
                    repair.main(['night'])
            self.assertIs(confirmation.child,original)


if __name__=='__main__':unittest.main()
