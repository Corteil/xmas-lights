"""Settings for the whole system, status and events, restarting, and the password."""
import asyncio
import json
import os
import sys
import unittest
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "tests", "shim"), os.path.join(ROOT, "device", "app"), os.path.join(ROOT, "tools")]

import pretend  # noqa: E402
import auth  # noqa: E402
import fleet  # noqa: E402
import hashlib  # noqa: E402
import link  # noqa: E402
import push  # noqa: E402
import web  # noqa: E402

WORD = "mince pies"


class Base(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.old = fleet.CALL, fleet.GONE, link.WAIT
        fleet.CALL, fleet.GONE, link.WAIT = 150, 700, 0.04
        self.net = pretend.Network()
        self.boards = [pretend.Board(self.net, k + 1, name=n, role="client" if k else "server")
                       for k, n in enumerate(("Tree", "Window", "Stars 2"))]
        self.web, self.at = [], []
        for b in self.boards:
            b.start(1797000000)
            b.app.updater.key = "the key"
            s = await web.start(b.app, b.root, 0, "127.0.0.1")
            self.web.append(s)
            self.at.append("127.0.0.1:%d" % s.sockets[0].getsockname()[1])
        self.a = self.boards[0].app
        self.cookies = {}
        await self.until(lambda: len(self.a.fleet.boards) == 2)

    async def asyncTearDown(self):
        for s in self.web:
            s.close()
        for b in self.boards:
            b.stop()
        fleet.CALL, fleet.GONE, link.WAIT = self.old

    async def until(self, test, seconds=8):
        for _ in range(int(seconds * 50)):
            if test():
                return
            await asyncio.sleep(0.02)
        self.fail("waited too long")

    async def ask(self, path, body=None, board=0, who="phone", method=None, **headers):
        """(status, answer), keeping cookies for each visitor."""
        def go():
            h = {"Content-Type": "application/json", **headers}
            if self.cookies.get(who):
                h["Cookie"] = "other=1; " + self.cookies[who]
            q = urllib.request.Request("http://%s%s" % (self.at[board], path), headers=h, method=method,
                                       data=None if body is None else json.dumps(body).encode())
            try:
                r = urllib.request.urlopen(q, timeout=8)
            except urllib.error.HTTPError as e:
                r = e
            with r:
                if r.headers.get("Set-Cookie"):
                    self.assertIn("HttpOnly; SameSite=Strict", r.headers["Set-Cookie"])
                    self.cookies[who] = r.headers["Set-Cookie"].split(";")[0]
                return r.status, json.loads(r.read())
        return await asyncio.to_thread(go)

    def events(self):
        return [t for _, t in self.a.events.list()]


class Settings(Base):
    async def test_settings(self):
        renamed = []
        self.a.net.rename = renamed.append
        status, s = await self.ask("/api/settings")
        self.assertEqual((s["host"], s["alexa_name"], s["has_password"]), ("xmas-lights", "Decorations", False))
        status, s = await self.ask("/api/settings", {"host": " Our-Lights ", "alexa_name": "Sparkles", "alexa_patterns": False})
        self.assertEqual((status, s["host"], renamed[-1]), (200, "our-lights", "our-lights"))
        have = {r["name"] for r in self.a.hue.lights().values()}
        self.assertEqual(have, {"Sparkles", "Tree", "Window", "Stars 2"})
        for bad in ({"host": "a b"}, {"host": "-x-"}, {"host": ""}, {"host": 3}, {"alexa_name": "Xmas lights"},
                    {"alexa_name": "tree"}, {"alexa": 1}, [], {"password": "x"}, {"password": True}, {"new": "short"}):
            status, r = await self.ask("/api/settings", bad)
            self.assertEqual(status, 400, bad)
        await self.ask("/api/settings", {"alexa": False})
        self.assertEqual(self.a.hue.lights() and (await self.ask("/api/x/lights"))[0], 404)
        # every board has them, and a new server carries on
        await self.until(lambda: self.boards[1].app.fleet.settings()["alexa_name"] == "Sparkles")
        self.assertEqual((await self.ask("/api/settings", {"alexa": True}, board=1))[0], 400)
        self.boards[1].app.fleet.promote()
        self.assertEqual(self.boards[1].app.hostname(), "our-lights")

    async def test_a_board_on_the_old_version_is_not_pestered(self):
        b = self.boards[1].app
        versions = b.fleet.shared.versions
        b.fleet.shared.versions = lambda: {k: v for k, v in versions().items() if k != "settings"}
        await self.ask("/api/settings", {"alexa_name": "Sparkles"})
        asked = []
        real = self.a.fleet._ask

        async def count(who, what, data):
            if isinstance(data, dict) and data.get("name") == "settings":
                asked.append(who)
            return await real(who, what, data)
        self.a.fleet._ask = count
        await asyncio.sleep(0.8)
        self.assertEqual(asked, [self.boards[2].id])


class Hide(Base):
    async def test_hide_and_show(self):
        window = self.boards[1]

        async def hidden(board=0):
            return [b["name"] for b in (await self.ask("/api/boards", board=board))[1]["boards"] if b.get("hidden")]

        async def hide(on, who=window.id):
            return (await self.ask("/api/boards/%s/hide" % who, {"hide": on}))[0]
        window.sock.on = False
        await self.until(lambda: not self.a.fleet.online(window.id))
        self.assertEqual(await hidden(), [])                    # never by itself
        for bad in ((1, window.id), (None, window.id), (True, "all"), (True, "nobody")):
            self.assertEqual(await hide(*bad), 400, bad)
        self.assertEqual(await hide(True), 200)                 # also while it is offline
        self.assertEqual(await hidden(), ["Window"])
        await self.ask("/api/settings", {"alexa_name": "Sparkles"})
        self.assertEqual(await hidden(), ["Window"])            # other settings leave it be
        window.sock.on = True
        await self.until(lambda: self.a.fleet.online(window.id))
        self.assertEqual(await hidden(), ["Window"])            # until it is unticked
        # a new server knows it too
        await self.until(lambda: self.boards[2].app.fleet.settings().get("hidden") == [window.id])
        self.assertEqual(await hide(False), 200)
        self.assertEqual(await hidden(), [])

    async def test_forgotten_is_not_hidden(self):
        window = self.boards[1]
        await self.ask("/api/boards/%s/hide" % window.id, {"hide": True})
        window.sock.on = False
        await self.until(lambda: not self.a.fleet.online(window.id))
        self.assertEqual((await self.ask("/api/boards/%s/forget" % window.id, {}))[0], 200)
        self.assertEqual(self.a.fleet.settings()["hidden"], [])


class Status(Base):
    async def test_gone_back_restarted(self):
        b = self.boards[1]
        b.sock.on = False
        await self.until(lambda: "Window stopped answering" in self.events())
        st = (await self.ask("/api/status"))[1]
        self.assertEqual((st["ago"][self.a.id], st["time_from"]), (0, "internet"))
        self.assertTrue(all(isinstance(t, int) for t, _ in st["events"]))
        b.sock.on = True
        await self.until(lambda: "Window is answering again" in self.events())
        self.assertEqual(self.events().count("Window stopped answering"), 1)
        b.app.up_ms += 100000
        await self.until(lambda: self.a.fleet.boards[b.id][2]["info"]["uptime"] >= 100)
        b.app.up_ms = b.app.fleet._next = 0
        b.app.why = "froze"
        await self.until(lambda: "Window restarted: it had stopped working" in self.events())

    async def test_most_and_file(self):
        e = self.a.events
        for k in range(50):
            e.add("number %d" % k)
        self.assertEqual((len(e.list()), e.list()[0][1]), (30, "number 49"))
        self.assertIn('"list of events"', json.dumps("list of events"))
        path = self.boards[0].root + "/events.json"
        e.path, e.unsaved = path, True
        e.save()
        import events
        self.assertEqual(events.Events(self.a, 100, path).list(), e.list())

    async def test_restart_button(self):
        for b in self.boards:
            b.app.updater.reset = lambda b=b: setattr(b, "was_reset", True)
        me, other = self.boards[0].id, self.boards[1].id
        self.assertEqual((await self.ask("/api/boards/all/restart", {}))[0], 400)
        self.assertEqual(await self.ask("/api/boards/%s/restart" % other, {}), (200, {"missed": []}))
        await self.until(lambda: hasattr(self.boards[1], "was_reset"))
        with open(self.boards[1].root + "/why") as f:
            self.assertEqual(f.read(), "asked")
        self.a.updater.trial = True
        status, r = await self.ask("/api/boards/%s/restart" % me, {})
        self.assertEqual(status, 400)
        self.assertIn("update", r["error"])
        self.assertFalse(hasattr(self.boards[0], "was_reset"))


    async def test_shut_down_button(self):
        me, other = self.boards[0].id, self.boards[1].id
        self.assertEqual((await self.ask("/api/boards/all/shutdown", {}))[0], 400)
        status, r = await self.ask("/api/boards/%s/shutdown" % me, {})
        self.assertEqual(status, 400)                   # a board is not a Pi
        self.assertIn("Raspberry Pi", r["error"])
        offs = []
        self.boards[1].app.power_off = lambda: offs.append(1)
        self.assertEqual(await self.ask("/api/boards/%s/shutdown" % other, {}), (200, {"missed": []}))
        await self.until(lambda: offs)


class Identify(Base):
    async def test_onboard_light_flashes_too(self):
        b = self.boards[1].app
        self.assertNotEqual(b.status(), "identify")
        await self.ask("/api/boards/%s/identify" % b.id, {})
        await self.until(lambda: b.status() == "identify")
        self.assertNotEqual(self.a.status(), "identify")
        b._identify_until = 0
        self.assertEqual(b.status(), "client")


class FixedSpeed(Base):
    async def test_quake_ignores_the_speed(self):
        me = self.a.id
        for speed in (0, 100):
            await self.ask("/api/boards/%s/state" % me, {"pattern": "quake", "speed": speed})
            await asyncio.sleep(0.2)
            self.assertEqual(self.a.factor, 256)
        await self.ask("/api/boards/%s/state" % me, {"pattern": "rainbow"})
        await asyncio.sleep(0.2)
        self.assertEqual(self.a.factor, 256)            # each pattern has its own speed
        await self.ask("/api/boards/%s/state" % me, {"speed": 100})
        await asyncio.sleep(0.2)
        self.assertEqual(self.a.factor, 1024)


class Password(Base):
    async def on(self):
        status, s = await self.ask("/api/settings", {"password": True, "new": WORD}, who="owner")
        self.assertEqual((status, s["password"]), (200, True))
        self.assertFalse({"hash", "salt", "key", "echo"} & set(s))

    async def test_hash_is_the_standard_one(self):
        self.assertEqual(await auth.stretch(WORD, "0102ff"),
                         hashlib.pbkdf2_hmac("sha256", WORD.encode(), b"\x01\x02\xff", auth.ROUNDS).hex())

    async def test_nothing_without_it(self):
        await self.on()
        await self.until(lambda: all(b.app.auth.on() for b in self.boards))
        me = self.boards[0].id
        for board in range(3):
            for path in ("boards", "patterns", "groups", "schedules", "report", "alexa", "status", "settings", "nothing"):
                self.assertEqual((await self.ask("/api/" + path, board=board))[0], 401, path)
            for path in ("boards/%s/state" % me, "state", "config", "groups", "settings", "schedules", "place", "time",
                         "echo", "boards/%s/restart" % me, "boards/%s/promote" % me):
                self.assertEqual((await self.ask("/api/" + path, {"on": False}, board=board))[0], 401, path)
            self.assertEqual((await self.ask("/api/login", board=board)), (200, {"on": True}))
        self.assertTrue(all(b.app.state.data["on"] for b in self.boards))
        self.assertEqual((await self.ask("/api/boards", who="owner"))[0], 200)
        self.assertEqual((await self.ask("/api/login", {"password": "wrong one"}))[0], 400)
        self.assertEqual((await self.ask("/api/login", {"password": WORD}))[0], 200)
        self.assertEqual((await self.ask("/api/boards"))[0], 200)
        # the same log-in works on the other boards, also once one of them is the server
        self.assertEqual((await self.ask("/api/boards", board=1))[0], 200)
        good = self.cookies["phone"]
        for bad in ("lights=", "lights=9999999999.", "lights=9999999999." + "0" * 64, good[:-1],
                    good.replace("=1", "=2")):
            self.cookies["phone"] = bad
            self.assertEqual((await self.ask("/api/boards"))[0], 401, bad)
        self.cookies["phone"] = good
        self.a.set_utc(1797000000 + 91 * 86400, 0)
        self.assertEqual((await self.ask("/api/boards"))[0], 401)

    async def test_switch(self):
        await self.on()
        off = {"password": False}
        self.assertEqual((await self.ask("/api/settings", off, who="owner"))[0], 400)
        self.assertEqual((await self.ask("/api/settings", dict(off, old="nope nope"), who="owner"))[0], 400)
        self.assertEqual((await self.ask("/api/settings", {"new": "another one"}, who="owner"))[0], 400)
        status, s = await self.ask("/api/settings", dict(off, old=WORD), who="owner")
        self.assertEqual((status, s["password"], s["has_password"]), (200, False, True))
        self.assertEqual((await self.ask("/api/boards"))[0], 200)
        self.assertEqual((await self.ask("/api/settings", {"password": True}, who="owner"))[0], 200)
        self.assertEqual((await self.ask("/api/boards"))[0], 401)
        self.assertEqual((await self.ask("/api/login", {"password": WORD}))[0], 200)
        # log out everywhere, except here
        self.assertEqual((await self.ask("/api/settings", {"logout": True}, who="owner"))[0], 200)
        self.assertEqual((await self.ask("/api/boards"))[0], 401)
        self.assertEqual((await self.ask("/api/boards", who="owner"))[0], 200)
        self.assertEqual((await self.ask("/api/settings", {"new": "another one", "old": WORD}, who="owner"))[0], 200)
        self.assertEqual((await self.ask("/api/login", {"password": WORD}))[0], 400)
        self.assertEqual((await self.ask("/api/login", {"password": "another one"}))[0], 200)

    async def test_guessing(self):
        await self.on()
        for _ in range(auth.FREE):
            self.assertIn("not the password", (await self.ask("/api/login", {"password": "guess"}))[1]["error"])
        status, r = await self.ask("/api/login", {"password": WORD})
        self.assertIn("wait", r["error"])
        self.assertEqual((await self.ask("/api/boards", who="owner"))[0], 200)
        await asyncio.sleep(2.1)
        self.assertEqual((await self.ask("/api/login", {"password": WORD}))[0], 200)

    async def test_echos(self):
        async def join():
            return (await self.ask("/api", {"devicetype": "Echo"}))[1][0]
        old = (await join())["success"]["username"]
        await self.on()
        self.assertIn("error", (await self.ask("/api/%s/lights" % old))[1][0])
        new = (await join())["success"]["username"]
        self.assertNotEqual(old, new)
        self.assertGreater(len((await self.ask("/api/%s/lights" % new))[1]), 3)
        n = [k for k, v in self.a.hue.lights().items() if v["name"] == "Tree"][0]
        for user, worked in ((old, False), ("nobody", False), ("boards", False), (new, True)):
            status, r = await self.ask("/api/%s/lights/%s/state" % (user, n), {"on": False}, method="PUT")
            self.assertEqual(self.a.state.data["on"], not worked, user)
        self.a.auth.echo_until = 0
        self.assertEqual((await join())["error"]["type"], 101)
        self.assertEqual((await self.ask("/api/echo", {}))[0], 401)
        self.assertEqual((await self.ask("/api/echo", {}, who="owner"))[0], 200)
        self.assertIn("success", await join())
        self.assertIn("Alexa: Tree off", self.events())

    async def test_tools(self):
        await self.on()
        b = await asyncio.to_thread(push.boards_at, self.at[0], "the key")
        self.assertEqual(len(b), 3)
        with self.assertRaises(SystemExit):
            await asyncio.to_thread(push.boards_at, self.at[0], "not the key")
        self.assertEqual((await self.ask("/api/settings", {"forget": True}))[0], 401)
        self.assertEqual((await self.ask("/api/settings", {"forget": True}, who="owner"))[0], 400)
        import forget_password
        await asyncio.to_thread(forget_password.forget, self.at[0], "the key")
        self.assertEqual((await self.ask("/api/settings"))[1]["has_password"], False)


if __name__ == "__main__":
    unittest.main()
