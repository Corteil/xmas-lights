"""Several sets of lights, each with its own server, on one Wi-Fi."""
import asyncio
import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tests", "shim"))
import pretend  # noqa: E402
import api  # noqa: E402
import fleet  # noqa: E402
import hue  # noqa: E402
import link  # noqa: E402
import state  # noqa: E402


class Sets(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        old = fleet.CALL, fleet.GONE, fleet.MOVED
        self.addCleanup(lambda: [setattr(fleet, k, v) for k, v in zip(("CALL", "GONE", "MOVED"), old)])
        fleet.CALL, fleet.GONE, fleet.MOVED = 100, 700, 1500
        self.net = pretend.Network(delay=0.01)
        self.boards = {}

    async def asyncTearDown(self):
        for b in self.boards.values():
            b.stop()

    def add(self, name, **cfg):
        b = self.boards[name] = pretend.Board(self.net, len(self.boards) + 1, name=name, **cfg)
        b.start()
        return b

    async def until(self, test, seconds=5):
        for _ in range(seconds * 50):
            if test():
                return
            await asyncio.sleep(0.02)
        self.fail("it did not happen")

    def names(self, b):
        return sorted(x["name"] for x in b.app.fleet.overview()["boards"] if x["online"])

    async def four(self):
        a, b = self.add("House", role="server"), self.add("Tree", role="client")
        c, d = self.add("Porch", role="server", set="porch"), self.add("Step", role="client", set="porch")
        await self.until(lambda: self.names(a) == ["House", "Tree"] and self.names(c) == ["Porch", "Step"])
        return a, b, c, d

    async def test_side_by_side(self):
        a, b, c, d = await self.four()
        await api.handle(c.app, "POST", "/api/boards/all/state", {"pattern": "fire"})
        await api.handle(a.app, "POST", "/api/boards/all/state", {"pattern": "rainbow"})
        await asyncio.sleep(1)
        self.assertEqual([x.app.state.data["pattern"] for x in (a, b, c, d)], ["rainbow", "rainbow", "fire", "fire"])
        self.assertEqual([x.app.cfg["role"] for x in (a, b, c, d)], ["server", "client", "server", "client"])
        self.assertEqual([x.app.fleet.term for x in (a, c)], [0, 0])        # neither has given way
        self.assertEqual((a.app.hostname(), c.app.hostname()), ("xmas-lights", "xmas-porch"))

    async def test_move(self):
        a, b, c, d = await self.four()
        await api.handle(a.app, "POST", "/api/groups", [{"name": "Hall", "boards": [b.id]}])
        await self.until(lambda: b.app.fleet.shared.get("groups"))
        r = await api.handle(a.app, "POST", "/api/boards/%s/set" % b.id, {"set": "Porch"})
        self.assertEqual(r, (200, {"missed": []}))
        await self.until(lambda: self.names(c) == ["Porch", "Step", "Tree"] and self.names(a) == ["House"])
        self.assertEqual(b.app.report()["set"], "porch")
        # the old set's lists did not come along, and did not get into the new set
        self.assertEqual((b.app.fleet.shared.get("groups"), c.app.fleet.shared.get("groups")), ([], []))
        await asyncio.sleep(1.7)                # longer than MOVED: it stays
        self.assertEqual(b.app.cfg["set"], "porch")
        with open(b.root + "/config.json") as f:
            self.assertEqual(json.load(f)["set"], "porch")
        await api.handle(a.app, "POST", "/api/boards/%s/forget" % b.id, {})

    async def test_new_set_from_a_client(self):
        a, b, c, d = await self.four()
        await api.handle(a.app, "POST", "/api/boards/%s/set" % b.id, {"set": "shed", "server": True})
        await self.until(lambda: b.app.cfg["set"] == "shed" and b.app.fleet.is_server())
        self.assertEqual((b.app.hostname(), self.names(b)), ("xmas-shed", ["Tree"]))
        self.assertTrue(a.app.fleet.is_server() and c.app.fleet.is_server())

    async def test_nobody_there(self):
        """Moved to a set with no server, by a slip: it comes back."""
        a, b, c, d = await self.four()
        await api.handle(a.app, "POST", "/api/boards/%s/set" % b.id, {"set": "typo"})
        await self.until(lambda: b.app.cfg["set"] == "typo")
        await self.until(lambda: b.app.cfg["set"] == "" and self.names(a) == ["House", "Tree"])

    async def test_refused(self):
        a, b, c, d = await self.four()
        for who, body in ((a.id, {"set": "x"}), ("all", {"set": "x"}), (b.id, {"set": ""}), (b.id, {"set": "a b"}),
                          (b.id, {"set": "lights"}), (b.id, {"set": 3}), (b.id, None), (b.id, {"set": "y" * 17})):
            with self.assertRaises(ValueError):
                await api.handle(a.app, "POST", "/api/boards/%s/set" % who, body)

    async def test_older_version(self):
        """A board from before there were sets cannot read a marked message."""
        got = []

        class Sock:
            def sendto(self, data, address):
                got.append(data)
        k = link.Link(Sock(), None)
        k.use("porch")
        k.send(("x", 1), {"t": "server"})
        with self.assertRaises(ValueError):
            json.loads(got[0].decode())
        usual = link.Link(Sock(), None)
        usual.send(("x", 1), {"t": "server"})
        self.assertEqual(json.loads(got[1].decode()), {"t": "server"})      # and the usual set is as before
        self.assertEqual((k.mine(got[0]), k.mine(got[1]), usual.mine(got[0]), usual.mine(got[1])),
                         (True, False, False, True))
        self.assertFalse(k.mine(b"porch2\n{}"))

    async def test_alexa(self):
        a, b, c, d = await self.four()
        mac, bridge, uuid = hue.names("")
        self.assertEqual((mac, bridge), ("026c69676874", "026C69FFFE676874"))       # as Echos know it
        one, two = a.app.hue, c.app.hue
        self.assertNotEqual(one._about()["bridgeid"], two._about()["bridgeid"])
        self.assertEqual(len(two._about()["mac"]), 17)
        search = b"M-SEARCH * HTTP/1.1\r\nMAN: \"ssdp:discover\"\r\nST: ssdp:all\r\n\r\n"
        self.assertIn(two._about()["bridgeid"], two.replies(search)[0])
        x, y = one.lights(), two.lights()
        self.assertFalse(set(x) & set(y))
        self.assertFalse({r["name"].lower() for r in x.values()} & {r["name"].lower() for r in y.values()})
        self.assertIn("Porch decorations", [r["name"] for r in y.values()])
        self.assertIn("porch rainbow", [r["name"] for r in y.values()])

    async def test_lamps(self):
        """Choosing a Pi's LEDs from the page, by way of the server."""
        a, b, c, d = await self.four()
        for who, body, why in ((b.id, {"kind": "hd"}, "only a Raspberry Pi"), ("all", {"kind": "hd"}, "one board"),
                               (b.id, {"kind": ["hd"]}, "which kind"), (b.id, [], "which kind")):
            with self.assertRaisesRegex(ValueError, why):
                await api.handle(a.app, "POST", "/api/boards/%s/lamps" % who, body)
        got = []
        b.app.change_lamps = got.append
        r = await api.handle(a.app, "POST", "/api/boards/%s/lamps" % b.id, {"kind": "string", "count": 1000, "x": 1})
        self.assertEqual((r, got), ((200, {"missed": []}), [{"kind": "string", "count": 1000}]))
        # with all a Pi says about its LEDs, a report still fits in one message
        b.app.lamps = {"kind": "string", "kinds": ["hat", "phat", "string", "hd", "mini", "none"], "most_ma": 100000,
                       "fault": "x" * 100}
        b.app.change_config({"matrix": {"w": 17, "h": 7, "columns": False, "move": "diagonal"}})
        self.assertLess(len(json.dumps(b.app.report())), 1300)
        await self.until(lambda: any(x["info"].get("most_ma") for x in a.app.fleet.overview()["boards"]))

    def test_names(self):
        self.assertEqual(state.set_name(" Front-2 "), "front-2")


if __name__ == "__main__":
    unittest.main()
