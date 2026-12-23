# Modified by Proyecto 26 (2026) from the Apache-2.0 "m5stack" bundle; see NOTICE.
"""Message dispatcher: JSON line in, JSON line out.

The BLE layer hands us raw byte buffers that happen to be lines. This
module parses them, routes to the right handler, and returns bytes
that the BLE layer notifies back. All protocol shapes live here so
the BLE transport stays dumb.

Host → device messages (what we receive):
    {"cmd":"status"}                             - ask us to ack state
    {"cmd":"name", "name":"..."}                 - rename the buddy
    {"cmd":"owner", "owner":"..."}               - set owner string
    {"cmd":"unpair"}                             - wipe pairing + state
    {"cmd":"char_begin"|"file"|"chunk"|...}      - folder push
    heartbeat, no "cmd": {"total":N, "running":N, "waiting":N,
        "msg":"...", "entries":N, "tokens":N, "tokens_today":N,
        "prompt":{"id":"...","tool":"...","hint":"..."}}

Device → host messages (what we emit):
    {"ack":"status","name":..,"sec":true,"bat":{...},"sys":{...},"stats":{...}}
    {"ack":"<other>","ok":true}
    {"cmd":"permission","id":"<prompt id>","decision":"once"|"deny"}
    {"cmd":"hello","name":..,"version":...}

Heartbeat detection: we key on absence of "cmd"/"ack" and presence of
one of the heartbeat-shape fields. That way we don't need the desktop
to tag heartbeats explicitly (it doesn't in the reference). Any other
unknown message is logged and ignored rather than crashing.
"""

import binascii
import hashlib
import json
import time


FIRMWARE_VERSION = "m5buddy-0.1"

# Shared with the computer over USB by `buddy.py pair`. It signs the
# answers to permission prompts, because the BLE link proves nothing.
_KEY_PATH = "/flash/buddy_key"

_HEARTBEAT_FIELDS = ("total", "running", "waiting", "tokens", "tokens_today", "entries")

# Unpair is destructive (wipes name/owner/stats and disconnects). The
# BLE link on UIFlow 2.0 is unauthenticated — see buddy_ble.py — so any
# central in range could otherwise issue this. We hold the request
# pending until the user presses Y on the device, or auto-cancel after
# this many ms.
_UNPAIR_CONFIRM_TIMEOUT_MS = 30_000


def _load_key():
    try:
        with open(_KEY_PATH) as f:
            key = binascii.unhexlify(f.read().strip())
        return key if len(key) == 32 else None
    except (OSError, ValueError):
        return None


def sign(key: bytes, *parts) -> str:
    """HMAC-SHA256 of the parts, as hex. MicroPython has no hmac module."""
    msg = "\n".join(parts).encode("utf-8")
    key = key + bytes(64 - len(key))
    inner = hashlib.sha256(bytes(b ^ 0x36 for b in key) + msg).digest()
    return binascii.hexlify(hashlib.sha256(bytes(b ^ 0x5C for b in key) + inner).digest()).decode()


def _text(v, limit: int) -> str:
    return v[:limit] if isinstance(v, str) else ""


def clean_heartbeat(hb: dict) -> dict:
    """Only the fields the UI draws, with the types it expects. The sender
    is not authenticated, and a wrong type would stop the main loop."""
    out = {}
    for k in ("total", "running", "waiting", "tokens_today"):
        v = hb.get(k)
        out[k] = v if type(v) is int and 0 <= v < 1 << 40 else 0
    for k in ("msg", "project", "mode"):
        out[k] = _text(hb.get(k), 120)
    p = hb.get("prompt")
    if isinstance(p, dict) and _text(p.get("id"), 80):
        out["prompt"] = {
            "id": _text(p.get("id"), 80),
            "tool": _text(p.get("tool"), 40),
            "hint": _text(p.get("hint"), 400),
        }
    return out


class BuddyProtocol:
    """Wire-format bridge between the BLE transport and app state."""

    def __init__(self, state, ui, chars, ble, battery_reader):
        self.state = state
        self.ui = ui
        self.chars = chars
        self.ble = ble
        self._battery = battery_reader
        self._key = _load_key()
        self._boot_ms = time.ticks_ms()
        # Unpair confirmation state. _unpair_pending_ms == 0 means
        # nothing pending; nonzero is the time.ticks_ms() when the
        # request arrived. The run loop polls unpair_pending() at its
        # tick rate, which auto-resolves the timeout.
        self._unpair_pending_ms = 0

    # ----- inbound

    def on_line(self, raw: bytes) -> None:
        try:
            msg = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeError) as e:
            print("buddy_protocol: bad line:", e, raw[:60])
            return
        if not isinstance(msg, dict):
            print("buddy_protocol: non-object msg:", type(msg))
            return

        cmd = msg.get("cmd")
        if cmd == "status":
            self._send(self._build_status_ack())
            return
        if cmd == "name":
            new = _text(msg.get("name"), 32).strip()
            if new:
                self.state.set_name(new)
                self.ui.update_identity(self.state.name, self.state.owner)
            self._send({"ack": "name", "ok": bool(new), "name": self.state.name})
            return
        if cmd == "owner":
            # The desktop sends {"cmd":"owner","name":"Felix"}
            # (REFERENCE.md in claude-desktop-buddy); older builds of
            # this bundle expected an "owner" key, so accept both.
            self.state.set_owner(_text(msg.get("name") or msg.get("owner"), 32).strip())
            self.ui.update_identity(self.state.name, self.state.owner)
            self._send({"ack": "owner", "ok": True, "owner": self.state.owner})
            return
        if cmd == "unpair":
            # Defer the actual wipe until the user confirms on the
            # device. See _UNPAIR_CONFIRM_TIMEOUT_MS for the threat
            # model. Re-arming the timer on duplicate requests is fine
            # — the user just sees the prompt persist.
            self._unpair_pending_ms = time.ticks_ms() or 1  # avoid 0
            self.ui.show_unpair_prompt()
            self._send({
                "ack": "unpair",
                "ok": False,
                "pending": True,
                "err": "awaiting on-device confirmation",
            })
            return
        if cmd in ("char_begin", "file", "chunk", "file_end", "char_end"):
            ack = self.chars.handle(msg)
            if ack:
                self._send(ack)
            return
        if cmd is not None:
            print("buddy_protocol: unknown cmd:", cmd)
            return

        # No "cmd" field → treat as heartbeat if it looks like one.
        if any(k in msg for k in _HEARTBEAT_FIELDS) or "prompt" in msg:
            self.ui.update_heartbeat(clean_heartbeat(msg))
            return

        # The desktop sends periodic {"time": <epoch>} ticks so the device
        # can correlate wall-clock time with its own uptime. We don't
        # render time anywhere yet, but we recognize the shape so it
        # doesn't spam the "unclassified msg" log. Don't route this to
        # _on_heartbeat — that would set self._last to a payload with no
        # queue/token fields and blank out the cached UI state.
        if "time" in msg and len(msg) == 1:
            return

        # The desktop also streams raw chat events — {"evt":..,"role":..,
        # "content":..} — forwarded from the active Claude session. These
        # are interesting raw material for a future "show the latest
        # assistant line on the buddy screen" feature, but we don't have
        # UI for them yet. Recognize and drop so the log stays quiet.
        if "evt" in msg and "role" in msg:
            return

        print("buddy_protocol: unclassified msg, keys:", list(msg.keys()))

    # ----- outbound

    def send_hello(self) -> None:
        """Called once on BLE encryption-established to announce ourselves.

        The desktop identifies us by the pairing address, but this
        gives it our friendly name + firmware version up front so the
        UI can render before the first status round-trip.
        """
        ok = self._send({
            "cmd": "hello",
            "name": self.state.name,
            "owner": self.state.owner,
            "version": FIRMWARE_VERSION,
        })
        print("buddy_protocol: send_hello ok=", ok)

    def _send(self, obj: dict) -> bool:
        line = json.dumps(obj, separators=(",", ":")).encode("utf-8")
        return self.ble.send_line(line)

    def send_permission(self, decision: str) -> bool:
        """Answer the prompt ON SCREEN with 'once' or 'deny'.

        Not the latest one received: that may not be drawn yet, and Y has
        to mean "yes to what I just read". Returns False if there is
        nothing to answer, so callers can say so.
        """
        prompt = self.ui.shown_prompt()
        if prompt is None:
            return False
        if decision == "once" and not self.ui.can_approve():
            self.ui.flash_toast("Read it first, or use the terminal")
            return True
        msg = {"cmd": "permission", "id": prompt["id"], "decision": decision}
        if self._key:
            # Signing the text too proves which text was on this screen.
            msg["mac"] = sign(self._key, prompt["id"], decision, prompt["tool"], prompt["hint"])
        self._send(msg)
        self.state.record_decision(decision)
        self.ui.prompt_answered()
        self.ui.flash_decision(decision)
        return True

    def unpair_pending(self) -> bool:
        """True iff a host-issued unpair is awaiting on-device Y/N.

        Auto-resolves the timeout: if more than
        _UNPAIR_CONFIRM_TIMEOUT_MS has elapsed since the request
        arrived, we clear the pending state and (best-effort) emit a
        timeout ack so the host UI doesn't spin forever. Safe to call
        at the run-loop tick rate; idempotent until the next unpair
        request arrives.
        """
        if not self._unpair_pending_ms:
            return False
        elapsed = time.ticks_diff(time.ticks_ms(), self._unpair_pending_ms)
        if elapsed > _UNPAIR_CONFIRM_TIMEOUT_MS:
            self._unpair_pending_ms = 0
            self.ui.clear_unpair_prompt()
            # Best-effort ack; if the host is already gone the send
            # just no-ops. Timeout is a normal outcome, not an error.
            self._send({
                "ack": "unpair",
                "ok": False,
                "timed_out": True,
                "err": "no on-device confirmation",
            })
            return False
        return True

    def confirm_unpair(self) -> None:
        """User pressed Y at the device — actually wipe state."""
        if not self.unpair_pending() or not self.ui.can_confirm_unpair():
            return
        self._unpair_pending_ms = 0
        # Ack first while the link is still up; the desktop closes on
        # this ack, so we send before tearing down. 200ms flush window
        # mirrors the original (pre-confirmation) flow.
        self._send({"ack": "unpair", "ok": True, "confirmed": True})
        time.sleep_ms(200)
        self.state.reset_all()
        self.ble.disconnect()
        self.ble.forget_bonds()
        self.ui.clear_unpair_prompt()
        self.ui.update_identity(self.state.name, self.state.owner)

    def cancel_unpair(self) -> None:
        """User pressed N at the device — clear pending, notify host."""
        if not self.unpair_pending():
            return
        self._unpair_pending_ms = 0
        self.ui.clear_unpair_prompt()
        self._send({"ack": "unpair", "ok": False, "cancelled": True})

    def _build_status_ack(self) -> dict:
        import gc

        uptime_s = time.ticks_diff(time.ticks_ms(), self._boot_ms) // 1000
        bat = self._battery()
        data = {
            "name": self.state.name,
            "owner": self.state.owner,
            # sec reflects whether the underlying link is encrypted+paired.
            # True on builds with pairing API; False on stock UIFlow 2.0.
            "sec": bool(getattr(self.ble, "encrypted", False)),
            "bat": bat,
            "sys": {
                "up": uptime_s,
                "heap": gc.mem_free(),
            },
            "stats": self.state.stats(),
            "version": FIRMWARE_VERSION,
        }
        # REFERENCE.md: the host reads these fields from "data".
        return {"ack": "status", "ok": True, "data": data}
