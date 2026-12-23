#!/usr/bin/env python3
"""Add or remove the buddy hooks in a Claude Code settings file.

Only needed when the skill was installed WITHOUT the plugin (`npx skills
add`, or a copy): the plugin brings the same hooks in hooks/hooks.json.

    python3 install_hooks.py                 # ~/.claude/settings.json
    python3 install_hooks.py --uninstall
    python3 install_hooks.py --settings path/to/settings.json

The hook script is copied to ~/.claude-buddy/, so moving or updating the
skill does not break it. Only entries that run buddy_hook.py are touched;
every other setting and hook is kept, and a backup is written first.
"""

import argparse
import json
import shutil
import sys
import time
from pathlib import Path

SOURCE = Path(__file__).resolve().with_name("buddy_hook.py")
HOME = Path.home() / ".claude-buddy"
MARK = "buddy_hook.py"
STATUS_EVENTS = ("SessionStart", "SessionEnd", "UserPromptSubmit", "PreToolUse", "PostToolUse", "Stop", "Notification")
# The test keeps the hook free when no bridge is running: no Python start.
COMMAND = '[ -S "$HOME/.claude-buddy/bridge.sock" ] || exit 0; exec python3 "$HOME/.claude-buddy/buddy_hook.py"'


def hook_groups(command):
    """{event: [group]} for the buddy; also the content of hooks/hooks.json."""
    out = {}
    for ev in STATUS_EVENTS:
        group = {"hooks": [{"type": "command", "command": command, "async": True}]}
        if ev in ("PreToolUse", "PostToolUse"):
            group = {"matcher": "*", **group}
        out[ev] = [group]
    out["PermissionRequest"] = [{"matcher": "*", "hooks": [{"type": "command", "command": command, "timeout": 120}]}]
    return out


def strip(hooks):
    """hooks without the buddy's own entries."""
    out = {}
    for event, groups in hooks.items():
        kept = []
        for g in groups or []:
            hs = [h for h in g.get("hooks", []) if MARK not in str(h.get("command", ""))]
            if hs:
                kept.append({**g, "hooks": hs})
        if kept:
            out[event] = kept
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--settings", default=str(Path.home() / ".claude" / "settings.json"))
    ap.add_argument("--uninstall", action="store_true")
    args = ap.parse_args()

    path = Path(args.settings).expanduser()
    data = {}
    if path.exists():
        data = json.loads(path.read_text() or "{}")
        backup = path.with_name(path.name + ".bak-" + time.strftime("%Y%m%d-%H%M%S"))
        shutil.copy2(path, backup)
        print("backup:", backup)

    hooks = strip(data.get("hooks") or {})
    if not args.uninstall:
        HOME.mkdir(mode=0o700, exist_ok=True)
        shutil.copy2(SOURCE, HOME / MARK)
        for ev, groups in hook_groups(COMMAND).items():
            hooks.setdefault(ev, []).extend(groups)
    if hooks:
        data["hooks"] = hooks
    else:
        data.pop("hooks", None)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n")
    print(("removed buddy hooks from " if args.uninstall else "installed buddy hooks in ") + str(path))


if __name__ == "__main__":
    sys.exit(main())
