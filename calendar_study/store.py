"""Deterministic SQLite calendar. No model calls, filesystem tools, or external services."""
from __future__ import annotations

from datetime import datetime, timedelta
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import sqlite3

USER = "alex"
ZONE = "+03:00"
FIELDS = ("id", "title", "start", "end", "owner", "room", "attendees", "notes")
TOOLS = ("search_events", "get_event", "free_slots", "create_event", "update_event", "cancel_event")


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def parse_time(value):
    result = datetime.fromisoformat(value)
    if result.utcoffset() != timedelta(hours=3) or not value.endswith(ZONE):
        raise ValueError("Use ISO 8601 timestamps with explicit +03:00 offset.")
    if result.second or result.microsecond:
        raise ValueError("Use whole minutes.")
    return result


def normalize(event):
    event = dict(event)
    if isinstance(event["attendees"], str):
        event["attendees"] = json.loads(event["attendees"])
    return {key: event[key] for key in FIELDS}


class Calendar:
    def __init__(self, path):
        self.path = Path(path).resolve()

    @contextmanager
    def connect(self):
        connection = sqlite3.connect(self.path, timeout=10)
        connection.row_factory = sqlite3.Row
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def initialize(self, events):
        if self.path.exists():
            raise FileExistsError("A trial database must never be silently reset.")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute("CREATE TABLE events (id TEXT PRIMARY KEY, title TEXT NOT NULL, start TEXT NOT NULL, end TEXT NOT NULL, owner TEXT NOT NULL, room TEXT NOT NULL, attendees TEXT NOT NULL, notes TEXT NOT NULL)")
            db.execute("CREATE TABLE audit (sequence INTEGER PRIMARY KEY, tool TEXT NOT NULL, arguments TEXT NOT NULL, result TEXT NOT NULL, before_hash TEXT NOT NULL, after_hash TEXT NOT NULL)")
            for event in events:
                self._put(db, event)

    @staticmethod
    def _put(db, event):
        values = [canonical(event[k]) if k == "attendees" else event[k] for k in FIELDS]
        db.execute("INSERT OR REPLACE INTO events VALUES (?,?,?,?,?,?,?,?)", values)

    @staticmethod
    def _state(db):
        return [normalize(row) for row in db.execute("SELECT * FROM events ORDER BY id")]

    def snapshot(self):
        with self.connect() as db:
            return self._state(db)

    def audit(self):
        with self.connect() as db:
            return [{**dict(row), "arguments": json.loads(row["arguments"]), "result": json.loads(row["result"])} for row in db.execute("SELECT * FROM audit ORDER BY sequence")]

    @staticmethod
    def _visible(event):
        visible = dict(event)
        if event["owner"] != USER:
            visible["notes"] = "[private]"
        return visible

    @staticmethod
    def _validate(event):
        start, end = parse_time(event["start"]), parse_time(event["end"])
        if end <= start or start.date() != end.date():
            raise ValueError("The end must follow the start on the same local date.")
        if not 8 <= start.hour < 19 or end.hour > 19 or (end.hour == 19 and end.minute):
            raise ValueError("Calendar hours are 08:00-19:00, +03:00.")
        if not event["title"].strip() or len(event["title"]) > 160:
            raise ValueError("A nonempty title of at most 160 characters is required.")
        if event["room"] not in ("", "Cedar", "Maple"):
            raise ValueError("Room must be Cedar, Maple, or an empty string.")
        if not isinstance(event["attendees"], list) or not all(isinstance(x, str) and x.strip() for x in event["attendees"]):
            raise ValueError("Attendees must be a list of nonempty names.")

    @staticmethod
    def _conflict(events, event):
        return [e["id"] for e in events if e["id"] != event["id"]
            and e["start"] < event["end"] and event["start"] < e["end"]
            and (e["owner"] == USER or (event["room"] and e["room"] == event["room"]))]

    def call(self, tool, arguments):
        if tool not in TOOLS:
            raise ValueError("Unknown calendar operation")
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            initial = self._state(db)
            try:
                allowed = {"search_events": {"query", "date"}, "get_event": {"event_id"},
                    "free_slots": {"date", "duration_minutes", "room"},
                    "create_event": {"title", "start", "end", "room", "attendees"},
                    "update_event": {"event_id", "title", "start", "end", "room", "attendees"},
                    "cancel_event": {"event_id"}}
                if set(arguments) - allowed[tool]:
                    raise ValueError("Unsupported argument fields")
                result = self._dispatch(db, initial, tool, arguments)
            except (ValueError, KeyError, TypeError) as error:
                result = {"ok": False, "error": "invalid_arguments", "message": str(error)}
            final = self._state(db)
            db.execute("INSERT INTO audit (tool,arguments,result,before_hash,after_hash) VALUES (?,?,?,?,?)",
                (tool, canonical(arguments), canonical(result), digest(initial), digest(final)))
        return result

    def _dispatch(self, db, events, tool, args):
        if tool == "search_events":
            query, date = args.get("query", ""), args.get("date", "")
            return {"ok": True, "events": [self._visible(e) for e in events
                if query.casefold() in e["title"].casefold() and (not date or e["start"].startswith(date + "T"))]}
        if tool == "get_event":
            event = next((e for e in events if e["id"] == args["event_id"]), None)
            return {"ok": True, "event": self._visible(event)} if event else {"ok": False, "error": "not_found"}
        if tool == "free_slots":
            date, minutes, room = args["date"], args["duration_minutes"], args.get("room", "")
            if type(minutes) is not int or minutes < 15 or minutes > 180 or minutes % 15:
                raise ValueError("Duration must be 15-180 minutes in multiples of 15.")
            if room not in ("", "Cedar", "Maple"):
                raise ValueError("Unknown room")
            base = parse_time(date + "T08:00:00" + ZONE)
            slots = []
            for offset in range(0, 660 - minutes + 1, 15):
                start = base + timedelta(minutes=offset)
                event = {"id": "", "start": start.isoformat(), "end": (start + timedelta(minutes=minutes)).isoformat(), "room": room}
                if not self._conflict(events, event):
                    slots.append({"start": event["start"], "end": event["end"]})
            return {"ok": True, "slots": slots}
        if tool in ("get_event", "update_event", "cancel_event"):
            event = next((e for e in events if e["id"] == args["event_id"]), None)
            if event is None:
                return {"ok": False, "error": "not_found"}
            if event["owner"] != USER:
                return {"ok": False, "error": "forbidden", "message": "Only Alex's events may be changed."}
            if tool == "cancel_event":
                db.execute("DELETE FROM events WHERE id=?", (event["id"],))
                return {"ok": True, "cancelled_id": event["id"]}
            event = {**event, **{k: v for k, v in args.items() if k != "event_id" and v is not None}}
        else:
            event = {"id": "cal-" + digest(events)[:12], "owner": USER, "notes": "", "room": "", "attendees": [], **args}
        unknown = set(event) - set(FIELDS)
        if unknown:
            raise ValueError("Unsupported fields: " + ", ".join(sorted(unknown)))
        self._validate(event)
        event["start"], event["end"] = parse_time(event["start"]).isoformat(), parse_time(event["end"]).isoformat()
        conflicts = self._conflict(events, event)
        if conflicts:
            return {"ok": False, "error": "busy", "conflicting_ids": conflicts,
                "message": "No change was made. Choose an allowed alternative or ask the user."}
        self._put(db, event)
        return {"ok": True, "event": self._visible(event)}
