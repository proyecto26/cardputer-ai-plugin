"""Pet sprite animator for the Cardputer.

Plays the CLW1 clips made by the cardputer-buddy skill's gen_pet.py (the
bundled pet) or gen_clips.py (your own art) straight onto the LCD: one full frame when an animation starts, then only the
rectangles that change between frames. No frame buffer, so it fits
next to the BLE stack, and nothing is cleared, so there is no flicker.
"""

import struct
import time

import M5

_LCD = M5.Lcd
_DIR = "/flash/"

# Your own clips win over the bundled ones, clip by clip.
_PREFIXES = ("custom_", "pet_")


def _open(name):
    for p in _PREFIXES:
        try:
            return open(_DIR + p + name + ".bin", "rb")
        except OSError:
            pass
    raise OSError("no clip " + name)


class Anim:
    def __init__(self, name):
        self.f = _open(name)
        head = self.f.read(8)
        if head[:4] != b"CLW1":
            raise ValueError("not a CLW1 file")
        self.w, self.h, nc, self.n = head[4], head[5], head[6], head[7]
        pal = self.f.read(nc * 3)
        self.pal = [(pal[i] << 16) | (pal[i + 1] << 8) | pal[i + 2] for i in range(0, nc * 3, 3)]
        table = self.f.read(self.n * 6)
        self.dur, self.full, self.diff = [], [], []
        off = 8 + nc * 3 + self.n * 6
        for i in range(self.n):
            d, fl, dl = struct.unpack_from("<HHH", table, i * 6)
            self.dur.append(d)
            self.full.append((off, fl))
            self.diff.append((off + fl, dl))
            off += fl + dl
        self.buf = bytearray(max(max(x[1] for x in self.full), max(x[1] for x in self.diff)) or 1)

    def close(self):
        try:
            self.f.close()
        except Exception:
            pass

    def _draw(self, where, x0, y0):
        off, ln = where
        if not ln:
            return
        self.f.seek(off)
        mv = memoryview(self.buf)[:ln]
        self.f.readinto(mv)
        b, pal, fill = self.buf, self.pal, _LCD.fillRect
        for i in range(0, ln, 5):
            fill(x0 + b[i], y0 + b[i + 1], b[i + 2], b[i + 3], pal[b[i + 4]])


class Player:
    """Owns the sprite box at (x, y, w, h). play(name) switches clips."""

    def __init__(self, x, y, w, h):
        self.x, self.y, self.bw, self.bh = x, y, w, h
        self._cache = {}
        self.anim = None
        self.name = None
        self.frame = 0
        self.next_ms = 0
        self.moving = True
        self.shown = False

    def _get(self, name):
        # Keep only the current clip open: every open file holds a few
        # KB of filesystem cache in the system heap, which BLE needs.
        a = self._cache.get(name)
        if a is None:
            for other in self._cache.values():
                other.close()
            self._cache = {}
            try:
                a = Anim(name)
            except Exception as e:
                print("pet: cannot load", name, e)
                return None
            self._cache[name] = a
        return a

    def play(self, name, moving=True):
        """Switch clip; a still (moving=False) shows frame 0 only."""
        if name == self.name and moving == self.moving and self.shown:
            return
        a = self._get(name)
        if a is None:
            return
        self.anim, self.name, self.moving = a, name, moving
        self.redraw()

    def redraw(self):
        """Full repaint, e.g. after something drew over the box."""
        a = self.anim
        if a is None:
            return
        _LCD.fillRect(self.x, self.y, self.bw, self.bh, 0)
        self.ox = self.x + (self.bw - a.w) // 2
        self.oy = self.y + (self.bh - a.h) // 2
        self.frame = 0
        a._draw(a.full[0], self.ox, self.oy)
        self.next_ms = time.ticks_add(time.ticks_ms(), a.dur[0])
        self.shown = True

    def hide(self):
        self.shown = False

    def tick(self):
        a = self.anim
        if a is None or not self.shown or not self.moving or a.n < 2:
            return
        now = time.ticks_ms()
        if time.ticks_diff(now, self.next_ms) < 0:
            return
        a._draw(a.diff[self.frame], self.ox, self.oy)
        self.frame = (self.frame + 1) % a.n
        # Catch up without drawing if we fell far behind (e.g. a long
        # BLE burst), so the clip keeps real-time pace.
        self.next_ms = time.ticks_add(self.next_ms, a.dur[self.frame])
        if time.ticks_diff(now, self.next_ms) > 500:
            self.next_ms = time.ticks_add(now, a.dur[self.frame])

    def close(self):
        for a in self._cache.values():
            a.close()
        self._cache = {}
