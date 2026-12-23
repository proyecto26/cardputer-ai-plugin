# Modified by Proyecto 26 (2026) from the Apache-2.0 "m5stack" bundle; see NOTICE.
"""Connect to your WiFi network on boot.

The network name and password are read from ``/flash/wifi_secrets.py``
on the device (two lines: ``SSID = "..."`` and ``PASSWORD = "..."``).
The setup skill's ``set_wifi.py`` writes that file straight to the
device, so the password never sits in this repository. Without it,
``SSID`` is empty and the launcher skips WiFi.

2.4 GHz only: the ESP32-S3 has no 5 GHz radio.

The module deliberately does NOT touch NVS. UIFlow's startup reads
WiFi creds from NVS keys (``ssid0``, ``pswd0``, ``net_mode``, etc.);
``boot_option=2`` bypasses UIFlow's launcher, so doing the connect in
plain Python from our own ``main.py`` is the deterministic path.
"""

SSID = ""
PASSWORD = ""
try:
    from wifi_secrets import SSID, PASSWORD
except ImportError:
    pass

# How long to wait for an IP before giving up. On a fresh boot the WLAN
# chip needs a few seconds to scan and associate.
CONNECT_TIMEOUT_MS = 8000


def connect(timeout_ms=CONNECT_TIMEOUT_MS):
    """Try to connect to the saved WiFi. Returns a status dict.

    On success:
      {"ok": True, "ssid": <str>, "ip": <str>, "rssi": <int|None>,
       "elapsed_ms": <int>}

    On failure:
      {"ok": False, "ssid": <str>, "err": <str>, "elapsed_ms": <int>}

    Idempotent: if the STA is already connected (e.g. retried after
    a soft reboot that didn't drop the link), returns success
    immediately without re-connecting.
    """
    if not SSID:
        return {"ok": False, "ssid": "", "err": "no network saved", "elapsed_ms": 0}

    import network
    import time

    sta = network.WLAN(network.STA_IF)
    if not sta.active():
        sta.active(True)

    if sta.isconnected():
        info = sta.ifconfig()
        return {
            "ok": True,
            "ssid": SSID,
            "ip": info[0],
            "rssi": _safe_rssi(sta),
            "elapsed_ms": 0,
        }

    t0 = time.ticks_ms()
    try:
        sta.connect(SSID, PASSWORD)
    except Exception as e:
        return {
            "ok": False,
            "ssid": SSID,
            "err": "connect call failed: {}".format(e),
            "elapsed_ms": time.ticks_diff(time.ticks_ms(), t0),
        }

    while not sta.isconnected():
        if time.ticks_diff(time.ticks_ms(), t0) > timeout_ms:
            return {
                "ok": False,
                "ssid": SSID,
                "err": "no IP within {}ms".format(timeout_ms),
                "elapsed_ms": time.ticks_diff(time.ticks_ms(), t0),
            }
        time.sleep_ms(200)

    info = sta.ifconfig()
    return {
        "ok": True,
        "ssid": SSID,
        "ip": info[0],
        "rssi": _safe_rssi(sta),
        "elapsed_ms": time.ticks_diff(time.ticks_ms(), t0),
    }


def is_connected():
    """Lightweight query for code that wants to render a status pip
    without re-attempting the connect. Returns True iff the STA
    currently reports an active link."""
    try:
        import network
        return network.WLAN(network.STA_IF).isconnected()
    except Exception:
        return False


def _safe_rssi(sta):
    """``sta.status('rssi')`` is supported on most builds but not
    universally. Wrap so a missing implementation doesn't crash the
    caller."""
    try:
        return sta.status("rssi")
    except Exception:
        return None
