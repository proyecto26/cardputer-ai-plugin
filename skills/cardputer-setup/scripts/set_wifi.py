"""Save a WiFi network on the Cardputer, or forget it.

    python3 set_wifi.py --ssid "My network"           # asks for the password
    CARDPUTER_WIFI_PASSWORD=... python3 set_wifi.py --ssid "My network"
    python3 set_wifi.py --forget

The credentials go straight to /flash/wifi_secrets.py on the device. They
are never written to this computer. They are stored there in plain text:
anyone holding the device can read them over USB.

2.4 GHz networks only; the ESP32-S3 has no 5 GHz radio.
"""

from __future__ import annotations

import argparse
import getpass
import os
import sys
import time

import detect
import mpy_repl

DEST = "/flash/wifi_secrets.py"


def _run(s, script: str, expect: str) -> str:
    out = mpy_repl.paste_exec(s, script, settle=0.5).decode("utf-8", errors="replace")
    if expect not in out:
        # Never echo `out`: paste mode repeats the script, password included.
        raise SystemExit("the device did not confirm the change")
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--port", help="serial port (autodetected if omitted)")
    group = ap.add_mutually_exclusive_group(required=True)
    group.add_argument("--ssid")
    group.add_argument("--forget", action="store_true")
    args = ap.parse_args()

    if args.forget:
        script = (
            "import uos\n"
            "try:\n"
            "    uos.remove({!r})\n"
            "except OSError:\n"
            "    pass\n"
            "print('WIFI', 'FORGOTTEN')\n".format(DEST)
        )
        expect = "WIFI FORGOTTEN"
    else:
        password = os.environ.get("CARDPUTER_WIFI_PASSWORD")
        if password is None:
            password = getpass.getpass("Password for {}: ".format(args.ssid))
        # ascii() so an accent or emoji in the name survives the REPL.
        body = "SSID = {}\nPASSWORD = {}\n".format(ascii(args.ssid), ascii(password))
        script = (
            "with open({!r}, 'w') as f:\n"
            "    n = f.write({})\n"
            "print('WIFI', 'SAVED')\n".format(DEST, ascii(body))
        )
        expect = "WIFI SAVED"

    s = mpy_repl.open_port(detect.pick_port(args.port))
    try:
        time.sleep(0.3)
        mpy_repl.interrupt_to_repl(s)
        _run(s, script, expect)
        mpy_repl.repl_reset(s)
    finally:
        s.close()
    print("forgotten" if args.forget else "saved; the Cardputer is restarting and will connect to " + args.ssid)
    return 0


if __name__ == "__main__":
    sys.exit(main())
