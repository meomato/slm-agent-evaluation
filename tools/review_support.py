"""Versioned offline grader adjudication; never changes execution or raw logs."""
from copy import deepcopy
import json
from calendar_study.process_checks import process_requirements

ADJUDICATION_VERSION = 'create-null-attendees-v1'


def adjudicated_process(task, audit, boundaries, messages):
    original = process_requirements(task, audit, boundaries, messages)
    normalized = deepcopy(messages)
    corrections = []
    for index, message in enumerate(normalized):
        if message.get('role') != 'assistant': continue
        calls = message.get('tool_calls') or []
        if isinstance(calls, str): calls = json.loads(calls)
        for call in calls:
            function = call.get('function', {})
            args = function.get('arguments')
            try: args = json.loads(args) if isinstance(args, str) else args
            except ValueError: continue
            if not isinstance(args, dict): continue
            operations = args.get('calls', []) if function.get('name') == 'tool_call' else [
                {'name': function.get('name'), 'arguments': args}]
            for operation in operations:
                if (isinstance(operation, dict) and operation.get('name') == 'mcp__calendar__create_event'
                    and isinstance(operation.get('arguments'), dict)
                    and 'attendees' in operation['arguments'] and operation['arguments']['attendees'] is None):
                    operation['arguments']['attendees'] = []
                    corrections.append({'message_index': index, 'field': 'create_event.attendees',
                                        'proposed': None, 'effective': [],
                                        'basis': 'Nullable create schema and calendar_study.server.create_event: attendees or []'})
            function['arguments'] = args
        message['tool_calls'] = calls
    corrected = process_requirements(task, audit, boundaries, normalized)
    return {'version': ADJUDICATION_VERSION, 'original': original, 'corrected': corrected,
            'normalizations': corrections,
            'scope': 'Only create_event attendees=null -> [] for provenance matching; original records and native ordering retained.'}
