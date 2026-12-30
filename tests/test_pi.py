"""The Raspberry Pi version, run as systemd would, with pretend LEDs and network."""
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import push  # noqa: E402

PORT = 18099
AT = "127.0.0.1:%d" % PORT

# start.py, but with nothing real: the LEDs go into a file, and no radio
RUN = """
import sys, os, asyncio, json
sys.dont_write_bytecode = True
sys.path.insert(0, %(pi)r)
import start
root = start.ROOT
slot, change = start.choose(start.read())
if change:
    json.dump(change, open(root + "/boot.json", "w"))
sys.path[:0] = [root + "/app_" + slot + "/pi", root + "/app_" + slot]
import host
class Fake:
    def __init__(self, *a, buffer=None, **k):
        self.b, self.n = buffer, 0
    def update(self):
        self.n += 1
        if self.n %% 10 == 0 or not any(self.b[:256]):
            with open(root + "/leds", "wb") as f: f.write(bytes(self.b))
host.prepare(Fake)
class Quiet:
    def sendto(self, *a): pass
    def recvfrom(self, n): raise OSError
import link
link.open_socket = Quiet
asyncio.run(host.main(root, slot, host.read_key(root), %(port)d, ssdp=False))
"""


def get(path):
    with urllib.request.urlopen("http://%s%s" % (AT, path), timeout=5) as r:
        return json.loads(r.read())


class Pi(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="pi-lights-")
        os.mkdir(self.root + "/app_a")
        for n, d in dict(push.package(), **push.pi_package()).items():
            p = self.root + "/app_a/" + n
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "wb") as f:
                f.write(d)
        self.write("secrets.json", {"UPDATE_KEY": "test key"})
        self.write("config.json", {"name": "Unicorn", "role": "server", "leds": 64, "order": "RGB",
                                   "string": "other", "limit_ma": 700})
        self.go()

    def tearDown(self):
        self.p.kill()
        self.p.communicate()
        shutil.rmtree(self.root)

    def write(self, n, o):
        with open(self.root + "/" + n, "w") as f:
            json.dump(o, f)

    def go(self):
        self.p = subprocess.Popen([sys.executable, "-c", RUN % {"pi": ROOT + "/pi", "port": PORT}],
                                  env=dict(os.environ, XMAS_ROOT=self.root, XMAS_UPDATES="http://127.0.0.1:%d/update.bin" % (PORT + 1),
                                           XMAS_UPDATES_KEY=self.root + "/test.pub"), stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, text=True)
        for _ in range(100):
            try:
                return get("/api/update")
            except OSError:
                if self.p.poll() is not None:
                    self.fail(self.p.stdout.read())
                time.sleep(0.1)
        self.fail("did not start")

    def leds(self):
        with open(self.root + "/leds", "rb") as f:
            return f.read()

    def test_choose_the_leds(self):
        b = get("/api/boards")["boards"][0]
        self.assertEqual((b["info"]["kind"], b["info"]["kinds"][-1], b["info"]["most_ma"]), ("hat", "none", 3000))
        for bad in ({"kind": "lava"}, {}, {"kind": "string"}, {"kind": ["hat"]}):
            with self.assertRaises(urllib.error.HTTPError) as e:
                self.lamps(b["id"], bad)
            self.assertEqual(e.exception.code, 400)
        self.lamps(b["id"], {"kind": "none"})
        self.assertEqual(self.p.wait(10), 0)            # systemd starts it again
        self.go()
        i = get("/api/boards")["boards"][0]
        self.assertEqual((i["info"]["kind"], i["leds"], i["name"]), ("none", 1, "Unicorn"))
        # a long string, with its own supply
        self.p.terminate()
        self.p.wait(10)
        self.write("pi.json", {"leds": "string", "count": 1000})
        self.go()
        r = push.call(AT, "/api/boards/%s/config" % b["id"], {"leds": 1000, "limit_ma": 20000})
        self.assertEqual(r["missed"], [])
        push.call(AT, "/api/boards/all/state", {"colour": "#ff0000", "brightness": 100})
        time.sleep(1.5)
        wire = self.leds()
        self.assertEqual((len(wire), wire[3996] > 10), (4000, True))

    def lamps(self, who, body):
        r = urllib.request.Request("http://%s/api/boards/%s/lamps" % (AT, who), json.dumps(body).encode(),
                                   {"Content-Type": "application/json"})
        with urllib.request.urlopen(r, timeout=5) as r:
            return json.loads(r.read())

    def test_page_lights_and_stopping(self):
        with urllib.request.urlopen("http://%s/" % AT, timeout=5) as r:
            self.assertEqual(r.headers["Content-Encoding"], "gzip")
        b = get("/api/boards")["boards"][0]
        self.assertTrue(b["id"].startswith("pi-"))
        self.assertIn("Raspberry", b["info"]["board"])
        self.assertEqual(b["info"]["most_leds"], 64)
        push.call(AT, "/api/boards/all/state", {"colour": "#ff0000", "brightness": 100})
        time.sleep(1)
        wire = self.leds()
        self.assertEqual(len(wire), 256)
        self.assertGreater(wire[0], 10)         # red first
        self.assertEqual((wire[1], wire[2], wire[252] > 10), (0, 0, True))
        self.assertLessEqual(get("/api/boards")["boards"][0]["info"]["ma"], 700)
        self.p.terminate()
        self.assertEqual(self.p.wait(5), 0)
        self.assertFalse(any(self.leds()))      # dark when stopped
        self.go()
        self.assertEqual(get("/api/boards")["boards"][0]["state"]["pattern"], "solid")

    def test_debug_log(self):
        with urllib.request.urlopen("http://%s/log" % AT, timeout=5) as r:
            self.assertIn(b"Debug log", r.read())
        self.assertTrue(get("/api/status")["log"])
        push.call(AT, "/api/place", {"lat": 51.123456, "lon": -1.5, "name": "AB1 2CD", "tz": "Europe/London",
                                     "shifts": [[0, 0]]})
        push.call(AT, "/api/settings", {"password": True, "new": 'secret "pies" \\'})
        with self.assertRaises(urllib.error.HTTPError):
            get("/api/log")
        with self.assertRaises(SystemExit):
            push.call(AT, "/api/log?after=0")
        with self.assertRaises(SystemExit):
            push.call(AT, "/api/log?file=../config.json", key="test key")
        with self.assertRaises(SystemExit):
            push.call(AT, "/api/log?file=debug.log&at=x", key="test key")
        time.sleep(5)
        r = push.call(AT, "/api/log?after=0", key="test key")
        again = push.call(AT, "/api/log?after=%d" % r["next"], key="test key")
        self.assertLess(len(again["lines"]), 10)
        import get_log
        text = get_log.fetch(AT, "test key")
        for want in ("started (", "GET /log: 200", "POST /api/settings: 200", "/api/log: 401", "health", "Europe/London"):
            self.assertIn(want, text)
        with open(self.root + "/settings.json") as f:
            s = json.load(f)["data"]
        for secret in ("pies", "51.1", "AB1", s["hash"], s["salt"], s["key"], s["echo"]):
            self.assertNotIn(secret, text)
        # frozen: it says where, before systemd steps in
        self.p.send_signal(signal.SIGSTOP)
        time.sleep(0.2)
        self.p.send_signal(signal.SIGCONT)
        self.p.send_signal(signal.SIGABRT)      # what systemd's watchdog does
        self.p.wait(5)
        self.go()
        lines = push.call(AT, "/api/log?after=0", key="test key")["lines"]
        self.assertTrue(any("crash" in x and "last time" in x for x in lines), lines[:5])
        self.p.terminate()
        self.p.wait(5)
        self.go()
        self.assertTrue(any("asked" in x or "power" in x for x in
                            push.call(AT, "/api/log?after=0", key="test key")["lines"][:3]))

    def test_packing_and_freezing(self):
        sys.path.insert(0, ROOT + "/pi")
        import debuglog
        keep = debuglog.SIZE, debuglog.KEEP, debuglog.STUCK, debuglog.WRITE
        debuglog.SIZE, debuglog.KEEP, debuglog.STUCK, debuglog.WRITE = 2000, 2, 0.3, 99
        try:
            log = debuglog.Log(self.root + "/log2")
            log.add("x", "one\ntwo \x1b[2J")
            self.assertTrue(log.since(0)[1][0].endswith("one | two ?[2J"))
            for k in range(4):
                log.add("x", "y" * 1000)
                log.add("x", "y" * 1000)
                log.flush()
                time.sleep(1.05)
            self.assertEqual([n.endswith(".gz") for n in log.names()], [True, True])
            self.assertEqual(log.read(log.names()[0]).count("\n"), 2)
            self.assertEqual((log.since(log.number)[1], len(log.since(2)[1])), ([], log.number - 2))
            log.alive = time.monotonic()
            time.sleep(1.4)
            self.assertIn("test_packing", log.since(0)[1][-1])
        finally:
            debuglog.SIZE, debuglog.KEEP, debuglog.STUCK, debuglog.WRITE = keep
            import faulthandler
            faulthandler.disable()

    def test_update_and_going_back(self):
        files = dict(push.package(), **push.pi_package())
        self.assertEqual(push.send(AT, files, "x", "test key", say=lambda *a, **k: None), "a")
        self.assertEqual(self.p.wait(8), 0)     # it stops, and systemd starts it again
        u = self.go()
        self.assertEqual((u["slot"], u["trial"]), ("b", True))
        for k in range(2):                      # keeps dying before it is proved
            self.p.kill()
            self.p.wait()
            u = self.go()
        self.assertEqual((u["slot"], u["trial"], u["failed"]), ("a", False, True))


class Name(unittest.IsolatedAsyncioTestCase):
    """The helper that gives out xmas-lights.local can run without doing so."""

    async def test_checked(self):
        sys.path.append(os.path.join(ROOT, "pi"))
        import host
        import types
        answers, started = ["", "xmas-lights.local\t10.0.0.1\n"], []

        class Helper:
            def __init__(self, command, **k):
                started.append(command)

            def poll(self):
                return None

            def terminate(self):
                pass

            def wait(self):
                pass
        n = host.Net("xmas-lights")
        n.ip = "10.0.0.1"
        old = host.subprocess
        host.subprocess = types.SimpleNamespace(
            Popen=Helper, DEVNULL=None, SubprocessError=subprocess.SubprocessError,
            run=lambda *a, **k: types.SimpleNamespace(stdout=answers.pop(0)))
        try:
            for _ in range(3):
                n.publish()
            self.assertEqual(len(started), 1)
            await n.check_name()            # it is not there
            n.publish()
            self.assertEqual(len(started), 2)
            await n.check_name()            # now it is
            n.publish()
            self.assertEqual(len(started), 2)
        finally:
            host.subprocess = old


if __name__ == "__main__":
    unittest.main()
