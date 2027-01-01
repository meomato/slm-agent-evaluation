"""Check the captured model-facing interface, including native Hermes deferral.

Calendar operations and discovery bridges are different layers. An unexpected
interface is an infrastructure defect; a model's bad invocation is task evidence.
"""
import re
from .store import TOOLS
from .protocol import read

BRIDGES = {"tool_search", "tool_describe", "tool_call"}
CALENDAR_NAMES = {"mcp__calendar__" + name for name in TOOLS}


def check_body(body, mode="deferred"):
    definitions = body.get("tools", [])
    functions = [t.get("function", {}) for t in definitions]
    names = [f.get("name") for f in functions]
    expected = BRIDGES if mode == "deferred" else CALENDAR_NAMES if mode == "direct" else None
    if expected is None:
        raise ValueError("Unknown tool exposure mode: " + str(mode))
    if set(names) != expected or len(names) != len(expected):
        raise RuntimeError(f"Unexpected {mode} model-facing tool definitions: {names}")
    if mode == "deferred":
        description = next(f for f in functions if f["name"] == "tool_search").get("description", "")
        # Inspect the trusted bridge catalog, never task text or conversation content.
        catalog = re.findall(r"^- ([A-Za-z0-9_]+)(?::[^\n]*)?$", description, flags=re.MULTILINE)
        if set(catalog) != CALENDAR_NAMES or len(catalog) != len(CALENDAR_NAMES):
            raise RuntimeError("Deferred catalog does not list exactly the six calendar operations: " + str(catalog))
    return {"mode": mode, "visible_tools": sorted(names), "calendar_operations": sorted(CALENDAR_NAMES)}


def check_captures(run, mode="deferred",*,model=None,base_url=None):
    paths = sorted((run / "requests").glob("*.json"))
    if not paths:
        raise RuntimeError("No prepared request capture; infrastructure evidence is incomplete")
    checked = []
    for path in paths:
        request=read(path).get("request",{});body=request.get("body",{})
        if model is not None and body.get("model")!=model:raise RuntimeError("Captured request model differs from declared model")
        if base_url is not None and request.get("url")!=base_url.rstrip("/")+"/chat/completions":raise RuntimeError("Captured inference route differs from the declared local endpoint")
        result = check_body(body, mode)
        checked.append({"file": path.name, **result})
    return {"request_count": len(checked), "mode": mode, "requests": checked,
            "scope": "Prepared model-facing definitions and listed catalog; not a claim that every model invocation is correct."}
