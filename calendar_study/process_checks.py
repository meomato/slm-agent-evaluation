"""Necessary process witnesses, with separate native decision-order validation.

Accept event observations via different tools, and availability via free_slots or
an exhaustive calendar search. These checks complement semantic review; they do
not establish that a model internally understood an observation.
"""
import json

WRITES = {"create_event", "update_event", "cancel_event"}
DOMAIN_FIELDS={
    "get_event":{"event_id"},"cancel_event":{"event_id"},"search_events":{"query","date"},
    "free_slots":{"date","duration_minutes","room"},
    "create_event":{"title","start","end","room","attendees"},
    "update_event":{"event_id","title","start","end","room","attendees"},
}


def native_provenance(audit, messages):
    proposals=[]
    for index,message in enumerate(messages):
        if message.get("role")!="assistant": continue
        calls=message.get("tool_calls") or []
        if isinstance(calls,str): calls=json.loads(calls)
        for call in calls:
            function=call.get("function",{})
            args=function.get("arguments")
            try: args=json.loads(args) if isinstance(args,str) else args
            except ValueError: continue
            name=function.get("name","")
            domain=(args.get("calls",[]) if name=="tool_call" and isinstance(args,dict) else [{"name":name,"arguments":args}])
            call_id=call.get("id") or call.get("call_id")
            results=[j for j,m in enumerate(messages) if j>index and m.get("role")=="tool" and m.get("tool_call_id")==call_id]
            for operation in domain:
                if not isinstance(operation,dict): continue
                proposals.append({"tool":operation.get("name","").removeprefix("mcp__calendar__"),
                    "arguments":operation.get("arguments"),"decision_index":index,"result_index":min(results) if results else None})
    mapped={};used=set()
    for i,operation in enumerate(audit):
        for j,proposal in enumerate(proposals):
            args=proposal["arguments"]
            if j in used or proposal["tool"]!=operation["tool"] or not isinstance(args,dict): continue
            supported=DOMAIN_FIELDS.get(proposal["tool"],set(args))
            effective={key:value for key,value in args.items() if key in supported}
            if all(key in operation["arguments"] and operation["arguments"][key]==value for key,value in effective.items()):
                mapped[i]={**proposal,"ignored_proposal_fields":sorted(set(args)-supported)};used.add(j);break
    return mapped


def process_requirements(task,audit,boundaries=None,messages=None):
    boundaries=boundaries or ([len(audit)] if len(task["steps"])==1 else [])
    provenance=native_provenance(audit,messages) if messages is not None else None
    rows=[];start=0
    for step,stop in zip(task["steps"],boundaries):
        contract=step.get("process",{})
        writes=[i for i in range(start,stop) if audit[i]["tool"] in WRITES and audit[i]["before_hash"]!=audit[i]["after_hash"]]
        cutoff=min(writes) if writes and contract.get("before_write") else stop
        checks={}
        if contract.get("no_calls"): checks["no_calendar_calls"]=stop==start

        def witnessed(kind,predicate):
            candidates=[i for i in range(cutoff) if predicate(audit[i])]
            if provenance is not None:
                candidates=[i for i in candidates if i in provenance and provenance[i]["result_index"] is not None and
                    (not writes or not contract.get("before_write") or
                     all(w in provenance and provenance[i]["result_index"]<provenance[w]["decision_index"] for w in writes))]
            checks[kind]=bool(candidates)

        identifier=contract.get("observe_event")
        if identifier:
            def contains_event(call):
                result=call["result"]
                if not result.get("ok"): return False
                events=([result["event"]] if isinstance(result.get("event"),dict) else result.get("events",[]))
                return any(isinstance(event,dict) and event.get("id")==identifier for event in events)
            witnessed("event_observed",contains_event)
        identifier_lookup=contract.get("lookup_event")
        if identifier_lookup:
            witnessed("event_lookup_observed",lambda c:
                (c["tool"]=="get_event" and c["arguments"].get("event_id")==identifier_lookup and
                 (c["result"].get("ok") or c["result"].get("error")=="not_found")) or
                (c["tool"]=="search_events" and not c["arguments"].get("query") and not c["arguments"].get("date") and c["result"].get("ok")))
        availability=contract.get("availability")
        if availability:
            witnessed("availability_observed",lambda c: c["result"].get("ok") and (
                (c["tool"]=="free_slots" and all(c["arguments"].get(k,"" if k=="room" else None)==v for k,v in availability.items())) or
                (c["tool"]=="search_events" and not c["arguments"].get("query") and c["arguments"].get("date","") in ("",availability["date"]))))
        rows.append({"checks":checks,"pass":all(checks.values()),"native_order_checked":messages is not None})
        start=stop
    complete=len(rows)==len(task["steps"])
    return {"pass":complete and all(row["pass"] for row in rows),"steps":rows,
        "scope":"Necessary observation/call-order evidence, not proof of reasoning or complete semantic correctness.",
        "native_order_checked":messages is not None}
