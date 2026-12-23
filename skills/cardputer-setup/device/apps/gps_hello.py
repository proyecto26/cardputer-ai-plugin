"""GPS hello — live readout from the Cap LoRa-1262's GNSS receiver.

Uses the ``GPSCap`` driver that ships frozen in UIFlow 2.0 for the
Cardputer-Adv, so nothing extra needs to be installed. The LoRa radio
on the same cap is never touched here: this app only listens to
satellites and transmits nothing.

A first fix needs open sky and can take a few minutes from cold.
Until then the receiver reports zero satellites and quality 0, which
the screen shows as "searching".

Same conventions as the rest of the bundle: 20 px header, orange
hairline, hint strip, Q / ESC exits through ``machine.reset()``.
"""

import time

import M5
import machine
from hardware import MatrixKeyboard

_BLACK = 0x000000
_ORANGE = 0xCC785C
_CREAM = 0xF0EEE6
_DARK = 0x1F1F1F
_GRAY_MID = 0x777777
_GREEN = 0x6FCF73
_RED = 0xE0605A

_LCD = M5.Lcd
_W = 240
_H = 135

_REFRESH_MS = 1000
_ROW_Y0 = 26
_ROW_H = 15
_LABEL_X = 8
_VALUE_X = 78


def _set_font():
    try:
        _LCD.setFont(_LCD.FONTS.DejaVu9)
    except Exception as e:
        print("gps: setFont fallback:", e)


def _draw_chrome():
    _LCD.fillScreen(_BLACK)
    _LCD.fillRect(0, 0, _W, 20, _DARK)
    _LCD.fillRect(0, 20, _W, 1, _ORANGE)
    _LCD.setTextSize(1)
    _LCD.setTextColor(_ORANGE, _DARK)
    _LCD.drawString("GPS hello", 6, 5)
    _LCD.fillRect(0, _H - 18, _W, 18, _DARK)
    _LCD.setTextColor(_GRAY_MID, _DARK)
    hint = "Q/ESC  back to menu"
    _LCD.drawString(hint, (_W - _LCD.textWidth(hint)) // 2, _H - 14)


def _draw_status(text, color):
    _LCD.fillRect(100, 0, _W - 100, 20, _DARK)
    _LCD.setTextSize(1)
    _LCD.setTextColor(color, _DARK)
    _LCD.drawString(text, _W - 6 - _LCD.textWidth(text), 5)


def _draw_row(i, label, value):
    y = _ROW_Y0 + i * _ROW_H
    _LCD.fillRect(0, y, _W, _ROW_H, _BLACK)
    _LCD.setTextSize(1)
    _LCD.setTextColor(_GRAY_MID, _BLACK)
    _LCD.drawString(label, _LABEL_X, y + 2)
    _LCD.setTextColor(_CREAM, _BLACK)
    _LCD.drawString(value, _VALUE_X, y + 2)


def _message(line1, line2=""):
    _LCD.fillRect(0, 21, _W, _H - 39, _BLACK)
    _LCD.setTextSize(1)
    _LCD.setTextColor(_CREAM, _BLACK)
    _LCD.drawString(line1, (_W - _LCD.textWidth(line1)) // 2, 52)
    if line2:
        _LCD.setTextColor(_GRAY_MID, _BLACK)
        _LCD.drawString(line2[:38], (_W - _LCD.textWidth(line2[:38])) // 2, 72)


def _safe(fn, default="?"):
    try:
        return fn()
    except Exception as e:
        print("gps: read warning:", e)
        return default


def _join(parts, sep):
    if isinstance(parts, (list, tuple)):
        return sep.join(str(p) for p in parts)
    return str(parts)


def _has_fix(quality, sats):
    try:
        return int(quality) > 0 and int(sats) > 0
    except Exception:
        return False


def _is_exit(k):
    if k is None:
        return False
    if isinstance(k, int):
        if k == 0x1B:
            return True
        if 0x20 <= k <= 0x7E:
            k = chr(k)
        else:
            return False
    if isinstance(k, str) and k:
        return k.lower() == "q"
    return False


def _paint(gps):
    sats = _safe(gps.get_satellite_num)
    quality = _safe(gps.get_pos_quality)
    fix = _has_fix(quality, sats)
    if fix:
        _draw_status("FIX", _GREEN)
    else:
        _draw_status("searching", _ORANGE)
    _draw_row(0, "Satellites", "{}   quality {}".format(sats, quality))
    _draw_row(1, "Latitude", str(_safe(gps.get_latitude)) if fix else "--")
    _draw_row(2, "Longitude", str(_safe(gps.get_longitude)) if fix else "--")
    _draw_row(3, "Altitude", "{} m".format(_safe(gps.get_altitude)) if fix else "--")
    _draw_row(
        4,
        "UTC",
        "{}  {}".format(
            _join(_safe(gps.get_gps_time, []), ":"),
            _join(_safe(gps.get_gps_date, []), "/"),
        ),
    )
    _draw_row(5, "Antenna", str(_safe(gps.get_antenna_state)))


def run():
    _set_font()
    _draw_chrome()

    kb = MatrixKeyboard()
    time.sleep_ms(400)

    gps = None
    try:
        try:
            from cap import GPSCap
            gps = GPSCap()
        except Exception as e:
            print("gps: init failed:", e)
            _draw_status("no GPS", _RED)
            _message("GPS cap not found", str(e))

        last = time.ticks_add(time.ticks_ms(), -_REFRESH_MS)
        while True:
            kb.tick()
            if _is_exit(kb.get_key()):
                return
            now = time.ticks_ms()
            if gps is not None and time.ticks_diff(now, last) >= _REFRESH_MS:
                last = now
                _paint(gps)
            time.sleep_ms(40)
    finally:
        if gps is not None:
            try:
                gps.deinit()
            except Exception as e:
                print("gps: deinit warning:", e)
        try:
            _LCD.fillScreen(_BLACK)
        except Exception as e:
            print("gps: clear warning:", e)
        time.sleep_ms(200)
        machine.reset()


run()
