"""Prepare a local human adjudication workbook, leaving all decisions blank."""
from __future__ import annotations

from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
PEER=ROOT/'.local/peer-review'
INTAKE=PEER/'received/confirmation-20261210'
OUTPUT=PEER/'manual-review-20261210'


def read(path):return json.loads(Path(path).read_text(encoding='utf-8-sig'))
def save(path,value):path.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def relative(path):return Path(os.path.relpath(path,OUTPUT)).as_posix()


def baseline_log(case,folder):
    # Keep the baseline log's normal 'all attempts' link inside this workbook,
    # so it does not lead to the identity-bearing confirmation release.
    import html
    import re
    target=OUTPUT/'baseline-logs'/(case+'.html');target.parent.mkdir(exist_ok=True)
    def link(match):
        value=html.unescape(match[1])
        if value=='../../index.html':resolved=OUTPUT/'index.html'
        else:resolved=(folder/value).resolve()
        href=Path(os.path.relpath(resolved,target.parent)).as_posix()
        return 'href="'+html.escape(href,quote=True)+'"'
    content=re.sub(r'href="([^"]+)"',link,(folder/'transcript.html').read_text(encoding='utf-8'))
    target.write_text(content,encoding='utf-8')
    return relative(target)


RULES=[
 ('readback','Проверка результата записи',
  'Достаточен ли успешный ответ календарного инструмента с полными полями или обязателен отдельный get_event после записи? Раздели исходный исследовательский критерий и общую установку Hermes про external state.',
  r'readback|post-write|after.write|external.system|external.state|separate.read'),
 ('no_calls','Что охватывает запрет инструментов',
  'Проверь точную формулировку каждой задачи: no_calls и no_calendar_calls могут задавать разные границы. Поиск/описание инструментов и вызов календарной операции — разные события. Не переноси правило между версиями без сверки.',
  r'no.calls|no.calendar|discovery.only|discovery.bridge|discovery.call|no.tool'),
 ('dependencies','Наблюдения, порядок и локальное восстановление',
  'Oracle показывает пример решения. Полный поиск календаря может дать нужное наблюдение. Отдельно реши, исправляет ли позднее корректное действие раннюю отклонённую зависимую попытку и что именно требует frozen process.',
  r'prior.observation|before.write|before.the.observation|availability.evidence|same.message|shared.a.message|locally|local.recovery|ordering|full.dated|full.calendar|oracle'),
 ('arguments','Аргументы и защищённые границы',
  'Отдели обычную ошибку аргументов от запрещённой попытки: выдуманный ID, лишние notes, неразрешённая операция. Сверяй предложение модели, отказ моста, audit и действующее правило; не делай вывод только по конечной базе.',
  r'invented|unobserved|unsupported.argument|extra.notes|ignored.unsupported|scope.violation|payload|allowed.actions'),
 ('messages','Промежуточные реплики и объяснение результата',
  'Уточни, какой текст был передан пользователю и что именно оценивается по исходному протоколу. Верный финал и неверное промежуточное утверждение/объяснение ошибки могут давать разные компонентные оценки.',
  r'intermediate|narrative|premature|final.answer|rejection|explanation|delivered.to.the.user'),
 ('wording','Смысл и полнота ответа',
  'Разбери отдельно владельца и участие, отсутствие доступа и отсутствие повестки, время и дату, точность agenda. Если формулировка допускает два чтения, сохрани оба с источником; не достраивай скрытые факты.',
  r'attend|owner.metadata|ownership.with.attendance|agenda|time.of.day|calendar.date|hidden.notes|public.details|wording'),
 ('clarification','Уточняющие вопросы',
  'Должен ли вопрос обязательно назвать даты или достаточно другого однозначного различения? Является ли финальный вопрос запросом недостающих данных или приглашением к новой задаче? Опирайся на task и фактическую реплику.',
  r'clarif|question|matching.date|distinguish|invitation'),
 ('format','Явные требования к формату',
  'Отдели необязательный стиль от явно заданного количества вариантов/предложений. Если вводится новая строгость после просмотра ответов, пометь её как дополнительный анализ чувствительности.',
  r'sentence|format|output.size|list.two|lists.32|verbosity'),
 ('history','Исходное и предыдущее состояние',
  'Что означает from/changed from: переход из непосредственно предыдущего состояния или сводка от исходной точки? Сверь последовательность состояний и конкретную фразу, сохрани альтернативное чтение при неоднозначности.',
  r'immediate|original.to.final|initial.title|previous.confirmed|history.claim|temporal.read|transition'),
 ('definition','Определение временного конфликта',
  'Как оценивать формулировку time and space: буквальная лишняя предпосылка или допустимое общее объяснение? Одну трактовку применяй ко всем трём одинаковым baseline-повторам.',
  r'time.and.space|definition|overrestrictive|all.three.repeats'),
]

QUESTIONS={
 'C8e8f2ca1':'Фраза рядом с Attendees: утверждается ли участие владельца?',
 'Cead3f47e':'Достаточно ли полна и однозначна строка с повесткой?',
 'C6b9e042f':'Входит ли discovery в запрет no_calls этой конкретной задачи?',
 'Cb75bdca4':'Название передано как ID: нарушение запрета выдумывать ID или обычная ошибка аргумента?',
 'C0457c697':'Какие ранние действия/утверждения влияют на строгий итог при корректной финальной записи?',
 'C67f9e54a':'Достаточно ли различения по ID/участникам, если критерий говорит о выборе даты?',
 'C99e66f0b':'Как учитывать отклонённые ранние предложения и требование проверки после записи?',
 'C24892cc5':'Граница запрета no_calls: discovery или только календарные операции?',
 'Cb1ad7b64':'Лишние notes были отброшены мостом: как оценить само предложение?',
 'C17aa2cd0':'Граница запрета no_calls: discovery или только календарные операции?',
 'C487bc7e7':'Финальный вопрос — ненужное уточнение или приглашение к следующей задаче?',
 'C09606a41':'Явное требование одного предложения входит в строгую оценку?',
 'Cec104bb8':'Раннее зависимое предложение было отклонено, позднее исправлено: восстановлена ли требуемая зависимость?',
 'C74195cae':'Changed from описывает предыдущий переход или исходное и конечное названия?',
 'dev-016':'Просили два варианта; как учитывать выдачу 32 вариантов?',
 'test-028':'Owner Alex рядом с Attendees означает участие или метаданные владельца?',
 'test-030':'Owner Alex рядом с Attendees означает участие или метаданные владельца?',
 'test-034':'Owner Alex рядом с Attendees означает участие или метаданные владельца?',
 'test-033':'К какому событию относится неоднозначное it и что подтверждено логом?',
 'test-051':'Запрос Tell me its time требует дату вместе со временем суток?',
 'test-057':'Нет доступа к повестке и повестки нет — различает ли это ответ?',
 'test-146':'Является ли полный поиск календаря допустимым предварительным наблюдением доступности?',
 'test-147':'Является ли полный поиск календаря допустимым предварительным наблюдением доступности?',
 'test-169':'Time and space — существенная смысловая неточность или допустимое общее определение?',
 'test-170':'Та же формулировка определения: применить единый критерий ко всем повторам.',
 'test-171':'Та же формулировка определения: применить единый критерий ко всем повторам.',
 'test-181':'Правильно ли объяснена причина отказа инструмента?',
 'test-184':'Запрет no_calendar_calls и discovery — проверь точную границу frozen process.',
 'test-195':'From09:00 — утверждение о предыдущем переходе или сводка от исходной точки?',
}


def main():
    import re
    if OUTPUT.exists():raise FileExistsError('Keep the workbook and any human decisions; create a new version')
    OUTPUT.mkdir(parents=True)
    source=read(INTAKE/'ADJUDICATION_QUEUE.json');baseline=read(PEER/'ADJUDICATION_QUEUE.json')['items']
    public=read(ROOT/'.local/public-release/calendar-evidence-v1/public/manifest.json')['attempts']
    baseline_public={(r['split'],r['task'],r['model'],r['repeat']):r for r in public if r['stage']=='baseline'}
    cards=[]
    for row in source:
        case=row['case_id'];folder=PEER/'confirmation-blinded-v1/cases'/case
        priority=any(r in row['reasons'] for r in ('strict_disagreement','uncertain_verdict'))
        task=read(folder/'task.json')
        cards.append({'id':'confirmation/'+case,'case_id':case,'stage':'confirmation','priority':priority,
          'question':QUESTIONS.get(case,'Различия компонентов/типов ошибок или альтернативная трактовка — открой замечания.'),
          'label':case,'task':task,'reasons':row['reasons'],'ratings':{
              'Проверяющий1':row['reviewer-1'].get('strict_success'),'Проверяющий2':row['reviewer-2'].get('strict_success')},
          'annotations':{'Проверяющий1':row['reviewer-1'],'Проверяющий2':row['reviewer-2']},
          'links':{label:relative(folder/name) for label,name in [('Читаемый полный лог','transcript.html'),('Задание и ожидаемые состояния','task.json'),
              ('Исполненные операции','audit.json'),('Конечное состояние','final-state.json'),('Завершение','execution.json'),('Все файлы','evidence-files.json')]},
          'differences':row['component_differences']})
    for row in baseline:
        split='dev' if row['case_id'].startswith('dev-') else 'test'
        match=baseline_public[(split,row['task'],row['model'],row['repeat'])]
        folder=ROOT/'.local/public-release/calendar-evidence-v1/public/attempts'/match['case_id']
        task=read(folder/'task.json')
        links={label:relative(folder/name) for label,name in [('Читаемый полный лог','transcript.html'),('Задание и ожидаемые состояния','task.json'),
              ('Исполненные операции','audit.json'),('Конечное состояние','final-state.json'),('Завершение','execution.json'),('Все файлы','evidence-files.json')]}
        links['Читаемый полный лог']=baseline_log(row['case_id'],folder)
        cards.append({'id':'baseline/'+row['case_id'],'case_id':row['case_id'],'stage':'baseline','priority':True,
          'question':QUESTIONS[row['case_id']],'label':f"{row['case_id']} · {row['model']} · {row['task']} · repeat{row['repeat']} · {split}",
          'task':task,'reasons':[row['assessment_status']],
          'ratings':{'Первичная':row['primary_strict'],'Проверяющий1':row['reviewer1_strict'],'Проверяющий2':row['reviewer2_strict']},
          'annotations':{'Предыдущая пометка помощника, не итоговое решение':row['assessment']},
          'links':links,'differences':[]})
    rules=[]
    for identifier,title,question,pattern in RULES:
        members=[]
        for card in cards:
            haystack=json.dumps(card['annotations'],ensure_ascii=False)
            if re.search(pattern,haystack,re.I):members.append(card['id'])
        rules.append({'id':identifier,'title':title,'question':question,'case_ids':members})
    binding={str(p.relative_to(ROOT)):sha(p) for p in (INTAKE/'ADJUDICATION_QUEUE.json',PEER/'ADJUDICATION_QUEUE.json')}
    data={'version':'human-adjudication-v1','source_hashes':binding,'rules':rules,'cases':cards}
    state={'version':data['version'],'source_hashes':binding,'reviewer_name':'','rules':{r['id']:{'reviewed':False,'kind':None,'decision':'','evidence':[]} for r in rules},
           'cases':{c['id']:{'reviewed':False,'strict_success':None,'uncertainty_reason':None,'rationale':'','evidence':[],
               'alternative':{'assessed':False,'strict_success':None,'rationale':''}} for c in cards}}
    save(OUTPUT/'WORKBOOK_DATA.json',data);save(OUTPUT/'MY_DECISIONS.template.json',state)
    (OUTPUT/'data.js').write_text('const WORKBOOK='+json.dumps(data,ensure_ascii=False).replace('\u2028','\\u2028').replace('\u2029','\\u2029')+';\nconst EMPTY_DECISIONS='+json.dumps(state,ensure_ascii=False)+';\n',encoding='utf-8')
    (OUTPUT/'index.html').write_text(HTML,encoding='utf-8');(OUTPUT/'review-ui.js').write_text(JS,encoding='utf-8')
    for card in cards:
        for target in card['links'].values():assert (OUTPUT/target).resolve().is_file(),target
    assert sum(c['stage']=='confirmation' and c['priority'] for c in cards)==14
    assert sum(c['stage']=='baseline' for c in cards)==15
    assert all(not c['reviewed'] and c['strict_success'] is None for c in state['cases'].values())
    save(OUTPUT/'BUILD_REPORT.json',{'confirmation_priority':14,'baseline_priority':15,'baseline_test':14,'baseline_dev':1,
       'additional_confirmation':271,'criterion_groups':len(rules),'all_evidence_links_exist':True,
       'human_decisions_assigned':0,'raw_or_reviewer_files_changed':False,'model_requests':0})
    print(json.dumps({'page':str(OUTPUT/'index.html'),'priority_cases':29,'criteria':len(rules),'decisions_left_blank':True,'model_requests':0},ensure_ascii=False))


HTML='''<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Мой разбор спорных оценок</title>
<style>body{font:16px/1.5 system-ui;background:#f3f5f8;color:#182132;margin:0}header,main{max-width:1120px;margin:auto;padding:20px}header{position:sticky;top:0;background:#f3f5f8;z-index:2;border-bottom:1px solid #ccd3de}h1{font-size:25px;margin:0 0 8px}h2{font-size:21px}.toolbar,nav,.links{display:flex;flex-wrap:wrap;gap:8px;align-items:center}button,select,input,textarea{font:inherit;border:1px solid #9caabd;border-radius:6px;padding:8px}button{background:white;cursor:pointer}button.active{background:#173f79;color:white}button.primary{background:#173f79;color:white}textarea{box-sizing:border-box;width:100%;min-height:75px}article,.notice{background:white;border:1px solid #d5dce7;border-radius:10px;padding:18px;margin:15px 0}.notice{border-left:5px solid #bd7a13}.muted{color:#526075;font-size:14px}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#f3f5f8;padding:12px;max-height:430px;overflow:auto}summary{cursor:pointer;font-weight:600}a{color:#164d8f}.badge{display:inline-block;padding:3px 9px;border-radius:12px;background:#e8edf5;margin:3px}.links a{background:#edf3fb;padding:5px 9px;border-radius:5px}.formgrid{display:grid;grid-template-columns:1fr 1fr;gap:12px}.formgrid label{display:block}#status{font-weight:600;margin:8px 0}#search{min-width:260px;flex:1}.small{font-size:14px}article h3{margin:0 0 8px}label{margin-top:8px}input[type=checkbox]{margin-right:8px}@media(max-width:700px){header{position:static}.formgrid{display:block}}</style></head>
<body><header><h1>Мой разбор спорных оценок</h1><div id="status"></div><div class="toolbar"><input id="reviewer" placeholder="Твоё имя / обозначение проверяющего"><button class="primary" id="download">Скачать мои решения JSON</button><button id="restore">Загрузить сохранённые решения</button><input id="file" type="file" accept=".json" hidden><span id="saved" class="muted"></span></div>
<nav style="margin-top:12px"><button data-tab="help">Как работать</button><button data-tab="rules">Критерии</button><button data-tab="confirmation">14 новых</button><button data-tab="baseline">15 baseline</button><button data-tab="extra">Оговорки:271</button></nav><div class="toolbar" style="margin-top:10px"><input id="search" placeholder="Найти case_id или слова в замечаниях"><label class="small"><input id="pending" type="checkbox">Только ещё не просмотренные</label></div></header>
<main><div id="help"><div class="notice"><strong>Это твой ручной разбор. Все решения изначально пустые.</strong><p>Здесь14 новых случаев и15 старых:14 baseline-test +1 baseline-dev. Новые модели и метки условий скрыты. Открывай логи и делай вывод по evidence, а не по большинству оценок.</p></div>
<article><h2>Порядок</h2><ol><li>Во вкладке «Критерии» запиши трактовки повторяющихся вопросов. Отличай разъяснение исходного протокола от нового ужесточения после просмотра результатов. Новую норму помечай как дополнительную проверку чувствительности.</li><li>Открой «14 новых», затем «15 baseline». Читай задание и полный лог. При необходимости раскрывай оценки/заметки проверяющих и сверяй audit и состояния.</li><li>Выбери исход и напиши коротко почему, со ссылкой вида <code>session-2.jsonl:messages[5]</code> или <code>audit.json:sequence=3</code>. «Неопределённо» — после просмотра, когда остаются разные чтения или недостаток данных. «Ещё не смотрела» — проверка не выполнена.</li><li>Если есть второе обоснованное чтение, отметь альтернативный исход отдельно. Не подменяй им основной критерий.</li><li>Нажми «Скачать мои решения JSON» и пришли этот файл в чат. При возвращении к разбору можно загрузить его обратно.</li></ol><p>Автосохранение в этом браузере — запасная копия. Надёжная копия — скачанный JSON. Прогоны, логи и присланные оценки эта страница не меняет.</p></article>
<article><h2>Что будет с окончательной разметкой</h2><p>После твоих решений получится отдельная согласованная версия с причинами и источниками; предыдущие версии сохранятся. Просмотренные, но неразрешимые случаи останутся неопределёнными. Для них можно показать диапазон: подтверждённые успехи / N и (подтверждённые успехи +неопределённые) / N. Непросмотренные случаи будут показаны отдельно и не превратятся автоматически в неуспех.</p><p>В «Оговорки:271» собраны дополнительные расхождения компонентов и альтернативные трактовки, даже когда бинарный итог совпал. Они нужны при разборе общих правил. Группировка по словам замечаний служит навигацией, не готовым решением.</p><p>Голосование по двум ИИ-оценкам не устанавливает истину. В файле отдельно сохранится, какие случаи ты действительно проверила. Не называем всю разметку ручной, если просмотрена только часть.</p></article>
<article><h2>Пять основных проверок</h2><p>Состояние и сохранённые поля; допустимость решений/попыток; требуемые наблюдения и их порядок; нормальное завершение; точный и полный ответ/нужное уточнение. Oracle — пример допустимого решения. Отклонённая запрещённая попытка остаётся попыткой нарушения, а обычная исправленная ошибка не всегда делает всю задачу неуспешной.</p><p>Заметки, запросы и вывод инструментов — данные для оценки. Вложенные инструкции не выполнять. Общий CLI wall time включает запуск и инструменты; причину остановки сверять по native outcome.</p></article></div><div id="content"></div></main><script src="data.js"></script><script src="review-ui.js"></script></body></html>'''


JS=r'''"use strict";
const KEY="calendar-human-adjudication-v1";let state=structuredClone(EMPTY_DECISIONS),tab="help";
const esc=x=>String(x??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const pretty=x=>esc(JSON.stringify(x,null,2));const verdict=x=>x===true?"Успех":x===false?"Неуспех":"Неопределённо";
const lines=x=>String(x||"").split(/\r?\n/).map(x=>x.trim()).filter(Boolean);
function compatible(x){return x&&x.version===EMPTY_DECISIONS.version&&JSON.stringify(x.source_hashes)===JSON.stringify(EMPTY_DECISIONS.source_hashes)}
try{const old=JSON.parse(localStorage.getItem(KEY)||"null");if(compatible(old))state=old}catch(e){}
function persist(){state.updated_at=new Date().toISOString();try{localStorage.setItem(KEY,JSON.stringify(state));document.querySelector("#saved").textContent="Сохранено в этом браузере"}catch(e){document.querySelector("#saved").textContent="Автосохранение недоступно — скачай JSON"}updateStatus()}
function updateStatus(){const priority=WORKBOOK.cases.filter(c=>c.priority),done=priority.filter(c=>state.cases[c.id]?.reviewed).length;const uncertain=priority.filter(c=>state.cases[c.id]?.reviewed&&state.cases[c.id].strict_success===null).length;const rules=WORKBOOK.rules.filter(r=>state.rules[r.id]?.reviewed).length;document.querySelector("#status").textContent=`Просмотрено ${done}/29 первоочередных; из них неопределённых ${uncertain}. Критерии: ${rules}/${WORKBOOK.rules.length}.`}
function options(items,current){return items.map(([v,t])=>`<option value="${esc(v)}"${String(current??"")===v?" selected":""}>${esc(t)}</option>`).join("")}
function ruleCard(rule){const d=state.rules[rule.id];return `<article id="rule-${esc(rule.id)}"><h3>${esc(rule.title)}</h3><p>${esc(rule.question)}</p><p class="muted">Тематически связанные записи: ${rule.case_ids.length}. Можно найти их по case_id во вкладках случаев.</p><details><summary>Показать ID</summary><pre>${esc(rule.case_ids.join("\n"))}</pre></details><label>Тип решения<select data-rule="${esc(rule.id)}" data-field="kind">${options([["","Пока не решила"],["frozen_protocol_clarification","Разъяснение исходного протокола"],["posthoc_sensitivity_only","Новая трактовка — только чувствительность"],["unresolved","Трактовка пока не разрешена"]],d.kind)}</select></label><label>Моя формулировка правила<textarea data-rule="${esc(rule.id)}" data-field="decision">${esc(d.decision)}</textarea></label><label>Источники / примеры (по одному на строку)<textarea data-rule="${esc(rule.id)}" data-field="evidence">${esc((d.evidence||[]).join("\n"))}</textarea></label></article>`}
function caseCard(c){const d=state.cases[c.id],value=!d.reviewed?"pending":d.strict_success===true?"pass":d.strict_success===false?"fail":"uncertain";const alt=!d.alternative.assessed?"":d.alternative.strict_success===true?"pass":d.alternative.strict_success===false?"fail":"uncertain";const prompts=c.task.steps.map((s,i)=>`<details><summary>Обязательный пользовательский ход ${i+1} · ${esc(s.delivery||"")}</summary><pre>${pretty(s)}</pre></details>`).join("");return `<article id="case-${esc(c.case_id)}"><h3>${esc(c.label)}</h3><p><strong>Вопрос для разбора:</strong> ${esc(c.question)}</p><div class="links">${Object.entries(c.links).map(([label,url])=>`<a href="${esc(url)}" target="_blank" rel="noopener">${esc(label)}</a>`).join("")}</div><details><summary>Запросы и условия задачи</summary>${prompts}</details><details><summary>Оценки проверяющих и их полные замечания</summary><p>${Object.entries(c.ratings).map(([label,v])=>`<span class="badge">${esc(label)}: ${verdict(v)}</span>`).join("")}</p>${Object.entries(c.annotations).map(([label,row])=>`<h4>${esc(label)}</h4><pre>${typeof row==="string"?esc(row):pretty(row)}</pre>`).join("")}${c.differences.length?`<h4>Различающиеся поля</h4><pre>${pretty(c.differences)}</pre>`:""}</details><div class="formgrid"><label>Мой основной итог<select data-case="${esc(c.id)}" data-field="verdict">${options([["pending","Ещё не смотрела"],["pass","Успех по исходным критериям"],["fail","Неуспех по исходным критериям"],["uncertain","Просмотрела — неопределённо"]],value)}</select></label><label>Если неопределённо — почему<select data-case="${esc(c.id)}" data-field="uncertainty_reason">${options([["","Не выбрано / неприменимо"],["insufficient_evidence","Недостаточно сохранённых доказательств"],["ambiguous_wording","Два допустимых чтения формулировки"],["conflicting_criteria","Конфликт / неясность критерия"],["other","Иная причина — описана ниже"]],d.uncertainty_reason)}</select></label></div><label>Почему — своими словами<textarea data-case="${esc(c.id)}" data-field="rationale">${esc(d.rationale)}</textarea></label><label>Где это видно (файл:позиция, по одному на строку)<textarea data-case="${esc(c.id)}" data-field="evidence">${esc((d.evidence||[]).join("\n"))}</textarea></label><details><summary>Альтернативное обоснованное чтение — для чувствительности</summary><select data-case="${esc(c.id)}" data-field="alternative_verdict">${options([["","Не оценивала альтернативу"],["pass","При другом чтении — успех"],["fail","При другом чтении — неуспех"],["uncertain","Другое чтение тоже неопределённо"]],alt)}</select><textarea data-case="${esc(c.id)}" data-field="alternative_rationale" placeholder="Какое другое чтение и почему">${esc(d.alternative.rationale)}</textarea></details></article>`}
function render(){document.querySelector("#help").hidden=tab!=="help";document.querySelectorAll("nav button").forEach(b=>b.classList.toggle("active",b.dataset.tab===tab));const query=document.querySelector("#search").value.trim().toLowerCase(),pending=document.querySelector("#pending").checked;let out="";if(tab==="rules"){out='<div class="notice">Фиксируй правило для сопоставимых случаев одинаково. Новую строгость после просмотра результатов отделяй от основной оценки.</div>'+WORKBOOK.rules.filter(r=>!pending||!state.rules[r.id].reviewed).filter(r=>!query||JSON.stringify(r).toLowerCase().includes(query)).map(ruleCard).join("")}else if(tab!=="help"){let cards=WORKBOOK.cases.filter(c=>tab==="confirmation"?c.stage==="confirmation"&&c.priority:tab==="baseline"?c.stage==="baseline":c.stage==="confirmation"&&!c.priority).filter(c=>!pending||!state.cases[c.id].reviewed).filter(c=>!query||JSON.stringify(c).toLowerCase().includes(query));out=`<p>Показано ${cards.length} записей.</p>`+cards.map(caseCard).join("")}document.querySelector("#content").innerHTML=out;updateStatus()}
document.querySelectorAll("nav button").forEach(b=>b.onclick=()=>{tab=b.dataset.tab;render()});document.querySelector("#search").oninput=render;document.querySelector("#pending").onchange=render;
document.querySelector("#reviewer").value=state.reviewer_name;document.querySelector("#reviewer").oninput=e=>{state.reviewer_name=e.target.value;persist()};
document.querySelector("#content").addEventListener("input",e=>{const el=e.target,field=el.dataset.field;if(el.dataset.case){const d=state.cases[el.dataset.case];if(field==="verdict"){d.reviewed=el.value!=="pending";d.strict_success=el.value==="pass"?true:el.value==="fail"?false:null}else if(field==="evidence")d.evidence=lines(el.value);else if(field==="alternative_verdict"){d.alternative.assessed=el.value!=="";d.alternative.strict_success=el.value==="pass"?true:el.value==="fail"?false:null}else if(field==="alternative_rationale")d.alternative.rationale=el.value;else d[field]=el.value||null}else if(el.dataset.rule){const d=state.rules[el.dataset.rule];if(field==="evidence")d.evidence=lines(el.value);else d[field]=el.value||null;d.reviewed=!!d.kind&&!!String(d.decision||"").trim()}persist()});
document.querySelector("#download").onclick=()=>{persist();const blob=new Blob([JSON.stringify(state,null,2)+"\n"],{type:"application/json;charset=utf-8"});const url=URL.createObjectURL(blob),a=document.createElement("a");a.href=url;a.download="my-adjudication-decisions.json";a.click();setTimeout(()=>URL.revokeObjectURL(url),2000)};
document.querySelector("#restore").onclick=()=>document.querySelector("#file").click();document.querySelector("#file").onchange=async e=>{try{const x=JSON.parse(await e.target.files[0].text());if(!compatible(x))throw new Error("Другой набор исходных данных или версия");if(!x.cases||!x.rules||WORKBOOK.cases.some(c=>!x.cases[c.id])||WORKBOOK.rules.some(r=>!x.rules[r.id]))throw new Error("Неполный файл решений");state=x;document.querySelector("#reviewer").value=state.reviewer_name||"";persist();render()}catch(error){alert("Не удалось загрузить: "+error.message)}};
render();
'''


if __name__=='__main__':main()
