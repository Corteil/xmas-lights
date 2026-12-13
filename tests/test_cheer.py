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
