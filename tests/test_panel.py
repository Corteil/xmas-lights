"""LEDs in rows and columns: where they are, and how the patterns use them."""
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "tests", "shim"), os.path.join(ROOT, "device", "app"), os.path.join(ROOT, "pi")]
import pretend  # noqa: E402
import api  # noqa: E402
import board  # noqa: E402
import hats  # noqa: E402
import panel  # noqa: E402
import patterns  # noqa: E402
import state  # noqa: E402

TIMES = (0, 1, 999, 4096, 61234, 3600000, 0x3FFFFFFF)


def of(w, h, **k):
    return panel.Panel(panel.check(dict(k, w=w, h=h), 2000))


def grid(p, key, t, **k):
    """{(column, row): colour}"""
    buf = bytearray(p.n * 3)
    patterns.make(key, p.n, panel=p, **k)(buf, t)
    return {p.at(i): bytes(buf[i * 3:i * 3 + 3]) for i in range(p.n)}


class Where(unittest.TestCase):
    def test_wiring(self):
        for k, want in (({}, [(0, 0), (1, 0), (2, 0), (2, 1), (1, 1), (0, 1)]),
                        ({"zigzag": False}, [(0, 0), (1, 0), (2, 0), (0, 1), (1, 1), (2, 1)]),
                        ({"columns": True}, [(0, 0), (0, 1), (1, 1), (1, 0), (2, 0), (2, 1)]),
                        ({"from": "br"}, [(2, 1), (1, 1), (0, 1), (0, 0), (1, 0), (2, 0)]),
                        ({"from": "tr", "columns": True, "zigzag": False}, [(2, 0), (2, 1), (1, 0), (1, 1), (0, 0), (0, 1)])):
            p = of(3, 2, **k)
            self.assertEqual([p.at(i) for i in range(6)], want, k)

    def test_unicorns(self):
        """As in Pimoroni's unicornhat library: its _map[x][top - y]."""
        hat, phat = [panel.Panel(hats.layout(k)) for k in ("hat", "phat")]
        self.assertEqual([hat.at(i) for i in (0, 7, 8, 15, 16, 63)], [(0, 0), (0, 7), (1, 7), (1, 0), (2, 0), (7, 0)])
        self.assertEqual([phat.at(i) for i in (0, 7, 8, 24, 31)], [(0, 0), (7, 0), (0, 1), (0, 3), (7, 3)])
        for kind in hats.WIRED:
            m = hats.layout(kind)
            self.assertEqual(panel.check(m, 2000), m)
            self.assertEqual(m["w"] * m["h"], hats.KINDS[kind][0])
        self.assertIsNone(hats.layout("string"))

    def test_page_knows_the_same_wiring(self):
        with open(ROOT + "/device/app/www/index.html") as f:
            page = f.read()
        for kind, (w, h, c, z) in hats.WIRED.items():
            self.assertIn("%s:[%d,%d,%d,%d]" % (kind, w, h, c, z), page)


class Patterns(unittest.TestCase):
    def test_all_fit(self):
        for w, h in ((1, 1), (8, 4), (17, 7), (1, 30), (30, 1)):
            for move in panel.MOVES:
                p = of(w, h, move=move, columns=True)
                for key in patterns.ORDER:
                    for t in TIMES:
                        self.assertEqual(len(grid(p, key, t)), w * h)

    def test_moves_across(self):
        for k in ({}, {"from": "br", "columns": True, "zigzag": False}):
            g = grid(of(16, 8, move="right", **k), "rainbow", 500, size=16)
            self.assertTrue(all(g[x, y] == g[x, 0] for x, y in g))
            self.assertGreater(len(set(g.values())), 10)
            left = grid(of(16, 8, move="left", **k), "rainbow", 500, size=16)
            self.assertTrue(all(left[x, y] == g[15 - x, y] for x, y in g))
            g = grid(of(16, 8, move="down", **k), "rainbow", 500, size=16)
            self.assertTrue(all(g[x, y] == g[0, y] for x, y in g))
            g = grid(of(16, 8, move="diagonal", **k), "rainbow", 500, size=16)
            self.assertTrue(all(g[x, y] == g[x - 1, y + 1] for x, y in g if x and y < 7))

    def test_same_picture_however_it_is_wired(self):
        for key in patterns.ORDER:
            a = grid(of(8, 8), key, 5000)
            self.assertEqual(a, grid(of(8, 8, columns=True, zigzag=False, **{"from": "tr"}), key, 5000), key)

    def test_random_ones_use_every_led(self):
        self.assertGreater(len({c for (x, y), c in grid(of(8, 8), "tree", 0).items() if x == 0}), 2)

    def test_chase_only(self):
        g = grid(of(8, 8), "solid", 0, choice="chase")
        self.assertTrue(all(g[x, y] == g[x, 0] for x, y in g))
        g = grid(of(8, 8), "red_green", 0)              # swapping: a chessboard
        self.assertTrue(all(g[x, y] != g[x - 1, y] for x, y in g if x))
        self.assertTrue(all(g[x, y] != g[x, y - 1] for x, y in g if y))

    def test_whole_columns_and_rows(self):
        for key in patterns.ORDER:
            for move in panel.MOVES:
                for wide in (1, 2, 3, 16):
                    for t in TIMES:
                        g = grid(of(8, 4, fill="rows", wide=wide, move=move), key, t)
                        self.assertTrue(all(g[x, y] == g[0, y // wide * wide] for x, y in g), key)
                        if key not in ("icicles", "party"):
                            g = grid(of(8, 4, fill="columns", wide=wide, move=move), key, t)
                            self.assertTrue(all(g[x, y] == g[x // wide * wide, 0] for x, y in g), key)
        g = grid(of(8, 4, fill="columns", wide=2), "tree", 0)       # a Unicorn pHAT in a lamp
        self.assertGreater(len(set(g.values())), 2)

    def test_icicles_run_down(self):
        p = of(8, 16)
        tops = []
        for t in range(0, 3072, 64):
            g = grid(p, "icicles", t)
            tops.append(max(range(16), key=lambda y: sum(g[0, y])))
        most = max(range(len(tops)), key=lambda i: tops[i])
        self.assertGreater(tops[most], 12)              # one gets to the bottom of its column

    def test_party(self):
        g = grid(of(8, 8), "party", 0)                  # starts with the rainbow
        self.assertTrue(all(g[x, y] == g[x, 0] for x, y in g))


class Setting(unittest.IsolatedAsyncioTestCase):
    def test_check(self):
        old = dict(board.DEFAULTS)
        m = {"w": 16, "h": 8, "from": "bl", "columns": True, "zigzag": False, "move": "up", "fill": "rows", "wide": 2}
        c = state.check_config(old, {"matrix": m})
        self.assertEqual((c["matrix"], c["leds"]), (m, 128))
        self.assertEqual(state.check_config(c, {"leds": 128, "name": "x"})["matrix"], m)
        with self.assertRaisesRegex(ValueError, "16 x 8"):
            state.check_config(c, {"leds": 50})
        self.assertEqual(state.check_config(c, {"matrix": None, "leds": 50})["leds"], 50)
        for bad in ([], {"w": 8}, {"w": 0, "h": 8}, {"w": 100, "h": 100}, {"w": True, "h": 1}, {"w": 8, "h": 8, "from": "x"},
                    {"w": 8, "h": 8, "move": "in"}, {"w": 8, "h": 8, "zigzag": 1}, {"w": 8, "h": 8, "move": []},
                    {"w": 8, "h": 8, "fill": "x"}, {"w": 8, "h": 8, "wide": 0}, {"w": 8, "h": 8, "wide": "2"}):
            with self.assertRaises(ValueError, msg=str(bad)):
                state.check_config(old, {"matrix": bad})

    def test_choosing_leds(self):
        with tempfile.TemporaryDirectory() as t:
            c = hats.change(t, {"leds": 64}, "phat")
            self.assertEqual((c["leds"], c["matrix"]), (32, hats.layout("phat")))
            self.assertIsNone(hats.change(t, c, "string", 256)["matrix"])
            c = {"leds": 256, "matrix": {"w": 32, "h": 8}}
            self.assertEqual(hats.change(t, c, "string", 256)["matrix"], c["matrix"])
            self.assertIsNone(hats.change(t, c, "string", 100)["matrix"])

    async def test_board(self):
        net = pretend.Network(delay=0.01)
        b = pretend.Board(net, 1, name="Wall", role="server", leds=50)
        self.addCleanup(b.stop)
        a, path = b.start(), "/api/boards/%s/" % b.id
        self.assertIsNone(a.report()["matrix"])
        with self.assertRaisesRegex(ValueError, "no panel"):
            await api.handle(a, "POST", path + "test", {"colour": 3})
        await api.handle(a, "POST", path + "config", {"matrix": {"w": 8, "h": 4, "columns": True}, "limit_ma": 3000})
        self.assertEqual((a.leds.n, a.report()["leds"], a.report()["matrix"]["move"]), (32, 32, "right"))
        await api.handle(a, "POST", path + "test", {"colour": 3})
        a.frame()
        p = a.panel()
        at = {p.at(i): tuple(bool(v) for v in a.leds.wire[i * 4:i * 4 + 3]) for i in range(32)}
        self.assertEqual((at[0, 0], at[7, 0], at[0, 3], at[1, 1]),
                         ((True,) * 3, (True, False, False), (False, False, True), (False,) * 3))
        await api.handle(a, "POST", path + "test", {"colour": None})
        await api.handle(a, "POST", path + "state", {"pattern": "rainbow", "size": 8})
        a.frame()
        self.assertEqual(a.leds.wire[0:4], a.leds.wire[4:8])            # down the first column
        self.assertNotEqual(a.leds.wire[0:4], a.leds.wire[8 * 4:9 * 4])
        # taken away again
        await api.handle(a, "POST", path + "config", {"matrix": None, "leds": 50})
        a.frame()
        self.assertEqual((a.leds.n, a.panel()), (50, None))


if __name__ == "__main__":
    unittest.main()
