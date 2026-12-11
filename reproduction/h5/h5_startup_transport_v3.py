"""One-shot, bounded setup/lifecycle CLI waits; model processes remain untouched."""
from datetime import datetime
import json
import os
from pathlib import Path
import re
import time

STARTUP_SECONDS = 600


def infrastructure_kind(command, executable):
    if not isinstance(command, (list, tuple)) or not command:
        return None
    if os.path.normcase(os.path.abspath(command[0])) != os.path.normcase(os.path.abspath(executable)):
        return None
    args = [str(x) for x in command[1:]]
    profile = r'calendar-[a-f0-9]{12}'
    if len(args) == 5 and args[:2] == ['profile', 'import'] and args[3] == '--name' and re.fullmatch(profile, args[4]):
        return 'profile_import'
    if len(args) == 4 and args[0] == '-p' and re.fullmatch(profile, args[1]):
        if args[2:] == ['config', 'path']:
            return 'config_path'
        if args[2:] == ['gateway', 'stop']:
            return 'profile_park'
    return None


def bounded_run(ordinary_run, executable, report_for_command):
    def run(command, **kwargs):
        kind = infrastructure_kind(command, executable)
        if kind is None:
            return ordinary_run(command, **kwargs)
        if kwargs.get('timeout') != 90:
            raise RuntimeError('Unexpected original startup timeout; reviewed amendment refuses substitution')
        kwargs['timeout'] = STARTUP_SECONDS
        kwargs['env'] = {**kwargs.get('env', os.environ), 'HERMES_DISABLE_LAZY_INSTALLS': '1'}
        report = Path(report_for_command(command))
        report.parent.mkdir(parents=True, exist_ok=True)
        started = time.perf_counter()
        record = {'started_at': datetime.now().astimezone().isoformat(), 'kind': kind,
                  'command': [str(x) for x in command], 'original_timeout': 90, 'timeout': STARTUP_SECONDS,
                  'model_requests_from_transport': 0, 'retry': False}
        try:
            result = ordinary_run(command, **kwargs)
            record['returncode'] = result.returncode
            return result
        except BaseException as error:
            record['error'] = repr(error)
            raise
        finally:
            record['elapsed_seconds'] = time.perf_counter()-started
            with report.open('a', encoding='utf-8') as stream:
                stream.write(json.dumps(record, ensure_ascii=False)+'\n')
    return run
