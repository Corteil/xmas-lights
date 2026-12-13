import asyncio
import os
import random
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "tests", "shim"), os.path.join(ROOT, "device", "app")]

import pretend  # noqa: E402
import api  # noqa: E402
import fleet  # noqa: E402
import link  # noqa: E402
import shared  # noqa: E402


class Together(unittest.IsolatedAsyncioTestCase):
    """Real apps on a pretend network, with the waits made short."""

    def setUp(self):
        self.old = fleet.CALL, fleet.GONE, link.WAIT
        fleet.CALL, fleet.GONE, link.WAIT = 150, 700, 0.04

    def tearDown(self):
        fleet.CALL, fleet.GONE, link.WAIT = self.old

    async def asyncTearDown(self):
        for b in self.boards:
            b.stop()

    def make(self, count, start=True, **net):
        self.net = pretend.Network(**net)
        self.boards = [pretend.Board(self.net, k + 1, name="B%d" % (k + 1),
                                     leds=50 + k, role="client" if k else "server")
                       for k in range(count)]
        if start:
            for b in self.boards:
                b.start()
        return self.boards

    async def until(self, test, what, seconds=6):
        for _ in range(int(seconds * 50)):
            if test():
                return
            await asyncio.sleep(0.02)
        self.fail("waited too long: " + what)

    def settled(self, count=None):
        """One server, which sees everyone, and all lists the same."""
        on = [b for b in self.boards if b.sock.on]
        servers = [b for b in on if b.app.fleet.is_server()]
        if len(servers) != 1:
            return False
        f = servers[0].app.fleet
        return (all(f.online(b.id) for b in on)
                and all(b.app.fleet.is_server() or (b.app.fleet.server_alive()
                        and b.app.fleet.server["id"] == servers[0].id) for b in on)
                and all(b.app.fleet.shared.docs == f.shared.docs for b in on)
                and len(f.shared.get("boards")) >= len(on))

    async def call(self, b, path, body=None, method="POST"):
        return await api.handle(b.app, method, path, body)

    def states(self, *boards):
        return [b.app.state.current() for b in boards]

    async def test_clients_appear_by_themselves(self):
        a, b, c = self.make(3)
        await self.until(self.settled, "all found")
        _, view = await self.call(a, "/api/boards", method="GET")
        self.assertEqual([x["name"] for x in view["boards"]], ["B1", "B2", "B3"])
        self.assertTrue(all(x["online"] for x in view["boards"]))
        self.assertEqual(b.app.status(), "client")
        self.assertEqual(a.app.status(), "server")

    async def test_names_known_at_first_report(self):
        fleet.CALL = 60000          # only one round of reports
        boards = self.make(6)
        f = boards[0].app.fleet
        await self.until(lambda: len(f.shared.get("boards")) == 6, "all named", 3)

    async def test_every_pattern_reaches_every_board(self):
        import patterns
        boards = self.make(3)
        await self.until(self.settled, "all found")
        for key in patterns.ORDER:
            for extra in ({}, {"choice": "all"}) if key == "party" else ({},):
                _, r = await self.call(boards[0], "/api/boards/all/state", dict(extra, pattern=key))
                self.assertFalse(r["missed"])
                one, *rest = self.states(*boards)
                self.assertEqual(one["pattern"], key)
                self.assertEqual(rest, [one, one])

    async def test_one_all_and_groups(self):
        a, b, c, d = self.make(4)
        await self.until(self.settled, "all found")
        _, groups = await self.call(a, "/api/groups", [
            {"name": "Front", "boards": [a.id, b.id]}, {"name": "Back", "boards": [b.id, c.id]}])
        front, back = ("/api/boards/group:%d/" % g["id"] for g in groups)
        await self.until(self.settled, "groups copied")

        await self.call(a, "/api/boards/%s/state" % c.id, {"pattern": "snow"})
        self.assertEqual([s["pattern"] for s in self.states(a, b, c, d)],
                         ["warm_white", "warm_white", "snow", "warm_white"])
        # b is in both groups and follows both
        await self.call(a, front + "state", {"brightness": 20})
        self.assertEqual([s["brightness"] for s in self.states(a, b, c, d)], [20, 20, 60, 60])
        await self.call(a, back + "state", {"on": False})
        self.assertEqual([s["on"] for s in self.states(a, b, c, d)], [True, False, False, True])
        await self.call(a, "/api/boards/all/state", {"on": True, "pattern": "fire"})
        self.assertEqual([(s["on"], s["pattern"]) for s in self.states(a, b, c, d)], [(True, "fire")] * 4)
        # brightness was not touched by that
        self.assertEqual([s["brightness"] for s in self.states(a, b, c, d)], [20, 20, 60, 60])

    async def test_a_group_takes_one_look(self):
        a, b, c = self.make(3)
        await self.until(self.settled, "all found")
        b.app.state.change({"pattern": "rainbow", "size": 10, "colours": ["#111111"], "speed": 90})
        await self.call(a, "/api/boards/all/state", {"pattern": "rainbow"})
        x, y, z = self.states(a, b, c)
        self.assertEqual(x, y)
        self.assertEqual(x, z)
        await self.call(a, "/api/boards/all/state", {"size": 100})
        self.assertEqual([s["size"] for s in self.states(a, b, c)], [100] * 3)
        await self.call(a, "/api/boards/all/state", {"pattern": "snow"})
        self.assertEqual([s["pattern"] for s in self.states(a, b, c)], ["snow"] * 3)
        with self.assertRaises(ValueError):
            await self.call(a, "/api/boards/all/state", {"size": 100})      # snow has no size

    async def test_in_step(self):
        boards = self.make(5, delay=0.03, lose=0.1)
        for k, b in enumerate(boards):
            b.app.up_ms += k * 12345          # started at different times
        await self.until(self.settled, "all found")
        await asyncio.sleep(1.5)
        clocks = [b.app.clock() for b in boards]
        self.assertLess(max(clocks) - min(clocks), 25, clocks)

    async def test_bad_network(self):
        boards = self.make(6, lose=0.3, delay=0.05, repeat=0.2)
        await self.until(self.settled, "all found", 15)
        for k in range(12):
            missed = (await self.call(boards[0], "/api/boards/all/state", {"brightness": 10 + k}))[1]["missed"]
            for b in boards:
                if b.id not in missed:
                    self.assertEqual(b.app.state.data["brightness"], 10 + k)

    async def test_last_slider_position_wins(self):
        a, b = self.make(2, lose=0.2, delay=0.03, repeat=0.3)
        await self.until(self.settled, "found", 10)
        path = "/api/boards/%s/state" % b.id
        await asyncio.gather(*[self.call(a, path, {"speed": v}) for v in range(0, 41)])
        await asyncio.sleep(0.2)
        self.assertEqual(b.app.state.current()["speed"], 40)

    async def test_server_moves_and_groups_are_kept(self):
        a, b, c = self.make(3)
        await self.until(self.settled, "all found")
        await self.call(a, "/api/groups", [{"name": "Pair", "boards": [a.id, c.id]}])
        await self.call(a, "/api/boards/%s/promote" % b.id, {})
        await self.until(lambda: b.app.fleet.is_server() and self.settled(), "moved")
        self.assertFalse(a.app.fleet.is_server())
        _, view = await self.call(b, "/api/boards", method="GET")
        self.assertEqual(view["groups"][0]["name"], "Pair")
        await self.call(b, "/api/boards/group:1/state", {"on": False})
        self.assertEqual([s["on"] for s in self.states(a, b, c)], [False, True, False])

    async def test_old_server_plugged_back_in(self):
        a, b, c = self.make(3)
        await self.until(self.settled, "all found")
        a.stop()
        await self.until(lambda: not c.app.fleet.server_alive(), "server lost")
        self.assertEqual(c.app.status(), "no_server")
        self.assertTrue(c.app.state.data["on"])
        await self.call(b, "/api/boards/%s/promote" % b.id, {})     # pressed on b itself
        await self.until(self.settled, "new server")
        await self.call(b, "/api/groups", [{"name": "New", "boards": [c.id]}])
        a.start()
        self.assertTrue(a.app.fleet.is_server())        # it still thinks so...
        await self.until(self.settled, "old one gives way")
        self.assertTrue(b.app.fleet.is_server())
        self.assertEqual(a.app.fleet.shared.get("groups")[0]["name"], "New")
        a.stop()
        a.start()
        self.assertFalse(a.app.fleet.is_server())       # ...and it remembers

    async def test_two_new_servers_become_one(self):
        a, b, c = self.make(3, start=False)
        b.app = None
        import board
        board.save(dict(board.DEFAULTS, name="B2", role="server"), b.root + board.CONFIG)
        for x in (a, b, c):
            x.start()
        await self.until(self.settled, "one server left")

    async def test_offline_and_forget(self):
        a, b, c = self.make(3)
        await self.until(self.settled, "all found")
        await self.call(a, "/api/groups", [{"name": "Two", "boards": [b.id, c.id]}])
        c.stop()
        await self.until(lambda: not a.app.fleet.online(c.id), "seen as offline")
        _, r = await self.call(a, "/api/boards/group:1/state", {"brightness": 33})
        self.assertEqual(r["missed"], [c.id])
        self.assertEqual(b.app.state.data["brightness"], 33)
        with self.assertRaises(ValueError):
            await self.call(a, "/api/boards/%s/state" % c.id, {"on": False})
        with self.assertRaises(ValueError):
            await self.call(a, "/api/boards/%s/forget" % b.id, {})
        a.stop()
        a.start()       # a restarted server still knows about it
        _, view = await self.call(a, "/api/boards", method="GET")
        self.assertIn(("B3", False), [(x["name"], x["online"]) for x in view["boards"]])
        await self.call(a, "/api/boards/%s/forget" % c.id, {})
        _, view = await self.call(a, "/api/boards", method="GET")
        self.assertEqual((len(view["boards"]), view["groups"][0]["boards"]), (2, [b.id]))

    async def test_names(self):
        a, b, c = self.make(3)
        await self.until(self.settled, "all found")
        await self.call(a, "/api/groups", [{"name": "Front", "boards": []}])
        path = "/api/boards/%s/config" % b.id
        for bad in ("b3", " front ", "ALL"):
            with self.assertRaises(ValueError):
                await self.call(a, path, {"name": bad})
        await self.call(a, path, {"name": "Tree", "leds": 120})
        self.assertEqual((b.app.cfg["name"], b.app.cfg["leds"], b.app.leds.n), ("Tree", 120, 120))
        self.assertEqual(a.app.fleet.shared.get("boards")[b.id], "Tree")
        for bad in ([{"name": "tree", "boards": []}], [{"name": "X", "boards": ["nope"]}],
                    [{"name": "", "boards": []}], [{"name": "X", "boards": []}] * 2, {}, [3]):
            with self.assertRaises(ValueError):
                await self.call(a, "/api/groups", bad)

    async def test_client_refuses_to_act_as_server(self):
        a, b = self.make(2)
        await self.until(self.settled, "found")
        for path, body in (("/api/boards/all/state", {}), ("/api/groups", []),
                           ("/api/boards/%s/state" % a.id, {})):
            with self.assertRaises(ValueError):
                await self.call(b, path, body)

    async def test_strange_messages(self):
        a, b = self.make(2)
        await self.until(self.settled, "found")
        rnd = random.Random(3)
        junk = [b"", b"{", b"[]", b"3", b'{"t":"do"}', b'{"t":"here"}', b'{"t":"time"}', b'{"t":"server"}',
                b'{"t":"do","what":"write","data":{}}', b'{"t":"do","what":"read","data":{"name":"x"}}',
                b'{"t":"do","what":"state","data":[1],"n":1}', b'{"t":"answer"}', b'{"t":["x"]}']
        junk += [bytes(rnd.randrange(256) for _ in range(40)) for _ in range(50)]
        for x in (a, b):
            for j in junk:
                x.app.fleet.link.take(j, ("10.0.0.99", 1))
        await asyncio.sleep(0.5)
        self.assertTrue(self.settled())

    async def test_twenty_seven_boards(self):
        fleet.CALL, fleet.GONE = 500, 3000
        boards = self.make(27, lose=0.05, delay=0.02)
        await self.until(self.settled, "all found", 25)
        _, r = await self.call(boards[0], "/api/boards/all/state", {"pattern": "comet"})
        self.assertEqual(r["missed"], [])
        self.assertEqual({b.app.state.data["pattern"] for b in boards}, {"comet"})


class Lists(unittest.TestCase):
    def test_long_list_in_parts_any_order(self):
        import tempfile
        with tempfile.TemporaryDirectory() as x, tempfile.TemporaryDirectory() as y:
            a, b = shared.Shared(x), shared.Shared(y)
            data = {"plasma-%06d" % i: "Näme \"%d\"" % i for i in range(200)}
            a.set("boards", data)
            parts = a.parts("boards")
            random.Random(1).shuffle(parts)
            self.assertEqual([b.take(p) for p in parts], [False] * (len(parts) - 1) + [True])
            self.assertEqual(b.docs, a.docs)
            self.assertFalse(b.take(parts[0]))                  # seen already
            self.assertEqual(shared.Shared(y).docs, a.docs)     # and saved


if __name__ == "__main__":
    unittest.main()
