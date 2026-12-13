import asyncio
import hashlib
import hmac
import importlib.util
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "tests", "shim"), os.path.join(ROOT, "device", "app")]

import pretend  # noqa: E402
import update  # noqa: E402
import web  # noqa: E402


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, path))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


boot, push = load("bootmain", "device/main.py"), load("pushtool", "tools/push.py")
KEY = "k" * 64
FILES = {"app.py": b"VERSION = 1\n", "patterns/x.py": b"x" * 5000, "www/index.html.gz": bytes(range(256)) * 20}


class Boot(unittest.TestCase):
    def test_trial_runs_out_then_goes_back(self):
        b, ran = {"good": "a", "try": "b", "left": update.TRIES}, []
        for _ in range(5):
            slot, change = boot.choose(b)
            ran.append(slot)
            b = change or b
        self.assertEqual(ran, ["b", "b", "a", "a", "a"])
        self.assertEqual(b, {"good": "a", "failed": "b"})

    def test_missing_or_damaged(self):
        self.assertEqual(boot.read(), {"good": "a"})
        self.assertEqual(boot.choose({"good": "b"}), ("b", None))
        self.assertEqual(boot.choose({"good": "b", "try": "z"}), ("b", None))


class Sign(unittest.TestCase):
    def test_is_real_hmac(self):
        for key in ("", "a", "k" * 64, "long" * 40):
            self.assertEqual(update.sign(key, ["he", "", "llo"]), hmac.new(key.encode(), b"hello", "sha256").hexdigest())

    def test_names(self):
        for n in ("app.py", "patterns/a_b.py", "www/index.html.gz"):
            self.assertTrue(update.good_name(n))
        for n in ("", "/app.py", "../main.py", "a/../b", "a/b/c/d", "a b", 3, "x" * 61, "a\nb"):
            self.assertFalse(update.good_name(n), n)


class Updates(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.b = pretend.Board(pretend.Network(), 1, name="B1", role="server")
        self.app = self.b.start()
        self.u = self.app.updater
        self.u.key = KEY
        self.resets = 0
        self.u.reset = self.reset
        self.server = await web.start(self.app, "/nowhere", 0, "127.0.0.1")
        self.ip = "127.0.0.1:%d" % self.server.sockets[0].getsockname()[1]
        self.old = update.PROVE, update.GIVE_UP

    async def asyncTearDown(self):
        update.PROVE, update.GIVE_UP = self.old
        self.server.close()
        self.b.stop()

    def reset(self):
        self.resets += 1

    def boot(self):
        with open(self.b.root + "/boot.json") as f:
            return json.load(f)

    def request(self, files=FILES, key=KEY, **k):
        listing = {n: [len(d), hashlib.sha256(d).hexdigest()] for n, d in files.items()}
        m = {"version": "9", "files": listing,
             "signature": update.sign(key, update.words(self.u.nonce, "9", listing))}
        m.update(k)
        return m

    async def give(self, name, data, length=None):
        left = [data]

        async def read(n):
            part, left[0] = left[0][:n], left[0][n:]
            return part
        await self.u.file(name, len(data) if length is None else length, read)

    async def test_the_start_is_in_the_list(self):
        self.u.begin(self.request())
        text = self.app.events.list()[0][1]
        self.assertTrue(text.startswith("Update to 9 started on B1 (was 0."), text)

    async def test_a_board_that_will_not_start_is_restarted_first(self):
        import sender
        old = sender.BEGIN_TRIES, sender.PAUSE
        sender.BEGIN_TRIES, sender.PAUSE = 2, 0
        self.addCleanup(lambda: setattr(sender, "BEGIN_TRIES", old[0]) or setattr(sender, "PAUSE", old[1]))
        begin, asked = self.u.begin, []

        def stuck(m):
            if not asked:
                raise RuntimeError("short of memory")
            return begin(m)
        self.u.begin = stuck
        said = []
        slot = await asyncio.to_thread(push.send, self.ip, FILES, "9", KEY, lambda *a, **k: said.append(a),
                                       lambda: asked.append(1) or self.ip)
        self.assertEqual((slot, asked), ("a", [1]))
        self.assertIn(("  it will not start the update: restarting it first",), said)
        self.u.begin, asked[:] = stuck, []
        with self.assertRaises(SystemExit):         # and without a way to restart it
            await asyncio.to_thread(push.send, self.ip, FILES, "9", KEY, lambda *a, **k: None)

    async def test_sent_by_the_tool(self):
        said = []
        slot = await asyncio.to_thread(push.send, self.ip, FILES, "9", KEY, lambda *a, **k: said.append(a))
        self.assertEqual(slot, "a")
        self.assertFalse(web._in_use)
        self.assertEqual(self.boot(), {"good": "a", "try": "b", "left": update.TRIES})
        for n, d in FILES.items():
            with open(self.b.root + "/app_b/" + n, "rb") as f:
                self.assertEqual(f.read(), d)
        self.assertEqual(self.resets, 0)        # the answer goes out first
        await asyncio.sleep(1.2)
        self.assertEqual(self.resets, 1)

    async def test_wrong_key_changes_nothing(self):
        os.mkdir(self.b.root + "/app_b")
        with self.assertRaises(SystemExit):
            await asyncio.to_thread(push.send, self.ip, FILES, "9", "wrong", lambda *a, **k: None)
        self.assertTrue(os.path.isdir(self.b.root + "/app_b"))
        self.assertFalse(os.path.exists(self.b.root + "/boot.json"))

    async def test_refusals(self):
        good = self.request()
        bad = [dict(good, signature=None), dict(good, signature=""), dict(good, version="8"), dict(good, files=[]),
               dict(good, files=3), {}, [], None, self.request({"../main.py": b"", "app.py": b""}),
               self.request({"patterns/x.py": b"x"}), self.request({"app.py": bytes(update.MOST), "b.py": b"1"})]
        for m in bad:
            with self.assertRaises(ValueError):
                self.u.begin(m)
        again = self.request()
        self.u.begin(again)
        with self.assertRaises(ValueError):     # the same message cannot be used twice
            self.u.begin(again)
        self.u.trial = True
        with self.assertRaises(ValueError):
            self.u.begin(self.request())
        self.u.trial, self.u.key = False, ""
        with self.assertRaises(ValueError):
            self.u.begin(self.request(key=""))

    async def test_damaged_files(self):
        with self.assertRaises(ValueError):
            await self.give("app.py", b"x")     # nothing begun
        self.u.begin(self.request())
        for name, data, length in (("main.py", b"x", None), ("app.py", b"short", None),
                                   ("app.py", b"X" * len(FILES["app.py"]), None),
                                   ("app.py", b"VER", len(FILES["app.py"]))):
            with self.assertRaises(ValueError):
                await self.give(name, data, length)
        with self.assertRaises(ValueError):
            await self.u.finish()
        for n, d in FILES.items():
            await self.give(n, d)
        with open(self.b.root + "/app_b/app.py", "ab") as f:
            f.write(b"!")                       # goes bad after it was stored
        with self.assertRaises(ValueError):
            await self.u.finish()
        self.assertFalse(os.path.exists(self.b.root + "/boot.json"))

    async def trial(self, well):
        self.u._write({"good": "a", "try": "b", "left": 1})
        self.u.running("b")
        self.assertTrue(self.u.trial)
        task = asyncio.create_task(self.u.run(well))
        await asyncio.sleep(1.8)
        task.cancel()

    async def test_kept_when_it_works(self):
        update.PROVE = 600
        await self.trial(lambda: True)
        self.assertEqual((self.boot(), self.u.trial, self.resets), ({"good": "b"}, False, 0))

    async def test_restarts_when_it_does_not(self):
        update.GIVE_UP = 600
        await self.trial(lambda: False)
        self.assertGreater(self.resets, 0)
        self.assertEqual(self.boot()["good"], "a")

    async def test_old_version_is_not_on_trial(self):
        self.u._write({"good": "a", "failed": "b"})
        self.u.running("a")
        self.assertFalse(self.u.trial)
        self.assertTrue(update.Updater(self.app, KEY, self.b.root).failed)


class Pieces(unittest.TestCase):
    def test_same_as_json(self):
        for o in ({}, [], 3, None, "a\"b", {"a": {}, "b": [], "c": [1, [2, {"d": [3, {"e": 4}]}]]}, [{"x": None}, (1, 2)]):
            self.assertEqual("".join(web._pieces(o)), json.dumps(o))
        import api
        longest = max(map(len, web._pieces(api.pattern_list())))
        self.assertLess(longest, 200)


class Package(unittest.TestCase):
    def test_everything_is_in_it(self):
        files = push.package()
        for n in ("app.py", "update.py", "patterns/__init__.py", "www/index.html.gz"):
            self.assertIn(n, files)
        self.assertTrue(all(update.good_name(n) for n in files))
        self.assertLess(sum(map(len, files.values())), update.MOST)
        self.assertNotIn("secrets.py", files)


if __name__ == "__main__":
    unittest.main()
