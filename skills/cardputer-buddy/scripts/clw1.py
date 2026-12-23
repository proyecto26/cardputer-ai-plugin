"""CLW1: the sprite clip format the Cardputer's pet.py plays.

    file   = b"CLW1" w h ncolors nframes  palette(ncolors * RGB888)
             nframes * (dur_ms:u16 full_len:u16 diff_len:u16)
             then per frame: full rects, then rects to reach the next frame
    rect   = x y w h colour_index   (5 bytes; colour 0 is the black background)

The device draws "full" once when a clip starts and then only the "diff"
rectangles, so nothing is cleared and nothing flickers, without a frame
buffer (there is no memory for one while BLE is on).

A grid is a list of rows of palette indexes. Standard library only.
"""

import struct

MAX_W, MAX_H = 112, 84


def rects(grid, want):
    """Rectangles covering the cells where want(x, y) is true: row runs,
    then runs with the same x, width and colour in following rows merged."""
    h, w = len(grid), len(grid[0])
    open_, out = {}, []
    for y in range(h):
        x = 0
        while x < w:
            if not want(x, y):
                x += 1
                continue
            c, x0 = grid[y][x], x
            while x < w and want(x, y) and grid[y][x] == c:
                x += 1
            key = (x0, x - x0, c)
            prev = open_.get(key)
            if prev is not None and prev[1] + prev[3] == y:
                prev[3] += 1
            else:
                open_[key] = r = [x0, y, x - x0, 1, c]
                out.append(r)
    return b"".join(struct.pack("5B", *r) for r in out)


def merge(frames):
    """[(grid, seconds)] with equal neighbours joined, also across the loop."""
    seq = []
    for g, dur in frames:
        if seq and seq[-1][0] == g:
            seq[-1][1] += dur
        else:
            seq.append([g, dur])
    if len(seq) > 1 and seq[0][0] == seq[-1][0]:
        seq[0][1] += seq.pop()[1]
    return seq


def encode(frames, palette):
    """bytes of a clip. frames: [(grid, seconds)]; palette: RGB tuples for
    indexes 1.. (index 0 is always the black background)."""
    seq = merge(frames)
    h, w = len(seq[0][0]), len(seq[0][0][0])
    if w > MAX_W or h > MAX_H or len(seq) > 255:
        raise ValueError("clip too large: {}x{}, {} frames".format(w, h, len(seq)))
    fulls, diffs = [], []
    for i, (g, _) in enumerate(seq):
        nxt = seq[(i + 1) % len(seq)][0]
        fulls.append(rects(g, lambda x, y: g[y][x] != 0))
        diffs.append(rects(nxt, lambda x, y: g[y][x] != nxt[y][x]))
    blob = bytearray(b"CLW1" + bytes([w, h, len(palette) + 1, len(seq)]))
    for c in [(0, 0, 0)] + list(palette):
        blob += bytes(c)
    for (_, dur), f, d in zip(seq, fulls, diffs):
        blob += struct.pack("<HHH", round(dur * 1000), len(f), len(d))
    for f, d in zip(fulls, diffs):
        blob += f + d
    return bytes(blob)


def decode(blob):
    """(w, h, palette, [(grid, seconds)]), replaying the diffs the way the
    device does, so it also proves that the diffs add up."""
    if blob[:4] != b"CLW1":
        raise ValueError("not a CLW1 file")
    w, h, nc, n = blob[4:8]
    pal = [tuple(blob[8 + i * 3: 11 + i * 3]) for i in range(nc)]
    pos = 8 + nc * 3
    table = [struct.unpack_from("<HHH", blob, pos + i * 6) for i in range(n)]
    off = pos + n * 6

    def paint(grid, data):
        for i in range(0, len(data), 5):
            x, y, rw, rh, c = data[i: i + 5]
            for yy in range(y, y + rh):
                for xx in range(x, x + rw):
                    grid[yy][xx] = c

    screen, frames = [[0] * w for _ in range(h)], []
    for i, (dur, fl, dl) in enumerate(table):
        if i == 0:
            paint(screen, blob[off: off + fl])
        frames.append(([row[:] for row in screen], dur / 1000))
        paint(screen, blob[off + fl: off + fl + dl])
        off += fl + dl
    if off != len(blob):
        raise ValueError("trailing or missing bytes")
    if screen != frames[0][0]:
        raise ValueError("the last diff does not return to frame 0")
    return w, h, pal, frames
