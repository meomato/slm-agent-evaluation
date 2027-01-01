"""Bounded pre-inference readiness for the pinned Hermes gateway.

The official CLI starts/adopts the fully configured profile. A scoped native
registration record confirms tool discovery. Actual model request captures are
still independently checked after the turn; readiness never relaxes that check.
"""
import json
import re
import subprocess
import time
from .protocol import ROOT, save,study
from .exposure import CALENDAR_NAMES


def registered_calendar_tools(log):
    matches=re.findall(r"MCP server 'calendar' \(stdio\): registered \d+ tool\(s\): ([^\r\n]+)",log)
    return {name.strip() for name in matches[-1].split(",")} if matches else set()


def wait_for_calendar_gateway(cli,env,profile_home,run,timeout=120):
    started=time.perf_counter()
    command=cli+["gateway","ensure","--json","--timeout",str(timeout)]
    save(run/"gateway-readiness-command.json",command)
    result=subprocess.run(command,cwd=ROOT,env=env,capture_output=True,timeout=timeout+15)
    (run/"gateway-readiness.stdout").write_bytes(result.stdout)
    (run/"gateway-readiness.stderr").write_bytes(result.stderr)
    try:verdict=json.loads(result.stdout.decode("utf-8-sig"))
    except (ValueError,UnicodeError) as error:
        raise RuntimeError("Hermes gateway readiness returned no valid JSON; no inference started") from error
    if result.returncode or verdict.get("state")!="ready":
        raise RuntimeError("Hermes gateway is not ready; no inference started. See gateway-readiness output.")
    expected=study()["hermes_revision"]
    if verdict.get("client_code_sha")!=expected or verdict.get("endpoint",{}).get("code_sha")!=expected:
        raise RuntimeError("Hermes client/gateway revision differs from the study pin or is unverifiable; no inference started.")
    log_path=profile_home/"logs/agent.log"
    names=set()
    while True:
        log=log_path.read_text(encoding="utf-8",errors="replace") if log_path.exists() else ""
        names=registered_calendar_tools(log)
        if names==CALENDAR_NAMES:
            report={"ready":True,"calendar_operations":sorted(names),"seconds":time.perf_counter()-started,
                "evidence":str(log_path),"gateway":verdict,"model_requests":0,
                "scope":"Official gateway ensure plus scoped native MCP registration; request captures remain mandatory."}
            save(run/"gateway-readiness.json",report)
            return report
        if time.perf_counter()-started>=timeout:break
        time.sleep(0.25)
    save(run/"gateway-readiness.json",{"ready":False,"calendar_operations":sorted(names),"model_requests":0,
        "evidence":str(log_path),"seconds":time.perf_counter()-started})
    raise RuntimeError("Gateway did not register exactly six calendar tools before the startup deadline; no inference started.")
