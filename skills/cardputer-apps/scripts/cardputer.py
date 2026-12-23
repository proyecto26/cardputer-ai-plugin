# /// script
# requires-python = ">=3.10"
# dependencies = ["pyserial==3.5"]
# ///
"""Work on MicroPython apps for a Cardputer over USB.

    uv run cardputer.py ls
    uv run cardputer.py push my_app.py                 # -> /flash/apps/my_app.py
    uv run cardputer.py push helper.py --to /flash/
    uv run cardputer.py pull /flash/apps/my_app.py [-o copy.py]
    uv run cardputer.py run  "import gc; print(gc.mem_free())"
    uv run cardputer.py log  --seconds 10
    uv run cardputer.py rm   /flash/apps/my_app.py
    uv run cardputer.py reset

Every command except `log` interrupts the app on screen, which leaves the
device looking frozen, so each one restarts it when it is done. Pass
--no-reset to stay at the REPL for several commands in a row.

--port is only needed with several boards plugged in.
"""

import argparse
import base64
import os
import sys
import time

import serial
from serial.tools import list_ports

ESPRESSIF_VID = 0x303A
CHUNK = 512


def find_port(explicit):
    if explicit:
        return explicit
    ports = [p.device for p in list_ports.comports() if p.vid == ESPRESSIF_VID]
    if len(ports) == 1:
        return ports[0]
    sys.exit("no Cardputer found on USB" if not ports else "several boards, pass --port: " + ", ".join(ports))


class Board:
    def __init__(self, port):
        self.s = serial.Serial(port, 115200, timeout=0.1)

    def _until(self, end, timeout):
        buf, deadline = b"", time.time() + timeout
        while end not in buf:
            if time.time() > deadline:
                raise SystemExit("the device did not answer within {} s: {!r}".format(timeout, buf[-200:]))
            buf += self.s.read(max(1, self.s.in_waiting))
        return buf

    def enter(self):
        """Stop the running app and switch to the raw REPL."""
        for _ in range(5):
            self.s.write(b"\x03")
            time.sleep(0.05)
        time.sleep(0.2)
        self.s.reset_input_buffer()
        self.s.write(b"\r\x01")
        self._until(b"raw REPL; CTRL-B to exit\r\n>", 5)

    def run(self, code, timeout=20):
        """Run code; return what it printed. A device traceback is an error."""
        data = code.encode()
        for i in range(0, len(data), 256):
            self.s.write(data[i: i + 256])
            time.sleep(0.01)
        self.s.write(b"\x04")
        self._until(b"OK", 5)
        buf = self._until(b"\x04>", timeout)
        out, _, err = buf[: buf.rindex(b"\x04>")].partition(b"\x04")
        if err.strip():
            raise SystemExit(out.decode(errors="replace") + err.decode(errors="replace").strip())
        return out.decode(errors="replace").replace("\r\n", "\n")

    def close(self, reset):
        if reset:
            self.s.write(b"import machine; machine.reset()\x04")
        else:
            self.s.write(b"\x02")
        time.sleep(0.2)
        self.s.close()


def push(b, src, dest):
    data = open(src, "rb").read()
    if dest.endswith("/"):
        dest += os.path.basename(src)
    b.run("import uos, ubinascii\nf = open({!r}, 'wb')".format(dest + ".part"))
    for i in range(0, len(data), CHUNK):
        b.run("_ = f.write(ubinascii.a2b_base64({!r}))".format(base64.b64encode(data[i: i + CHUNK]).decode()))
        print("\r{}: {}/{}".format(dest, min(i + CHUNK, len(data)), len(data)), end="", file=sys.stderr)
    # Swap at the end, so a cut cable never leaves half an app behind.
    size = b.run(
        "f.close()\n"
        "try:\n    uos.remove({0!r})\nexcept OSError:\n    pass\n"
        "uos.rename({1!r}, {0!r})\nprint(uos.stat({0!r})[6])".format(dest, dest + ".part")
    )
    print(file=sys.stderr)
    if int(size) != len(data):
        raise SystemExit("size mismatch on the device: " + size)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port")
    ap.add_argument("--no-reset", action="store_true", help="stay at the REPL instead of restarting the device")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("ls", help="files on /flash with sizes, and free space")
    p = sub.add_parser("push")
    p.add_argument("files", nargs="+")
    p.add_argument("--to", default="/flash/apps/", help="device folder (ends in /) or full path")
    p = sub.add_parser("pull")
    p.add_argument("path")
    p.add_argument("-o", "--out")
    p = sub.add_parser("run")
    p.add_argument("code")
    p.add_argument("--timeout", type=float, default=20)
    p = sub.add_parser("log")
    p.add_argument("--seconds", type=float, default=10)
    p = sub.add_parser("rm")
    p.add_argument("path")
    sub.add_parser("reset")
    a = ap.parse_args()
    if a.cmd == "push" and len(a.files) > 1 and not a.to.endswith("/"):
        ap.error("--to must be a folder ending in / for several files")

    b = Board(find_port(a.port))
    if a.cmd == "log":
        end = time.time() + a.seconds
        while time.time() < end:
            sys.stdout.write(b.s.read(max(1, b.s.in_waiting)).decode(errors="replace"))
            sys.stdout.flush()
        b.s.close()
        return 0
    try:
        b.enter()
        if a.cmd == "ls":
            print(b.run(
                "import uos\n"
                "def _ls(d):\n"
                "    for e in sorted(uos.ilistdir(d)):\n"
                "        p = d + '/' + e[0]\n"
                "        if e[1] & 0x4000:\n            _ls(p)\n"
                "        else:\n            print('{:>8}  {}'.format(uos.stat(p)[6], p))\n"
                "_ls('/flash')\n"
                "v = uos.statvfs('/flash')\nprint('{} KB free'.format(v[0] * v[3] // 1024))"
            ), end="")
        elif a.cmd == "push":
            for f in a.files:
                push(b, f, a.to)
        elif a.cmd == "pull":
            text = b.run(
                "import ubinascii\n"
                "with open({!r}, 'rb') as f:\n"
                "    while True:\n"
                "        d = f.read(384)\n"
                "        if not d:\n            break\n"
                "        print(ubinascii.b2a_base64(d).decode().strip())".format(a.path), timeout=60)
            data = b"".join(base64.b64decode(line) for line in text.split())
            out = a.out or os.path.basename(a.path)
            with open(out, "wb") as f:
                f.write(data)
            print("{} bytes -> {}".format(len(data), out))
        elif a.cmd == "run":
            print(b.run(a.code, a.timeout), end="")
        elif a.cmd == "rm":
            b.run("import uos\nuos.remove({!r})".format(a.path))
            print("removed", a.path)
    finally:
        b.close(reset=not a.no_reset)
    return 0


if __name__ == "__main__":
    sys.exit(main())
