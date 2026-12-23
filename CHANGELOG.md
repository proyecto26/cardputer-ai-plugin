# Changelog

## 0.1.0 — 2026-12-23

First version, based on the Apache-2.0 [m5stack bundle](https://github.com/moremas/build-with-claude).

### Added
- `cardputer-setup`: flash UIFlow 2.0, install or refresh the app bundle, `set_wifi.py`.
- `cardputer-buddy`: Bluetooth bridge between Claude Code and the Claude Buddy app, with
  `buddy.py start / stop / status / demo / logs`, plugin hooks, and optional Y / N approvals signed with a key shared over USB (`buddy.py pair`).
- `cardputer-apps`: `cardputer.py` (list, push, pull, run, log, remove, reset) and `build_mpy.py`.
- Apps: Sat Globe (GPS satellites and the ISS around a globe), GPS Hello, Pet Gallery.
- An original animated pet, and `gen_clips.py` to use your own art instead.

### Changed from the original bundle
- Installing keeps the apps you added; `--clean` removes them.
- Uploads are confirmed by the device, swapped in when complete, and several times faster.
- No WiFi network is built in. Yours is saved only on the device.
- File push over Bluetooth stays disabled, and status messages carry no prompts or command lines.
- A permission prompt fills the screen, and only what is shown in full can be approved. Before, the
  text was cut to one line.
- Everything received over Bluetooth has a size limit and is checked before it is drawn.
