---
name: cardputer-setup
description: Set up an M5Stack Cardputer or Cardputer-Adv over USB - flash UIFlow 2.0 firmware, install the buddy app bundle (launcher, Claude Buddy, Sat Globe, GPS, Snake), refresh those apps on a device that is already set up, or save a WiFi network on it. Use when the user plugs in a Cardputer or another M5Stack ESP32 board, says "install the buddy", "set up / provision / flash / reset my Cardputer", "same for this other one", "update the apps on it", "connect the Cardputer to my WiFi", or when the device is frozen, boot-loops or shows UIFlow's pairing screen. To run the Claude Code link afterwards use cardputer-buddy; to write new apps use cardputer-apps.
---

# Cardputer setup

Run the scripts from this skill's `scripts/` folder. They work on macOS, Linux and Windows with
Python 3.10+. [uv](https://docs.astral.sh/uv/) is recommended: it provides `esptool`. Without uv, use
`python3` and `onboard.py` offers to install `esptool` with pip. `pyserial` is bundled.

## Which command

| Situation | Command |
|---|---|
| New device, or one stuck in a boot loop | `uv run onboard.py --apps buddy` (**erases the device**) |
| Already runs UIFlow 2.0 or this launcher | `python3 onboard.py --skip-flash --apps buddy` |
| Update one file | `python3 install_apps.py --port PORT --src buddy --files main.py` |
| Save or forget WiFi | `python3 set_wifi.py --ssid "NAME"` / `--forget` |
| Something seems broken | `python3 smoke_test.py --port PORT` (I2C, screen, speaker, buttons) |

Find the port with `python3 detect.py`. If several boards are connected, ask which one; do not guess.

## Before flashing

Flashing writes a full image and **deletes every file on the device**, including the user's own apps
and saved WiFi. If the device already runs MicroPython:

1. List it: `uv run ../../cardputer-apps/scripts/cardputer.py ls`.
2. If something there is not part of this bundle, tell the user and copy it with `cardputer.py pull`.
3. Prefer `--skip-flash` unless the firmware itself is the problem.

The default firmware is `--variant cardputer-adv`. "Cardputer" without "Adv" is a different image, and
the wrong one boot-loops the board (recoverable: flash again with the right one). USB detection cannot
tell them apart, so ask when the user has not said which they own. Other boards need their own
`--variant`; the bundled apps are drawn for the Cardputer's 240x135 screen and keyboard.

## Running the full setup

It takes a few minutes and needs the user's hands once. Run it in the background with the output in a
log file, watch the log, and relay the prompts as they appear. In the foreground its button prompt
would only be seen after the command has given up.

A Cardputer enters download mode only by hand. Both buttons are on the back:

1. Press and hold **BtnG0**.
2. While holding it, tap **BtnRST**.
3. Keep holding BtnG0 for one more second, then let go. The screen is dark: that is download mode.

If it boots normally instead, BtnG0 was released too early; repeat. No software reset can replace this:
DTR and RTS are not wired on native USB. Do not unplug it while it flashes. If that happens, run the
command again: the chip's bootloader is in ROM and survives.

## What gets installed

- The launcher (`/flash/main.py`), its modules in `/flash/` and the apps in `/flash/apps/`.
- The NVS key `boot_option=2`, so UIFlow runs our `main.py` instead of its own launcher, whose
  background Bluetooth advertising breaks other BLE apps (see `references/uiflow2_nvs.md`).
- UIFlow's demo `helloworld.py` is removed. Apps the user added are kept, unless `--clean` is passed to
  `install_apps.py`, which deletes every app that is not in the bundle. Ask before using it.

Afterwards the device restarts into a menu: `;` and `.` move, Enter opens, and each app shows its own
exit key. To go back to UIFlow, delete `/flash/main.py` and restart.

## WiFi

`set_wifi.py` asks for the password without showing it. If you run it for the user, pass it in the
`CARDPUTER_WIFI_PASSWORD` environment variable, not as an argument, and do not write it to any file on
the computer. It is stored **in plain text** on the device: anyone who has the Cardputer can read it.
Only 2.4 GHz networks work. The buddy itself does not need WiFi; Sat Globe's ISS tracking does.

## When something fails

- **Port found but cannot be opened (Linux):** the user needs the `dialout` group (`uucp` on some
  distros), then to log in again.
- **The install stops with "the device did not answer":** restart it with BtnRST, wait for the menu and
  run the same command again. Files are replaced one by one when complete, so nothing is left half done.
- **Port busy:** another serial monitor or a running script has it. Close it; do not kill it blindly.
- **The screen is frozen after a script:** using the REPL stops the running app. Restart it with
  `cardputer.py reset` or the BtnRST button.
- **Lost connection while flashing:** esptool retries by itself. Leave the speeds as they are; faster
  ones fail on these boards.
- **Windows and an older board (Core2, Basic):** it needs WCH's CH9102 driver. Cardputers do not.

Board fingerprints are in `references/hardware_signatures.md`.
