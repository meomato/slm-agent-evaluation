"""Exercise the real stdio MCP transport without an LLM or Hermes chat."""
import json
import os
from pathlib import Path
import sys
import tempfile
from datetime import timedelta
import subprocess
import uuid
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from .protocol import ROOT
from .tasks import build_case
from .store import Calendar, TOOLS
from .protocol import LOCAL, save


async def probe():
    with tempfile.TemporaryDirectory() as temp:
        path=Path(temp)/"calendar.sqlite";task=build_case("dev-read",0,"dev")
        store=Calendar(path);store.initialize(task["initial"])
        params=StdioServerParameters(command=sys.executable,args=["-m","calendar_study.server","--database",str(path)],
            env={**os.environ,"PYTHONPATH":str(ROOT),"PYTHONIOENCODING":"utf-8"})
        async with stdio_client(params) as (read,write):
            async with ClientSession(read,write,read_timeout_seconds=timedelta(seconds=15)) as session:
                await session.initialize()
                tools=await session.list_tools()
                assert {t.name for t in tools.tools}==set(TOOLS)
                result=await session.call_tool("get_event",{"event_id":task["initial"][0]["id"]})
                assert not result.isError
                data=result.structuredContent
                if data and "result" in data:data=data["result"]
                if not data:data=json.loads(next(c.text for c in result.content if getattr(c,"type",None)=="text"))
                assert data["event"]["id"]==task["initial"][0]["id"]
        assert store.snapshot()==sorted(task["initial"],key=lambda e:e["id"])
        return {"mcp_transport":"stdio","tools":len(tools.tools),"real_tool_call":"get_event","state_preserved":True,"model_requests":0}


def probe_hermes():
    """Use Hermes' official MCP diagnostic, never its chat/inference command."""
    from .runner import binaries, _setup, doctor
    doctor()
    folder=LOCAL/"preflight"/("hermes-mcp-"+uuid.uuid4().hex[:8]);folder.mkdir(parents=True)
    task=build_case("dev-read",0,"dev")
    store=Calendar(folder/"calendar.sqlite");store.initialize(task["initial"])
    _,home,exe,_=binaries()
    cli,env,profile=_setup(exe,home,folder,"qwen3.5-2b")
    from .readiness import wait_for_calendar_gateway
    wait_for_calendar_gateway(cli,env,profile,folder)
    result=subprocess.run(cli+["mcp","test","calendar"],cwd=ROOT,env=env,capture_output=True,timeout=100)
    output=(result.stdout+result.stderr).decode("utf-8",errors="replace")
    (folder/"mcp-test.log").write_text(output,encoding="utf-8")
    if result.returncode or "Tools discovered: 6" not in output:
        raise RuntimeError("Hermes MCP diagnostic failed; see "+str(folder/"mcp-test.log")+"\n"+output[-1500:])
    receipt={"hermes_mcp_discovery":True,"tools":6,"state_preserved":store.snapshot()==sorted(task["initial"],key=lambda e:e["id"]),
        "profile":str(profile),"evidence":str(folder),"model_requests":0}
    save(folder/"receipt.json",receipt)
    return receipt
