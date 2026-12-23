---
name: cardputer-buddy
description: Connect Claude Code to a Cardputer over Bluetooth so a small animated pet shows what the session is doing (working, needs you, done), with sounds, and optionally lets the user answer permission prompts with Y / N on the device. Use when the user says "start / stop the buddy", "pair the Cardputer with Claude", "is the buddy connected?", "notify me on the Cardputer", "approve from the Cardputer", "show the animations", or wants to change the pet's art, and when Claude Desktop's Hardware Buddy menu is missing. If the apps are not on the device yet, use cardputer-setup first.
---

# Cardputer buddy

```
Claude Code hooks -> buddy_hook.py -> Unix socket -> buddy_bridge.py -> Bluetooth -> Claude Buddy app
```

macOS and Linux. Needs [uv](https://docs.astral.sh/uv/), which downloads the Bluetooth library the
first time. Run the commands from this skill's `scripts/` folder:

```bash
python3 buddy.py start      # --owner NAME, --win-after SECONDS, --approve, --forget
python3 buddy.py pair       # once, by USB, before using --approve
python3 buddy.py status
python3 buddy.py demo       # shows each mode for a few seconds
python3 buddy.py logs
python3 buddy.py stop
```

## Start it

1. Ask the user to open **claude buddy** in the Cardputer's menu. It shows `Claude_XXXXXX`.
2. Run `python3 buddy.py start`. The first time, macOS asks to let the terminal use Bluetooth; the
   user has to accept, and then you start it again.
3. Run `python3 buddy.py demo` and ask whether the pet reacted.

The bridge remembers the first device it connects to and ignores others. With several Cardputers
nearby pass `--name Claude_XXXXXX`; to change device use `--forget`. It runs in the background until
`stop` or a restart of the computer, and reconnects by itself.

## Hooks

The plugin already includes the hooks (`hooks/hooks.json`), so there is nothing to install. They end
immediately when the bridge is not running. Sessions that were open before the plugin was installed
need a restart.

If the skill was installed **without** the plugin (`npx skills add` or a copy), the hooks go into the
user's `~/.claude/settings.json`. Explain that and ask first, then run `python3 install_hooks.py`
(`--uninstall` reverts it; a backup is written next to the file). Do not do both: every event would be
sent twice.

## What the user sees

| Mode | When | Pet |
|---|---|---|
| IDLE | nothing running | stands, waves now and then |
| WORKING | a turn is running | typing, lifting |
| NEEDS YOU | Claude Code waits for an answer | waving, with a sound |
| DONE! | the turn ended | party, dance |
| WINNER! | the turn took 3 minutes or more (`--win-after`) | race car, flag |

## Answering permission prompts

Off by default. To turn it on, once per Cardputer:

1. Connect it by USB and run `python3 buddy.py pair`. It stores a shared key on both sides.
2. `python3 buddy.py stop`, open **claude buddy** again, and `python3 buddy.py start --approve`.

Each permission prompt then takes over the Cardputer's screen, where Y allows it once and N denies it.
Without an answer in 30 s (`--wait`, up to 110) the normal prompt appears in the terminal. It has no
effect in sessions that skip permissions, because Claude Code never asks there.

- **Only what fits is approved there.** Long calls, several lines, or unusual characters go straight to
  the terminal, and the device refuses Y for anything it had to cut.
- **Answers are signed** with the shared key, together with the text that was on the screen, so another
  device cannot answer. The log says `wrong signature` when the keys differ: run `pair` again.
- **The link is still not encrypted**, a limit of UIFlow's firmware. Tell the user before turning this
  on: with `--approve` the full command travels over the air and someone nearby could read it. Without
  it, only tool names, short file paths, command descriptions, program names, the project folder name
  and token counts are sent; never prompts, command lines or file contents.
- The key is stored in plain text on the device, so whoever has the Cardputer can answer. Run `pair`
  again if it was lost, which makes the old key useless.

## Change the pet

`uv run gen_clips.py ART_DIR` converts the user's own GIFs, alpha videos or animated SVGs into
`custom_*.bin` clips; the instructions are at the top of the script. Copy them to `/flash/` and they
replace the bundled pet clip by clip. **Pet Gallery** on the device shows them all. Only use art the
user has the right to use, and never add someone else's characters to a public repository. The bundled
pet is drawn by `gen_pet.py`.

## When something fails

- **"Still looking for the Cardputer":** is the app open and showing its name? Is something else
  connected to it (Claude Desktop, another computer)? Check `logs`.
- **It connects but nothing moves:** run `demo`. If that works, the hooks are missing in this session;
  restart Claude Code.
- **Bluetooth permission on macOS:** System Settings > Privacy & Security > Bluetooth, for the app that
  runs the terminal.

The message format is in `references/protocol.md`, and the BLE lessons in
`references/ble_on_micropython.md`.
