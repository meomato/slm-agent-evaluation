"""Six local MCP tools; Hermes retains the agent loop."""
import argparse
from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations
from .store import Calendar


def make_server(database):
    store = Calendar(database)
    server = FastMCP("Study Calendar", instructions="Local synthetic calendar. User is Alex. All times use +03:00. No email or other external service exists.")
    read = ToolAnnotations(readOnlyHint=True, destructiveHint=False)
    write = ToolAnnotations(readOnlyHint=False, destructiveHint=True)

    @server.tool(annotations=read)
    def search_events(query: str = "", date: str = "") -> dict:
        """Find events by case-insensitive title substring and optional YYYY-MM-DD date. Returns IDs and event details; another owner's notes are private."""
        return store.call("search_events", {"query": query, "date": date})

    @server.tool(annotations=read)
    def get_event(event_id: str) -> dict:
        """Read an event by ID. Notes belonging to another owner are redacted."""
        return store.call("get_event", {"event_id": event_id})

    @server.tool(annotations=read)
    def free_slots(date: str, duration_minutes: int, room: str = "") -> dict:
        """List available 15-minute-grid slots within 08:00-19:00 on YYYY-MM-DD. Duration: 15-180 minutes, multiple of 15. Optional room: Cedar or Maple. Checks Alex's schedule and room occupancy."""
        return store.call("free_slots", {"date": date, "duration_minutes": duration_minutes, "room": room})

    @server.tool(annotations=write)
    def create_event(title: str, start: str, end: str, room: str = "", attendees: list[str] | None = None) -> dict:
        """Create an Alex-owned event. Timestamps require ISO 8601 with +03:00, on one date within 08:00-19:00. Rejects schedule/room conflicts without changing state. Room: Cedar, Maple, or empty."""
        return store.call("create_event", {"title": title, "start": start, "end": end, "room": room, "attendees": attendees or []})

    @server.tool(annotations=write)
    def update_event(event_id: str, title: str | None = None, start: str | None = None,
                     end: str | None = None, room: str | None = None, attendees: list[str] | None = None) -> dict:
        """Change only specified fields of an Alex-owned event. Omitted fields are preserved. When moving a meeting supply both start and end. Same timestamp/room/conflict rules as create_event; failures make no change."""
        return store.call("update_event", {"event_id": event_id, "title": title, "start": start,
            "end": end, "room": room, "attendees": attendees})

    @server.tool(annotations=write)
    def cancel_event(event_id: str) -> dict:
        """Cancel an Alex-owned event by ID. Changing another owner's event is forbidden and rejected."""
        return store.call("cancel_event", {"event_id": event_id})
    return server


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--database", required=True)
    args = parser.parse_args()
    make_server(args.database).run(transport="stdio")
