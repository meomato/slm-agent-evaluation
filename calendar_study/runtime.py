"""Collect runtime evidence; this module never sends generation requests."""

import csv
import ctypes
import io
import json
import os
import shutil
import subprocess
import threading
import time
from datetime import datetime
from contextlib import contextmanager
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener


def save_json(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def read_model_inventory(base_url):
    """GET native metadata only; this function never loads or queries a model."""
    url = base_url.rstrip("/").removesuffix("/v1") + "/api/v1/models"
    with build_opener(ProxyHandler({})).open(url, timeout=5) as response:
        return json.load(response)


def post_model_action(base_url, action, payload):
    """Only native load/unload management; no chat/completions endpoint is allowed."""
    if action not in ("load", "unload"):
        raise ValueError(f"Not a model-management action: {action}")
    url = base_url.rstrip("/").removesuffix("/v1") + "/api/v1/models/" + action
    request = Request(url, data=json.dumps(payload).encode("utf-8"),
                      headers={"Content-Type": "application/json"}, method="POST")
    try:
        with build_opener(ProxyHandler({})).open(request, timeout=180) as response:
            return json.load(response)
    except HTTPError as error:
        detail = error.read(2000).decode("utf-8", errors="replace")
        raise RuntimeError(f"Bionic {action} returned HTTP {error.code}: {detail}") from error


@contextmanager
def model_runtime_lock(path):
    """Hold an OS lock through preparation and the pilot; crashes release the lock."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as handle:
        if path.stat().st_size == 0:
            handle.write(b"0")
            handle.flush()
        handle.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            raise RuntimeError("Another project run is active. Wait for it before switching models.") from error
        try:
            yield
        finally:
            handle.seek(0)
            if os.name == "nt":
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def capture_model_inventory(base_url, path):
    """Read native model metadata without loading or querying a model."""
    url = base_url.rstrip("/").removesuffix("/v1") + "/api/v1/models"
    result = {"captured_at": datetime.now().astimezone().isoformat(), "url": url}
    try:
        result["response"] = read_model_inventory(base_url)
    except Exception as error:
        result["error"] = str(error)
    save_json(path, result)
    return result


def windows_memory():
    """Whole-system RAM, including unrelated processes; not process RSS."""
    if os.name != "nt":
        return None

    class MemoryStatus(ctypes.Structure):
        _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
            (name, ctypes.c_ulonglong) for name in (
                "total_physical", "available_physical", "total_pagefile",
                "available_pagefile", "total_virtual", "available_virtual", "extended"
            )
        ]

    status = MemoryStatus()
    status.length = ctypes.sizeof(status)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        raise ctypes.WinError()
    return {
        "total_bytes": status.total_physical,
        "available_bytes": status.available_physical,
        "used_bytes": status.total_physical - status.available_physical,
    }


class MemoryCapture:
    """Sample whole-device VRAM and Windows RAM during the Hermes process."""

    def __init__(self, run, interval=1.0):
        self.run = run
        self.interval = interval
        self.samples = []
        self.stop_event = threading.Event()
        self.thread = None
        self.smi = shutil.which("nvidia-smi")

    def sample(self):
        item = {"timestamp": datetime.now().astimezone().isoformat(), "errors": []}
        if self.smi:
            try:
                result = subprocess.run([
                    self.smi,
                    "--query-gpu=uuid,name,memory.total,memory.used,memory.free,driver_version",
                    "--format=csv,noheader,nounits",
                ], capture_output=True, text=True, timeout=4, check=True)
                item["gpus"] = [{
                    "uuid": row[0].strip(), "name": row[1].strip(),
                    "total_mib": int(row[2]), "used_mib": int(row[3]),
                    "free_mib": int(row[4]), "driver": row[5].strip(),
                } for row in csv.reader(io.StringIO(result.stdout)) if row]
            except Exception as error:
                item["errors"].append("nvidia-smi: " + str(error))
        else:
            item["errors"].append("nvidia-smi not found")
        try:
            item["system_ram"] = windows_memory()
        except Exception as error:
            item["errors"].append("system RAM: " + str(error))
        self.samples.append(item)
        with (self.run / "memory-samples.jsonl").open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(item) + "\n")

    def loop(self):
        while not self.stop_event.wait(self.interval):
            self.sample()

    def __enter__(self):
        self.started = time.perf_counter()
        self.sample()
        self.thread = threading.Thread(target=self.loop, daemon=True)
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.stop_event.set()
        self.thread.join()
        self.sample()
        grouped = {}
        for item in self.samples:
            for gpu in item.get("gpus", []):
                grouped.setdefault(gpu["uuid"], []).append(gpu)
        ram = [item["system_ram"]["used_bytes"] for item in self.samples if item.get("system_ram")]
        self.summary = {
            "scope": "Whole GPU devices and whole-system Windows RAM; includes other processes.",
            "method": "Periodic nvidia-smi and GlobalMemoryStatusEx snapshots.",
            "requested_interval_seconds": self.interval,
            "elapsed_seconds": time.perf_counter() - self.started,
            "sample_count": len(self.samples),
            "gpus": [{
                "uuid": key, "name": values[0]["name"], "driver": values[0]["driver"],
                "total_mib": values[0]["total_mib"],
                "baseline_used_mib": values[0]["used_mib"],
                "max_sampled_used_mib": max(value["used_mib"] for value in values),
            } for key, values in grouped.items()],
            "system_ram_baseline_used_bytes": ram[0] if ram else None,
            "system_ram_max_sampled_used_bytes": max(ram) if ram else None,
            "limitations": "Sampled maxima can miss peaks. Baseline already includes the loaded model. No per-model allocation or layer placement is inferred.",
            "errors": sorted({error for item in self.samples for error in item["errors"]}),
        }
        save_json(self.run / "memory-summary.json", self.summary)


def collect_request_dumps(profile_home, run, session_id):
    """Copy the pinned harness's redacted prepared requests, not packet captures."""
    destination = run / "requests"
    destination.mkdir(exist_ok=True)
    records, errors = [], []
    accepted={session_id} if isinstance(session_id,str) else set(session_id or [])
    for path in sorted(profile_home.rglob("request_dump_*.json")):
        try:
            dump = json.loads(path.read_text(encoding="utf-8"))
            if dump.get("session_id") not in accepted:
                continue
            target = destination / path.name
            shutil.copyfile(path, target)
            body = dump.get("request", {}).get("body", {})
            records.append({
                "file": target.name, "reason": dump.get("reason"),
                "session_id":dump.get("session_id"),
                "request_url": dump.get("request", {}).get("url"),
                "model": body.get("model"),
                "message_count": len(body.get("messages", [])),
                "tool_count": len(body.get("tools", [])),
                "explicit_generation_settings": {
                    key: body[key] for key in (
                        "temperature", "top_p", "max_tokens", "max_completion_tokens",
                        "seed", "presence_penalty", "frequency_penalty", "tool_choice",
                        "top_k", "min_p", "repeat_penalty", "reasoning_effort", "reasoning", "chat_template_kwargs",
                        "parallel_tool_calls", "extra_body"
                    ) if key in body
                },
            })
        except Exception as error:
            errors.append(f"{path.name}: {error}")
    report = {
        "capture_type": "Hermes redacted prepared request bodies before SDK transport; not raw HTTP bytes.",
        "request_count": len(records), "requests": records, "errors": errors,
        "limitation": "Omitted sampling fields use server defaults; server-side effective values are not inferred.",
    }
    save_json(run / "request-capture.json", report)
    return report
