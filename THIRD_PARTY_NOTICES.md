# Third-party software

| Package | Version | License | Where |
|---|---|---|---|
| [pyserial](https://github.com/pyserial/pyserial) | 3.5 | BSD-3-Clause | bundled in `skills/cardputer-setup/scripts/vendor/`, license text in [`LICENSE-pyserial.txt`](skills/cardputer-setup/scripts/vendor/LICENSE-pyserial.txt) |
| [m5stack bundle](https://github.com/moremas/build-with-claude) | 2026 | Apache-2.0 | base of this project, see [`NOTICE`](NOTICE) |

Downloaded when needed, not included in this repository:

| Package | License | Used for |
|---|---|---|
| [esptool](https://github.com/espressif/esptool) | GPL-2.0-or-later | flashing the firmware |
| [bleak](https://github.com/hbldh/bleak) | MIT | Bluetooth on the computer |
| [mpy-cross](https://pypi.org/project/mpy-cross/) | MIT | precompiling large modules |
| [Pillow](https://github.com/python-pillow/Pillow), [Playwright](https://github.com/microsoft/playwright-python) | MIT-CMU, Apache-2.0 | converting your own pet art |
| [UIFlow 2.0](https://github.com/m5stack/uiflow-micropython) firmware | see its repository | downloaded from M5Stack and written to the device |

Refresh procedure for the bundled pyserial: `skills/cardputer-setup/scripts/vendor/__init__.py`.
