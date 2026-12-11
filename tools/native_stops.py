"""Classify a matched, typed native truncation without retrying execution.

This changes post-generation recording only. Unknown provider/transport errors
continue to use the frozen classifier's fail-closed behavior.
"""
import re


def classify_native_stop(ordinary, process_code, event, usage, max_turns, native_result=None):
    result = ordinary(process_code, event, usage, max_turns, native_result)
    if result.get('kind') != 'technical_failure':
        return result
    native = native_result if isinstance(native_result, dict) else {}
    saved = native.get('result', {})
    if not isinstance(saved, dict) or not isinstance(usage, dict):
        return result
    if (native.get('available') is True
            and bool(event.get('session_id'))
            and native.get('session_id') == event['session_id'] == usage.get('session_id')
            and native.get('status') == 'terminal' and native.get('outcome') == 'failed'
            and bool(native.get('admission_id'))
            and re.fullmatch(r'[0-9a-f]{64}', str(native.get('source_sha256', '')))
            and process_code in (1, 2) and event.get('exit_code') == process_code
            and usage.get('failed') is True and usage.get('completed') is False
            and not usage.get('interrupted') and saved.get('interrupted') is False
            and saved.get('failure_reason') == 'truncated'
            and saved.get('failed') is True and saved.get('completed') is False
            and saved.get('partial') is True
            and isinstance(saved.get('error'), str) and saved['error']
            and event.get('error') == saved['error']):
        return {**result, 'kind': 'output_truncated', 'completed': False,
                'reason': 'truncated', 'native_admission_id': native['admission_id'],
                'detail': 'Matched native terminal truncation; unsuccessful recorded execution, no retry',
                'cost_warning': 'Native aggregate usage can omit the failed final response; preserve per-call evidence and flag incomplete costs.'}
    return result
