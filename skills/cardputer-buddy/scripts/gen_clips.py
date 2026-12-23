# /// script
# requires-python = ">=3.10,<3.15"
# dependencies = ["playwright>=1.40", "pillow>=10"]
# ///
"""Turn your own animations into custom clips for the Cardputer pet.

    uv run gen_clips.py ART_DIR        # reads ART_DIR/clips.json, writes ART_DIR/custom_*.bin

clips.json maps a clip name (type, work, dance, done, race, win, wave,
mini) to its source:

    {
      "wave":  {"file": "waving.gif"},
      "race":  {"file": "car.gif", "first": 12, "last": 36},
      "type":  {"file": "laptop.webm", "fps": 12},
      "done":  {"file": "party.svg", "period": 1.0, "step": 0.125}
    }

GIFs need nothing else, alpha videos need ffmpeg, and CSS-animated SVGs are
rendered in Google Chrome ("period" is the loop length in seconds). Then
copy the files to the device:

    uv run ../../cardputer-apps/scripts/cardputer.py push ART_DIR/custom_*.bin --to /flash/

A custom clip replaces the bundled one of the same name; delete it from
/flash to go back. Only use art you have the right to use, and do not
publish clips made from someone else's.
"""

import argparse
import asyncio
import json
import re
import subprocess
import tempfile
from collections import Counter
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageSequence

import clw1

NAMES = ("type", "work", "dance", "done", "race", "win", "wave", "mini")
MAX_COLOURS = 8
# Near-black pixels vanish on the black LCD: draw them in this grey instead.
DARK_AS = (90, 90, 90)


def raster_frames(path, spec):
    """(RGBA frames, seconds each) from a GIF or an alpha video."""
    if path.suffix.lower() == ".gif":
        frames = [(f.convert("RGBA"), f.info.get("duration", 100) / 1000) for f in ImageSequence.Iterator(Image.open(path))]
    else:
        with tempfile.TemporaryDirectory() as tmp:
            codec = ["-c:v", "libvpx-vp9"] if path.suffix.lower() == ".webm" else []  # keeps VP9 alpha
            subprocess.run(["ffmpeg", "-v", "error", *codec, "-i", str(path), str(Path(tmp, "f%04d.png"))], check=True)
            frames = [(Image.open(f).convert("RGBA"), 1 / spec.get("fps", 12)) for f in sorted(Path(tmp).glob("f*.png"))]
    frames = frames[spec.get("first", 0): spec.get("last")]
    return [f for f, _ in frames], [d for _, d in frames]


async def svg_frames(browser, path, spec, box):
    """Pause the SVG's CSS animations mid-step and photograph each step."""
    svg = path.read_text(encoding="utf-8")
    step = spec["step"]
    times = [(k + 0.5) * step for k in range(round(spec["period"] / step))]
    # Only the root tag: shapes inside keep their own width and height.
    svg = re.sub(r"<svg\b[^>]*>", lambda m: re.sub(r'\s(width|height)="[^"]*"', "", m.group(0)), svg, count=1)
    vb = [float(v) for v in re.search(r'viewBox="([^"]+)"', svg).group(1).split()]
    page = await browser.new_page(device_scale_factor=1)

    async def shoot(scale):
        w, h = vb[2] * scale, vb[3] * scale
        await page.set_content(
            "<html><body style='margin:0;background:transparent'>"
            f"<div id=box style='padding:{60 * scale}px;display:inline-block'>"
            + svg.replace("<svg", f"<svg width='{w}' height='{h}'", 1) + "</div></body></html>")
        out = []
        for t in times:
            await page.evaluate("t => document.getAnimations().forEach(a => { a.pause(); a.currentTime = t * 1000; })", t)
            png = await page.locator("#box").screenshot(omit_background=True, animations="allow")
            out.append(Image.open(BytesIO(png)).convert("RGBA"))
        return out

    x0, y0, x1, y1 = bbox(await shoot(1.0))
    # Render 4x larger and average down: at a fractional scale, crisp edges
    # can round a block border to an empty row (a black line in the art).
    frames = await shoot(min(box[0] / (x1 - x0), box[1] / (y1 - y0)) * 4)
    await page.close()
    return frames, [step] * len(frames)


def bbox(frames):
    boxes = [b for b in (f.getchannel("A").point(lambda a: 255 if a >= 128 else 0).getbbox() for f in frames) if b]
    return min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)


def palette_of(frames):
    cnt = Counter()
    for f in frames[:: max(1, len(frames) // 8)]:
        for n, (r, g, b, a) in f.getcolors(f.width * f.height):
            if a >= 128:
                cnt[(r >> 3 << 3, g >> 3 << 3, b >> 3 << 3)] += n
    return [c for c, _ in cnt.most_common(MAX_COLOURS)]


def to_grid(img, palette, memo):
    px, grid = img.load(), []
    for y in range(img.height):
        row = []
        for x in range(img.width):
            *c, a = px[x, y]
            c = tuple(c)
            if a < 128:
                row.append(0)
                continue
            if c not in memo:
                memo[c] = 1 + min(range(len(palette)), key=lambda i: sum((p - q) ** 2 for p, q in zip(palette[i], c)))
            row.append(memo[c])
        grid.append(row)
    return grid


async def build(art, specs):
    browser = play = None
    for name, spec in specs.items():
        if name not in NAMES:
            raise SystemExit("unknown clip {!r}; use one of {}".format(name, ", ".join(NAMES)))
        path, box = art / spec["file"], (72, 72) if name == "mini" else (clw1.MAX_W, clw1.MAX_H)
        resample = Image.NEAREST
        if path.suffix.lower() == ".svg":
            if browser is None:
                from playwright.async_api import async_playwright
                play = await async_playwright().start()
                browser = await play.chromium.launch(channel="chrome")
            frames, durs = await svg_frames(browser, path, spec, box)
            resample = Image.BOX
        else:
            frames, durs = raster_frames(path, spec)
        x0, y0, x1, y1 = bbox(frames)
        scale = min(box[0] / (x1 - x0), box[1] / (y1 - y0))
        size = max(1, round((x1 - x0) * scale)), max(1, round((y1 - y0) * scale))
        frames = [f.crop((x0, y0, x1, y1)).resize(size, resample) for f in frames]
        palette, memo = palette_of(frames), {}
        grids = [to_grid(f, palette, memo) for f in frames]
        blob = clw1.encode(list(zip(grids, durs)), [DARK_AS if max(c) < 60 else c for c in palette])
        clw1.decode(blob)
        out = art / "custom_{}.bin".format(name)
        out.write_bytes(blob)
        print("{}: {}x{}, {} bytes".format(out, *size, len(blob)))
    if browser is not None:
        await browser.close()
        await play.stop()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("art_dir", type=Path)
    art = ap.parse_args().art_dir
    asyncio.run(build(art, json.loads((art / "clips.json").read_text(encoding="utf-8"))))


if __name__ == "__main__":
    main()
