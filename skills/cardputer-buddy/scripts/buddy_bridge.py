# /// script
# requires-python = ">=3.10,<3.15"
# dependencies = ["bleak>=1.0"]
# ///
"""Claude Code <-> Cardputer Buddy bridge.

Bluetooth host for the Claude Buddy app on the Cardputer. It speaks the
Nordic UART JSON protocol that Claude Desktop's Hardware Buddy uses
(references/protocol.md), but its input is Claude Code: `buddy_hook.py`,
registered as a hook, sends every hook event over a private Unix socket.
The bridge turns those events into heartbeats for the device and, only
with --approve, forwards permission prompts to be answered with Y / N on
the Cardputer.

Usually started through `buddy.py start`. Directly:

    uv run buddy_bridge.py            # scan, pin, connect
    uv run buddy_bridge.py --forget   # pick a new device

The Bluetooth link is not encrypted (UIFlow has no pairing), so by
default the device is only told what kind of thing is happening: tool
names, short file paths and command descriptions, never prompts, command
lines or file contents. --approve has to send the full command, and only
accepts answers signed with the key that `buddy.py pair` stores on both
sides over USB. What cannot be shown in full is left to the terminal.

Only this user can reach the socket (~/.claude-buddy, mode 0700), and
the bridge only connects to the device it pinned the first time.
"""

import argparse
import asyncio
import datetime as dt
import hashlib
import hmac
import json
import os
import re
import secrets
import shlex
import signal
import socket
import sys
import time
from collections import deque
from pathlib import Path
from urllib.parse import urlsplit

NUS_SERVICE = "6e400001-b5a3-f393-e0a9-e50e24dcca9e"
NUS_RX = "6e400002-b5a3-f393-e0a9-e50e24dcca9e"  # we write here
NUS_TX = "6e400003-b5a3-f393-e0a9-e50e24dcca9e"  # device notifies here

HOME = Path(os.environ.get("CLAUDE_BUDDY_HOME", Path.home() / ".claude-buddy"))
SOCK_PATH = HOME / "bridge.sock"
STATE_PATH = HOME / "bridge.json"
KEY_PATH = HOME / "device_key"  # written by pair_buddy.py, also on the device

KEEPALIVE_S = 10          # REFERENCE.md: keepalive every 10 s
STATUS_POLL_S = 30        # device stats, for the log only
SESSION_STALE_S = 30 * 60  # forget sessions silent for this long
MAX_ENTRIES = 5
CELEBRATE_S = 8           # how long the pet celebrates a finished turn
ATTN_TYPES = ("permission_prompt", "elicitation_dialog")
MAX_HINT = 90
MAX_PROMPT = 170          # about what fits on the screen; the device checks again
MAX_LINE = 8192
WRITE_CHUNK = 180         # stay under the usual negotiated MTU


def log(*a):
    ts = time.strftime("%H:%M:%S")
    print(ts, *a, flush=True)


# --------------------------------------------------------------- state


def _load_state() -> dict:
    try:
        return json.loads(STATE_PATH.read_text())
    except (OSError, ValueError):
        return {}


def _save_state(d: dict) -> None:
    tmp = STATE_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, indent=2))
    os.chmod(tmp, 0o600)
    tmp.replace(STATE_PATH)


def _clip(s: str, n: int) -> str:
    s = " ".join(str(s).split())
    return s if len(s) <= n else s[: n - 1] + "…"


def tool_hint(inp: dict) -> str:
    """One short line about a tool call for the status screen, leaving out
    anything that could hold a secret: a Bash call shows its description or
    program name, a URL only its host."""
    if not isinstance(inp, dict):
        return ""

    def text(key):
        v = inp.get(key)
        return v.strip() if isinstance(v, str) else ""

    for key in ("file_path", "notebook_path", "path"):
        if text(key):
            return _clip(_short_path(text(key)), MAX_HINT)
    if text("description"):
        return _clip(text("description"), MAX_HINT)
    if text("command"):
        return _program(text("command"))
    if text("url"):
        try:
            return _clip(urlsplit(text("url")).hostname or "", MAX_HINT)
        except ValueError:
            return ""
    return ""


def _program(command: str) -> str:
    """The program a shell command starts with, or "" when unsure."""
    try:
        words = shlex.split(command)
    except ValueError:  # cut in the middle of a quote
        return ""
    while words and re.match(r"[A-Za-z_][A-Za-z0-9_]*=", words[0]):
        words.pop(0)
    name = words[0].rsplit("/", 1)[-1] if words else ""
    return name if re.fullmatch(r"[A-Za-z0-9._+-]{1,24}", name) else ""


def prompt_text(tool: str, inp) -> "str | None":
    """Everything a tool call would do, for approving it on the device, or
    None when that cannot be shown there: then the terminal asks.

    Only plain ASCII passes: line breaks, invisible or look-alike characters
    could make the small screen show something other than what runs.
    """
    if not isinstance(inp, dict):
        return None
    # Only Bash is known to mean nothing else by these three. Any other tool
    # (an MCP server's, say) shows every argument.
    if tool == "Bash" and set(inp) <= {"command", "description", "timeout"} and isinstance(inp.get("command"), str):
        text = inp["command"]
    elif inp:
        text = json.dumps(inp)  # also escapes anything unusual, so it shows
    else:
        text = "(no arguments)"
    return text if len(text) <= MAX_PROMPT and re.fullmatch(r"[ -~]+", text) else None


def load_key() -> "bytes | None":
    try:
        key = bytes.fromhex(KEY_PATH.read_text().strip())
    except (OSError, ValueError):
        return None
    return key if len(key) == 32 else None


def sign(key: bytes, *parts: str) -> str:
    return hmac.new(key, "\n".join(parts).encode(), hashlib.sha256).hexdigest()


def _short_path(p: str) -> str:
    home = str(Path.home())
    if p.startswith(home):
        p = "~" + p[len(home):]
    parts = p.split("/")
    return "/".join(parts[-3:]) if len(parts) > 3 else p


def _dur(s: float) -> str:
    s = int(s)
    return "{}m{:02d}s".format(s // 60, s % 60) if s >= 60 else "{}s".format(s)


def _call_key(ev: dict) -> str:
    # Cut like buddy_hook.py does, so a request and its later result match.
    inp = {k: v[:300] for k, v in (ev.get("tool_input") or {}).items() if isinstance(v, str)}
    return (ev.get("tool_name") or "") + json.dumps(inp, sort_keys=True)


class Tokens:
    """Output tokens read from Claude Code transcripts, per session.

    Claude Code writes one JSONL line per assistant content block, and
    each line repeats the message's usage, so tokens are counted once
    per message id. Files are read incrementally from a saved offset.
    """

    def __init__(self, persisted: dict):
        self.total = 0
        today = dt.date.today().isoformat()
        self.day = persisted.get("day", today)
        self.today = persisted.get("tokens_today", 0) if self.day == today else 0
        self.day = today
        self._offsets = {}
        self._seen = {}

    def _roll_day(self):
        today = dt.date.today().isoformat()
        if today != self.day:
            self.day, self.today = today, 0

    def scan(self, transcript: str) -> None:
        if not transcript:
            return
        try:
            size = os.path.getsize(transcript)
        except OSError:
            return
        start = self._offsets.get(transcript)
        if start is None:
            # First sight of this session: only count what comes next.
            self._offsets[transcript] = size
            self._seen[transcript] = set()
            return
        if size <= start:
            return
        seen = self._seen.setdefault(transcript, set())
        added = 0
        try:
            with open(transcript, "rb") as f:
                f.seek(start)
                data = f.read(size - start)
        except OSError:
            return
        # Keep a partial trailing line for next time.
        cut = data.rfind(b"\n")
        if cut < 0:
            return
        self._offsets[transcript] = start + cut + 1
        for raw in data[: cut + 1].splitlines():
            try:
                rec = json.loads(raw)
            except ValueError:
                continue
            if rec.get("type") != "assistant":
                continue
            msg = rec.get("message") or {}
            mid = msg.get("id")
            out = (msg.get("usage") or {}).get("output_tokens")
            if not mid or not isinstance(out, int) or mid in seen:
                continue
            seen.add(mid)
            added += out
        if added:
            self._roll_day()
            self.total += added
            self.today += added


class Bridge:
    def __init__(self, args):
        self.args = args
        self.key = load_key()
        self.persist = _load_state()
        self.tokens = Tokens(self.persist)
        self.sessions = {}            # session_id -> dict(state, last, cwd)
        self.entries = deque(maxlen=MAX_ENTRIES)
        self.msg = "Claude Code idle"
        self.prompts = {}             # id -> dict(tool, hint, future, session)
        self.order = deque()          # prompt ids, oldest first
        self.client = None
        self.connected = asyncio.Event()
        self.changed = asyncio.Event()
        self._rx_buf = b""
        self._write_lock = asyncio.Lock()
        self.device_status = {}
        self.finished = None          # (monotonic time, "done"|"win")
        self.project = ""

    # ---------------------------------------------------- snapshot

    def _live_sessions(self):
        now = time.time()
        for sid in [s for s, v in self.sessions.items() if now - v["last"] > SESSION_STALE_S]:
            del self.sessions[sid]
        return self.sessions.values()

    def snapshot(self) -> dict:
        live = list(self._live_sessions())
        snap = {
            "total": len(live),
            "running": sum(1 for s in live if s["state"] == "running"),
            "waiting": len(self.prompts) or sum(1 for s in live if s["state"] == "waiting"),
            "msg": self.msg,
            "entries": list(self.entries),
            "tokens": self.tokens.total,
            "tokens_today": self.tokens.today,
        }
        snap["project"] = self.project
        snap["mode"] = self._mode(live)
        if self.order:
            pid = self.order[0]
            p = self.prompts[pid]
            snap["prompt"] = {"id": pid, "tool": p["tool"], "hint": p["hint"]}
            snap["msg"] = "approve: " + p["tool"]
        return snap

    def _mode(self, live) -> str:
        if self.order or any(s.get("attn") for s in live):
            return "attn"
        if self.finished and time.monotonic() - self.finished[0] < CELEBRATE_S:
            return self.finished[1]
        if any(s["state"] == "running" for s in live):
            return "work"
        return "idle"

    def _entry(self, text: str):
        self.entries.appendleft(time.strftime("%H:%M ") + _clip(text, 60))

    def _touch(self, sid: str, state: str, cwd: str = ""):
        s = self.sessions.setdefault(sid or "?", {"state": "idle", "last": 0, "cwd": cwd})
        s["state"], s["last"] = state, time.time()
        s["attn"] = False
        if cwd:
            s["cwd"] = cwd

    # ---------------------------------------------------- hook events

    async def on_hook(self, ev: dict):
        name = ev.get("hook_event_name", "")
        sid = ev.get("session_id", "")
        cwd = ev.get("cwd", "")
        project = Path(cwd).name if cwd else ""
        if project:
            self.project = project
        self.tokens.scan(ev.get("transcript_path", ""))

        if name == "SessionStart":
            self._touch(sid, "idle", cwd)
            self.msg = "session started " + project
        elif name == "SessionEnd":
            self.sessions.pop(sid, None)
            self._drop_session_prompts(sid)
            self.msg = "session ended " + project
        elif name == "UserPromptSubmit":
            self._touch(sid, "running", cwd)
            self.sessions[sid or "?"]["turn_start"] = time.monotonic()
            self.finished = None  # a new turn ends any celebration
            self.msg = "working in " + project if project else "working"
            self._entry("new turn")
        elif name == "PreToolUse":
            self._touch(sid, "running", cwd)
            tool = ev.get("tool_name", "?")
            hint = tool_hint(ev.get("tool_input") or {})
            self.msg = tool + (": " + hint if hint else "")
        elif name == "PostToolUse":
            self._touch(sid, "running", cwd)
            tool = ev.get("tool_name", "?")
            self._entry(tool + " " + tool_hint(ev.get("tool_input") or {}))
            # The same call ran, so it was answered somewhere else.
            self._drop_session_prompts(sid, _call_key(ev))
        elif name in ("Stop", "SubagentStop"):
            if name == "Stop":
                start = self.sessions.get(sid or "?", {}).get("turn_start")
                self._touch(sid, "idle", cwd)
                self._drop_session_prompts(sid)
                took = time.monotonic() - start if start else 0
                kind = "win" if took >= self.args.win_after else "done"
                self.finished = (time.monotonic(), kind)
                asyncio.get_running_loop().call_later(CELEBRATE_S + 0.2, self.changed.set)
                self.msg = "done in {} ({})".format(project or "?", _dur(took)) if took else "done"
                self._entry(self.msg)
        elif name == "Notification":
            self._touch(sid, self.sessions.get(sid, {}).get("state", "idle"), cwd)
            if ev.get("notification_type") in ATTN_TYPES:
                self.sessions[sid or "?"]["attn"] = True
            self.msg = _clip(ev.get("message", ""), 60)
        self.changed.set()

    def _drop_session_prompts(self, sid: str, key=None):
        """The session moved on without the device answering (e.g. the
        user answered in the terminal): retract its prompts, or only
        the one for this exact tool call when key is given."""
        for pid in [p for p, v in self.prompts.items() if v["session"] == sid and (key is None or v["key"] == key)]:
            self._finish(pid, None)

    def _finish(self, pid: str, decision):
        p = self.prompts.pop(pid, None)
        if p is None:
            return
        try:
            self.order.remove(pid)
        except ValueError:
            pass
        if not p["future"].done():
            p["future"].set_result(decision)
        self.changed.set()

    async def ask(self, ev: dict, timeout: float):
        """Show a permission prompt on the device; return 'once', 'deny' or None."""
        if not self.args.approve or not self.key or not self.connected.is_set():
            return None
        text = prompt_text(ev.get("tool_name", ""), ev.get("tool_input"))
        if text is None or not re.fullmatch(r"[ -~]{1,24}", ev.get("tool_name", "")):
            log("prompt for", repr(ev.get("tool_name")), "cannot be shown in full; left to the terminal")
            return None
        sid = ev.get("session_id", "")
        tool = ev["tool_name"]
        pid = "req_" + secrets.token_hex(8)
        fut = asyncio.get_running_loop().create_future()
        self.prompts[pid] = {
            "tool": tool,
            "hint": text,
            "future": fut,
            "session": sid,
            "key": _call_key(ev),
        }
        self.order.append(pid)
        self._touch(sid, "waiting", ev.get("cwd", ""))
        self.changed.set()
        log("prompt", pid, tool)
        try:
            return await asyncio.wait_for(asyncio.shield(fut), timeout)
        except asyncio.TimeoutError:
            log("prompt", pid, "timed out, falling back to the terminal")
            return None
        finally:
            self._finish(pid, None)
            if sid in self.sessions and self.sessions[sid]["state"] == "waiting":
                self._touch(sid, "running")

    # ---------------------------------------------------- unix socket

    async def serve_hooks(self):
        if SOCK_PATH.exists():
            SOCK_PATH.unlink()
        server = await asyncio.start_unix_server(self._on_hook_conn, path=str(SOCK_PATH), limit=1 << 20)
        os.chmod(SOCK_PATH, 0o600)
        log("listening for Claude Code hooks on", SOCK_PATH)
        async with server:
            await server.serve_forever()

    async def _on_hook_conn(self, reader, writer):
        try:
            line = await asyncio.wait_for(reader.readline(), 5)
            req = json.loads(line or b"{}")
            ev = req.get("event") or {}
            if req.get("op") == "permission":
                decision = await self.ask(ev, self.args.wait)
                writer.write((json.dumps({"decision": decision}) + "\n").encode())
                await writer.drain()
            elif req.get("op") == "status":
                writer.write((json.dumps({
                    "connected": self.connected.is_set(),
                    "device": self.persist.get("device_name"),
                    "approve": self.args.approve,
                    "snapshot": self.snapshot(),
                    "device_status": self.device_status,
                }) + "\n").encode())
                await writer.drain()
            else:
                await self.on_hook(ev)
        except (ValueError, asyncio.TimeoutError, ConnectionError) as e:
            log("hook connection error:", repr(e))
        finally:
            writer.close()

    # ---------------------------------------------------- BLE

    async def send(self, obj: dict) -> bool:
        c = self.client
        if c is None or not c.is_connected:
            return False
        data = (json.dumps(obj, separators=(",", ":"), ensure_ascii=False) + "\n").encode()
        async with self._write_lock:
            try:
                for i in range(0, len(data), WRITE_CHUNK):
                    await c.write_gatt_char(NUS_RX, data[i : i + WRITE_CHUNK], response=False)
                    await asyncio.sleep(0.01)
                return True
            except Exception as e:  # bleak raises backend-specific types
                log("write failed:", repr(e))
                return False

    def _on_notify(self, _char, data: bytearray):
        self._rx_buf += bytes(data)
        while b"\n" in self._rx_buf:
            line, self._rx_buf = self._rx_buf.split(b"\n", 1)
            if line.strip():
                self._on_device_line(line)
        if len(self._rx_buf) > MAX_LINE:
            self._rx_buf = b""

    def _on_device_line(self, line: bytes):
        try:
            msg = json.loads(line)
        except ValueError:
            msg = None
        if not isinstance(msg, dict):
            log("device sent something else:", line[:80])
            return
        if msg.get("cmd") == "permission":
            pid, decision = msg.get("id"), msg.get("decision")
            p = self.prompts.get(pid) if isinstance(pid, str) else None
            if p is None or decision not in ("once", "deny"):
                log("ignored an answer to an unknown prompt")
            elif not hmac.compare_digest(sign(self.key, pid, decision, p["tool"], p["hint"]).encode(),
                                         str(msg.get("mac")).encode()):
                # Not our Cardputer, another key, or it showed other text.
                log("IGNORED an answer with a wrong signature for", pid, "(run buddy.py pair again?)")
            else:
                log("device answered", pid, decision)
                self._finish(pid, decision)
        elif msg.get("cmd") == "hello":
            log("device hello:", repr(msg.get("name")), repr(msg.get("version")))
        elif msg.get("ack") == "status":
            self.device_status = msg.get("data") or msg
        elif msg.get("ack"):
            log("ack", repr(msg.get("ack")), "ok" if msg.get("ok") else msg)

    async def _find_device(self):
        from bleak import BleakScanner

        pinned = self.persist.get("device_address")
        if pinned and not self.args.forget:
            dev = await BleakScanner.find_device_by_address(pinned, timeout=10)
            if dev:
                return dev
            log("pinned device", self.persist.get("device_name"), "not in range yet")
            return None

        log("scanning for a device named Claude_* ...")
        found = await BleakScanner.discover(timeout=8, return_adv=True)
        cands = []
        for addr, (d, adv) in found.items():
            name = adv.local_name or d.name or ""
            if name.startswith("Claude") and (not self.args.name or name == self.args.name):
                cands.append((adv.rssi, d, name))
        if not cands:
            log("no Claude_* device found; open Claude Buddy on the Cardputer")
            return None
        cands.sort(key=lambda t: t[0], reverse=True)
        if len(cands) > 1 and not self.args.name:
            log("several devices found, pass --name to choose:", ", ".join(c[2] for c in cands))
            return None
        _, dev, name = cands[0]
        self.persist.update(device_address=dev.address, device_name=name)
        _save_state(self.persist)
        self.args.forget = False
        log("pinned", name, dev.address)
        return dev

    async def ble_loop(self):
        from bleak import BleakClient

        backoff = 2
        while True:
            dev = await self._find_device()
            if dev is None:
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 30)
                continue
            disconnected = asyncio.Event()
            loop = asyncio.get_running_loop()
            try:
                async with BleakClient(
                    dev, disconnected_callback=lambda _c: loop.call_soon_threadsafe(disconnected.set)
                ) as client:
                    self.client = client
                    self._rx_buf = b""
                    await client.start_notify(NUS_TX, self._on_notify)
                    self.connected.set()
                    backoff = 2
                    log("connected to", self.persist.get("device_name"))
                    off = dt.datetime.now().astimezone().utcoffset()
                    await self.send({"time": [int(time.time()), int(off.total_seconds()) if off else 0]})
                    if self.args.owner:
                        await self.send({"cmd": "owner", "name": self.args.owner})
                    await self.send({"cmd": "status"})
                    self.changed.set()
                    await disconnected.wait()
            except Exception as e:
                log("BLE error:", repr(e))
            finally:
                self.client = None
                self.connected.clear()
                for pid in list(self.prompts):
                    self._finish(pid, None)
            log("disconnected; retrying")
            await asyncio.sleep(backoff)

    async def heartbeat_loop(self):
        last_sent = None
        last_t = 0.0
        last_status = 0.0
        while True:
            try:
                await asyncio.wait_for(self.changed.wait(), KEEPALIVE_S)
            except asyncio.TimeoutError:
                pass
            self.changed.clear()
            await asyncio.sleep(0.05)  # coalesce bursts of hook events
            if not self.connected.is_set():
                continue
            snap = self.snapshot()
            now = time.monotonic()
            if snap != last_sent or now - last_t >= KEEPALIVE_S:
                if await self.send(snap):
                    last_sent, last_t = snap, now
            if now - last_status >= STATUS_POLL_S:
                last_status = now
                await self.send({"cmd": "status"})
            self.persist["day"] = self.tokens.day
            self.persist["tokens_today"] = self.tokens.today

    async def run(self):
        tasks = [self.serve_hooks(), self.heartbeat_loop()]
        if not self.args.no_ble:
            tasks.append(self.ble_loop())
        await asyncio.gather(*tasks)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--forget", action="store_true", help="forget the pinned device and scan again")
    ap.add_argument("--name", help="only pin a device with this exact name, e.g. Claude_A1B2C3")
    ap.add_argument("--owner", help="name shown as the owner on the device")
    ap.add_argument("--win-after", type=float, default=180,
                    help="turns at least this many seconds long end with the winner clips")
    ap.add_argument("--approve", action="store_true",
                    help="also answer permission prompts with Y / N on the device")
    ap.add_argument("--wait", type=float, default=30,
                    help="with --approve: seconds to wait for Y / N before asking in the terminal")
    ap.add_argument("--no-ble", action="store_true", help="socket only, for testing")
    args = ap.parse_args()
    # The hook gives up after 120 s, so never wait longer than that.
    args.wait = max(1.0, min(args.wait, 110.0))

    HOME.mkdir(mode=0o700, exist_ok=True)
    os.chmod(HOME, 0o700)
    # Two bridges would steal each other's socket and Bluetooth link.
    probe = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        probe.connect(str(SOCK_PATH))
        sys.exit("a bridge is already running (buddy.py stop)")
    except OSError:
        pass
    finally:
        probe.close()

    bridge = Bridge(args)
    if args.approve and not bridge.key:
        sys.exit("--approve needs a shared key: connect the Cardputer by USB and run  buddy.py pair")
    loop = asyncio.new_event_loop()

    def _stop(*_):
        _save_state(bridge.persist)
        for t in asyncio.all_tasks(loop):
            t.cancel()

    for s in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(s, _stop)
    try:
        loop.run_until_complete(bridge.run())
    except asyncio.CancelledError:
        pass
    finally:
        _save_state(bridge.persist)
        try:
            SOCK_PATH.unlink()
        except OSError:
            pass
        log("bridge stopped")


if __name__ == "__main__":
    sys.exit(main())
