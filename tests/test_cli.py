"""The command-line tool, against pretend boards and a real web server."""
import asyncio
import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
import unittest

import tests.test_phase8 as phase8
from tests.test_phase8 import ROOT

loader = importlib.machinery.SourceFileLoader("xmas", os.path.join(ROOT, "pi", "xmas"))
xmas = importlib.util.module_from_spec(importlib.util.spec_from_loader("xmas", loader))
loader.exec_module(xmas)


class Commands(phase8.Base):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        xmas.COOKIE = self.boards[0].root + "/none/cookie"
        self.ports = [s.sockets[0].getsockname()[1] for s in self.web]

    async def run_it(self, line, port=0):
        """(how it ended, what it printed)"""
        out = io.StringIO()

        def go():
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                try:
                    return xmas.main(["--server", "127.0.0.1:%d" % self.ports[port]] + line.split())
                except SystemExit as e:
                    return e.code
        return await asyncio.to_thread(go), out.getvalue()

    async def good(self, line):
        code, out = await self.run_it(line)
        self.assertEqual(code, 0, line + ": " + out)
        return out

    async def test_changes(self):
        names = [b.app.cfg["name"] for b in self.boards]
        one = self.boards[1].app
        out = await self.good("status")
        for n in names:
            self.assertIn(n, out)
        self.assertIn("%s (server)" % names[0], out)
        self.assertEqual(await self.good(""), out)
        await self.good("off")
        self.assertEqual([b.app.state.data["on"] for b in self.boards], [False] * len(self.boards))
        await self.good("on " + names[1].upper())
        self.assertEqual([b.app.state.data["on"] for b in self.boards][:2], [False, True])
        await self.good("pattern christmas tree " + names[1])
        self.assertEqual(one.state.data["pattern"], "tree")
        await self.good("pattern red_green " + one.id)
        await self.good("brightness 40% " + names[1])
        await self.good("speed 0 " + names[1])
        await self.good("colours red,#00FF88 " + names[1])
        s = one.state.current()
        self.assertEqual((s["pattern"], s["brightness"], s["speed"], s["colours"]), ("red_green", 40, 0, ["#ff0000", "#00ff88"]))
        await self.good("colour --solid blue " + names[1])
        self.assertEqual(one.state.data["pattern"], "solid")
        await self.good("id " + names[1])
        self.assertEqual(one.status(), "identify")
        self.assertIn(one.id, await self.good("show " + names[1]))
        self.assertEqual(json.loads(await self.good("status --json"))["me"], self.a.id)

    async def test_lists(self):
        self.a.fleet.set_groups([{"name": "Upstairs", "boards": [self.boards[1].app.id]}])
        self.assertIn("Upstairs: " + self.boards[1].app.cfg["name"], await self.good("groups"))
        await self.good("off upst")
        self.assertFalse(self.boards[1].app.state.data["on"])
        self.assertIn("No schedules", await self.good("schedule"))
        self.a.fleet.set_schedules([{"who": ["group:1"], "days": [0, 5], "start": {"at": "time", "min": 990},
                                     "end": {"at": "time", "min": 1380}, "look": {"pattern": "fire"}}])
        out = await self.good("schedule")
        for word in ("Upstairs", "16:30", "23:00", "Mon Sat", "Fire"):
            self.assertIn(word, out)
        await self.good("schedule off 1")
        self.assertFalse(self.a.fleet.shared.get("schedules")[0]["use"])
        await self.good("schedule on 1")
        self.assertTrue(self.a.fleet.shared.get("schedules")[0]["use"])
        self.assertIn("Quake flicker", await self.good("patterns"))
        await self.good("events")
        self.assertIn("no password", await self.good("login"))

    async def test_names(self):
        one = self.boards[1].app
        await self.good("name %s Hall" % one.id)
        self.assertEqual(one.cfg["name"], "Hall")
        await self.good("name hall Attic")
        self.assertEqual(one.cfg["name"], "Attic")
        code, out = await self.run_it("name attic " + self.a.cfg["name"])
        self.assertEqual((code, one.cfg["name"]), (1, "Attic"))
        self.assertIn("already used", out)
        self.assertNotEqual((await self.run_it("name attic Two Words"))[0], 0)      # it needs quotes
        self.assertEqual(await self.good("address"), "http://xmas-lights.local\n")
        await self.good("address http://My-Lights.local/")
        self.assertEqual(self.a.hostname(), "my-lights")
        self.assertEqual(await self.good("address"), "http://my-lights.local\n")
        self.assertNotEqual((await self.run_it("address my_lights"))[0], 0)

    async def test_server(self):
        one, names = self.boards[1].app, [b.app.cfg["name"] for b in self.boards]
        self.assertEqual(await self.good("server"), names[0] + "\n")
        self.assertIn("already", await self.good("server " + names[0]))
        self.assertIn(names[0] + " a client", await self.good("server " + names[1]))
        for _ in range(200):
            if one.fleet.is_server() and not self.a.fleet.is_server():
                break
            await asyncio.sleep(0.05)
        self.assertEqual((one.cfg["role"], self.a.cfg["role"]), ("server", "client"))

    async def test_wrong(self):
        for line, why in (("off nosuch", "There is:"), ("pattern nosuch", "There is:"), ("colours mud", "not a colour"),
                          ("brightness 0", "use 1 to 100"), ("brightness x", "invalid"), ("schedule on 9", "by its number"),
                          ("nonsense", "invalid choice"), ("wifi nosuch", "There is:"), ("show", "required")):
            code, out = await self.run_it(line)
            self.assertNotEqual(code, 0, line)
            self.assertIn(why, out, line)
            self.assertNotIn("Traceback", out)
        self.assertTrue(all(b.app.state.data["on"] for b in self.boards))

    async def test_password(self):
        await self.a.fleet.set_settings({"password": True, "new": "sleigh bells"})
        old = xmas.sys.stdin, xmas.getpass.getpass
        tries = ["wrong one", "sleigh bells"]
        try:
            xmas.sys.stdin = io.StringIO()
            self.assertIn("xmas login", (await self.run_it("off"))[1])
            xmas.sys.stdin = type("Tty", (io.StringIO,), {"isatty": lambda s: True})()
            xmas.getpass.getpass = lambda p: tries.pop(0)
            await self.good("off")
            self.assertEqual(os.stat(xmas.COOKIE).st_mode & 0o777, 0o600)
            await self.good("on")           # remembered
            self.assertEqual(tries, [])
        finally:
            xmas.sys.stdin, xmas.getpass.getpass = old


class Live(Commands):
    """xmas top, in a pretend terminal, with keys pressed."""
    test_changes = test_lists = test_wrong = test_password = None

    async def test_keys(self):
        import fcntl
        import pty
        import struct
        import sys
        import termios
        one, seen = self.boards[2].app, []      # Stars 2: second by name, after All lights
        pid, fd = pty.fork()
        if not pid:
            os.environ.update(TERM="xterm-256color", XDG_CONFIG_HOME="/nowhere")
            os.execv(sys.executable, [sys.executable, "-B", os.path.join(ROOT, "pi", "xmas"), "--server",
                                      "127.0.0.1:%d" % self.ports[0], "top"])
        fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 80, 0, 0))
        os.set_blocking(fd, False)

        def read():
            try:
                while True:
                    seen.append(os.read(fd, 9999))
            except OSError:
                pass
            return b"".join(seen)
        try:
            await self.until(lambda: b"Stars 2" in read() and b"quit" in read())
            for keys, test in ((b"\x1b[B ", lambda: not one.state.data["on"]), (b" ", lambda: one.state.data["on"]),
                               (b"-", lambda: one.state.data["brightness"] % 10 == 0),
                               (b"p", None), (b"quake\r", lambda: one.state.data["pattern"] == "quake"),
                               (b"psnow", None), (b"\r", lambda: one.state.data["pattern"] == "snow"),
                               (b"cblue\r", lambda: one.state.current()["colours"] == ["#0000ff"]),
                               (b"i", lambda: one.status() == "identify"), (b"\x1b", None), (b"\x1b[99~", None)):
                os.write(fd, keys)
                if test:
                    await self.until(lambda: read() and test())
                else:
                    await asyncio.sleep(0.4)
                read()
            self.assertEqual([b.app.state.data["pattern"] == "snow" for b in self.boards], [False, False, True])
            self.assertEqual(os.waitpid(pid, os.WNOHANG)[0], 0)
            os.write(fd, b"q")
            ended = []
            await self.until(lambda: read() and ended or ended.append(os.waitpid(pid, os.WNOHANG)) or ended.pop()[0])
            pid = 0
            self.assertNotIn(b"Traceback", read())
        finally:
            if pid:
                os.kill(pid, 9)
                os.waitpid(pid, 0)
            os.close(fd)


class Names(unittest.TestCase):
    def test_odd_names(self):
        self.assertEqual(xmas.printable("a\0\x1b[2Jé●"), "a??[2Jé●")

    def test_pick(self):
        have = {"Stars": 1, "Stars 2": 2, "Long dots": 3}
        self.assertEqual([xmas.pick(t, have, "x") for t in ("stars", "stars2", "LONG", "Long-Dots")], [1, 2, 3, 3])
        for bad in ("star", "", "!", "z"):
            with self.assertRaises(xmas.Wrong):
                xmas.pick(bad, have, "x")


if __name__ == "__main__":
    unittest.main()
