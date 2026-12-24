# Cardputer AI Plugin

[![License: Apache-2.0](https://img.shields.io/badge/License-Apache_2.0-yellow.svg)](LICENSE)
[![Claude Code](https://img.shields.io/badge/Claude_Code-Plugin-blueviolet)](https://code.claude.com/docs/en/plugins)
[![Agent Plugins](https://img.shields.io/badge/Agent_Plugins-1.0-blue)](https://agent-plugins.org/)
[![Python](https://img.shields.io/badge/Python-3.10%2B_%7C_uv-informational)](https://docs.astral.sh/uv/)

**Set up an M5Stack Cardputer from your AI agent, and turn it into a buddy for Claude Code.** Plug it
in, ask your agent to install it, and a small pet on the Cardputer shows what your session is doing:
typing while Claude works, waving when it needs you, and celebrating when it is done.

![The pet's animations](docs/pet.gif)

---

## Quick Start

### Installation

#### Option 1: Claude Code plugin (recommended)

```bash
/plugin marketplace add proyecto26/cardputer-ai-plugin
/plugin install cardputer-ai-plugin
```

This is the only option that also installs the hooks that feed the buddy.

#### Option 2: Skills CLI (any agent: Claude Code, Codex, Cursor, Copilot CLI, ...)

```bash
npx skills add proyecto26/cardputer-ai-plugin
```

#### Option 3: Clone and copy

```bash
git clone https://github.com/proyecto26/cardputer-ai-plugin.git
cp -r cardputer-ai-plugin/skills/* ~/.claude/skills/
```

Keep the three skills together: they use each other's files.

### Requirements

- An M5Stack **Cardputer-Adv** and a USB-C data cable.
- Python 3.10+ and [uv](https://docs.astral.sh/uv/).
- For the buddy: Claude Code on macOS or Linux, with Bluetooth.

### First run

Ask your agent:

> *"Install the buddy on my Cardputer"*

> *"Start the buddy"*

Or call the skills directly:

| Command | What it does |
|---|---|
| `/cardputer-ai-plugin:cardputer-setup` | Flash the firmware, install or update the apps, save your WiFi |
| `/cardputer-ai-plugin:cardputer-buddy` | Start, stop and check the link with Claude Code |
| `/cardputer-ai-plugin:cardputer-apps` | Write, upload and debug your own apps |

> [!WARNING]
> Flashing the firmware erases everything on the device. If yours already runs UIFlow 2.0, the agent
> can install only the apps, which keeps your files.

---

## Features

| | |
|---|---|
| **Claude Buddy** | Working, needs you, done and winner modes, with animations and sounds, across all your open sessions. |
| **Approve from the device** | Optional: answer permission prompts with Y / N on the Cardputer's keyboard, with signed answers. |
| **More apps** | GPS Hello, Snake, a keyboard and screen demo, and a gallery of the animations. |
| **Your own pet** | Convert your GIFs, videos or animated SVGs into clips that replace the bundled ones. |
| **Your own apps** | One tool to upload, run and read logs over USB, plus notes on the limits of the hardware. |

**Another app to try:** [Sat Globe](https://github.com/proyecto26/cardputer-sat-globe) shows the GPS satellites you receive and the ISS around a
rotating globe. It needs the Cap LoRa-1262 and has its own install steps.

## How it works

```
Claude Code ── hooks ──> buddy_hook.py ── Unix socket ──> buddy_bridge.py ── Bluetooth LE ──> Cardputer
```

The scripts also work without an agent. From a clone:

```bash
# device
uv run  skills/cardputer-setup/scripts/onboard.py --apps buddy                # flash + install (erases it)
python3 skills/cardputer-setup/scripts/onboard.py --skip-flash --apps buddy   # only the apps
python3 skills/cardputer-setup/scripts/set_wifi.py --ssid "My network"

# buddy
python3 skills/cardputer-buddy/scripts/buddy.py start
python3 skills/cardputer-buddy/scripts/buddy.py demo
python3 skills/cardputer-buddy/scripts/buddy.py pair                          # by USB, to use start --approve
python3 skills/cardputer-buddy/scripts/buddy.py stop

# your apps
uv run skills/cardputer-apps/scripts/cardputer.py push my_app.py
uv run skills/cardputer-apps/scripts/cardputer.py log
```

## Platform support

| | macOS | Linux | Windows |
|---|---|---|---|
| Set up the device, write apps | tested | expected to work | expected to work |
| Claude Code buddy | tested | expected to work | no |

Only the Cardputer-Adv has been tested. The original Cardputer needs `--variant cardputer`.

## Security and privacy

- **The Bluetooth link is not encrypted.** UIFlow's firmware has no pairing. By default only tool names,
  short file paths, command descriptions, program names, the project folder name and token counts are
  sent; never your prompts, command lines or file contents.
- **Approvals are off by default.** They need a key shared once over USB (`buddy.py pair`): the device
  signs each answer with the text it showed, and anything that does not fit on its screen is left to
  the terminal. With `--approve` the full command does travel over the air, readable by someone nearby.
- **WiFi passwords** go straight to the device and are stored there in plain text. They are never written
  to your computer.
- The hooks do nothing unless you started the bridge, and it only listens on a socket that belongs to
  your user.

## Project structure

```
cardputer-ai-plugin/
├── plugin.json                    # Agent Plugins 1.0 manifest (Cursor, Copilot CLI)
├── .claude-plugin/                # Claude Code plugin + marketplace manifests
├── .codex-plugin/plugin.json      # OpenAI Codex manifest
├── .agents/plugins/marketplace.json
├── hooks/hooks.json               # Claude Code events -> buddy
├── skills/
│   ├── cardputer-setup/           # flash, install, WiFi
│   │   ├── scripts/
│   │   └── device/                # what runs on the Cardputer
│   ├── cardputer-buddy/           # bridge, hook, pet generator
│   └── cardputer-apps/            # USB tool and precompiler
├── tests/                         # offline tests (no device needed)
└── scripts/                       # test.sh, check-manifests.sh
```

## Development

```bash
bash scripts/test.sh               # offline tests, precompiled modules up to date
bash scripts/check-manifests.sh    # manifests, privacy scan, claude plugin validate, schema
```

After changing a module in `skills/cardputer-setup/device/` that has a `.mpy` next to it, run
`uv run skills/cardputer-apps/scripts/build_mpy.py --bundle`, and after changing the pet run
`python3 skills/cardputer-buddy/scripts/gen_pet.py`.

---

## 🌟 Star History

[![Star History Chart](https://api.star-history.com/svg?repos=proyecto26/cardputer-ai-plugin&type=Date)](https://star-history.com/#proyecto26/cardputer-ai-plugin&Date)

## 💜 Sponsors

This project is free and open source. Sponsors help keep it maintained and growing.

[**Become a Sponsor**](https://github.com/sponsors/proyecto26) | [Sponsorship Program](https://proyecto26.com/sponsors/)

## 🤝 Contribution

When contributing to this repository, please first discuss the change you wish to make via issue,
email, or any other method with the owners of this repository before making a change.

Contributions are what make the open-source community such an amazing place to learn, inspire, and create. Any contributions you make are **greatly appreciated** ❤️.

You can learn more about how you can contribute to this project in the [contribution guide](https://github.com/proyecto26/.github/blob/master/CONTRIBUTING.md).

## ⚖️ License

[Apache License 2.0](./LICENSE). See [`NOTICE`](./NOTICE) and [`THIRD_PARTY_NOTICES.md`](./THIRD_PARTY_NOTICES.md).

This is an unofficial project, not affiliated with or endorsed by Anthropic or M5Stack. "Claude" is a
trademark of Anthropic, and "M5Stack" and "Cardputer" belong to M5Stack. The pet is original art;
Anthropic's Clawd mascot is not included.

## 👍 Credits

- [moremas/build-with-claude](https://github.com/moremas/build-with-claude) — the original installer, launcher and Claude Buddy app
- [UIFlow 2.0](https://github.com/m5stack/uiflow-micropython) — M5Stack's MicroPython firmware
- [bleak](https://github.com/hbldh/bleak), [pyserial](https://github.com/pyserial/pyserial) and [esptool](https://github.com/espressif/esptool)
- [Open Notify](http://open-notify.org/) — ISS position

## Happy vibe coding 💯
Made with ❤️ by [Proyecto 26](https://proyecto26.com) - Changing the world with small contributions.

One hand can accomplish great things, but many can take you into space and beyond! 🌌

Together we do more, together we are more ❤️ <img width="150px" src="https://avatars0.githubusercontent.com/u/28855608?s=200&v=4" align="right">
