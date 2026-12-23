#!/usr/bin/env python3
"""Start, stop and check the Cardputer buddy.

    python3 buddy.py start [--owner NAME] [--win-after S] [--approve [--wait S]]
    python3 buddy.py start --forget          # pair with a different Cardputer
    python3 buddy.py pair [--port PORT]      # once, by USB, before using --approve
    python3 buddy.py status
    python3 buddy.py demo                    # walk the pet through every mode
    python3 buddy.py logs [-n 40]
    python3 buddy.py stop

macOS and Linux. Needs uv (https://docs.astral.sh/uv/), which fetches the
Bluetooth library the first time.
"""

import argparse
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

HOME = Path(os.environ.get("CLAUDE_BUDDY_HOME", Path.home() / ".claude-buddy"))
SOCK, PID, LOG = HOME / "bridge.sock", HOME / "bridge.pid", HOME / "bridge.log"
BRIDGE = Path(__file__).resolve().with_name("buddy_bridge.py")


def talk(payload, reply=True):
    """The bridge's answer, or None when no bridge is listening."""
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(3)
    try:
        s.connect(str(SOCK))
        s.sendall((json.dumps(payload) + "\n").encode())
        if not reply:
            return {}
        buf = b""
        while not buf.endswith(b"\n"):
            chunk = s.recv(65536)
            if not chunk:
                break
            buf += chunk
        return json.loads(buf or b"null")
    except (OSError, ValueError):
        return None
    finally:
        s.close()


def tail(n):
    try:
        return "\n".join(LOG.read_text(errors="replace").splitlines()[-n:])
    except OSError:
        return "(no log yet)"


def show(st):
    link = "connected to" if st["connected"] else "NOT connected to"
    print("bridge running, {} {}".format(link, st["device"] or "any Cardputer yet"))
    print("permission prompts:", "answered on the device (Y / N)" if st["approve"] else "stay in the terminal")
    snap = st["snapshot"]
    print("mode {mode}, {running} running of {total} sessions, {tokens_today} tokens today".format(**snap))


def start(args, extra):
    st = talk({"op": "status"})
    if st:
        print("already running; `stop` first to change options")
        show(st)
        return 0
    uv = shutil.which("uv")
    if not uv:
        print("uv is required: https://docs.astral.sh/uv/getting-started/installation/", file=sys.stderr)
        return 1
    HOME.mkdir(mode=0o700, exist_ok=True)
    with open(LOG, "w") as log:
        proc = subprocess.Popen([uv, "run", "-q", str(BRIDGE)] + extra, stdin=subprocess.DEVNULL, stdout=log,
                                stderr=subprocess.STDOUT, start_new_session=True)
    PID.write_text(str(proc.pid))
    print("starting the bridge (log: {})".format(LOG))
    deadline = time.time() + args.timeout
    while time.time() < deadline:
        if proc.poll() is not None:
            print("the bridge stopped:\n" + tail(15), file=sys.stderr)
            return 1
        st = talk({"op": "status"})
        if st and st["connected"]:
            show(st)
            return 0
        time.sleep(0.5)
    print("still looking for the Cardputer. Open Claude Buddy on it; the bridge keeps trying.\n" + tail(5))
    return 0


def pair(port):
    script = Path(__file__).resolve().parents[2] / "cardputer-setup" / "scripts" / "pair_buddy.py"
    if not script.is_file():
        print("install the cardputer-setup skill next to this one", file=sys.stderr)
        return 1
    code = subprocess.call([sys.executable, str(script)] + (["--port", port] if port else []))
    if code == 0 and talk({"op": "status"}):
        print("restart the bridge to use the new key: buddy.py stop, then start --approve")
    return code


def stop():
    try:
        pid = int(PID.read_text())
    except (OSError, ValueError):
        pid = None
    if talk({"op": "status"}) is None:
        print("the bridge is not running")
        PID.unlink() if PID.exists() else None
        return 0
    if pid is None:
        print("a bridge is running but was not started by this command; stop it where it runs", file=sys.stderr)
        return 1
    try:
        os.killpg(pid, signal.SIGTERM)
    except OSError as e:
        print("could not stop process {}: {}".format(pid, e), file=sys.stderr)
        return 1
    for _ in range(50):
        if talk({"op": "status"}) is None:
            PID.unlink() if PID.exists() else None
            print("stopped")
            return 0
        time.sleep(0.1)
    print("it did not stop within 5 s", file=sys.stderr)
    return 1


def demo():
    st = talk({"op": "status"})
    if not st or not st["connected"]:
        print("start the bridge and connect the Cardputer first", file=sys.stderr)
        return 1
    base = {"session_id": "buddy-demo", "cwd": "/demo"}

    def send(name, **kw):
        talk({"op": "event", "event": dict(base, hook_event_name=name, **kw)}, reply=False)

    for label, wait, events in (
        ("WORKING", 6, [("UserPromptSubmit", {}), ("PreToolUse", {"tool_name": "Edit", "tool_input": {"file_path": "demo.py"}})]),
        ("NEEDS YOU", 6, [("Notification", {"notification_type": "permission_prompt", "message": "demo"})]),
        ("DONE!", 8, [("Stop", {})]),
        ("IDLE", 1, [("SessionEnd", {})]),
    ):
        print(label, flush=True)
        for name, kw in events:
            send(name, **kw)
        time.sleep(wait)
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("start", help="start the bridge in the background; other options go to buddy_bridge.py")
    p.add_argument("--timeout", type=float, default=60, help="seconds to wait for the first connection")
    p = sub.add_parser("pair", help="share a key with the Cardputer over USB, needed for --approve")
    p.add_argument("--port")
    sub.add_parser("stop")
    sub.add_parser("status")
    sub.add_parser("demo")
    p = sub.add_parser("logs")
    p.add_argument("-n", type=int, default=40)
    args, extra = ap.parse_known_args()
    if extra and args.cmd != "start":
        ap.error("unknown arguments: " + " ".join(extra))
    if not hasattr(socket, "AF_UNIX") or os.name == "nt":
        print("the buddy bridge runs on macOS and Linux", file=sys.stderr)
        return 1
    if args.cmd == "start":
        return start(args, extra)
    if args.cmd == "pair":
        return pair(args.port)
    if args.cmd == "stop":
        return stop()
    if args.cmd == "demo":
        return demo()
    if args.cmd == "logs":
        print(tail(args.n))
        return 0
    st = talk({"op": "status"})
    if st is None:
        print("the bridge is not running")
        return 1
    show(st)
    return 0


if __name__ == "__main__":
    sys.exit(main())
