---
name: cardputer-apps
description: Write, upload, run and debug MicroPython apps for the M5Stack Cardputer-Adv on UIFlow 2.0 - screen layout, keyboard, sound, microSD, GPS / LoRa cap, WiFi and HTTP, memory limits and precompiling. Use when the user wants a new Cardputer app or game, asks to change one, to put a .py on the device, to read its logs or files, or reports cut-off text, MemoryError, ImportError, a frozen screen or an SD card that will not mount.
---

# Cardputer apps

One tool does everything over USB (run it from this skill's `scripts/` folder, with
[uv](https://docs.astral.sh/uv/)):

```bash
uv run cardputer.py ls                              # files and free space
uv run cardputer.py push my_app.py                  # -> /flash/apps/, shows up in the menu
uv run cardputer.py push helper.py --to /flash/     # a module that apps import
uv run cardputer.py pull /flash/apps/my_app.py
uv run cardputer.py run "import gc; print(gc.mem_free())"
uv run cardputer.py log --seconds 10                # print() output of the running app
uv run cardputer.py rm /flash/apps/my_app.py
```

Every command except `log` stops the app on screen and restarts the device at the end. With
`--no-reset` it stays at the REPL and **looks frozen** until `cardputer.py reset`; always finish with a
restart.

## Workflow

1. Look at the closest app in `../cardputer-setup/device/apps/`: `hello_cardputer.py` (keys, screen,
   sound), `snake.py` (game loop), `gps_hello.py` (serial hardware).
2. Test pure logic on the computer with `M5` and `machine` stubbed. Example of a large app with tests:
   https://github.com/proyecto26/cardputer-sat-globe (`tests/test_sat_globe.py`).
3. `push`, open the app on the device, and read `log` for tracebacks.
4. You cannot see the screen. Ask the user for a photo or a description before saying that a layout
   works.

`ls` before the first `push`, so that you do not overwrite an app of the user's with the same name.

## An app

A file in `/flash/apps/` that the launcher imports. It runs its own loop and exits with a restart,
which is the reliable way to give the memory and hardware back:

```python
import time
import M5, machine
from hardware import MatrixKeyboard

LCD = M5.Lcd

def run():
    kb = MatrixKeyboard()
    LCD.setFont(LCD.FONTS.DejaVu9)
    LCD.fillScreen(0x000000)
    LCD.setTextColor(0xFFFFFF, 0x000000)
    LCD.drawString("Hello! q = exit", 6, 6)
    try:
        while True:
            kb.tick()
            k = kb.get_key()
            if k in (ord("q"), 0x1B):
                break
            time.sleep_ms(30)
    finally:
        machine.reset()

run()
```

## Hardware facts (Cardputer-Adv, UIFlow 2.0, MicroPython 1.27)

- **Screen:** 240x135. `DejaVu9` is about 13 px tall: leave 14-15 px per line and keep the last one at
  `y <= 135 - 14`. Measure with `LCD.textWidth(text)` before drawing, and shorten what does not fit.
- **No flicker:** redraw only what changed, and draw text with a background colour instead of clearing
  first. There is no memory for a full-screen buffer while Bluetooth is on.
- **Keys:** `get_key()` returns an int or None. Arrows are the keys `;` (up) `.` (down) `,` (left)
  `/` (right); Enter is `0x0A`; Esc is `0x1B`.
- **Memory:** no PSRAM. A source file over about 25 KB fails on import with `MemoryError`, because the
  board compiles it. Move the code to `big_app.py`, run `uv run build_mpy.py big_app.py`, push
  `big_app.mpy` to `/flash/`, and leave `import big_app` as the only line of
  `/flash/apps/my_app.py`. Delete `big_app.py` from the device: the import prefers it.
- **Bluetooth and WiFi:** start Bluetooth first. WiFi first leaves too little memory for it.
- **HTTP:** plain `http://` where the API allows it; TLS needs a lot of memory. Use a non-blocking
  socket that the main loop polls, or the screen freezes during the request.
- **GPS (Cap LoRa-1262):** `machine.UART(1, baudrate=115200, tx=13, rx=15)`. The first fix takes
  minutes and needs open sky.
- **microSD:** FAT32 only. Cards up to 32 GB come that way; larger ones come as exFAT and do not mount.
  Before formatting one, list what is on it and check that it is not FAT32 already. With the LoRa cap attached,
  drive its chip select high first, because it shares the bus:

  ```python
  machine.Pin(5, machine.Pin.OUT, value=1)
  sd = machine.SDCard(slot=3, sck=40, miso=39, mosi=14, cs=12)
  os.mount(sd, "/sd")
  ```

- **Radio caps:** attach the antenna before transmitting, and use a frequency allowed in the user's
  country.
