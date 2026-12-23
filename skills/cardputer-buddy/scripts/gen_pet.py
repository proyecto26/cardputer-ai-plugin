#!/usr/bin/env python3
"""Draw the bundled pet: an original little handheld-computer robot.

    python3 gen_pet.py                      # writes pet_*.bin into the device bundle
    uv run --with pillow gen_pet.py --preview out.gif

Everything is drawn here in code on a coarse pixel grid (1 cell = 4 LCD
pixels), so there is no source art to ship. One clip per buddy mode, plus
"mini" for the launcher.
"""

import argparse
from pathlib import Path

import clw1

OUT_DIR = Path(__file__).resolve().parents[2] / "cardputer-setup" / "device"
CELL = 4
W, H = 28, 21

# palette indexes
TEAL, DARKTEAL, SCREEN, CREAM, ORANGE, YELLOW, GRAY, RED = range(1, 9)
PALETTE = [
    (0x38, 0xB6, 0xA8), (0x1F, 0x75, 0x70), (0x20, 0x30, 0x40), (0xF0, 0xEE, 0xE6),
    (0xF2, 0x8C, 0x38), (0xFF, 0xD8, 0x4A), (0x78, 0x80, 0x88), (0xE8, 0x55, 0x55),
]


class Grid:
    def __init__(self, w=W, h=H):
        self.w, self.h = w, h
        self.g = [[0] * w for _ in range(h)]

    def box(self, x, y, w, h, c):
        for yy in range(max(0, y), min(self.h, y + h)):
            for xx in range(max(0, x), min(self.w, x + w)):
                self.g[yy][xx] = c

    def dots(self, pts, c):
        for x, y in pts:
            self.box(x, y, 1, 1, c)

    def scaled(self):
        return [[c for c in row for _ in range(CELL)] for row in self.g for _ in range(CELL)]


def pet(g, x, y, eyes="open", arms=("down", "down"), legs=(2, 2), tip=ORANGE):
    """The robot, 12 wide and 13 tall without legs; (x, y) is the top-left
    of its case. The antenna goes 3 above it, the legs below."""
    # antenna
    g.box(x + 8, y - 2, 1, 2, GRAY)
    g.box(x + 8, y - 3, 1, 1, tip)
    # case with a face screen and a small keyboard
    g.box(x, y, 12, 10, TEAL)
    g.box(x, y + 9, 12, 1, DARKTEAL)
    g.box(x + 1, y + 1, 10, 5, SCREEN)
    for i in range(5):
        g.box(x + 1 + i * 2, y + 7, 1, 1, CREAM)
    if eyes == "open":
        g.box(x + 3, y + 2, 1, 2, CREAM)
        g.box(x + 8, y + 2, 1, 2, CREAM)
        g.box(x + 5, y + 4, 2, 1, CREAM)
    elif eyes == "blink":
        g.box(x + 3, y + 3, 1, 1, CREAM)
        g.box(x + 8, y + 3, 1, 1, CREAM)
        g.box(x + 5, y + 4, 2, 1, CREAM)
    elif eyes == "happy":
        for ex in (x + 2, x + 7):
            g.dots([(ex, y + 3), (ex + 1, y + 2), (ex + 2, y + 3)], CREAM)
        g.box(x + 5, y + 4, 2, 1, ORANGE)
    elif eyes == "down":
        g.box(x + 3, y + 3, 1, 2, CREAM)
        g.box(x + 8, y + 3, 1, 2, CREAM)
    elif eyes == "effort":
        g.dots([(x + 2, y + 2), (x + 3, y + 3), (x + 9, y + 2), (x + 8, y + 3)], CREAM)
        g.box(x + 5, y + 4, 2, 1, CREAM)
    # arms: down, out, up, high
    for side, a in enumerate(arms):
        ax = x - 1 if side == 0 else x + 12
        out = -1 if side == 0 else 1
        if a == "down":
            g.box(ax, y + 5, 1, 4, DARKTEAL)
        elif a == "out":
            g.box(ax, y + 5, 1, 1, DARKTEAL)
            g.box(ax + out, y + 5, 1, 1, DARKTEAL)
        elif a == "up":
            g.box(ax, y + 4, 1, 2, DARKTEAL)
            g.box(ax + out, y + 1, 1, 4, DARKTEAL)
        elif a == "high":
            g.box(ax, y - 1, 1, 6, DARKTEAL)
    for lx, n in zip((x + 2, x + 8), legs):
        g.box(lx, y + 10, 2, n, DARKTEAL)


def note(g, x, y, c):
    g.box(x + 1, y, 1, 3, c)
    g.box(x + 2, y, 1, 1, c)
    g.box(x, y + 2, 2, 1, c)


def star(g, x, y, c):
    g.dots([(x, y - 1), (x - 1, y), (x, y), (x + 1, y), (x, y + 1)], c)


def clip_type():
    out = []
    for i in range(8):
        g = Grid()
        pet(g, 8, 4, eyes="blink" if i == 5 else "down", arms=("down", "down"), tip=YELLOW if i % 4 < 2 else ORANGE)
        g.box(6, 13, 16, 6, GRAY)          # laptop lid, seen from behind
        g.box(13, 15, 2, 2, CREAM)
        g.box(4, 19, 20, 1, CREAM)         # table edge
        up = i % 2
        g.box(5, 12 - up, 1, 2, DARKTEAL)  # hands tapping in turns
        g.box(22, 11 + up, 1, 2, DARKTEAL)
        for k in range(3):                 # code rising from the laptop
            y = 10 - ((i + k * 3) % 8)
            if y >= 0:
                g.box((1, 24, 2)[k], y, (2, 3, 3)[k], 1, (YELLOW, CREAM, ORANGE)[k])
        out.append((g.scaled(), 0.14))
    return out


def clip_work():
    out = []
    for arm, bar_y, eyes, dur in (("up", 5, "effort", .3), ("high", 2, "effort", .16), ("high", 1, "happy", .5),
                                  ("high", 2, "open", .16), ("up", 5, "open", .3)):
        g = Grid()
        g.box(4, bar_y, 20, 1, CREAM)
        for bx in (2, 23):
            g.box(bx, bar_y - 1, 3, 3, GRAY)
        pet(g, 8, 7, eyes=eyes, arms=(arm, arm))
        g.box(6, 19, 16, 1, GRAY)
        out.append((g.scaled(), dur))
    return out


def clip_wave():
    out = []
    for i in range(6):
        g = Grid()
        pet(g, 8, 6, eyes="blink" if i == 4 else "open", arms=("down", "up" if i % 2 else "out"),
            tip=RED if i % 2 else ORANGE)
        if i % 2:
            g.box(22, 5, 2, 1, YELLOW)
            g.box(23, 2, 1, 2, YELLOW)
        out.append((g.scaled(), 0.26))
    return out


def clip_dance():
    out = []
    poses = ((0, 0, ("down", "down"), (2, 2)), (-2, -1, ("up", "out"), (3, 2)), (0, 0, ("out", "out"), (2, 2)),
             (2, -1, ("out", "up"), (2, 3)))
    for r in range(2):
        for i, (dx, dy, arms, legs) in enumerate(poses):
            g = Grid()
            # Frame 0 is also the still "idle" picture: standing, no props.
            still = r == 0 and i == 0
            pet(g, 8 + dx, 7 + dy, eyes="open" if still else "happy", arms=arms, legs=legs)
            if not still:
                note(g, 1, 3 + (i % 2) * 2, YELLOW)
                note(g, 24, 5 - (i % 2) * 2, ORANGE)
            out.append((g.scaled(), 0.22))
    return out


def clip_done():
    out = []
    bits = [(2, 0, RED), (5, 5, YELLOW), (24, 2, ORANGE), (26, 8, CREAM), (3, 11, ORANGE), (22, 13, YELLOW), (1, 16, CREAM), (25, 17, RED)]
    for i, dy in enumerate((0, -2, -3, -2, 0, 0)):
        g = Grid()
        for x, y, c in bits:
            g.box(x + (i // 2) % 2, (y + i * 3) % 18, 1, 1, c)
        air = dy < 0
        pet(g, 8, 7 + dy, eyes="happy", arms=("up", "up") if air else ("out", "out"), legs=(1, 1) if air else (2, 2),
            tip=YELLOW if air else ORANGE)
        out.append((g.scaled(), 0.13))
    return out


def clip_race():
    out = []
    for i in range(4):
        g = Grid()
        bob = i % 2
        pet(g, 7, 4 + bob, eyes="happy", arms=("down", "down"), legs=(0, 0), tip=YELLOW)
        y = 12 + bob
        g.box(3, y, 21, 4, RED)            # car body, nose and spoiler
        g.box(24, y + 2, 3, 2, RED)
        g.box(1, y - 2, 2, 4, RED)
        g.box(12, y + 1, 3, 2, CREAM)
        for wx in (5, 18):
            g.box(wx, 15, 4, 4, GRAY)
            g.dots([((wx + 1, 16), (wx + 2, 16), (wx + 2, 17), (wx + 1, 17))[i]], CREAM)
        for x in range(-7, 28, 7):         # road marks moving backwards
            g.box(x + 6 - i * 7 // 4, 20, 3, 1, CREAM)
        for k, sy in enumerate((3, 7, 10)):  # speed lines
            g.box(1 + (i + k) % 3, sy, 3, 1, GRAY)
        out.append((g.scaled(), 0.09))
    return out


def clip_win():
    out = []
    for i in range(6):
        g = Grid()
        pet(g, 5, 7 - (i % 2), eyes="happy", arms=("out", "high"), legs=(2 + i % 2, 2 + i % 2), tip=YELLOW)
        g.box(17, 1, 1, 15, GRAY)          # chequered flag
        for fy in range(6):
            for fx in range(8):
                wave = 1 if (fx + i) % 6 < 3 else 0
                g.box(18 + fx, 1 + fy + wave, 1, 1, CREAM if (fx // 2 + fy // 2) % 2 else GRAY)
        star(g, *((2, 3), (22, 14), (25, 17))[i // 2], YELLOW)
        out.append((g.scaled(), 0.15))
    return out


def clip_mini():
    out = []
    for eyes, tip, dur in (("open", ORANGE, .9), ("open", YELLOW, .9), ("blink", ORANGE, .12), ("open", ORANGE, .7),
                           ("happy", YELLOW, .9)):
        g = Grid(18, 18)
        pet(g, 3, 4, eyes=eyes, tip=tip, arms=("down", "up" if eyes == "happy" else "down"))
        out.append((g.scaled(), dur))
    return out


CLIPS = {
    "type": clip_type, "work": clip_work, "dance": clip_dance, "done": clip_done,
    "race": clip_race, "win": clip_win, "wave": clip_wave, "mini": clip_mini,
}


def build():
    return {name: clw1.encode(fn(), PALETTE) for name, fn in CLIPS.items()}


def preview(path):
    """All clips side by side in one looping GIF (needs Pillow)."""
    from PIL import Image

    names = [n for n in CLIPS if n != "mini"]
    pal = [(0, 0, 0)] + PALETTE
    step, total, cols = 0.05, 2.4, 4
    timelines = {n: clw1.merge(CLIPS[n]()) for n in names}
    frames = []
    for k in range(round(total / step)):
        im = Image.new("RGB", (cols * 124 + 12, 2 * 96 + 12))
        for i, n in enumerate(names):
            seq = timelines[n]
            t = (k * step) % sum(d for _, d in seq)
            for grid, d in seq:
                if t < d:
                    break
                t -= d
            cell = Image.new("RGB", (W * CELL, H * CELL))
            cell.putdata([pal[c] for row in grid for c in row])
            im.paste(cell, (12 + (i % cols) * 124, 12 + (i // cols) * 96))
        frames.append(im.resize((im.width * 3 // 2, im.height * 3 // 2), Image.NEAREST))
    frames[0].save(path, save_all=True, append_images=frames[1:], duration=int(step * 1000), loop=0)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", type=Path, default=OUT_DIR)
    ap.add_argument("--preview", type=Path, help="also write a GIF of every clip")
    args = ap.parse_args()
    for name, blob in build().items():
        (args.out / "pet_{}.bin".format(name)).write_bytes(blob)
        w, h, _, frames = clw1.decode(blob)
        print("pet_{}.bin: {}x{}, {} frames, {} bytes".format(name, w, h, len(frames), len(blob)))
    if args.preview:
        preview(args.preview)
        print("preview:", args.preview)


if __name__ == "__main__":
    main()
