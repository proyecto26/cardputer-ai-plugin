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

    def test_program_name_never_leaks_part_of_an_assignment(self):
        for cmd, want in ((f'KEY="{SECRET} two" /usr/bin/curl x', "curl"), (f'KEY="{SECRET} two', ""), (f"'{SECRET} x' y", ""),
                          (f"$(echo {SECRET})", ""), ("git push", "git"), ("", "")):
            self.assertEqual(buddy_bridge._program(cmd), want, cmd)

    def test_hook_drops_long_and_unused_fields(self):
        slim = buddy_hook._slim({"hook_event_name": "PostToolUse", "prompt": "p", "tool_response": {"x": 1},
                                 "tool_input": {"content": "x" * 10_000, "n": 3}})
        self.assertEqual(slim, {"hook_event_name": "PostToolUse", "tool_input": {"content": "x" * 300}})

    def test_hook_passes_a_permission_request_whole_or_not_at_all(self):
        ev = {"hook_event_name": "PermissionRequest", "tool_input": {"command": "x" * 500, "n": 3}}
        self.assertEqual(buddy_hook._slim(ev), ev)
        ev["tool_input"]["command"] *= 10
        self.assertNotIn("tool_input", buddy_hook._slim(ev))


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


class Approvals(unittest.TestCase):
    EV = {"session_id": "s", "tool_name": "Bash", "tool_input": {"command": "rm -rf build", "description": "Tidy"}}

    def setUp(self):
        time.ticks_ms = lambda: self.now  # the MicroPython clock
        time.ticks_diff = lambda a, b: a - b
        time.ticks_add = lambda a, b: a + b
        self.now = 1000

    def device(self, key):
        """The Cardputer's real protocol and prompt logic, without a screen."""
        lcd = types.SimpleNamespace(textWidth=lambda t: 7 * len(t), drawString=lambda t, x, y: self.drawn.append(t),
                                    FONTS=types.SimpleNamespace(DejaVu9=0, DejaVu12=0, DejaVu18=0))
        for n in ("fillScreen", "fillRect", "setFont", "setTextSize", "setTextColor"):
            setattr(lcd, n, lambda *a: None)
        self.drawn = []
        sys.modules["M5"] = types.SimpleNamespace(Lcd=lcd)
        sys.modules["pet"] = None
        sys.path.insert(0, str(DEVICE))
        import buddy_protocol
        import buddy_ui_cp
        buddy_ui_cp._LCD = lcd  # the module is imported only once
        ui = buddy_ui_cp.BuddyUI()
        ui.set_connection("encrypted")
        self.sent = []
        ble = types.SimpleNamespace(send_line=lambda b: self.sent.append(b) or True)
        state = types.SimpleNamespace(record_decision=lambda d: None)
        proto = buddy_protocol.BuddyProtocol(state, ui, None, ble, dict)
        proto._key = key
        return proto, ui

    def ready(self, key=b"k" * 32, **kw):
        b = bridge(approve=True, **kw)
        b.key = key
        b.connected.set()
        return b

    def test_only_with_approve_and_a_key(self):
        async def go():
            b = self.ready()
            b.args.approve = False
            self.assertIsNone(await b.ask(self.EV, 1))
            self.assertIsNone(await self.ready(key=None).ask(self.EV, 1))
        asyncio.run(go())

    def test_the_device_signs_what_it_showed(self):
        async def go():
            for device_key, want in ((b"k" * 32, "once"), (b"x" * 32, None), (None, None)):
                b = self.ready()
                proto, ui = self.device(device_key)
                task = asyncio.ensure_future(b.ask(self.EV, 0.05))
                await asyncio.sleep(0)
                proto.on_line(json.dumps(b.snapshot()).encode())
                self.assertFalse(proto.send_permission("once"))   # received, not drawn yet
                ui.tick()
                self.assertIn("rm -rf build", self.drawn)
                self.assertTrue(proto.send_permission("once"))    # too soon: refused
                self.assertEqual(self.sent, [])
                self.now += 1000
                proto.send_permission("once")
                b._on_device_line(self.sent[-1])
                self.assertEqual(await task, want)
                self.assertFalse(proto.send_permission("once"))   # answered: nothing left to press
        asyncio.run(go())

    def test_forged_answers_are_ignored(self):
        async def go():
            b = self.ready()
            task = asyncio.ensure_future(b.ask(self.EV, 0.05))
            await asyncio.sleep(0)
            p = b.snapshot()["prompt"]
            good = {"cmd": "permission", "id": p["id"], "decision": "once"}
            for bad in (good, {**good, "mac": 5}, {**good, "mac": "é"}, {**good, "id": ["x"]}, ["x"],
                        {**good, "mac": buddy_bridge.sign(b.key, p["id"], "deny", p["tool"], p["hint"])},
                        {**good, "mac": buddy_bridge.sign(b.key, p["id"], "once", p["tool"], "ls")}):
                b._on_device_line(json.dumps(bad).encode())
                self.assertFalse(task.done(), bad)
            self.assertIsNone(await task)
        asyncio.run(go())

    def test_what_does_not_fit_cannot_be_approved(self):
        for inp in ({"command": "x" * 171}, {"command": "ls\nrm -rf /"}, {"command": "ls \u202e"}, None, {"command": ""}):
            self.assertIsNone(buddy_bridge.prompt_text("Bash", inp), inp)
        self.assertIn("dangerous", buddy_bridge.prompt_text("Bash", {"command": "ls", "dangerouslyDisableSandbox": True}))
        self.assertIn("/a/b/c/d/e.py", buddy_bridge.prompt_text("Bash", {"file_path": "/a/b/c/d/e.py"}))
        # The device decides by what it could draw, whoever sent it.
        proto, ui = self.device(b"k" * 32)
        proto.on_line(json.dumps({"total": 1, "prompt": {"id": "a", "tool": "Bash", "hint": "y" * 390}}).encode())
        ui.tick()
        self.now += 1000
        proto.send_permission("once")
        self.assertEqual(self.sent, [])
        proto.send_permission("deny")
        self.assertEqual(json.loads(self.sent[0])["decision"], "deny")

    def test_other_tools_show_every_argument(self):
        text = buddy_bridge.prompt_text("mcp__ssh__run", {"command": "ls", "description": "host: production"})
        self.assertIn("production", text)

    def test_nothing_paints_over_a_prompt(self):
        proto, ui = self.device(b"k" * 32)
        beat = {"total": 1, "prompt": {"id": "a", "tool": "Bash", "hint": "rm -rf build"}}
        proto.state.set_owner = proto.state.set_name = lambda v: None
        proto.state.name, proto.state.owner = "Buddy", "x"
        proto.on_line(json.dumps(beat).encode())
        ui.tick()
        self.now += 1000
        self.drawn.clear()
        for cmd in ({"cmd": "owner", "name": "Allow Read?"}, {"cmd": "name", "name": "fake"}):
            proto.on_line(json.dumps(cmd).encode())
            ui.tick()
        self.assertEqual(self.drawn, [])
        # An unpair request covers the prompt: Y no longer approves it, and
        # does not unpair either before the overlay has been read.
        self.sent.clear()
        proto.on_line(b'{"cmd":"unpair"}')
        self.assertEqual(self.drawn, [])
        proto.confirm_unpair()
        self.assertFalse(proto.send_permission("once"))
        ui.tick()
        self.assertIn("UNPAIR REQUEST", self.drawn)
        proto.confirm_unpair()
        self.assertTrue(proto.unpair_pending())
        # Cancelling brings the prompt back, to be read again.
        proto.cancel_unpair()
        self.assertIn("rm -rf build", self.drawn)
        self.assertFalse(ui.can_approve())
        self.now += 1000
        self.assertTrue(ui.can_approve())

    def test_a_drawing_error_never_leaves_an_approvable_prompt(self):
        self.device(None)  # makes the device's modules importable
        import buddy_ui_cp
        beat = {"total": 1, "prompt": {"id": "a", "tool": "Bash", "hint": "rm -rf build"}}
        for broken in ("Allow Bash?", "rm -rf build", "N deny"):
            proto, ui = self.device(b"k" * 32)
            draw = buddy_ui_cp._LCD.drawString

            def fail(text, x, y):
                if text == broken:
                    raise MemoryError
                draw(text, x, y)
            buddy_ui_cp._LCD.drawString = fail
            proto.on_line(json.dumps(beat).encode())
            for _ in range(3):
                try:
                    ui.tick()
                except MemoryError:
                    ui.drawing_failed()
                self.now += 1000
                proto.send_permission("once")
            self.assertEqual(self.sent, [], broken)
            buddy_ui_cp._LCD.drawString = draw  # it recovers by itself
            ui.tick()
            self.now += 1000
            proto.send_permission("once")
            self.assertEqual(json.loads(self.sent[0])["decision"], "once")

    def test_a_malformed_heartbeat_does_not_break_the_screen(self):
        proto, ui = self.device(None)
        for hb in ({"total": "x", "running": None, "tokens_today": [1], "msg": 5, "project": {}, "mode": ["work"]},
                   {"total": 1, "prompt": "x"}, {"total": 1, "prompt": {"id": 7}}, {"prompt": {"id": "a", "tool": 1, "hint": None}},
                   {"total": True, "waiting": -1, "tokens_today": 1 << 80}):
            proto.on_line(json.dumps(hb).encode())
            ui.tick()

    def ble(self):
        """The device's BLE class without a radio."""
        sys.modules.setdefault("bluetooth", types.SimpleNamespace(UUID=lambda x: x, FLAG_READ=1, FLAG_WRITE=2, FLAG_NOTIFY=4,
                                                                  FLAG_WRITE_NO_RESPONSE=8))
        sys.modules.setdefault("micropython", types.SimpleNamespace(const=lambda x: x, schedule=lambda f, a: f(a)))
        sys.path.insert(0, str(DEVICE))
        import buddy_ble
        b = buddy_ble.BuddyBLE.__new__(buddy_ble.BuddyBLE)
        b._rx_h, b._rx_buf, b._rx_skip, b._shutting_down = 1, bytearray(), False, False
        b._conn, b._tx_h, b._pairing_supported, b._tx, b._sending, b._tx_cut = 1, 2, False, [], False, False
        return b

    def test_lines_sent_at_the_same_time_do_not_mix(self):
        b, out = self.ble(), []

        def notify(conn, handle, data):
            out.append(bytes(data))
            if len(out) == 2:  # the callback interrupts the first line
                self.assertTrue(b.send_line(b"S" * 50))
        b._ble = types.SimpleNamespace(gatts_notify=notify)
        self.assertTrue(b.send_line(b"P" * 70))
        self.assertEqual(b"".join(out), b"P" * 70 + b"\n" + b"S" * 50 + b"\n")
        self.assertEqual((b._tx, b._sending), ([], False))

    def test_a_line_that_failed_half_way_does_not_spoil_the_next(self):
        b, out = self.ble(), []
        time.sleep_ms = lambda ms: None

        def notify(conn, handle, data):
            if len(out) == 1 and b"y" in data:
                raise OSError("no buffers")
            out.append(bytes(data))
        b._ble = types.SimpleNamespace(gatts_notify=notify)
        self.assertFalse(b.send_line(b"y" * 50))
        self.assertTrue(b.send_line(b"next"))
        self.assertEqual(b"".join(out).split(b"\n")[1], b"next")

    def test_an_endless_line_is_dropped(self):
        b = self.ble()
        import buddy_ble
        got, chunk = [], [b""]
        b._ble = types.SimpleNamespace(gatts_read=lambda h: chunk[0])
        b._on_line = got.append

        def write(data):
            chunk[0] = data
            b._irq(buddy_ble._IRQ_GATTS_WRITE, (0, 1))
        for _ in range(100):
            write(b"x" * 180)
            self.assertLess(len(b._rx_buf), 4500)
        write(b'tail"}\n{"a":1}\n')
        write(b'{"b":')
        write(b"2}\n")
        self.assertEqual(got, [b'{"a":1}', b'{"b":2}'])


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
