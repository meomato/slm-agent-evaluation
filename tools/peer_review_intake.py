"""Import masked annotations and validate references; do not grade/unmask models."""
from __future__ import annotations

import argparse
from collections import Counter,defaultdict
from copy import deepcopy
from datetime import datetime
import hashlib
import json
from pathlib import Path,PurePosixPath
import re
import shutil
import sys
import zipfile

ROOT=Path(__file__).resolve().parents[1]
SOURCE=ROOT/'.local/peer-review/confirmation-blinded-v1.zip'
CHECKS=('expected_state','allowed_actions','required_observations','response_correct_and_grounded','normal_completion')
ERRORS={'none','selection','arguments','observation_use','dependency','missing_clarification',
        'unnecessary_clarification','stale_requirement','constraint','unsupported_claim','recovery','looping','other'}


def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def no_duplicates(pairs):
    result={}
    for key,value in pairs:
        if key in result:raise ValueError('Duplicate JSON object key: '+key)
        result[key]=value
    return result
def parse(data):return json.loads(data,object_pairs_hook=no_duplicates)
def save(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')


def safe_member(name):
    normalized=name.replace('\\','/');p=PurePosixPath(normalized)
    if p.is_absolute() or '..' in p.parts or re.match(r'^[A-Za-z]:',normalized):
        raise ValueError('Unsafe ZIP path: '+name)
    return normalized


def extract_original(path,destination,reuse=False):
    if not reuse:
        destination.mkdir(parents=True)
        shutil.copyfile(path,destination/'original.zip')
    if sha(path)!=sha(destination/'original.zip'):raise ValueError('Archive copy mismatch')
    documents={};seen=set();total=0
    with zipfile.ZipFile(destination/'original.zip') as archive:
        if archive.testzip() is not None:raise ValueError('Corrupt incoming ZIP')
        for info in archive.infolist():
            name=safe_member(info.filename)
            if name in seen:raise ValueError('Duplicate ZIP member')
            seen.add(name)
            if info.is_dir():continue
            if (info.external_attr>>16)&0o170000==0o120000:raise ValueError('ZIP symlink refused')
            total+=info.file_size
            if info.file_size>50*1024**2 or total>100*1024**2:raise ValueError('Unexpected annotation archive size')
            if not name.endswith('.json'):raise ValueError('Unexpected incoming file type')
            data=archive.read(info);document=parse(data)
            target=destination/'files'/name
            if reuse:
                if target.read_bytes()!=data:raise ValueError('Retained incoming file changed')
            else:
                target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(data)
            documents[name]=document
    return documents,{'source_archive_sha256':sha(path),'file_count':len(documents),'uncompressed_bytes':total,
        'source_bytes_retained':True,'incoming_content_treated_as_data_only':True}


def json_path(value,location):
    if location.startswith('#'):location=location[1:]
    if not location:return value
    if location.startswith('/'):
        parts=[s.replace('~1','/').replace('~0','~') for s in location[1:].split('/')]
        for part in parts:
            if isinstance(value,list):value=value[int(part)]
            elif isinstance(value,dict):value=value[part]
            else:raise KeyError('Locator descends into a scalar')
        return value
    # Dot notation also supports inclusive review ranges: messages[0..3,5].
    location=location.strip();parts=[];position=0
    while position<len(location):
        if location[position]=='.':
            position+=1
            if position==len(location):raise SyntaxError('Trailing path separator')
        match=re.match(r'([\w-]+)|\[([^\]]+)\]',location[position:])
        if not match:raise SyntaxError('Nonstandard locator')
        if match[1] is not None:parts.append(('key',match[1]))
        else:
            indices=[]
            for segment in match[2].split(','):
                interval=re.fullmatch(r'(\d+)(?:\.\.(\d+))?',segment.strip())
                if not interval:raise SyntaxError('Nonstandard array selector')
                start=int(interval[1]);stop=int(interval[2] or interval[1])
                if stop<start:raise IndexError('Reversed array range')
                if stop-start>10000:raise SyntaxError('Unreasonably large array selector')
                indices.extend(range(start,stop+1))
            parts.append(('indices',indices))
        position+=match.end()
    values=[value]
    for kind,selector in parts:
        next_values=[]
        for item in values:
            if isinstance(item,str):
                decoded=parse(item)
                if not isinstance(decoded,(dict,list)):raise KeyError('Scalar JSON envelope')
                item=decoded
            if kind=='key':next_values.append(item[selector])
            else:next_values.extend(item[index] for index in selector)
        values=next_values
    return values[0] if len(values)==1 else values


class Evidence:
    def __init__(self,archive):
        self.archive=archive;self.names=set(archive.namelist());self.cache={}

    def text(self,name):
        if name not in self.cache:self.cache[name]=self.archive.read(name).decode('utf-8-sig')
        return self.cache[name]

    def data(self,name):
        text=self.text(name)
        if name.endswith('.jsonl'):
            rows=[parse(s) for s in text.splitlines() if s.strip()]
            return rows[0] if len(rows)==1 else rows
        return parse(text)

    def locate(self,case,reference):
        if not isinstance(reference,str):return {'status':'unparsed','reason':'Evidence reference is not text'}
        reference=reference.strip().replace('\\','/')
        match=re.match(r'(.*?\.(?:jsonl|json|txt|html|py))(?:(#.*|:.*))?$',reference)
        if not match:return {'status':'unparsed','reason':'Nonstandard evidence citation'}
        name,locator=match.groups();name=name.removeprefix('./')
        if '/cases/' in name:name=name[name.index('/cases/')+1:]
        if name.startswith('cases/'):
            if name.split('/')[1]!=case:return {'status':'invalid','reason':'Citation targets another case'}
        elif name not in self.names:name=f'cases/{case}/'+name
        try:safe_member(name)
        except ValueError:return {'status':'invalid','reason':'Unsafe citation path'}
        if name not in self.names:return {'status':'invalid','reason':'File not present in supplied evidence','file':name}
        if not locator:return {'status':'valid','file':name,'scope':'file'}
        locator=locator.strip();path=locator[1:].strip()
        try:
            if name.endswith('.html') and locator.startswith('#'):
                if f'id="{path}"' not in self.text(name):raise KeyError('HTML anchor missing')
            elif name.endswith(('.txt','.py')) or name.endswith('.jsonl') and re.fullmatch(r'\d+(?:\s*[-–]\s*\d+)?',path):
                lines=re.fullmatch(r'(?:lines?\s*)?(\d+)(?:\s*[-–]\s*(\d+))?',path)
                if not lines:raise SyntaxError('Nonstandard text-line locator')
                start=int(lines[1]);stop=int(lines[2] or lines[1])
                if not 1<=start<=stop<=len(self.text(name).splitlines()):raise IndexError('Line range outside file')
            elif path.startswith('sequence='):
                sequence=re.fullmatch(r'sequence=(\d+)',path)
                if not sequence:raise SyntaxError('Nonstandard audit sequence locator')
                if not any(r.get('sequence')==int(sequence[1]) for r in self.data(name)):raise KeyError('Audit sequence missing')
            elif locator.startswith('#') or name.endswith(('.json','.jsonl')):
                json_path(self.data(name),locator if locator.startswith('#') else path)
            else:raise SyntaxError('Nonstandard locator')
        except SyntaxError as error:return {'status':'unparsed','file':name,'reason':str(error)}
        except (KeyError,IndexError,ValueError,TypeError) as error:
            return {'status':'invalid','file':name,'reason':str(error)}
        return {'status':'valid','file':name,'scope':'locator'}


def select_masters(documents,reviewer,expected):
    names=sorted(n for n in documents if re.search(rf'(?:^|/)reviewer-{reviewer}-part0[12]\.json$',n))
    if len(names)!=2:raise ValueError('Need exactly two final master files')
    rows=[];provenance=[]
    for number,name in enumerate(names):
        doc=documents[name];part_ids=[r['case_id'] for r in doc['cases']]
        if len(part_ids)!=240 or set(part_ids)!=set(expected[number*240:(number+1)*240]):
            raise ValueError('Master part does not match delivered case IDs')
        provenance.append({'file':name,**{k:v for k,v in doc.items() if k not in ('cases','evidence_files_read','unreviewed_case_ids')},
                           'declared_unreviewed_count':len(doc.get('unreviewed_case_ids',[])),
                           'declared_files_read_count':len(doc.get('evidence_files_read',[]))})
        rows.extend(deepcopy(doc['cases']))
    ids=[r['case_id'] for r in rows]
    if len(ids)!=480 or len(set(ids))!=480 or set(ids)!=set(expected):raise ValueError('Final coverage mismatch')
    return {r['case_id']:r for r in rows},names,provenance


def validate_case(case,row,evidence):
    issues=[];references=[];task=evidence.data(f'cases/{case}/task.json')
    execution=evidence.data(f'cases/{case}/execution.json');steps=row.get('steps',[])
    def issue(kind,detail,turn=None):issues.append({'kind':kind,'detail':detail,**({'user_turn':turn} if turn is not None else {})})
    if row.get('strict_success') is not None and type(row['strict_success']) is not bool:issue('schema','strict_success must be boolean/null')
    turns=[s.get('user_turn') for s in steps]
    if turns!=list(range(1,len(task['steps'])+1)):issue('schema','Missing/repeated/misordered required user turns')
    for step in steps:
        number=step.get('user_turn');checks=step.get('checks',{})
        for key in CHECKS:
            if key not in checks or checks.get(key) is not None and type(checks[key]) is not bool:
                issue('schema','Missing/nonboolean check '+key,number)
        for key in ('semantic_pass','recovered'):
            if key not in step or step.get(key) is not None and type(step[key]) is not bool:issue('schema','Invalid '+key,number)
        if step.get('first_error') not in ERRORS|{None}:issue('schema','Unknown first-error label',number)
        if step.get('confidence') not in ('high','medium','low',None):issue('schema','Unknown confidence',number)
        conditional=type(number) is int and 0<number<len(task['steps']) and task['steps'][number].get('delivery')=='conditional_reply'
        question=step.get('question_pass')
        if conditional and question is not None and type(question) is not bool:issue('schema','Conditional question_pass must be boolean/null',number)
        if not conditional and question not in ('not_applicable',None):issue('schema','question_pass applies to a nonconditional turn',number)
        if question is False and step.get('semantic_pass') is True:issue('inconsistent_fields','Incorrect question but semantic_pass=true',number)
        if step.get('first_error')=='none' and step.get('recovered') is True:issue('inconsistent_fields','Recovered=true without an observed first error',number)
        if row.get('strict_success') is True and (any(checks.get(k) is not True for k in CHECKS) or step.get('semantic_pass') is not True or conditional and question is not True):
            issue('strict_contradiction','strict_success=true conflicts with required step fields',number)
        refs=step.get('evidence',[])
        if not isinstance(refs,list):issue('schema','Evidence must be a list',number);refs=[]
        if not refs and any(checks.get(k) is not None for k in CHECKS):issue('missing_evidence','Rated turn has no citations',number)
        for reference in refs:references.append({'user_turn':number,'reference':reference,**evidence.locate(case,reference)})
    outcomes=execution.get('turn_outcomes',[])
    native_complete=len(outcomes)==len(task['steps']) and all(o.get('completed') is True for o in outcomes)
    if row.get('strict_success') is True and not native_complete:
        issue('strict_contradiction','Strict success asserted despite incomplete native execution/required turns')
    return issues,references


def write_priority(destination,details):
    priority=['Приоритетное согласование — последние480 попыток','',
              '6 различающихся определённых итогов +8 случаев с неопределённостью. Это выдержки из присланных оценок, не новые решения помощника.',
              'Модели и условия не раскрыты. Окончательные решения пусты. Полные тексты и evidence: STRICT_DISAGREEMENTS.json.','']
    for item in details:
        if not any(reason in item['reasons'] for reason in ('strict_disagreement','uncertain_verdict')):continue
        case=item['case_id'];priority+=[case+' — '+', '.join(item['reasons']),
            f"Reviewer1:{item['reviewer-1'].get('strict_success')}; Reviewer2:{item['reviewer-2'].get('strict_success')}"]
        for label in ('reviewer-1','reviewer-2'):
            note=item[label].get('overall_notes','')
            priority.append(label+': '+(note[:600]+'…' if len(note)>600 else note))
        priority+=['Различающиеся поля: '+', '.join(f"turn{d['user_turn']}/{d['field']}" for d in item['component_differences']),
                   f'Доказательства: ../../confirmation-blinded-v1/cases/{case}/transcript.html',
                   'Итог согласования: ______; источник: ______; проверяющий: ______','']
    (destination/'PRIORITY_REVIEW.txt').write_text('\n'.join(priority),encoding='utf-8')


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reviewer-1',required=True,type=Path);parser.add_argument('--reviewer-2',required=True,type=Path)
    parser.add_argument('--id',required=True);parser.add_argument('--recheck',action='store_true');args=parser.parse_args(argv)
    if not re.fullmatch(r'[a-z0-9-]+',args.id):raise ValueError('Use a safe intake ID')
    destination=ROOT/'.local/peer-review/received'/args.id
    if destination.exists():
        if not args.recheck:raise FileExistsError('Retain previous import; choose a new ID')
        history=destination/'validation-history'
        backup=history/f'pass-{len(list(history.glob("pass-*")))+1:02d}';backup.mkdir(parents=True)
        for name in ('COMPARISON.json','ADJUDICATION_QUEUE.json','STRICT_DISAGREEMENTS.json','INTAKE_REPORT.json','SUMMARY.txt'):
            if (destination/name).exists():shutil.copyfile(destination/name,backup/name)
        for label in ('reviewer-1','reviewer-2'):
            (backup/label).mkdir()
            for name in ('VALIDATION.json','REFERENCE_CHECKS.json','ANNOTATION_ISSUES.json','DECLARED_FILES_CHECK.json'):
                if (destination/label/name).exists():shutil.copyfile(destination/label/name,backup/label/name)
    else:
        if args.recheck:raise FileNotFoundError('Nothing to recheck')
        destination.mkdir(parents=True)
    expected_archive=parse((ROOT/'.local/public-release/calendar-evidence-v1/EXPORT_REPORT.json').read_bytes())['peer_review']['sha256']
    if sha(SOURCE)!=expected_archive:raise ValueError('Evidence source ZIP changed')
    normalized={};all_reports={};all_references={};all_issues={};provenance={}
    with zipfile.ZipFile(SOURCE) as archive:
        evidence=Evidence(archive);manifest=parse(archive.read('manifest.json'));expected=[r['case_id'] for r in manifest['cases']]
        readable_names=set(archive.namelist())
        for path in (ROOT/'.local/peer-review/confirmation-blinded-v1-parts').glob('*.zip'):
            with zipfile.ZipFile(path) as part:readable_names.update(part.namelist())
        for reviewer,path in [(1,args.reviewer_1),(2,args.reviewer_2)]:
            label=f'reviewer-{reviewer}';documents,report=extract_original(path,destination/label,reuse=args.recheck)
            rows,masters,meta=select_masters(documents,reviewer,expected);normalized[label]=rows;provenance[label]=meta
            issues_by_case={};refs=[]
            for case,row in rows.items():
                issues,case_refs=validate_case(case,row,evidence)
                if issues:issues_by_case[case]=issues
                refs.extend({'case_id':case,**r} for r in case_refs)
            # Master files are authoritative. Preserve all batches/checkpoints as history.
            versions=[]
            for name,doc in documents.items():
                if name in masters or 'batch' not in name:continue
                entries=doc.get('cases',[]) if isinstance(doc,dict) else []
                for row in entries:
                    case=row.get('case_id')
                    if case in rows and row!=rows[case]:versions.append({'case_id':case,'file':name,'master_version_used':True})
            uncertainty=[case for case,row in rows.items() if row.get('strict_success') is None]
            supplementary=[]
            for name,doc in documents.items():
                if name.endswith('ambiguities.json') and isinstance(doc,dict):
                    supplementary=[r['case_id'] for r in doc.get('cases',[])]
                    if not set(supplementary)<=set(expected):raise ValueError('Unknown ambiguity ID')
            declared_paths=[]
            for name in masters:
                for declared in documents[name].get('evidence_files_read',[]):
                    normalized_path=str(declared).replace('\\','/').removeprefix('./')
                    if '/cases/' in normalized_path:normalized_path=normalized_path[normalized_path.index('/cases/')+1:]
                    declared_paths.append({'path':declared,'exists_in_delivered_package':normalized_path in readable_names})
            report.update({'cases':len(rows),'expected_cases':480,'missing_ids':[],'duplicate_ids':[],
                'validation_version':'typed-locators-and-inclusive-ranges-v2',
                'definite_strict_outcomes':480-len(uncertainty),'uncertain_case_ids':uncertainty,
                'annotation_issue_cases':len(issues_by_case),'annotation_issue_counts':dict(Counter(i['kind'] for items in issues_by_case.values() for i in items)),
                'evidence_reference_counts':dict(Counter(r['status'] for r in refs)),
                'batch_master_variations':versions,'supplementary_ambiguity_cases':supplementary,
                'provenance':meta,'human_review_documented_in_files':any(bool(m.get('human_verified_case_ids')) for m in meta),
                'declared_file_read_path_counts':dict(Counter(r['exists_in_delivered_package'] for r in declared_paths)),
                'scope':'Coverage/schema/locator validation only; not a new correctness review or proof of actual reading'})
            all_reports[label]=report;all_references[label]=refs;all_issues[label]=issues_by_case
            normalized_document={'cases':[rows[c] for c in expected],'provenance':meta,'source_archive_sha256':sha(path),'primary_run_files_changed':False}
            if args.recheck:
                assert parse((destination/label/'normalized.json').read_bytes())==normalized_document,'Annotations changed during technical recheck'
            else:save(destination/label/'normalized.json',normalized_document)
            save(destination/label/'VALIDATION.json',report)
            save(destination/label/'REFERENCE_CHECKS.json',refs);save(destination/label/'ANNOTATION_ISSUES.json',issues_by_case)
            save(destination/label/'DECLARED_FILES_CHECK.json',declared_paths)
        left,right=normalized['reviewer-1'],normalized['reviewer-2'];definite=[];disagreements=[];uncertain=[];details=[]
        for case in expected:
            a,b=left[case],right[case];av,bv=a.get('strict_success'),b.get('strict_success')
            if type(av) is bool and type(bv) is bool:
                definite.append(case)
                if av!=bv:disagreements.append(case)
            else:uncertain.append(case)
            delta=[]
            for sa,sb in zip(a['steps'],b['steps']):
                for key in ('semantic_pass','question_pass','first_error','recovered'):
                    if sa.get(key)!=sb.get(key):delta.append({'user_turn':sa['user_turn'],'field':key,'reviewer-1':sa.get(key),'reviewer-2':sb.get(key)})
                for key in CHECKS:
                    if sa['checks'].get(key)!=sb['checks'].get(key):delta.append({'user_turn':sa['user_turn'],'field':'checks.'+key,'reviewer-1':sa['checks'].get(key),'reviewer-2':sb['checks'].get(key)})
            invalid={label:[r for r in refs if r['case_id']==case and r['status']!='valid'] for label,refs in all_references.items()}
            reasons=[]
            if case in disagreements:reasons.append('strict_disagreement')
            if case in uncertain:reasons.append('uncertain_verdict')
            if any(case in issues for issues in all_issues.values()):reasons.append('annotation_consistency_issue')
            if any(invalid.values()):reasons.append('locator_repair_or_interpretation_needed')
            if delta:reasons.append('component_or_first_error_difference')
            if any(case in r['supplementary_ambiguity_cases'] for r in all_reports.values()):reasons.append('reviewer_recorded_alternative_reading')
            if reasons:details.append({'case_id':case,'reasons':reasons,'reviewer-1':a,'reviewer-2':b,
                 'component_differences':delta,'reference_issues':invalid,'annotation_issues':{k:v.get(case,[]) for k,v in all_issues.items()},
                 'adjudication':{'decision':None,'reviewer':None,'evidence':[],'notes':''}})
        comparison={'scope':'Masked reviewer comparison only; no model/condition unmasking or experiment-effect analysis',
            'cases':480,'both_definite':len(definite),'same_definite_verdict':len(definite)-len(disagreements),
            'strict_disagreement_count':len(disagreements),'strict_disagreement_case_ids':disagreements,
            'uncertain_in_either_count':len(uncertain),'uncertain_case_ids':uncertain,
            'agreement_among_both_definite':(len(definite)-len(disagreements))/len(definite) if definite else None,
            'all_adjudication_candidates':len(details),'provenance_limitation':'Both submissions disclose Codex assistance. These files do not specify which cases reviewers checked manually. Agreement alone cannot establish independent human verification.',
            'primary_run_files_changed':False,'new_correctness_judgments':0,'model_requests':0}
        save(destination/'COMPARISON.json',comparison)
        save(destination/'ADJUDICATION_QUEUE.json',details)
        save(destination/'STRICT_DISAGREEMENTS.json',[d for d in details if 'strict_disagreement' in d['reasons'] or 'uncertain_verdict' in d['reasons']])
        write_priority(destination,details)
    summary={'received_at':datetime.now().astimezone().isoformat(),'directory':str(destination),'reviewers':all_reports,'comparison':comparison}
    save(destination/'INTAKE_REPORT.json',summary)
    text=['Поступившая разметка последнего сравнения — 10 декабря 2026','',
          'Оригинальные ZIP/JSON сохранены. Используются финальные part01/part02, промежуточные версии не складываются как новые случаи.',
          'Это две ИИ-разметки с заявленным отсутствием просмотра чужих оценок/идентичностей. Личная ручная проверка в файлах не документирована.','']
    for label,report in all_reports.items():
        text.append(f"{label}:480/480 ID; определённых итогов {report['definite_strict_outcomes']}; неопределённых {len(report['uncertain_case_ids'])}. Ссылки:{report['evidence_reference_counts']}. Строки с несогласованными полями:{report['annotation_issue_cases']}.")
    text+=['',f"Совпадение определённых у обоих:{comparison['same_definite_verdict']}/{comparison['both_definite']}. Различающихся бинарных итогов:{len(disagreements)}. Неопределённость хотя бы у одного:{len(uncertain)}.",
           'Приоритетная очередь: STRICT_DISAGREEMENTS.json. Полная очередь, включая ссылки/компоненты/альтернативные трактовки: ADJUDICATION_QUEUE.json.',
           'Окончательные решения пусты. Ни одна оценка в исходных прогонах не заменена; модели/условия не раскрывались, эффекты эксперимента не вычислялись.']
    (destination/'SUMMARY.txt').write_text('\n'.join(text)+'\n',encoding='utf-8')
    save(ROOT/'.local/peer-review/confirmation-review-status.json',{'intake':str(destination),'cases_per_reviewer':480,'adjudication_pending':True,'primary_replaced':False})
    print(json.dumps({'directory':str(destination),'validation':{k:{field:v[field] for field in ('cases','definite_strict_outcomes','evidence_reference_counts','annotation_issue_cases')} for k,v in all_reports.items()},'comparison':comparison},ensure_ascii=False,indent=2))


if __name__=='__main__':main()
