# Modified by Proyecto 26 (2026) from the Apache-2.0 "m5stack" bundle; see NOTICE.
"""Render the buddy's state to the 240x135 Cardputer-Adv LCD.

### Rendering API choice

We use **`M5.Lcd.drawString(text, x, y)`** and **`M5.Lcd.textWidth(text)`**
everywhere instead of `setCursor()+print()` + char-count estimates.
Two reasons:

1. **Cursor origin on this build is baseline, not top-left.**
   `setCursor(x, y)` sets (x, baseline_y). DejaVu9 has ~8 px of ascender
   above the baseline, so text we thought was landing at y=118 was
   actually rendering around y=110..120 — half above the hint strip's
   DARK background. `drawString` uses the driver's text datum, which
   defaults to TL_DATUM (top-left), so (x, y) is the top-left corner
   of the glyph cell. That matches how the rest of the layout math
   thinks about rectangles.

2. **Proportional font widths are not `_CHAR_W * len(text)`.**
   Measured on hardware with DejaVu9 at size 1:

        "Y once"            = 38 px  (not 6*6=36)
        "Q = back to menu"  = 103 px
        "100%"              = 31 px  (not 4*6=24 — this is why the
                                      '%' was wrapping to a second
                                      line when we did x = 240-6-24)
        "Claude Buddy"      = 79 px
        "Settings > Buddy"  = 101 px

   So we call `_LCD.textWidth(...)` for every centering or right-
   alignment calculation. It's a cheap call (pure lookup over the
   font's advance table) and eliminates the off-by-a-few-pixels
   rendering glitches that show up when a layout guesses wrong.

### Font selection

`M5.Lcd.FONTS.DejaVu9` — the smallest DejaVu variant (10 px tall).
The default font is ~16 px and too bulky; DejaVu12 fits body text
but pushes the 3-column hint strip to within 7 px of the right edge
and fits the idle help awkwardly. DejaVu9 gives us ~17 px of strip
right margin and enough vertical room that we can bump the passkey
to size 4 for cross-room readability.

### State-specific layouts

  Idle (advertising / disconnected) — DejaVu9, all size 1:
    y=0..20    header "Claude Buddy" + status badge
    y=28       "Waiting to pair..."
    y=48       "Open Claude, go to"
    y=66       "Settings > Buddy"
    y=84       "and pick this one"
    y=112..134 hint strip "Q = Exit" (centered)

  Connected with heartbeat:
    y=0..20    header
    y=26       identity band (name + owner)
    y=42       queue line  ("Q: Nrun Nwait Ntot")
    y=58       tokens line ("Today: N,NNN tok")
    y=74       status msg (if hb["msg"] is set)
    y=21..110  permission prompt, instead of all of the above
    y=112..134 hint strip (Y once / N deny / Q exit columns)

  Passkey overlay (during BLE pairing, layered over main):
    y=28       "Pairing passkey:"
    y=44..84   6-digit code at setTextSize(4)
    y=96       "type it into Claude"
"""

import time

import M5

try:
    import pet
except Exception as e:  # module missing: keep the text-only layout
    print("buddy_ui_cp: no pet:", e)
    pet = None

# Anthropic palette, inlined — byte-for-byte matches ui_theme.py.
ORANGE = 0xCC785C
CREAM = 0xF0EEE6
DARK = 0x1F1F1F
BLACK = 0x000000
WHITE = 0xFFFFFF
GRAY_DIM = 0x333333
GRAY_MID = 0x777777
GREEN = 0x00FF00
CYAN = 0x00FFFF
YELLOW = 0xFFFF00
RED = 0xFF0000

_LCD = M5.Lcd

_W = 240
_H = 135

# Pet sprite box (left) and text column (right) in the main panel.
_BOX = (2, 23, 118, 87)
_COL = 124
_COL_W = _W - _COL - 4

# mode -> (clips, animated, label, colour). Each time a mode starts it
# plays the next clip of its list; WORKING also rotates every
# _ROTATE_MS. "mode" comes from the Claude Code bridge; Claude Desktop
# doesn't send it, so it is derived from running/waiting when absent.
_MODES = {
    "work": (("type", "work"), True, "WORKING", ORANGE),
    "done": (("dance", "done"), True, "DONE!", GREEN),
    "win": (("race", "win"), True, "WINNER!", YELLOW),
    "attn": (("wave",), True, "NEEDS YOU", RED),
    "idle": (("dance",), False, "IDLE", GRAY_MID),
}
_ROTATE_MS = 40_000

_READ_MS = 700        # a prompt must be on screen this long before Y works
_PROMPT_ROWS = 5


def _right(y: int, pad: int, text: str) -> int:
    """Cursor X so `text` ends `pad` px from the right edge."""
    return _W - pad - _LCD.textWidth(text)


def _center(text: str) -> int:
    """Cursor X to horizontally center `text` in the viewport."""
    return (_W - _LCD.textWidth(text)) // 2


class BuddyUI:
    """240x135 view. Mirrors the Basic's BuddyUI API so the protocol
    and app layers don't care which display is underneath."""

    def __init__(self):
        self._last = {}
        self._passkey = None
        # Unpair confirmation overlay: True while the host has asked
        # us to unpair and we're waiting for an on-device Y/N press.
        # See the threat model in buddy_ble.py — the BLE link is
        # unauthenticated, so destructive commands need an in-person
        # confirmation that an in-range BLE attacker can't fake.
        self._unpair_prompt = False
        self._unpair_since = None  # when the overlay was drawn
        self._connection_state = "advertising"
        self._prompt = None
        self._new_prompt = None
        self._answered = None      # id of the prompt that got its answer
        self._prompt_fits = False
        self._prompt_since = 0
        self._identity_name = "Buddy"
        self._identity_owner = ""
        self._mode = "idle"
        self._dirty = False
        self._sound = None
        self._blink = 0
        self._player = pet.Player(*_BOX) if pet else None
        self._turn = {}        # mode -> how many times it started
        self._shown_mode = None
        self._clip_since = 0
        _LCD.fillScreen(BLACK)
        # setFont is sticky across setTextSize calls, so we pick
        # DejaVu9 once at init. Wrapped in try/except so a future
        # UIFlow build that drops the font still loads us (falls back
        # to the default at an uglier size).
        try:
            _LCD.setFont(_LCD.FONTS.DejaVu9)
        except Exception as e:
            print("buddy_ui_cp: setFont fallback:", e)
        # No setRotation — Cardputer-Adv boots in landscape already.
        self._redraw_chrome()

    # ---- public setters (shape matches Basic's BuddyUI)

    def set_connection(self, state: str):
        if state == self._connection_state:
            return
        self._connection_state = state
        self._draw_header()
        if state in ("advertising", "disconnected"):
            self._prompt = self._new_prompt = None
            self._last = {}
        self._draw_main()
        self.restore_button_hints()

    def show_passkey(self, pk: int):
        self._passkey = pk
        self._draw_passkey_overlay()
        self.restore_button_hints()

    def clear_passkey(self):
        if self._passkey is None:
            return
        self._passkey = None
        self._draw_main()

    def show_unpair_prompt(self):
        """Show the destructive-action confirmation overlay.

        Repaints the main panel and the hint strip so the only useful
        keys are Y (confirm) and N (cancel) — Q stays an exit even
        here, mirroring the passkey overlay's escape hatch.
        """
        # Called from the BLE callback: tick() draws it.
        self._unpair_prompt = True
        self._unpair_since = None
        self._dirty = True

    def can_confirm_unpair(self) -> bool:
        """Same rule as can_approve(): on screen, and for a moment."""
        return (self._unpair_since is not None
                and time.ticks_diff(time.ticks_ms(), self._unpair_since) > _READ_MS)

    def clear_unpair_prompt(self):
        if not self._unpair_prompt:
            return
        self._unpair_prompt = False
        self._draw_main()
        self.restore_button_hints()

    def update_heartbeat(self, hb: dict):
        # Runs in BLE-callback context: only record state here and let
        # tick() (main loop) draw, so LCD writes never interleave.
        self._last = hb
        mode = hb.get("mode")
        if mode not in _MODES:
            mode = "attn" if hb.get("waiting") else ("work" if hb.get("running") else "idle")
        if mode != self._mode and mode in ("done", "win", "attn"):
            self._sound = mode
        self._mode = mode
        self._new_prompt = hb.get("prompt")
        self._dirty = True

    def tick(self):
        """Main-loop work: apply heartbeats, step the pet, play sounds."""
        if self._dirty:
            self._dirty = False
            new = self._new_prompt
            if new and new["id"] == self._answered:
                new = None
            changed = new != self._prompt or (self._unpair_prompt and self._unpair_since is None)
            if changed:
                self._prompt_fits = False  # until all of it is drawn
            self._prompt = new
            if changed:
                if self._player:
                    self._player.hide()
                self._draw_main()
                self.restore_button_hints()
            elif self._prompt:
                pass  # already on screen
            elif self._connection_state not in ("advertising", "disconnected") and self._passkey is None and not self._unpair_prompt:
                self._draw_connected_main()
        if self._sound:
            _play_sound(self._sound)
            self._sound = None
        if self._mode == "attn" and not self._prompt:
            now = time.ticks_ms()
            if time.ticks_diff(now, self._blink) >= 0:
                self._blink = time.ticks_add(now, 500)
                self._attn_on = not getattr(self, "_attn_on", False)
                self._draw_label("NEEDS YOU", RED if self._attn_on else DARK)
        if self._player and not self._prompt:
            clips = _MODES[self._mode][0]
            if (self._shown_mode == self._mode and len(clips) > 1 and self._mode == "work"
                    and time.ticks_diff(time.ticks_ms(), self._clip_since) > _ROTATE_MS):
                self._next_clip()
            self._player.tick()

    def update_identity(self, name: str, owner: str):
        # Also reached from the BLE callback. Drawing here could paint over
        # a permission prompt that is being read, so tick() does it.
        self._identity_name = name or "Buddy"
        self._identity_owner = owner or ""
        self._dirty = True

    def drawing_failed(self):
        """Whatever is on screen may be incomplete: approve nothing until
        tick() has drawn the prompt again from the start."""
        self._prompt = None
        self._prompt_fits = False
        self._unpair_since = None
        self._dirty = True

    def update_footer(self, stats: dict, battery: dict):
        # The pet layout has no footer row; approvals live in the
        # status ack for the host instead.
        return

    def shown_prompt(self):
        """The permission prompt on screen, or None."""
        p = self._prompt
        if self._unpair_prompt or self._passkey is not None or (p and p["id"] == self._answered):
            return None
        return p

    def can_approve(self) -> bool:
        """Whether all of the prompt is visible, and has been for a moment
        (a key meant for something else must not approve it)."""
        return self._prompt_fits and time.ticks_diff(time.ticks_ms(), self._prompt_since) > _READ_MS

    def prompt_answered(self):
        self._answered = self._prompt["id"] if self._prompt else None
        self._dirty = True

    def flash_decision(self, decision: str):
        color = GREEN if decision == "once" else RED
        self.flash_toast(decision.upper() + " sent", color)

    def flash_toast(self, text: str, color: int = CYAN):
        """Overwrite the hint strip with a one-line colored status."""
        _LCD.fillRect(0, 112, _W, _H - 112, color)
        _LCD.setTextColor(WHITE, color)
        _LCD.setTextSize(1)
        # Clip to whatever fits on the strip; in practice callers
        # keep text short.
        t = text
        while _LCD.textWidth(t) > _W - 12 and len(t) > 1:
            t = t[:-1]
        _LCD.drawString(t, 6, 117)

    def restore_button_hints(self):
        """Paint the hint strip. Shows the keyboard-command menu.

        Two modes:
          - Passkey on screen: Q only — Y/N are no-ops during pairing
            and showing them would be misleading.
          - Otherwise: full Y / N / Q menu, regardless of whether a
            prompt is currently pending. The earlier "only show what
            does something right now" version hid Y/N until a prompt
            arrived, which meant the operator couldn't learn the
            bindings just by looking at the device — the whole
            keyboard menu was invisible except during the ~1s windows
            of active prompts. When Y/N are pressed without a prompt,
            the main loop flashes a "no prompt" toast so the user
            still gets feedback; the menu staying visible is what
            makes the toast's meaning obvious.
        """
        # Thin orange hairline above the strip + DARK fill.
        _LCD.fillRect(0, 111, _W, 1, ORANGE)
        _LCD.fillRect(0, 112, _W, _H - 112, DARK)
        _LCD.setTextColor(CREAM, DARK)
        _LCD.setTextSize(1)
        if self._unpair_prompt:
            # Only Y and N during a destructive-action confirmation;
            # showing Q here invites a thumb-fumble exit that leaves
            # the host hanging on a pending ack.
            _LCD.drawString("Y confirm", 8, 117)
            n = "N cancel"
            _LCD.drawString(n, _right(117, 8, n), 117)
            return
        if self._passkey is not None:
            # During pairing only Q makes sense — Y and N don't
            # actually do anything until the encrypted state fires.
            label = "Q = Exit"
            _LCD.drawString(label, _center(label), 117)
            return
        # 3-column layout. Measured widths on DejaVu9: 38/39/34 px.
        # Left-aligned columns at x=8/96/right-aligned-8 give the
        # eye a clear "approve / deny / back" reading order.
        if self._prompt is None or self._prompt_fits:
            _LCD.drawString("Y once", 8, 117)
        _LCD.drawString("N deny", 96, 117)
        q = "Q exit"
        _LCD.drawString(q, _right(117, 8, q), 117)

    def is_idle(self) -> bool:
        return (
            self._connection_state in ("advertising", "disconnected")
            and self._passkey is None
            and self._prompt is None
            and not self._unpair_prompt
        )

    def tick_idle_burst(self, frame, last_tick):
        # No burst animation on Cardputer-Adv — kept for API shape
        # so buddy_app's main loop can call unconditionally.
        return frame, last_tick

    # ---- drawing primitives

    def _draw_header(self):
        _LCD.fillRect(0, 0, _W, 20, DARK)
        _LCD.fillRect(0, 20, _W, 1, ORANGE)
        _LCD.setTextSize(1)
        _LCD.setTextColor(ORANGE, DARK)
        _LCD.drawString("Claude Buddy", 6, 5)
        icon, color = self._connection_icon()
        _LCD.setTextColor(color, DARK)
        _LCD.drawString(icon, _right(5, 6, icon), 5)

    def _connection_icon(self):
        s = self._connection_state
        if s == "encrypted":
            return ("LINKED", GREEN)
        if s == "connected":
            return ("PAIR..", YELLOW)
        if s == "disconnected":
            return ("OFF", RED)
        return ("ADV", CYAN)

    def _draw_identity(self):
        name = (self._identity_name or "Buddy")[:22]
        owner = self._identity_owner or ""
        _LCD.fillRect(0, 24, _W, 14, BLACK)
        _LCD.setTextSize(1)
        _LCD.setTextColor(ORANGE, BLACK)
        _LCD.drawString(name, 6, 26)
        if owner:
            _LCD.setTextColor(GRAY_MID, BLACK)
            # Place owner text just after name with an 8 px gutter.
            x = 6 + _LCD.textWidth(name) + 8
            suffix = "<- " + owner
            # Clip the owner suffix to whatever fits before the right
            # margin (the status icon is in the header, not here).
            while x + _LCD.textWidth(suffix) > _W - 6 and len(suffix) > 1:
                suffix = suffix[:-1]
            _LCD.drawString(suffix, x, 26)

    def _draw_main(self):
        # Clear from just under the header hairline down to just above
        # the hint strip hairline — leaves those dividers intact.
        self._prompt_fits = False
        _LCD.fillRect(0, 21, _W, 90, BLACK)
        if self._player:
            self._player.hide()
        # Overlays take precedence over the layout under them. The
        # unpair prompt outranks the passkey because they should never
        # both be live at once (passkey only fires during a real
        # pairing flow, which doesn't exist on this build), but
        # ordering it first means future builds with both don't
        # accidentally render the wrong thing.
        if self._unpair_prompt:
            self._draw_unpair_overlay()
            return
        if self._passkey is not None:
            self._draw_passkey_overlay()
            return
        if self._connection_state in ("advertising", "disconnected"):
            self._draw_idle_main()
            return
        self._draw_connected_main()

    def _draw_idle_main(self):
        if self._player:
            self._shown_mode = None
            self._player.play("wave", True)
        x = _COL if self._player else 6
        _LCD.setTextSize(1)
        _LCD.setTextColor(CREAM, BLACK)
        _LCD.drawString("Waiting...", x, 28)
        _LCD.setTextColor(GRAY_MID, BLACK)
        _LCD.drawString("In Claude Code:", x, 48)
        _LCD.drawString("/cardputer-buddy", x, 64)
        _LCD.drawString("start", x, 80)

    def _next_clip(self):
        clips, moving = _MODES[self._mode][0], _MODES[self._mode][1]
        self._turn[self._mode] = self._turn.get(self._mode, 0) + 1
        self._clip_since = time.ticks_ms()
        self._player.play(clips[self._turn[self._mode] % len(clips)], moving)

    def _draw_label(self, text, color):
        # Measured on the device: DejaVu18 is 21 px tall and the widest
        # label ("NEEDS YOU") is 111 px, inside the 112 px column.
        # DejaVu12 (16 px) is the fallback for anything wider.
        _LCD.fillRect(_COL, 23, _COL_W, 23, BLACK)
        _LCD.setTextSize(1)
        _LCD.setTextColor(color, BLACK)
        try:
            _LCD.setFont(_LCD.FONTS.DejaVu18)
            if _LCD.textWidth(text) > _COL_W:
                _LCD.setFont(_LCD.FONTS.DejaVu12)
            _LCD.drawString(text, _COL, 24)
        finally:
            _LCD.setFont(_LCD.FONTS.DejaVu9)

    def _fit(self, text, width):
        text = str(text)
        while text and _LCD.textWidth(text) > width:
            text = text[:-1]
        return text

    def _draw_connected_main(self):
        if self._player is None or self._prompt:
            self._draw_text_main()
            return
        clips, moving, label, color = _MODES[self._mode]
        if self._shown_mode != self._mode or not self._player.shown:
            if self._shown_mode != self._mode:
                self._turn[self._mode] = self._turn.get(self._mode, -1) + 1
            self._shown_mode = self._mode
            self._clip_since = time.ticks_ms()
            self._player.play(clips[self._turn[self._mode] % len(clips)], moving)
        hb = self._last
        self._draw_label(label, color)
        _LCD.fillRect(_COL, 46, _COL_W, 64, BLACK)
        _LCD.setTextSize(1)
        rows = (
            (CREAM, hb.get("project") or self._identity_owner or ""),
            (WHITE, "{} run  {} total".format(hb.get("running", 0), hb.get("total", 0))),
            (CYAN, "Today " + "{:,}".format(hb.get("tokens_today", 0)).replace(",", "'") + " tok"),
            (GRAY_MID, hb.get("msg", "")),
        )
        y = 48
        for color, text in rows:
            _LCD.setTextColor(color, BLACK)
            _LCD.drawString(self._fit(text, _COL_W), _COL, y)
            y += 15

    def _draw_text_main(self):
        if self._prompt:
            self._draw_prompt(self._prompt)
            return
        self._draw_identity()
        hb = self._last
        _LCD.setTextSize(1)
        running = hb.get("running", 0)
        waiting = hb.get("waiting", 0)
        total = hb.get("total", 0)
        _LCD.setTextColor(WHITE, BLACK)
        queue = "Q: {}run {}wait {}tot".format(running, waiting, total)
        # Clip to screen width so large numbers don't wrap.
        while _LCD.textWidth(queue) > _W - 12 and len(queue) > 1:
            queue = queue[:-1]
        _LCD.drawString(queue, 6, 42)
        tokens_today = hb.get("tokens_today", 0)
        _LCD.setTextColor(CYAN, BLACK)
        tok = "{:,}".format(tokens_today).replace(",", "'")
        tok_line = "Today: " + tok + " tok"
        while _LCD.textWidth(tok_line) > _W - 12 and len(tok_line) > 1:
            tok_line = tok_line[:-1]
        _LCD.drawString(tok_line, 6, 58)
        msg = hb.get("msg", "")
        if msg:
            _LCD.setTextColor(GRAY_MID, BLACK)
            _LCD.drawString(self._fit(msg, _W - 12), 6, 74)

    def _draw_prompt(self, prompt: dict):
        """The whole panel for the prompt: approving something that was
        cut off is worse than not being able to approve it here. Y works
        only after the last line below, when everything has been drawn."""
        self._prompt_fits = False
        _LCD.fillRect(0, 21, _W, 90, BLACK)
        _LCD.setTextSize(1)
        title = "Allow " + prompt["tool"] + "?"
        rest, rows = prompt["hint"], []
        while rest and len(rows) <= _PROMPT_ROWS:
            n = 1
            while n < len(rest) and _LCD.textWidth(rest[: n + 1]) <= _W - 12:
                n += 1
            rows.append(rest[:n])
            rest = rest[n:]
        fits = len(rows) <= _PROMPT_ROWS and _LCD.textWidth(title) <= _W - 12
        _LCD.setTextColor(ORANGE, BLACK)
        _LCD.drawString(self._fit(title, _W - 12), 6, 24)
        _LCD.setTextColor(CREAM, BLACK)
        if not fits:
            rows = rows[: _PROMPT_ROWS - 1]
        y = 40
        for row in rows:
            _LCD.drawString(row, 6, y)
            y += 14
        if not fits:
            _LCD.setTextColor(RED, BLACK)
            _LCD.drawString("Too long: answer in the terminal", 6, y)
        self._prompt_since = time.ticks_ms()
        self._prompt_fits = fits

    def _draw_unpair_overlay(self):
        if not self._unpair_prompt:
            return
        _LCD.fillRect(0, 21, _W, 90, BLACK)
        _LCD.setTextSize(1)
        _LCD.setTextColor(RED, BLACK)
        # Two-line attention header so the destructive nature is clear
        # at a glance — this is the only path that wipes user state.
        _LCD.drawString("UNPAIR REQUEST", 6, 28)
        _LCD.setTextColor(CREAM, BLACK)
        _LCD.drawString("from connected host.", 6, 46)
        _LCD.drawString("Wipes name, owner, stats", 6, 64)
        _LCD.drawString("and disconnects.", 6, 78)
        _LCD.setTextColor(GRAY_MID, BLACK)
        _LCD.drawString("Y confirm   N cancel", 6, 96)
        self._unpair_since = time.ticks_ms()

    def _draw_passkey_overlay(self):
        if self._passkey is None:
            return
        _LCD.fillRect(0, 21, _W, 90, BLACK)
        _LCD.setTextSize(1)
        _LCD.setTextColor(ORANGE, BLACK)
        _LCD.drawString("Pairing passkey:", 6, 28)
        # Size 4 passkey on DejaVu9 = 40 px tall, ~6 digits wide.
        # Centered with textWidth so size-4 doesn't throw off the math.
        pk_str = "{:06d}".format(self._passkey)
        _LCD.setTextColor(CREAM, BLACK)
        _LCD.setTextSize(4)
        pk_w = _LCD.textWidth(pk_str)
        _LCD.drawString(pk_str, (_W - pk_w) // 2, 44)
        _LCD.setTextSize(1)
        _LCD.setTextColor(GRAY_MID, BLACK)
        _LCD.drawString("type it into Claude", 6, 96)

    def _redraw_chrome(self):
        _LCD.fillScreen(BLACK)
        self._draw_header()
        self._draw_main()
        self.restore_button_hints()


# Short chimes on the Cardputer speaker; silent if the API is missing.
_TUNES = {
    "done": ((1319, 90), (1760, 140)),
    "win": ((1047, 90), (1319, 90), (1568, 90), (2093, 220)),
    "attn": ((880, 120), (0, 80), (880, 120)),
}


def _play_sound(kind):
    try:
        spk = M5.Speaker
        for freq, ms in _TUNES.get(kind, ()):
            if freq:
                spk.tone(freq, ms)
            time.sleep_ms(ms + 10)
    except Exception as e:
        print("buddy_ui_cp: sound:", e)
