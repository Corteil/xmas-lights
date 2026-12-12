import asyncio
import json
import os
import sys
import unittest
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "tests", "shim"), os.path.join(ROOT, "device", "app")]

import pretend  # noqa: E402
import api  # noqa: E402
import fleet  # noqa: E402
import hue  # noqa: E402
import link  # noqa: E402
import web  # noqa: E402

SEARCH = ('M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\nMAN: "ssdp:discover"\r\n'
          'MX: 3\r\nST: %s\r\n\r\n')


class Colours(unittest.TestCase):
    def test_there_and_back(self):
        self.assertEqual([hue.from_hs(h * 65536 // 6, 254) for h in range(6)],
                         ["#ff0000", "#ffff00", "#00ff00", "#00ffff", "#0000ff", "#ff00ff"])
        self.assertEqual(hue.from_hs(1000, 0), "#ffffff")
        for c in ("#ff0000", "#00ff00", "#0000ff", "#ff8000", "#ff40c0", "#80c0ff"):
            h, s = hue.to_hs(c)
            back = hue.from_hs(h, s)
            for i in (1, 3, 5):
                self.assertAlmostEqual(int(back[i:i + 2], 16), int(c[i:i + 2], 16), delta=2)
        for p in range(1, 101):
            self.assertEqual(hue.to_percent(hue.to_bri(p)), p)

    def test_xy_and_whites(self):
        def rgb(t):
            return [int(t[i:i + 2], 16) for i in (1, 3, 5)]
        r, g, b = rgb(hue.from_xy(0.675, 0.322))
        self.assertTrue(r == 255 and g < 60 and b < 60)
        r, g, b = rgb(hue.from_xy(0.167, 0.04))
        self.assertTrue(b == 255 and r < 90 and g < 60)
        for m in range(100, 601, 25):
            hue.from_ct(m)
        self.assertGreater(rgb(hue.from_ct(160))[2], 230)
        self.assertLess(rgb(hue.from_ct(450))[2], 120)


class Echo(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.old = fleet.CALL, fleet.GONE, link.WAIT
        fleet.CALL, fleet.GONE, link.WAIT = 150, 700, 0.04
        self.net = pretend.Network()
        self.boards = [pretend.Board(self.net, k + 1, name=n, role="client" if k else "server")
                       for k, n in enumerate(("Tree", "Window", "Stars 2"))]
        for b in self.boards:
            b.start(1797000000)
        self.a = self.boards[0].app
        self.server = await web.start(self.a, self.boards[0].root, 0, "127.0.0.1")
        self.port = self.server.sockets[0].getsockname()[1]
        await self.until(lambda: len(self.a.fleet.boards) == 2)

    async def asyncTearDown(self):
        self.server.close()
        for b in self.boards:
            b.stop()
        fleet.CALL, fleet.GONE, link.WAIT = self.old

    async def until(self, test, seconds=8):
        for _ in range(int(seconds * 50)):
            if test():
                return
            await asyncio.sleep(0.02)
        self.fail("waited too long")

    async def ask(self, method, path, body=None, kind="application/x-www-form-urlencoded"):
        def go():
            q = urllib.request.Request("http://127.0.0.1:%d%s" % (self.port, path), method=method,
                                       data=None if body is None else json.dumps(body).encode(),
                                       headers={"Content-Type": kind})
            with urllib.request.urlopen(q, timeout=8) as r:
                return r.read().decode()
        text = await asyncio.to_thread(go)
        return text if path.endswith("xml") else json.loads(text)

    async def find(self):
        """As an Echo does it. {name: number}"""
        user = (await self.ask("POST", "/api", {"devicetype": "Echo"}))[0]["success"]["username"]
        self.user = "/api/" + user
        self.all = await self.ask("GET", self.user + "/lights")
        return {v["name"]: k for k, v in self.all.items()}

    async def put(self, number, **body):
        return await self.ask("PUT", "%s/lights/%s/state" % (self.user, number), body)

    def now(self, key="pattern"):
        return [b.app.state.current()[key] for b in self.boards]

    async def test_searches(self):
        h = self.a.hue
        for st, n in (("ssdp:all", 3), ("upnp:rootdevice", 1), ("urn:schemas-upnp-org:device:basic:1", 1),
                      ("urn:dial-multiscreen-org:service:dial:1", 0)):
            out = h.replies((SEARCH % st).encode())
            self.assertEqual(len(out), n, st)
            for r in out:
                self.assertIn("LOCATION: http://10.0.0.1:80/description.xml\r\n", r)
                self.assertTrue(r.endswith("\r\n\r\n"))
        for junk in (b"", b"\xff\xfe", b"NOTIFY * HTTP/1.1\r\nST: ssdp:all\r\n\r\n"):
            self.assertEqual(h.replies(junk), [])

    async def test_discovery(self):
        await api.handle(self.a, "POST", "/api/groups", [{"name": "Snow", "boards": [self.boards[1].id]}])
        text = await self.ask("GET", "/description.xml")
        self.assertIn("http://10.0.0.1:80/", text)
        have = await self.find()
        for n in ("Decorations", "Tree", "Window", "Stars 2", "Candy cane", "Witches brew"):
            self.assertIn(n, have)
        self.assertNotIn("Solid", have)
        self.assertEqual(self.all[have["Snow decorations"]]["type"], "Extended color light")
        await self.put(have["Snow decorations"], on=True, bri=102)
        self.assertEqual(self.now("brightness"), [60, 40, 60])      # the group, not the pattern
        self.assertEqual(self.now()[0], "warm_white")
        self.assertEqual(len({v["uniqueid"] for v in self.all.values()}), len(self.all))
        one = await self.ask("GET", self.user + "/lights/" + have["Tree"])
        self.assertEqual(one["state"]["bri"], hue.to_bri(60))
        self.assertIn("error", (await self.ask("GET", self.user + "/lights/5"))[0])
        # the same after a change of server
        self.boards[1].app.fleet.promote()
        await self.until(lambda: len(self.boards[1].app.fleet.boards) == 2 and not self.a.fleet.is_server())
        await asyncio.sleep(0.5)
        self.assertEqual({n: r["name"] for n, r in self.boards[1].app.hue.lights().items()},
                         {n: v["name"] for n, v in self.all.items()})

    async def test_commands(self):
        have = await self.find()
        r = await self.put(have["Window"], on=True, bri=102)
        self.assertIn("success", r[0])
        self.assertEqual(self.now("brightness"), [60, 40, 60])
        await self.put(have["Stars 2"], on=True, hue=43690, sat=254)
        s = self.boards[2].app.state.current()
        self.assertEqual((s["pattern"], s["colours"][s["pick"]]), ("solid", "#0000ff"))
        one = await self.ask("GET", self.user + "/lights/" + have["Stars 2"])
        self.assertEqual((one["state"]["hue"], one["state"]["sat"]), (43690, 254))
        await self.put(have["Candy cane"], on=True)
        self.assertEqual(self.now(), ["candy_cane"] * 3)
        one = await self.ask("GET", self.user + "/lights/" + have["Candy cane"])
        self.assertTrue(one["state"]["on"])
        await self.put(have["Tree"], ct=400)
        self.assertEqual(self.now(), ["solid", "candy_cane", "candy_cane"])
        await self.put(have["Candy cane"], on=False)            # only those showing it
        self.assertEqual(self.now("on"), [True, False, False])
        await self.put(have["Decorations"], on=True)
        self.assertEqual(self.now("on"), [True] * 3)
        await self.put(have["Decorations"], on=False)
        self.assertEqual(self.now("on"), [False] * 3)
        before = [b.app.state.current() for b in self.boards]
        for bad in ({}, {"bri": "x"}, {"xy": [1]}, {"hue": None}, {"xy": 3}):
            self.assertIn("error", (await self.put(have["Tree"], **bad))[0], bad)
        self.assertEqual([b.app.state.current() for b in self.boards], before)

    async def test_offline_board(self):
        have = await self.find()
        self.boards[2].stop()
        await self.until(lambda: not self.a.fleet.online(self.boards[2].id))
        self.assertIn("error", (await self.put(have["Stars 2"], on=True))[0])
        one = await self.ask("GET", self.user + "/lights/" + have["Stars 2"])
        self.assertFalse(one["state"]["reachable"])
        self.assertIn("success", (await self.put(have["Snow"], on=True))[0])

    async def test_our_own_page_is_unharmed(self):
        self.assertEqual(len((await self.ask("GET", "/api/boards"))["boards"]), 3)
        r = await self.ask("POST", "/api/boards/all/state", {"pattern": "snow"}, "application/json")
        self.assertEqual(r, {"missed": []})
        for p in ("/api/boards", "/api/boards/all/state", "/api/state", "/api/update/begin", "/", "/api/schedules"):
            self.assertFalse(hue.wanted(p), p)


if __name__ == "__main__":
    unittest.main()
