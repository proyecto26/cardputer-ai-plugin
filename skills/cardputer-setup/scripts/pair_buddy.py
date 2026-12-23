"""Share a secret key between this computer and the Cardputer, over USB.

    python3 pair_buddy.py

The buddy's Bluetooth link is neither encrypted nor authenticated. With this
key the Cardputer signs its answers to permission prompts, and the bridge
ignores any other. It is stored in ~/.claude-buddy/device_key (readable only
by you) and in /flash/buddy_key on the device. Run it again to replace it.
"""

from __future__ import annotations

import argparse
import os
import secrets
import sys
import time
from pathlib import Path

import detect
import mpy_repl

HOME = Path(os.environ.get("CLAUDE_BUDDY_HOME", Path.home() / ".claude-buddy"))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--port", help="serial port (autodetected if omitted)")
    args = ap.parse_args()

    key = secrets.token_hex(32)
    s = mpy_repl.open_port(detect.pick_port(args.port))
    try:
        time.sleep(0.3)
        mpy_repl.interrupt_to_repl(s)
        mpy_repl.enter_raw(s)
        out = mpy_repl.raw_exec(
            s, "with open('/flash/buddy_key', 'w') as f:\n    print(f.write({!r}))".format(key)
        )
        mpy_repl.leave_raw(s)
        mpy_repl.repl_reset(s)
    finally:
        s.close()
    if out.strip() != str(len(key)):
        sys.exit("the device did not confirm the key")

    HOME.mkdir(mode=0o700, exist_ok=True)
    path = HOME / "device_key"
    tmp = path.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(key + "\n")
    os.replace(tmp, path)
    print("paired; the Cardputer is restarting")
    return 0


if __name__ == "__main__":
    sys.exit(main())
