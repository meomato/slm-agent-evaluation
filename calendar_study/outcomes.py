"""Distinguish native task stopping outcomes from infrastructure failures.

A stream-json exit code alone is insufficient: the pinned CLI omits completion
flags there, but exposes them through its official --usage-file ledger.
"""
import re


def classify_terminal(process_code,event,usage,max_turns,native_result=None):
    reason=usage.get("turn_exit_reason") if isinstance(usage,dict) else None
    result={"kind":"technical_failure","completed":False,"reason":reason,
        "process_exit_code":process_code,"native_exit_code":event.get("exit_code"),
        "native_completed":usage.get("completed") if isinstance(usage,dict) else None}
    if process_code==130 and event.get("exit_code")==130:
        if isinstance(usage,dict) and event.get("session_id") and usage.get("session_id") not in (None,event["session_id"]):
            return {**result,"detail":"Interrupted event and ledger session identities disagree"}
        return {**result,"kind":"interrupted","scope":"native_turn","detail":"Native interruption; operator cancellation is tracked by the parent controller separately"}
    if not isinstance(usage,dict) or not event.get("session_id"):
        return {**result,"detail":"Missing native completion ledger or session identity"}
    if process_code!=event.get("exit_code") or usage.get("session_id")!=event["session_id"]:
        return {**result,"detail":"Process/result codes or session identities disagree"}
    if process_code==130 or usage.get("interrupted"):
        return {**result,"kind":"interrupted"}
    native=native_result or {}
    saved=native.get("result",{})
    if (native.get("available") is True and native.get("session_id")==event["session_id"]
        and native.get("status")=="terminal" and native.get("outcome")=="failed"
        and saved.get("failure_reason")=="context_overflow" and saved.get("compaction_disabled") is True
        and saved.get("failed") is True and saved.get("completed") is False
        and usage.get("failed") is True and usage.get("completed") is False and process_code in (1,2)):
        return {**result,"kind":"context_exhausted","detail":"Native context overflow with automatic compaction explicitly disabled; terminal unsuccessful attempt, no retry"}
    if event.get("error") or usage.get("failed") is True or usage.get("error"):
        return {**result,"detail":"Native execution/provider failure"}
    budget=re.fullmatch(r"max_iterations_reached\((\d+)/(\d+)\)",str(reason))
    known_budget=(budget and int(budget[1])>=int(budget[2]) and int(budget[2])==max_turns) or reason=="budget_exhausted"
    if known_budget and usage.get("completed") is False and process_code in (1,2):
        return {**result,"kind":"budget_exhausted","detail":"Declared agent-step budget exhausted; no automatic retry"}
    if usage.get("completed") is True and not usage.get("partial"):
        if process_code in (0,1) and not (event.get("text") or "").strip():
            return {**result,"kind":"empty_response","detail":"Native completed turn supplied no final answer"}
        if process_code==0:
            return {**result,"kind":"completed","completed":True}
    return {**result,"detail":"Unrecognized or incomplete native outcome; not silently accepted"}
