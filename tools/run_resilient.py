"""Continue the frozen scripted-user study with a client-only session-init deadline.

No retry after prompt admission. Native model server, prompts and task budgets
stay unchanged. Only session.create/session.resume RPC waits become90 seconds.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
from pathlib import Path
import runpy
import sqlite3
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]
BASE=ROOT/'.local/calendar/confirmation/calendar-confirm-four-hypotheses-v2'
REGISTRATION=BASE/'gateway-init-v1/registration.json'
STOP_REGISTRATION=BASE/'native-stops-v1/registration.json'
INIT_DEADLINE=90


def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def read(path):return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def load_registration():
    data=read(REGISTRATION)
    amendment=read(STOP_REGISTRATION)
    if (amendment['launcher_sha256']!=sha(__file__)
        or amendment['helper_sha256']!=sha(ROOT/'tools/native_stops.py')
        or amendment['previous_registration_sha256']!=sha(REGISTRATION)
        or amendment['previous_launcher_sha256']!=data['launcher_sha256']
        or sha(STOP_REGISTRATION.parent/'run_resilient.before.py')!=data['launcher_sha256']
        or amendment.get('offline_controls_passed') is not True
        or data['scripted_launcher_sha256']!=sha(ROOT/'tools/run_unattended.py')
        or data['blueprint_sha256']!=sha(BASE/'blueprint.json')):
        raise RuntimeError('Registered gateway-initialization extension changed')
    if not data.get('offline_controls_passed'):
        raise RuntimeError('Offline gateway-initialization controls required')
    return data


def rpc_deadline(method,explicit):
    return INIT_DEADLINE if method in ('session.create','session.resume') and explicit is None else explicit


def native_python():
    candidates=list((ROOT/'.cache/hermes-home/installs').glob('*/environments/*/venv/Scripts/python.exe'))
    if len(candidates)!=1:
        raise RuntimeError('Need one unambiguous pinned native Hermes interpreter')
    return candidates[0].resolve()


def load_scripted():
    spec=importlib.util.spec_from_file_location('registered_scripted_user',ROOT/'tools/run_unattended.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    module.load_registration()
    return module


def native_rpc_snapshot(profile):
    with sqlite3.connect((Path(profile)/'state.db').resolve().as_uri()+'?mode=ro',uri=True,timeout=3) as db:
        db.row_factory=sqlite3.Row
        counts={t:db.execute('select count(*) from '+t).fetchone()[0] for t in ('sessions','messages','session_model_usage','session_admissions','session_turn_leases')}
        sessions=[dict(r) for r in db.execute('select * from sessions')]
    return {'counts':counts,'sessions':sessions}


def require_empty_snapshot(snapshot,identifier):
    counts=snapshot['counts']
    if counts!={'sessions':1,'messages':0,'session_model_usage':0,'session_admissions':0,'session_turn_leases':0}:
        raise RuntimeError('Native evidence does not establish a single unadmitted empty session')
    row=snapshot['sessions'][0]
    if row['id']!=identifier or any(row.get(k)!=0 for k in ('message_count','tool_call_count','api_call_count','input_tokens','output_tokens','cache_read_tokens','cache_write_tokens')):
        raise RuntimeError('Native session identity or usage is not empty')


def _native(args):
    # Use the pinned managed interpreter and source, not a local agent loop.
    sys.path.insert(0,str(ROOT/'.cache/hermes-agent'))
    import hermes_bootstrap
    from hermes_cli.gateway_client import GatewayClient
    ordinary=GatewayClient.rpc
    async def rpc(self,method,*,_timeout=None,**params):
        return await ordinary(self,method,_timeout=rpc_deadline(method,_timeout),**params)
    GatewayClient.rpc=rpc
    sys.argv=['hermes',*args]
    runpy.run_module('hermes_cli.main',run_name='__main__')


def _close_empty(identifier):
    # This operator-only infrastructure action never creates/prompts a session.
    profile=Path(os.environ['HERMES_HOME']).resolve()
    before=native_rpc_snapshot(profile);require_empty_snapshot(before,identifier)
    if before['sessions'][0].get('ended_at') and before['sessions'][0].get('end_reason') in ('ws_orphan_reap','connection_recovery'):
        print(json.dumps({'already_natively_settled':True,'after':before,'model_requests':0}));return
    sys.path.insert(0,str(ROOT/'.cache/hermes-agent'))
    import asyncio
    from hermes_cli.gateway_client import connect_gateway
    async def close():
        async with connect_gateway() as client:
            snapshot=await client.rpc('session.resume',session_id=identifier,_timeout=INIT_DEADLINE)
            require_empty_snapshot(native_rpc_snapshot(profile),identifier)
            return await client.rpc('session.detach',session_id=snapshot['session_id'],
                subscription_id=snapshot['subscription_id'],end_reason='connection_recovery',_timeout=INIT_DEADLINE)
    result=asyncio.run(close())
    after=native_rpc_snapshot(profile);require_empty_snapshot(after,identifier)
    if not after['sessions'][0].get('ended_at') or after['sessions'][0].get('end_reason') not in ('connection_recovery','ws_orphan_reap'):
        raise RuntimeError('Native session.detach did not settle the empty session')
    print(json.dumps({'native_session_detach':result,'after':after,'model_requests':0}))


def _entry(project,args):
    registration=load_registration();project=Path(project).resolve()
    if str(project) not in registration['projects'] or not args or args[0] not in ('dev','case'):
        raise RuntimeError('Foreign project or command refused')
    sys.path.insert(0,str(project))
    from calendar_study import runner
    if str(ROOT) not in sys.path:sys.path.insert(1,str(ROOT))
    from tools.native_stops import classify_native_stop
    ordinary_classifier=runner.classify_terminal
    runner.classify_terminal=lambda *a,**k:classify_native_stop(ordinary_classifier,*a,**k)
    ordinary=runner.subprocess
    class Transport:
        def __getattr__(self,key):return getattr(ordinary,key)
        def Popen(self,command,**kwargs):
            if not isinstance(command,list) or command[0].lower()!=str(ROOT/'.cache/hermes-home/bin/hermes.exe').lower() or not all(v in command for v in ('chat','--oneshot','--query-file','stream-json')):
                raise RuntimeError('Unexpected CLI command; transport extension refuses substitution')
            # Every model-facing CLI flag/file stays identical. No model budget,
            # outer360s process guard, execution source or provider is modified.
            rewritten=[str(native_python()),str(Path(__file__).resolve()),'_native',*command[1:]]
            kwargs['env']={**kwargs.get('env',os.environ),'HERMES_DISABLE_LAZY_INSTALLS':'1'}
            return ordinary.Popen(rewritten,**kwargs)
    runner.subprocess=Transport()
    save=runner.save
    def recorded_save(path,value):
        if Path(path).name=='receipt.json':value={**value,'infrastructure_phase':'gateway-init90-v1','infrastructure_registration_sha256':sha(REGISTRATION),
             'outcome_recorder':'typed-native-stops-v1','outcome_registration_sha256':sha(STOP_REGISTRATION)}
        return save(path,value)
    runner.save=recorded_save
    setup=runner._setup
    def recorded_setup(exe,home,run,model):
        save(run/'native-stop-amendment.json',{'registration':str(STOP_REGISTRATION),'registration_sha256':sha(STOP_REGISTRATION),
             'scope':'Post-generation typed terminal classification only; no model input/budget changes and no retry.'})
        save(run/'gateway-init-extension.json',{'registration':str(REGISTRATION),'registration_sha256':sha(REGISTRATION),
             'native_python':str(native_python()),'methods':['session.create','session.resume'],'rpc_wait_seconds':INIT_DEADLINE,
             'model_budget_seconds':240,'main_loop_steps':8,'outer_process_guard_seconds':360,
             'scope':'Client-only RPC deadlines; no prompt or model-call retry.'})
        return setup(exe,home,run,model)
    runner._setup=recorded_setup
    load_scripted()._entry(str(project),args)


def main(argv=None):
    argv=list(sys.argv[1:] if argv is None else argv)
    if argv[:1]==['_native']:_native(argv[1:]);return
    if argv[:1]==['_close_empty']:_close_empty(argv[1]);return
    if argv[:1]==['_entry']:_entry(argv[1],argv[2:]);return
    load_registration();scripted=load_scripted();ordinary=scripted.subprocess
    class Children:
        def run(self,command,**kwargs):
            if len(command)>2 and Path(command[1]).resolve()==(ROOT/'tools/run_unattended.py').resolve() and command[2]=='_entry':
                command=[command[0],str(Path(__file__).resolve()),*command[2:]]
            return ordinary.run(command,**kwargs)
    scripted.subprocess=Children()
    try:scripted.main(argv)
    finally:scripted.subprocess=ordinary


if __name__=='__main__':main()
