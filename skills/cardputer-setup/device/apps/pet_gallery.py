"""Pet Gallery: browse every buddy animation on the Cardputer.

Plays each clip on a loop and moves on every 8 s.
  , or ;   previous clip       / or .   next clip
  Space    pause / resume auto-advance
  Q / ESC  back to the launcher
"""

import sys
import time

import M5
import machine
from hardware import MatrixKeyboard

if "/flash" not in sys.path:
    sys.path.insert(0, "/flash")
import pet

# (clip name, title, where Claude Buddy uses it)
CLIPS = (
    ("type", "Typing", "WORKING"),
    ("work", "Exercise", "WORKING"),
    ("dance", "Dancing", "DONE!"),
    ("done", "Celebrating", "DONE!"),
    ("race", "Race car", "WINNER!"),
    ("win", "Flag winner", "WINNER!"),
    ("wave", "Waving", "NEEDS YOU"),
)
ADVANCE_MS = 8000

L = M5.Lcd
ORANGE, CREAM, DARK, GRAY, BLACK = 0xCC785C, 0xF0EEE6, 0x1F1F1F, 0x777777, 0x000000
BOX = (64, 23, 112, 87)


def _char(k):
    if isinstance(k, int):
        return chr(k) if 0x20 <= k <= 0x7E else ("\x1b" if k == 0x1B else None)
    return k[0] if isinstance(k, str) and k else None


def _chrome():
    L.fillScreen(BLACK)
    L.fillRect(0, 0, 240, 20, DARK)
    L.fillRect(0, 20, 240, 1, ORANGE)
    L.fillRect(0, 111, 240, 1, ORANGE)
    L.setTextSize(1)
    L.setTextColor(ORANGE, DARK)
    L.drawString("Pet Gallery", 6, 5)


def _caption(i, auto):
    # One line fits the 23 px strip (DejaVu9 is 15 px tall): the clip
    # on the left, its position on the right, "||" while paused.
    _, title, used = CLIPS[i]
    L.fillRect(0, 112, 240, 23, DARK)
    count = ("|| " if not auto else "") + "{}/{}".format(i + 1, len(CLIPS))
    right = 234 - L.textWidth(count)
    text = "{} - {}".format(title, used)
    while text and 6 + L.textWidth(text) > right - 8:
        text = text[:-1]
    L.setTextColor(CREAM, DARK)
    L.drawString(text, 6, 117)
    L.setTextColor(GRAY, DARK)
    L.drawString(count, right, 117)
    L.fillRect(150, 3, 90, 15, DARK)
    hint = "< , / >  Q"
    L.drawString(hint, 234 - L.textWidth(hint), 5)


def run():
    try:
        L.setFont(L.FONTS.DejaVu9)
    except Exception:
        pass
    _chrome()
    player = pet.Player(*BOX)
    kb = MatrixKeyboard()
    time.sleep_ms(400)
    i, auto = 0, True
    player.play(CLIPS[i][0])
    _caption(i, auto)
    since = time.ticks_ms()
    try:
        while True:
            kb.tick()
            c = _char(kb.get_key())
            step = 0
            if c in ("q", "Q", "\x1b"):
                return
            if c in (",", ";"):
                step = -1
            elif c in ("/", "."):
                step = 1
            elif c == " ":
                auto = not auto
                _caption(i, auto)
                since = time.ticks_ms()
            if not step and auto and time.ticks_diff(time.ticks_ms(), since) > ADVANCE_MS:
                step = 1
            if step:
                i = (i + step) % len(CLIPS)
                player.play(CLIPS[i][0])
                _caption(i, auto)
                since = time.ticks_ms()
            player.tick()
            time.sleep_ms(20)
    finally:
        player.close()
        L.fillScreen(BLACK)
        time.sleep_ms(100)
        machine.reset()


run()
