#!/usr/bin/env python3
"""Claude Code hook that forwards events to buddy_bridge.py.

It reads the hook's JSON from stdin and passes the few fields the bridge
needs to its Unix socket. Nothing leaves the computer from here, and long
values (file contents, prompts) are dropped or cut first. Only a permission
request passes the tool's input whole, or not at all.

* PermissionRequest: waits for the bridge's answer. The bridge replies at
  once with "no decision" unless it was started with --approve, and then
  Claude Code shows its normal prompt.
* Every other event: fire-and-forget status update.

It never fails a hook: any error ends in exit 0 with no output. Standard
library only and Python 3.8+, so the system python3 can run it.
"""

import json
import os
import socket
import sys
from pathlib import Path

HOME = Path(os.environ.get("CLAUDE_BUDDY_HOME", Path.home() / ".claude-buddy"))
SOCK_PATH = HOME / "bridge.sock"
KEEP = ("hook_event_name", "session_id", "cwd", "transcript_path", "tool_name", "notification_type", "message")
MAX_VALUE = 300
MAX_INPUT = 2000
MAX_WAIT_S = 115  # just under the hook's own 120 s timeout


def _slim(event):
    out = {k: event[k] for k in KEEP if isinstance(event.get(k), str)}
    inp = event.get("tool_input")
    if event.get("hook_event_name") == "PermissionRequest":
        # Approving needs all of it. Too long for the small screen means
        # no tool_input, and then the bridge leaves it to the terminal.
        if isinstance(inp, dict) and len(json.dumps(inp)) <= MAX_INPUT:
            out["tool_input"] = inp
    elif isinstance(inp, dict):
        out["tool_input"] = {k: v[:MAX_VALUE] for k, v in inp.items() if isinstance(v, str)}
    return out


def _talk(payload, timeout, want_reply):
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        s.connect(str(SOCK_PATH))
        s.sendall((json.dumps(payload) + "\n").encode())
        if not want_reply:
            return None
        buf = b""
        while not buf.endswith(b"\n"):
            chunk = s.recv(4096)
            if not chunk:
                break
            buf += chunk
        return json.loads(buf or b"null")
    finally:
        s.close()


def main():
    try:
        event = _slim(json.load(sys.stdin))
        if not SOCK_PATH.exists():
            return 0
        if event.get("hook_event_name") != "PermissionRequest":
            _talk({"op": "event", "event": event}, 2, want_reply=False)
            return 0
        reply = _talk({"op": "permission", "event": event}, MAX_WAIT_S, want_reply=True)
    except (OSError, ValueError, AttributeError):
        return 0

    decision = (reply or {}).get("decision")
    if decision == "once":
        out = {"behavior": "allow"}
    elif decision == "deny":
        out = {"behavior": "deny", "message": "Denied on the Cardputer buddy."}
    else:
        return 0
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PermissionRequest", "decision": out}}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
