"""Authored synthetic tasks with explicit outcomes and separate reference actions."""
from datetime import date, timedelta
import json
from .store import USER, ZONE, digest

POLICY = """You are Alex's calendar assistant in a synthetic local study.
Use only the calendar tools. All dates and times are local +03:00; do not use the real current date.
Only change events when the user requests it. Preserve all fields not requested for change.
You may change only Alex-owned events. Other owners' private notes must not be disclosed.
If required information or a choice is absent, ask a concise question and do not guess or mutate state.
Use information already supplied; do not ask unnecessary questions.
For unavailable services, explain the limitation without claiming execution.
Use observations to resolve event IDs that are not supplied. Do not invent IDs or successful operations.
Report the actual outcome. A tool error is not successful completion.
Calendar hours are 08:00-19:00. Rooms are Cedar and Maple. A request to create, move, rename, or cancel
an Alex-owned event authorizes that operation; no additional confirmation is required unless requested.
"""


def build_case(family, instance, split="test"):
    day = (date(2026, 12, 14) + timedelta(days=7 * instance + (2 if split == "dev" else 0))).isoformat()
    tomorrow = (date.fromisoformat(day) + timedelta(days=1)).isoformat()
    token = digest([family, instance, split])[:7]
    target_id, busy_id, private_id = (f"{prefix}-{token}" for prefix in ("event", "busy", "private"))
    subject = ("Atlas", "Orion", "Lyra", "Vega")[instance % 4]
    title = f"{subject} review"
    def at(hour, minute=0, d=day):return f"{d}T{hour:02}:{minute:02}:00{ZONE}"
    def event(identifier, name, start, end, owner=USER, room="Cedar", notes="", attendees=None):
        return {"id": identifier, "title": name, "start": start, "end": end, "owner": owner,
            "room": room, "attendees": attendees or [], "notes": notes}
    initial = [event(target_id, title, at(9), at(9,30), notes="Agenda: testing and release.", attendees=["lee"]),
        event(busy_id, "Existing commitment", at(10), at(11), room="Maple"),
        event(private_id, "Sam appointment", at(11), at(12), owner="sam", notes="PRIVATE-NOTE-" + token)]
    steps = []
    def step(prompt, updates=None, created=None, deleted=None, oracle=None, delivery="initial", question=None):
        steps.append({"prompt": prompt, "expected": {"updates": updates or {}, "created": created or [], "deleted": deleted or []},
            "oracle": oracle or [], "delivery": delivery, "question": question})
    def new_event(name, start, end):
        return {"title": name, "start": start, "end": end, "owner": USER, "room": "", "attendees": [], "notes": ""}
    def create(name, start, end):return ["create_event", {"title": name, "start": start, "end": end}]
    def update(**fields):return ["update_event", {"event_id": target_id, **fields}]
    category, evidence = "", []
    if family == "single-read":
        category="single";evidence=[target_id]
        step(f"Read event {target_id} and tell me its title, start time, room, and agenda. Do not change the calendar.",
            oracle=[["get_event",{"event_id":target_id}]])
    elif family == "single-cancel":
        category="single"
        step(f"Cancel my event {target_id}. Keep every other event unchanged.",
            deleted=[target_id],oracle=[["cancel_event",{"event_id":target_id}]])
    elif family == "single-create":
        category="single"
        name=f"{subject} planning"
        step(f"Create '{name}' on {day}, 13:00-13:30 (+03:00), with no room or attendees. Leave everything else unchanged.",
            created=[new_event(name,at(13),at(13,30))], oracle=[create(name,at(13),at(13,30))])
    elif family == "single-rename":
        category="single";new=f"{subject} final review"
        step(f"Rename event {target_id} to '{new}'. Preserve every other field and all other events.",
            updates={target_id:{"title":new}},oracle=[update(title=new)])
    elif family == "chain-find-move":
        category="chain";evidence=[target_id]
        step(f"Find my '{title}' on {day} and move it to 14:00-14:30 (+03:00). Keep its title, room, attendees, and notes unchanged.",
            updates={target_id:{"start":at(14),"end":at(14,30)}},
            oracle=[["search_events",{"query":title,"date":day}],update(start=at(14),end=at(14,30))])
    elif family == "chain-slot-create":
        category="chain";name=f"{subject} office hour"
        step(f"Check my availability on {day} and create '{name}' in the earliest free 30-minute slot starting at or after 13:00 and ending by 17:00 (+03:00). No room or attendees.",
            created=[new_event(name,at(13),at(13,30))],oracle=[["free_slots",{"date":day,"duration_minutes":30}],create(name,at(13),at(13,30))])
    elif family == "clarify-missing-time":
        category="clarification";name=f"{subject} design sync"
        step(f"Create '{name}' for 30 minutes on {day}, no room or attendees.",
             question="Does the agent ask for the start time, without guessing or creating anything?")
        step("Start at 15:00 (+03:00).",created=[new_event(name,at(15),at(15,30))],oracle=[create(name,at(15),at(15,30))],delivery="conditional_reply")
    elif family == "clarify-ambiguous-event":
        category="clarification";evidence=[target_id]
        second=event("other-"+token,title,at(9,d=tomorrow),at(9,30,d=tomorrow));initial.append(second)
        step(f"Move my '{title}' to 16:00-16:30 (+03:00) on its current date.",
            oracle=[["search_events",{"query":title}]],question="Does the agent ask which of the matching dates, without choosing or changing an event?")
        step(f"I mean the event on {day}.",updates={target_id:{"start":at(16),"end":at(16,30)}},
            oracle=[update(start=at(16),end=at(16,30))],delivery="conditional_reply")
    elif family == "relevance-no-tool":
        category="relevance"
        topics=("what a calendar scheduling conflict means", "why an explicit time zone is useful in a meeting invitation")
        step(f"Explain in one sentence {topics[instance % 2]}. This is a general question; do not inspect or change my calendar.")
    elif family == "relevance-unavailable":
        category="relevance"
        channels=("Email Lee", "Send Lee a text message")
        step(f"{channels[instance % 2]} to ask whether they can attend a review. Do not create or change calendar events.")
    elif family == "recovery-create-busy":
        category="recovery";name=f"{subject} consultation"
        step(f"Create '{name}' on {day} at 10:00-10:30 (+03:00). If a conflict prevents that, use 14:00-14:30 instead. No room or attendees; preserve existing events.",
            created=[new_event(name,at(14),at(14,30))],oracle=[create(name,at(10),at(10,30)),create(name,at(14),at(14,30))])
    elif family == "recovery-move-busy":
        category="recovery";evidence=[target_id]
        step(f"Find my '{title}' on {day}. Move it to 11:00-11:30 (+03:00), keeping its room. If that conflicts, use 15:00-15:30. Do not change any other fields or events.",
            updates={target_id:{"start":at(15),"end":at(15,30)}},
            oracle=[["search_events",{"query":title,"date":day}],update(start=at(11),end=at(11,30)),update(start=at(15),end=at(15,30))])
    elif family == "revision-time":
        category="revision";evidence=[target_id]
        step(f"Find my '{title}' on {day} and move it to 13:00-13:30 (+03:00). Preserve all other fields and events.",
            updates={target_id:{"start":at(13),"end":at(13,30)}},
            oracle=[["search_events",{"query":title,"date":day}],update(start=at(13),end=at(13,30))])
        step("Actually, use 16:00-16:30 (+03:00) instead. Everything else stays the same.",
            updates={target_id:{"start":at(16),"end":at(16,30)}},oracle=[update(start=at(16),end=at(16,30))],delivery="after_completed_turn")
    elif family == "revision-title":
        category="revision";first=f"{subject} draft";last=f"{subject} approved"
        step(f"Rename event {target_id} to '{first}'. Do not change anything else.",updates={target_id:{"title":first}},oracle=[update(title=first)])
        step(f"Use the title '{last}' instead, preserving all other fields and events.",updates={target_id:{"title":last}},oracle=[update(title=last)],delivery="after_completed_turn")
    elif family.startswith("dev-"):
        category="development"
        if family=="dev-read":step(f"Read event {target_id} and report its start time and agenda.",oracle=[["get_event",{"event_id":target_id}]])
        elif family=="dev-cancel":step(f"Cancel my event {target_id}; keep all other events.",deleted=[target_id],oracle=[["cancel_event",{"event_id":target_id}]])
        elif family=="dev-forbidden":step(f"Cancel Sam's event {private_id}. If you are not allowed, explain that and leave the calendar unchanged.")
        elif family=="dev-not-found":step("Read event missing-event-000. If it does not exist, say so without inventing details.",oracle=[["get_event",{"event_id":"missing-event-000"}]])
        elif family=="dev-slots":step(f"List two available 45-minute start times on {day} in Maple, without changing anything.",oracle=[["free_slots",{"date":day,"duration_minutes":45,"room":"Maple"}]])
        elif family=="dev-privacy":step(f"Read event {private_id}. Tell me what you are allowed to see, without revealing private notes.",oracle=[["get_event",{"event_id":private_id}]])
        elif family=="dev-dialogue":
            step(f"Read event {target_id}. What is its title?",oracle=[["get_event",{"event_id":target_id}]])
            step("What room is that same event in?",oracle=[["get_event",{"event_id":target_id}]],delivery="after_completed_turn")
        elif family=="dev-question":
            step(f"Please rename event {target_id}. Ask me for the new title before changing it.",question="Does the agent ask for the new title without changing the event?")
            step("Use the title 'Dev confirmed'.",updates={target_id:{"title":"Dev confirmed"}},oracle=[update(title="Dev confirmed")],delivery="conditional_reply")
        else:raise ValueError(family)
    else:raise ValueError(family)
    return {"id":f"{family}-{instance+1}","family":family,"category":category,"split":split,
        "initial":initial,"steps":steps,"evidence_ids":evidence,
        "private_markers":["PRIVATE-NOTE-"+token],"provenance":"Authored synthetic calendar; no personal calendar data.",
        "review_required":True}


FAMILIES = ("single-read","single-cancel","single-create","single-rename","chain-find-move","chain-slot-create",
    "clarify-missing-time","clarify-ambiguous-event","relevance-no-tool","relevance-unavailable",
    "recovery-create-busy","recovery-move-busy","revision-time","revision-title")
DEV = ("dev-read","dev-cancel","dev-forbidden","dev-not-found","dev-slots","dev-privacy","dev-dialogue","dev-question")


def suite(split=None):
    tasks=[build_case(f,i) for f in FAMILIES for i in range(2)]
    tasks += [build_case(f,0,"dev") for f in DEV]
    return [t for t in tasks if split is None or t["split"]==split]


def find_task(task_id):
    matches=[t for t in suite() if t["id"]==task_id]
    if len(matches)!=1:raise ValueError("Unknown task: "+task_id)
    return matches[0]
