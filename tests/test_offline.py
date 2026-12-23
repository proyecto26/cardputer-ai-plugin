"""Tests that need no Cardputer, Bluetooth or Claude Code session."""

import ast
import asyncio
import json
import os
import subprocess
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SETUP, BUDDY = ROOT / "skills" / "cardputer-setup", ROOT / "skills" / "cardputer-buddy"
DEVICE = SETUP / "device"
sys.dont_write_bytecode = True
sys.path[:0] = [str(BUDDY / "scripts"), str(SETUP / "scripts")]

import buddy_bridge  # noqa: E402
import buddy_hook  # noqa: E402
import clw1  # noqa: E402
import gen_pet  # noqa: E402
import install_apps  # noqa: E402
import install_hooks  # noqa: E402

SECRET = "sk-very-secret"


def bridge(**kw):
    args = types.SimpleNamespace(approve=False, wait=1.0, win_after=180, owner=None, name=None, forget=False, no_ble=True)
    args.__dict__.update(kw)
    b = buddy_bridge.Bridge.__new__(buddy_bridge.Bridge)
    buddy_bridge._load_state = dict
    b.__init__(args)
    return b


class Clips(unittest.TestCase):
    def test_shipped_clips_match_the_generator_and_decode(self):
        for name, blob in gen_pet.build().items():
            self.assertEqual((DEVICE / f"pet_{name}.bin").read_bytes(), blob, name)
            clw1.decode(blob)

    def test_every_clip_the_device_plays_exists(self):
        for f in ("buddy_ui_cp.py", "apps/pet_gallery.py"):
            tree = ast.parse((DEVICE / f).read_text(encoding="utf-8"))
            for node in tree.body:
                if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") in ("_MODES", "CLIPS"):
                    names = [e.elts[0].value for e in node.value.elts] if node.targets[0].id == "CLIPS" else [
                        c.value for v in node.value.values for c in v.elts[0].elts]
                    self.assertTrue(names)
                    for n in names:
                        self.assertTrue((DEVICE / f"pet_{n}.bin").is_file(), n)


class Bundle(unittest.TestCase):
    def test_plan_ships_compiled_modules_instead_of_sources(self):
        dests = [d for _, d in install_apps._plan_uploads(str(DEVICE))]
        self.assertIn("/flash/sat_globe_app.mpy", dests)
        self.assertNotIn("/flash/sat_globe_app.py", dests)
        self.assertIn("/flash/pet_wave.bin", dests)
        self.assertIn("/flash/apps/claude_buddy.py", dests)
        self.assertEqual(len(dests), len(set(dests)))

    def test_buddy_resolves_inside_the_skill(self):
        self.assertEqual(Path(install_apps._DEFAULT_BUDDY_DIR).resolve(), DEVICE.resolve())

    def test_large_modules_are_precompiled(self):
        for f in list(DEVICE.glob("*.py")) + list(DEVICE.glob("apps/*.py")):
            if f.stat().st_size > 28_000:
                self.assertTrue(f.with_suffix(".mpy").is_file(), f"{f.name} is too large to compile on the board")

    def test_no_wifi_network_is_baked_in(self):
        src = (DEVICE / "wifi_setup.py").read_text(encoding="utf-8")
        self.assertIn('SSID = ""\nPASSWORD = ""\n', src)
        self.assertFalse((DEVICE / "wifi_secrets.py").exists())

    def test_sat_globe_maths(self):
        r = subprocess.run([sys.executable, "-B", str(ROOT / "tests" / "check_sat_globe.py")], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


class Privacy(unittest.TestCase):
    def test_status_updates_never_carry_the_command_or_prompt(self):
        async def go():
            b = bridge()
            ev = {"session_id": "s", "cwd": "/w/proj"}
            await b.on_hook({**ev, "hook_event_name": "UserPromptSubmit", "prompt": SECRET})
            for name in ("PreToolUse", "PostToolUse"):
                for tool, inp in (("Bash", {"command": f"TOKEN={SECRET} curl -H {SECRET} x"}),
                                  ("Bash", {"command": f"curl {SECRET}", "description": "Call the API"}),
                                  ("WebFetch", {"url": f"https://example.com/?k={SECRET}", "prompt": SECRET}),
                                  ("Grep", {"pattern": SECRET}), ("Write", {"file_path": "/a/b/c/d.py", "content": SECRET}),
                                  ("mcp__x__y", {"query": SECRET})):
                    await b.on_hook({**ev, "hook_event_name": name, "tool_name": tool, "tool_input": inp})
                    self.assertNotIn(SECRET, json.dumps(b.snapshot()), tool)
            self.assertEqual(b.snapshot()["project"], "proj")
        asyncio.run(go())

    def test_an_approval_shows_the_real_command(self):
        self.assertEqual(buddy_bridge.tool_hint("Bash", {"command": "rm -rf build", "description": "Tidy"}, full=True), "rm -rf build")

    def test_hook_drops_long_and_unused_fields(self):
        slim = buddy_hook._slim({"hook_event_name": "PostToolUse", "prompt": "p", "tool_response": {"x": 1},
                                 "tool_input": {"content": "x" * 10_000, "n": 3}})
        self.assertEqual(slim, {"hook_event_name": "PostToolUse", "tool_input": {"content": "x" * 300}})


class Modes(unittest.TestCase):
    def test_modes_follow_the_session(self):
        async def go():
            b = bridge()
            async def ev(name, **kw):
                await b.on_hook({"hook_event_name": name, "session_id": "s", **kw})
                return b.snapshot()["mode"]
            self.assertEqual(await ev("SessionStart"), "idle")
            self.assertEqual(await ev("UserPromptSubmit"), "work")
            self.assertEqual(await ev("Notification", notification_type="permission_prompt"), "attn")
            self.assertEqual(await ev("PreToolUse", tool_name="Read"), "work")
            self.assertEqual(await ev("Stop"), "done")
            await ev("UserPromptSubmit")
            b.sessions["s"]["turn_start"] = time.monotonic() - 500
            self.assertEqual(await ev("Stop"), "win")
        asyncio.run(go())

    def test_prompts_only_reach_the_device_with_approve(self):
        async def go():
            ev = {"session_id": "s", "tool_name": "Bash", "tool_input": {"command": "ls"}}
            b = bridge()
            b.connected.set()
            self.assertIsNone(await b.ask(ev, 1))
            b = bridge(approve=True)
            b.connected.set()
            task = asyncio.ensure_future(b.ask(ev, 1))
            await asyncio.sleep(0)
            pid = b.snapshot()["prompt"]["id"]
            b._on_device_line(json.dumps({"cmd": "permission", "id": "req_other", "decision": "once"}).encode())
            self.assertFalse(task.done())
            b._on_device_line(json.dumps({"cmd": "permission", "id": pid, "decision": "deny"}).encode())
            self.assertEqual(await task, "deny")
        asyncio.run(go())


@unittest.skipIf(os.name == "nt", "the bridge needs Unix sockets")
class Hooks(unittest.TestCase):
    def test_plugin_hooks_match_the_installer(self):
        shipped = json.loads((ROOT / "hooks" / "hooks.json").read_text())["hooks"]
        command = shipped["Stop"][0]["hooks"][0]["command"]
        self.assertIn("${CLAUDE_PLUGIN_ROOT}/skills/cardputer-buddy/scripts/buddy_hook.py", command)
        self.assertEqual(shipped, install_hooks.hook_groups(command))

    def test_install_then_uninstall_keeps_other_settings(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d, "settings.json")
            mine = {"model": "x", "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "say hi"}]}]}}
            path.write_text(json.dumps(mine))
            cmd = [sys.executable, "-B", str(BUDDY / "scripts" / "install_hooks.py"), "--settings", str(path)]
            env = {**os.environ, "HOME": d}
            for _ in range(2):  # installing twice must not duplicate
                subprocess.run(cmd, check=True, capture_output=True, env=env)
            data = json.loads(path.read_text())
            self.assertEqual(len(data["hooks"]["Stop"]), 2)
            self.assertTrue(Path(d, ".claude-buddy", "buddy_hook.py").is_file())
            subprocess.run(cmd + ["--uninstall"], check=True, capture_output=True, env=env)
            self.assertEqual(json.loads(path.read_text()), mine)

    def test_hook_to_bridge_round_trip(self):
        # A short path: Unix socket names are limited to ~100 characters.
        with tempfile.TemporaryDirectory(dir="/tmp") as d:
            home = Path(d, ".claude-buddy")
            env = {**os.environ, "HOME": d, "CLAUDE_BUDDY_HOME": str(home), "CLAUDE_PLUGIN_ROOT": str(ROOT)}
            command = json.loads((ROOT / "hooks" / "hooks.json").read_text())["hooks"]["Stop"][0]["hooks"][0]["command"]

            def hook(**ev):
                r = subprocess.run(["sh", "-c", command], input=json.dumps({"session_id": "s", **ev}), env=env,
                                   capture_output=True, text=True, timeout=10)
                self.assertEqual((r.returncode, r.stdout), (0, ""), r.stderr)

            def buddy(*a):
                return subprocess.run([sys.executable, "-B", str(BUDDY / "scripts" / "buddy.py"), *a], env=env,
                                      capture_output=True, text=True, timeout=10)

            hook(hook_event_name="Stop")  # no bridge: silent and harmless
            self.assertEqual(buddy("status").returncode, 1)
            run = [sys.executable, "-B", str(BUDDY / "scripts" / "buddy_bridge.py"), "--no-ble"]
            proc = subprocess.Popen(run, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                deadline = time.time() + 10
                while not (home / "bridge.sock").exists() and time.time() < deadline:
                    time.sleep(0.05)
                hook(hook_event_name="UserPromptSubmit", cwd="/x/demo")
                hook(hook_event_name="PermissionRequest", tool_name="Bash", tool_input={"command": "ls"})
                self.assertIn("mode work, 1 running of 1", buddy("status").stdout)
                second = subprocess.run(run, env=env, capture_output=True, text=True, timeout=10)
                self.assertIn("already running", second.stderr)
                self.assertEqual(home.stat().st_mode & 0o777, 0o700)
            finally:
                proc.terminate()
                proc.wait(10)
            self.assertFalse((home / "bridge.sock").exists())


if __name__ == "__main__":
    unittest.main()
