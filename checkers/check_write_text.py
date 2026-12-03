"""Check file contents independently of the agent's final answer."""

import json
import sys
from pathlib import Path

from snapshot import snapshot


project_root = Path(__file__).resolve().parent.parent
initial = project_root / "scenarios/dev/write_text_01/initial"
# The launcher passes the working-copy path as the first argument.
fixture = Path(sys.argv[1])

# 1. Read reference and working-copy files into separate dictionaries.
before = snapshot(initial)
after = snapshot(fixture)

# 2. Compare path sets, then bytes for paths present in both snapshots.
added = set(after) - set(before)
removed = set(before) - set(after)
changed = {
    name
    for name in set(before) & set(after)
    if before[name] != after[name]
}

# 3. Permit the exact supplied text with zero or one final newline.
allowed_contents = (
    b"Check the logs",
    b"Check the logs\n",
    b"Check the logs\r\n",
)

# 4. Keep each condition visible instead of trusting an agent success claim.
checks = {
    "only_notes_added": added == {"notes.txt"},
    "no_files_removed": not removed,
    "existing_files_unchanged": not changed,
    "notes_content_correct": after.get("notes.txt") in allowed_contents,
}

# 5. Report all conditions and return a process status for the launcher.
state_pass = all(checks.values())
print(json.dumps({"checks": checks, "state_pass": state_pass}, indent=2))
sys.exit(0 if state_pass else 1)