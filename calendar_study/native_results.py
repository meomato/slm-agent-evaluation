"""Read the pinned owner's settled receipt, without starting or changing execution."""
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3


def settled_result(profile,session_id,prompt):
    database=Path(profile).resolve()/"state.db"
    if not database.exists():return {"available":False,"detail":"Native database unavailable"}
    try:
        with closing(sqlite3.connect(database.as_uri()+"?mode=ro",uri=True,timeout=2)) as db:
            rows=db.execute("select admission_id,status,outcome,payload_json from session_admissions where target_session_id=? order by seq desc",(session_id,)).fetchall()
            for admission,status,outcome,payload in rows:
                if json.loads(payload).get("text","").strip()!=prompt.strip():continue
                if status!="terminal":return {"available":False,"detail":"Matching native admission is unsettled"}
                row=db.execute("select value from state_meta where key=?",("gateway.admission.result.v1."+admission,)).fetchone()
                if not row:return {"available":False,"detail":"Native terminal result unavailable"}
                value=json.loads(row[0]);result=value.get("result",{})
                keys=("completed","failed","partial","interrupted","compaction_disabled","failure_reason","failure_retryable","turn_exit_reason","error","api_calls")
                return {"available":True,"session_id":session_id,"admission_id":admission,"status":status,"outcome":outcome,
                        "result":{key:result[key] for key in keys if key in result},
                        "native_usage":value.get("usage"),"native_session_usage":value.get("session_usage"),
                        "source_sha256":hashlib.sha256(row[0].encode()).hexdigest(),
                        "scope":"Read-only projection of the native settled receipt matched to this session and exact user prompt"}
    except (sqlite3.Error,ValueError,TypeError) as error:
        return {"available":False,"detail":"Native result could not be verified","error":repr(error)}
    return {"available":False,"detail":"No admission matches this session and prompt"}
