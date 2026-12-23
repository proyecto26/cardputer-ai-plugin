# /// script
# requires-python = ">=3.10"
# dependencies = ["mpy-cross==1.27.0.post2"]
# ///
"""Precompile MicroPython modules for the Cardputer's UIFlow firmware
(MicroPython 1.27, .mpy format 6.3, xtensawin).

    uv run build_mpy.py big_app.py [more.py ...]    # writes big_app.mpy next to it
    uv run build_mpy.py --bundle                    # the modules this repo ships

A module over about 25 KB runs out of memory when the board compiles it on
import. Ship it as .mpy, and put a one-line `import big_app` stub in
/flash/apps/ because the launcher only lists .py files.

The device must not also hold the .py: its import looks for that first.
"""

import argparse
import subprocess
import sys
from pathlib import Path

BUNDLE = Path(__file__).resolve().parents[2] / "cardputer-setup" / "device"
BUNDLED = ("sat_globe_app.py", "iss_feed.py", "buddy_ble.py", "buddy_ui_cp.py")


def build(src: Path, out: Path) -> None:
    # -s keeps the local path out of the file, so builds are reproducible.
    subprocess.run(["mpy-cross", "-march=xtensawin", "-s", src.name, "-o", str(out), str(src)], check=True)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("files", nargs="*", type=Path)
    ap.add_argument("--bundle", action="store_true")
    ap.add_argument("--out-dir", type=Path, help="write there instead of next to each source")
    args = ap.parse_args()
    files = list(args.files) + ([BUNDLE / n for n in BUNDLED] if args.bundle else [])
    if not files:
        ap.error("name the modules to compile, or pass --bundle")
    for src in files:
        out = (args.out_dir or src.parent) / (src.stem + ".mpy")
        build(src, out)
        print("{}: {} bytes".format(out.name, out.stat().st_size))
    return 0


if __name__ == "__main__":
    sys.exit(main())
