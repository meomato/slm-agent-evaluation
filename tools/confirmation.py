"""Separate confirmation workspaces, dev gates and a counterbalanced user launcher.

stage/status are offline. dev/run start models only when explicitly invoked by
the operator. The original frozen baseline is never edited or overwritten.
"""
from __future__ import annotations
import argparse
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from calendar_study.protocol import LOCAL, read, save, require_frozen
from calendar_study.runner import binaries
from calendar_study.quiescence import require_quiescent

CONDITIONS = ('control', 'direct')


def sha(path): return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def balanced_schedule(task_ids, models):
    schedule = []
    for model_index, model in enumerate(models):
        for i, task in enumerate(task_ids):
            conditions = CONDITIONS if (i + model_index) % 2 == 0 else tuple(reversed(CONDITIONS))
            for condition in conditions:
                schedule.append({'model': model, 'task': task, 'condition': condition, 'repeat': 1})
    return schedule


def attempt_action(receipts):
    if not receipts: return 'run'
    if len(receipts) == 1 and receipts[0].get('status') == 'finished': return 'skip'
    raise RuntimeError('Existing unfinished or duplicate attempt; inspect it. No automatic replacement.')


def package_dir(identifier):
    if not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,47}', identifier):
        raise ValueError('Use a short lowercase experiment identifier')
    return LOCAL / 'confirmation' / identifier


ENTRY = '''import argparse,json,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from calendar_study.protocol import read,save,source_fingerprint,snapshot_protocol,require_frozen,freeze,LOCAL,study
from calendar_study.runner import run_task,prepare_model
from calendar_study.tasks import suite,find_task
from calendar_study.analysis import review_attempt
from calendar_study.lineage import logical_messages
from tools.review_support import adjudicated_process
p=argparse.ArgumentParser();p.add_argument('command',choices=['snapshot','dev','case','freeze','review']);p.add_argument('--model');p.add_argument('--task');p.add_argument('--review');p.add_argument('--run');a=p.parse_args()
manifest=read(Path(__file__).with_name('staging.json'))
if a.command=='snapshot':
 print(json.dumps(snapshot_protocol()));raise SystemExit()
if source_fingerprint()!=manifest['sources']:raise RuntimeError('Staged sources changed; no inference started')
if a.command=='freeze':print(json.dumps(freeze(a.review)));raise SystemExit()
if a.command=='review':
 run=Path(a.run).resolve();r=read(run/'receipt.json')
 if r.get('study_id')!=study()['study_id'] or run.parent!=LOCAL/'runs':raise RuntimeError('Review outside this condition')
 grade=review_attempt(run);task=read(run/'task.json')
 adj=adjudicated_process(task,read(run/'audit.json'),read(run/'audit-boundaries.json'),[m for m,l in logical_messages(run)])
 grade['offline_process_adjudication']=adj;grade['native_process_requirements']=adj['corrected']
 grade['strict_success']=bool(grade['automatic_requirements_pass'] and grade['semantic_pass'] and adj['corrected']['pass'])
 save(run/'grade.json',grade);print(json.dumps(grade));raise SystemExit()
task=find_task(a.task)
if a.command=='case':
 require_frozen()
 if task['split']!='test':raise RuntimeError('Not a confirmation test case')
elif task['split']!='dev':raise RuntimeError('Reserve cannot be used as dev')
prepare_model(a.model)
run_task(task,a.model,1)
'''


def child(project, command, *args, capture=False):
    result = subprocess.run([sys.executable, str(project/'entry.py'), command, *args], cwd=project,
                            capture_output=capture, text=True, encoding='utf-8',
                            env={**os.environ, 'PYTHONIOENCODING':'utf-8'})
    if result.returncode:
        raise RuntimeError((result.stderr or '') if capture else 'Condition command failed; original evidence retained')
    return json.loads(result.stdout) if capture else None


def stage(registration):
    frozen = require_frozen()
    review_path = LOCAL/'reviews/baseline-v2.1-20261207/applied-reviews.json'
    reviewed = read(review_path)
    if len(reviewed['attempts']) != 240 or any(r['grade'].get('semantic_review') != 'complete' for r in reviewed['attempts']):
        raise ValueError('Finish baseline analysis before staging confirmation')
    spec = read(registration)
    if spec.get('status') != 'registered' or spec.get('intervention') != {'tool_exposure':'direct'}:
        raise ValueError('Requires one registered deferred-to-direct exposure change')
    for key in ('hypothesis','mechanism','primary_metric','limitations','dev_definition'):
        if not spec.get(key): raise ValueError('Missing registration field: '+key)
    if spec.get('baseline_review_sha256') != sha(review_path):
        raise ValueError('Registration does not identify this baseline review')
    destination = package_dir(spec['id'])
    if destination.exists(): raise FileExistsError('Staging already exists; preserve its evidence')
    reserve = deepcopy(read(ROOT/'tasks/confirmation-reserve.json')['tasks'])
    assert len(reserve)==40 and len({t['id'] for t in reserve})==40
    dev = deepcopy(read(Path(spec['dev_definition']))['tasks'])
    if len(dev)!=4 or any(t['split']!='dev' for t in dev): raise ValueError('Need four independent integration dev probes')
    if {t['id'] for t in dev} & {t['id'] for t in reserve}: raise ValueError('Reserve/dev overlap')
    local, home, executable, source = binaries()
    source_text = (ROOT/'.local/settings.toml').read_text(encoding='utf-8')
    absolute = {'hermes_home':str(home.resolve()),'hermes_source':str(source.resolve()),'hermes_executable':str(executable.resolve()),
                'models_dir':str(Path(local['models_dir']).resolve())}
    for key,value in absolute.items():
        source_text,n = re.subn(r'^'+key+r'\s*=.*$',lambda m: key+' = '+json.dumps(value),source_text,count=1,flags=re.M)
        if n!=1: raise ValueError('Missing local setting: '+key)
    conditions = {}
    for condition in CONDITIONS:
        project = destination/condition/'project'; project.mkdir(parents=True)
        for name in frozen['protocol']['sources']:
            target=project/name;target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes((ROOT/name).read_bytes())
        (project/'.local').mkdir();(project/'.local/settings.toml').write_text(source_text,encoding='utf-8')
        config=(project/'config/study.toml').read_text(encoding='utf-8')
        study_id=f"{spec['id']}-{condition}"
        config=re.sub(r'^study_id\s*=.*$',f'study_id = "{study_id}"',config,count=1,flags=re.M)
        config=re.sub(r'^repeats\s*=.*$','repeats = 1',config,count=1,flags=re.M)
        if condition=='direct': config=config.replace('tool_exposure = "deferred"','tool_exposure = "direct"')
        (project/'config/study.toml').write_text(config,encoding='utf-8')
        cases=deepcopy(reserve)
        for t in cases:t['split']='test'
        save(project/'tasks/confirmation-manifest.json',{'policy':frozen['protocol']['policy'],'tasks':cases+dev})
        (project/'calendar_study/tasks.py').write_text('''from copy import deepcopy
import json
from pathlib import Path
DATA=json.loads((Path(__file__).resolve().parents[1]/'tasks/confirmation-manifest.json').read_text(encoding='utf-8'))
POLICY=DATA['policy']
FAMILIES=tuple(sorted({t['family'] for t in DATA['tasks'] if t['split']=='test'}))
DEV=tuple(t['id'] for t in DATA['tasks'] if t['split']=='dev')
def suite(split=None):return deepcopy([t for t in DATA['tasks'] if split is None or t['split']==split])
def find_task(identifier):
 rows=[t for t in suite() if t['id']==identifier]
 if len(rows)!=1:raise ValueError(identifier)
 return rows[0]
def build_case(*args,**kwargs):raise RuntimeError('Use only frozen manifest cases')
''',encoding='utf-8')
        protocol=project/'calendar_study/protocol.py';text=protocol.read_text(encoding='utf-8')
        text=text.replace('LOCAL=ROOT/".local/calendar"','LOCAL=Path('+repr(str(LOCAL.resolve()))+')')
        text=text.replace('LOCK=LOCAL/"protocol.lock.json"','LOCK=ROOT/".local/confirmation.protocol.lock.json"')
        text=text.replace('ROOT/"tasks/confirmation-reserve.json",ROOT/"tasks/research-design.json"',
                          'ROOT/"tasks/confirmation-reserve.json",ROOT/"tasks/research-design.json",ROOT/"tasks/confirmation-manifest.json",ROOT/"tools/review_support.py",ROOT/"entry.py"')
        text=text.replace('str(path.parent.relative_to(ROOT))','str(path.parent.resolve())')
        protocol.write_text(text,encoding='utf-8')
        runner=project/'calendar_study/runner.py';text=runner.read_text(encoding='utf-8')
        text=text.replace('ROOT/".cache/model-runtime.lock"','Path('+repr(str((ROOT/'.cache/model-runtime.lock').resolve()))+')')
        runner.write_text(text,encoding='utf-8')
        (project/'tools').mkdir();(project/'tools/review_support.py').write_bytes((ROOT/'tools/review_support.py').read_bytes())
        (project/'entry.py').write_text(ENTRY,encoding='utf-8');save(project/'staging.json',{'sources':{}})
        snapshot=child(project,'snapshot',capture=True)
        save(project/'staging.json',{'sources':snapshot['sources']})
        conditions[condition]={'project':str(project.resolve()),'study_id':study_id,'snapshot':snapshot}
    schedule=balanced_schedule([t['id'] for t in reserve],frozen['protocol']['study']['models'])
    blueprint={'registration':spec,'baseline_lock_sha256':sha(LOCAL/'protocol.lock.json'),'reserve_sha256':sha(ROOT/'tasks/confirmation-reserve.json'),
               'launcher_sha256':sha(__file__),'conditions':conditions,'schedule':schedule,'attempts':len(schedule),
               'dev_attempts':16,'native_dev_validated':False,'model_requests':0,
               'lifecycle':'Shared project execution lock and global quiescence registry; park each finished native profile after export/scoring for both conditions.'}
    save(destination/'blueprint.json',blueprint);require_frozen()
    return {'staged':str(destination),'planned_test_attempts':160,'required_native_dev_attempts':16,'model_requests':0,'ready_for_test':False}


def load_package(identifier):
    require_frozen();base=package_dir(identifier);blueprint=read(base/'blueprint.json')
    if blueprint['launcher_sha256'] != sha(__file__):raise RuntimeError('Launcher changed after staging')
    if blueprint['baseline_lock_sha256'] != sha(LOCAL/'protocol.lock.json'):raise RuntimeError('Baseline lock changed')
    for c in CONDITIONS:
        project=Path(blueprint['conditions'][c]['project'])
        if child(project,'snapshot',capture=True)!=blueprint['conditions'][c]['snapshot']:
            raise RuntimeError('Condition source/config/task/policy changed')
    return base,blueprint


def matching(study_id,model,task):
    return [read(p) for p in (LOCAL/'runs').glob('*/receipt.json') if
            (lambda r:(r.get('study_id'),r.get('model'),r.get('task'),r.get('repeat'))==(study_id,model,task,1))(read(p))]


def park_finished(receipt):
    require_quiescent()
    if receipt['status']!='finished':raise RuntimeError('Cannot park unfinished work')
    _,home,exe,_=binaries();profile=Path(receipt['profile_home']).resolve()
    if profile.parent!=(home/'profiles').resolve():raise ValueError('Foreign native profile')
    subprocess.run([str(exe),'-p',profile.name,'gateway','stop'],env={**os.environ,'HERMES_HOME':str(home)},check=True,timeout=90)


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__);sub=parser.add_subparsers(dest='command',required=True)
    p=sub.add_parser('stage');p.add_argument('--registration',required=True,type=Path)
    for command in ('status','dev','freeze','review','run'):
        p=sub.add_parser(command);p.add_argument('--id',required=True)
        if command in ('dev','freeze','review'):p.add_argument('--condition',choices=CONDITIONS,required=True)
        if command in ('dev','run'):p.add_argument('--model',choices=('qwen3.5-2b','qwen3.5-4b'),required=True)
        if command=='freeze':p.add_argument('--review',type=Path,required=True)
        if command=='review':p.add_argument('--run',type=Path,required=True)
    args=parser.parse_args(argv)
    if args.command=='stage':print(json.dumps(stage(args.registration),indent=2));return
    base,b=load_package(args.id)
    if args.command=='status':
        print(json.dumps({'attempts':b['attempts'],'required_dev_attempts':b['dev_attempts'],
                          'frozen':{c:(Path(b['conditions'][c]['project'])/'.local/confirmation.protocol.lock.json').exists() for c in CONDITIONS},'model_requests':0},indent=2));return
    if args.command in ('freeze','review'):
        extra=['--review',str(args.review.resolve())] if args.command=='freeze' else ['--run',str(args.run.resolve())]
        child(Path(b['conditions'][args.condition]['project']),args.command,*extra);return
    require_quiescent()
    if args.command=='dev':
        spec=b['conditions'][args.condition]
        tasks=[t['id'] for t in spec['snapshot']['tasks'] if t['split']=='dev']
        queue=[{'model':args.model,'task':t,'condition':args.condition} for t in tasks]
    else:
        for c in CONDITIONS:
            project=Path(b['conditions'][c]['project'])
            if not (project/'.local/confirmation.protocol.lock.json').is_file():
                raise RuntimeError('Both conditions need reviewed native dev and separate freeze before any confirmation inference')
            if read(project/'.local/confirmation.protocol.lock.json').get('protocol')!=b['conditions'][c]['snapshot']:
                raise RuntimeError('Condition lock differs from the staged protocol; no inference started')
        queue=[r for r in b['schedule'] if r['model']==args.model]
    # Inspect the entire block before preparing even the first model.
    todo=[]
    for row in queue:
        spec=b['conditions'][row['condition']]
        if attempt_action(matching(spec['study_id'],args.model,row['task']))=='run':todo.append(row)
    for row in todo:
        spec=b['conditions'][row['condition']]
        child(Path(spec['project']),'dev' if args.command=='dev' else 'case','--model',args.model,'--task',row['task'])
        receipts=matching(spec['study_id'],args.model,row['task'])
        if len(receipts)!=1 or receipts[0]['status']!='finished':raise RuntimeError('Attempt not settled/finished; inspect evidence')
        park_finished(receipts[0])
    print(json.dumps({'finished_this_invocation':len(todo),'model':args.model,'kind':args.command},indent=2))


if __name__=='__main__':main()
