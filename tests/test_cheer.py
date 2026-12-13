"""The CheerLights pattern and feed."""
import asyncio
import os
import sys
import types
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_phase4 as p4  # noqa: E402

import cheer  # noqa: E402
import patterns  # noqa: E402
import state  # noqa: E402

M = patterns.load("cheerlights")


def tearDownModule():
    # leave the pattern as it starts, for the other tests
    M._now[:] = [M.WAITING, M.WAITING, None]
    M._new[0] = M.WAITING


class Feed(unittest.TestCase):
    def test_parse(self):
        ok = b"HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\n\r\n#FDF5E6"
        self.assertEqual(cheer.parse(ok), (0xfd, 0xf5, 0xe6))
        for bad in (b"", b"HTTP/1.1 404 Not Found\r\n\r\n#ff0000", b"HTTP/1.1 200 OK\r\n\r\nred",
                    b"HTTP/1.1 200 OK\r\n\r\n", b"HTTP/1.1 200 OK\r\n\r\n#gg0000", b"HTTP/1.1 200 OK\r\n\r\n\xff\xfe"):
            self.assertIsNone(cheer.parse(bad), bad)

    def test_fades_to_a_new_colour(self):
        M.take((0, 0, 0))
        buf = bytearray(3 * 4)
        draw = M.make((), 4)
        draw(buf, 0)
        draw(buf, 5000)
        self.assertEqual(buf[:3], bytes((0, 0, 0)))
        M.take((255, 0, 200))
        draw(buf, 10000)
        self.assertEqual(buf[:3], bytes((0, 0, 0)))
        draw(buf, 11000)
        self.assertTrue(100 < buf[0] < 155, buf[:3])
        draw(buf, 12000)
        self.assertEqual(buf[:3], bytes((255, 0, 200)))
        self.assertEqual(buf[9:12], bytes((255, 0, 200)))

    def test_only_fetched_while_shown(self):
        app = types.SimpleNamespace(state=types.SimpleNamespace(data={"on": True, "pattern": "fire"}),
                                    fleet=types.SimpleNamespace(boards={"b": [None, 0, {"state": {"on": True, "pattern": "fire"}}]},
                                                                online=lambda who: True))
        self.assertFalse(cheer.wanted(app))
        app.fleet.boards["b"][2]["state"]["pattern"] = "cheerlights"
        self.assertTrue(cheer.wanted(app))
        app.fleet.boards["b"][2]["state"]["on"] = False
        self.assertFalse(cheer.wanted(app))

    @unittest.skipUnless(os.environ.get("NET"), "set NET=1 to read the real feed")
    def test_real_feed(self):
        self.assertEqual(len(asyncio.run(cheer.fetch(None))), 3)


class Modes(unittest.TestCase):
    def tearDown(self):
        tearDownModule()

    def test_each_mode_keeps_its_own_speed_and_size(self):
        path = os.path.join(self.tmp(), "state.json")
        s = state.State(path)
        s.change({"pattern": "fire", "speed": 70})
        s.change({"pattern": "cheerlights", "choice": "flash", "speed": 10})
        s.change({"choice": "chase", "speed": 90, "size": 12})
        s.change({"choice": "random"})
        self.assertEqual(s.current()["speed"], 50)
        s.change({"speed": 30})
        for mode, speed in (("flash", 10), ("chase", 90), ("random", 30), ("steady", 50)):
            s.change({"choice": mode})
            self.assertEqual(s.current()["speed"], speed, mode)
        s.change({"choice": "chase"})
        self.assertEqual(s.current()["size"], 12)
        s.change({"pattern": "fire"})
        self.assertEqual(s.current()["speed"], 70)          # other patterns as before
        s.save()
        again = state.State(path)
        again.change({"pattern": "cheerlights", "choice": "flash"})
        self.assertEqual(again.current()["speed"], 10)
        self.assertIsNone(patterns.speed_of(M, "steady"))
        self.assertEqual(patterns.speed_of(M, "chase"), M.SPEEDS["chase"])

    def test_every_pattern_keeps_its_own_speed(self):
        path = os.path.join(self.tmp(), "state.json")
        s = state.State(path)
        s.change({"pattern": "rainbow", "speed": 60})       # before 0.9.17 this was for all
        s.change({"pattern": "fire", "speed": 80})
        s.change({"pattern": "twinkle"})
        self.assertEqual(s.current()["speed"], 50)  # the rainbow change was its own
        s.change({"pattern": "twinkle", "speed": 20, "colours": ["#ff0000"]})
        s.change({"pattern": "fire"})
        self.assertEqual(s.current()["speed"], 80)
        s.save()
        again = state.State(path)
        for key, speed in (("fire", 80), ("twinkle", 20), ("rainbow", 60), ("comet", 50)):
            again.change({"pattern": key})
            self.assertEqual(again.current()["speed"], speed, key)

    def test_solid_flash_switch_is_the_flash_mode(self):
        s = state.State(None)
        s.change({"pattern": "solid", "flash": True, "second": "#000000"})     # as 0.9.16 schedules
        self.assertEqual((s.current()["choice"], s.current()["flash"]), ("flash", True))
        s.change({"choice": "chase"})
        self.assertFalse(s.current()["flash"])
        s.change({"flash": False})                  # Alexa's colours do this: leaves Chase alone
        self.assertEqual(s.current()["choice"], "chase")
        s.change({"choice": "flash"})
        s.change({"flash": False})
        self.assertEqual(s.current()["choice"], "steady")

    def test_the_four_patterns_modes(self):
        n = 30
        def moves(key, choice, **k):
            draw = patterns.make(key, n, k.get("colours"), None, 100, None, choice)
            frames = set()
            for t in range(0, 8000, 40):
                buf = bytearray(3 * n)
                draw(buf, t)
                frames.add(bytes(buf))
            return len(frames)
        for key, choice in (("solid", "chase"), ("solid", "random"), ("warm_white", "random"),
                            ("candy_cane", "chase"), ("red_green", "swap"), ("red_green", "chase")):
            self.assertGreater(moves(key, choice), 1, (key, choice))
        for key, choice in (("solid", "steady"), ("warm_white", "steady"), ("candy_cane", "still")):
            self.assertEqual(moves(key, choice), 1, (key, choice))
        buf = bytearray(3 * n)
        patterns.make("warm_white", n, None, None, 100, None, "random")(buf, 0)
        self.assertGreaterEqual(min(buf[0::3]), 255 * 90 // 255)    # a gentle sparkle: never dark

    def tmp(self):
        import tempfile
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        return d.name

    def test_modes_draw(self):
        M.take((200, 100, 0))
        M._now[:] = [(200, 100, 0), (200, 100, 0), None]
        n = 30
        for mode in ("flash", "chase", "random"):
            draw = patterns.make("cheerlights", n, None, 5, 100, None, mode)
            frames = set()
            for t in range(0, 6000, 50):
                buf = bytearray(3 * n)
                draw(buf, t)
                frames.add(bytes(buf))
            self.assertGreater(len(frames), 1, mode)
            self.assertTrue(any(any(f) for f in frames), mode)
        buf = bytearray(3 * n)
        patterns.make("cheerlights", n, None, 5, 100, None, "flash")(buf, 1500)
        self.assertEqual(bytes(buf), bytes(3 * n))           # the dark half
        patterns.make("cheerlights", n, None, 5, 100, None, "chase")(buf, 0)
        self.assertEqual([buf[3 * i] for i in range(12)], [200] * 5 + [0] * 5 + [200] * 2)


class Shared(unittest.IsolatedAsyncioTestCase):
    setUp, asyncTearDown, start = p4.Running.setUp, p4.Running.asyncTearDown, p4.Running.start

    async def test_the_colour_goes_to_the_boards(self):
        await self.start(2)
        b = self.boards[1].app
        # the pretend boards share one pattern module, so look at the messages
        got = []
        b.fleet._cheer = lambda m: got.append(m.get("cheer"))
        M.take((10, 20, 30))
        for _ in range(100):
            if "#0a141e" in got:
                break
            await asyncio.sleep(0.05)
        self.assertIn("#0a141e", got)


if __name__ == "__main__":
    unittest.main()
