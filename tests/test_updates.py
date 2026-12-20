"""New versions from a pretend GitHub."""
import http.server
import json
import os
import subprocess
import sys
import threading
import time
import types
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "tests", "shim"), os.path.join(ROOT, "tools"), os.path.join(ROOT, "tests")]
import push  # noqa: E402
import release  # noqa: E402
import test_pi  # noqa: E402
import updates  # noqa: E402

AT = test_pi.AT


def new_key(path):
    subprocess.run(["openssl", "genpkey", "-algorithm", "ED25519", "-out", path + ".key"], check=True, capture_output=True)
    subprocess.run(["openssl", "pkey", "-in", path + ".key", "-pubout", "-out", path + ".pub"], check=True)
    return path + ".key"


class FromGitHub(test_pi.Pi):
    test_page_lights_and_stopping = test_debug_log = test_packing_and_freezing = test_update_and_going_back = None

    def setUp(self):
        self.data = None
        me = self

        class Hub(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200 if me.data else 404)
                self.send_header("Last-Modified", "Sun, 20 Dec 2026 19:54:30 GMT")
                self.end_headers()
                self.wfile.write(me.data or b"")

            def log_message(self, *a):
                pass
        self.hub = http.server.ThreadingHTTPServer(("127.0.0.1", test_pi.PORT + 1), Hub)
        threading.Thread(target=self.hub.serve_forever, daemon=True).start()
        super().setUp()
        self.key = new_key(self.root + "/test")

    def tearDown(self):
        super().tearDown()
        self.hub.shutdown()
        self.hub.server_close()

    def new(self, version, key=None, change=lambda f, p: None, notes="Snow is whiter"):
        f, p = push.package(), push.pi_package()
        was = push.version_of(f)
        f["app.py"] = f["app.py"].replace(b'VERSION = "%s"' % was.encode(), b'VERSION = "%s"' % version.encode())
        change(f, p)
        return release.bundle(version, notes, f, p, key or self.key)

    def do(self, **o):
        return push.call(AT, "/api/updates", o)

    def check(self):
        self.do(do="check")
        for _ in range(60):
            u = test_pi.get("/api/updates")
            if not u["working"]:
                return u
            time.sleep(0.1)
        self.fail("still looking")

    def test_look_refuse_and_install(self):
        self.assertIn("Nothing has been released", self.check()["said"])
        good = self.new("9.0.1", change=lambda f, p: p.update({"pi/log.html": b"new log page"}))
        # not signed with the right key, changed on the way, or not an update at all
        for bad in (self.new("9.0.2", new_key(self.root + "/other")), good.replace(b"Snow", b"Sn0w"),
                    good.split(b"\n", 1)[1], b"hello", b"\n"):
            self.data = bad
            u = self.check()
            self.assertEqual((u["new"], u["bad"]), (None, True))
            self.assertIn("not signed", u["said"])
            with self.assertRaises(SystemExit):
                self.do(do="install")
        self.data = self.new("0.0.1")
        u = self.check()
        self.assertEqual((u["new"], u["bad"]), (None, False))
        self.assertEqual(u["github"], "0.0.1")         # shown even when it is older
        self.data = good
        u = self.check()
        self.assertEqual((u["new"], u["notes"], u["behind"]), ("9.0.1", "Snow is whiter", ["Unicorn"]))
        self.assertEqual(u["github"], "9.0.1")
        self.assertEqual(u["github_date"], 1797796470)       # from Last-Modified
        self.assertEqual(test_pi.get("/api/status")["update"]["new"], "9.0.1")
        self.assertIn("Version 9.0.1 is available", [e[1] for e in test_pi.get("/api/status")["events"]])
        self.do(do="install")
        self.assertEqual(self.p.wait(20), 0)        # systemd would start it again
        u = self.go()
        self.assertEqual((u["slot"], u["trial"]), ("b", True))
        u = test_pi.get("/api/updates")
        self.assertEqual((u["mine"], u["new"], u["behind"]), ("9.0.1", None, []))
        import urllib.request
        with urllib.request.urlopen("http://%s/log" % AT, timeout=5) as r:
            self.assertEqual(r.read(), b"new log page")     # its own part came too
        with self.assertRaises(SystemExit):
            self.do(do="install")

    def test_broken_version_goes_back(self):
        def spoil(f, p):
            p["pi/host.py"] = b"raise SystemExit('spoiled')\n"
        self.data = self.new("9.1.0", change=spoil)
        self.check()
        self.do(do="install")
        self.p.wait(20)
        for _ in range(2):                          # two tries, each dies
            p = subprocess.run([sys.executable, "-c", test_pi.RUN % {"pi": ROOT + "/pi", "port": test_pi.PORT}],
                               env=dict(os.environ, XMAS_ROOT=self.root), capture_output=True, text=True, timeout=20)
            self.assertIn("spoiled", p.stderr)
        u = self.go()
        self.assertEqual((u["slot"], u["failed"]), ("a", True))
        u = test_pi.get("/api/updates")
        self.assertEqual((u["new"], u["bad"]), ("9.1.0", True))
        self.assertIn("went back", u["said"])
        with open(self.root + "/updates.json") as f:
            self.assertEqual(json.load(f)["failed"], "9.1.0")       # not tried again by itself

    def test_settings_and_password(self):
        u = self.do(do="auto", on=True, hour=23)
        self.assertEqual((u["auto"], u["hour"]), (True, 23))
        for bad in ({"do": "auto", "on": 1, "hour": 3}, {"do": "auto", "on": True, "hour": 24}, {"do": "x"}, {}):
            with self.assertRaises(SystemExit):
                self.do(**bad)
        push.call(AT, "/api/settings", {"password": True, "new": "mince pies"})
        for o in ({"do": "install"}, {"do": "check"}):
            with self.assertRaises(SystemExit) as e:
                self.do(**o)
            self.assertIn("log in", str(e.exception))


class Order(unittest.TestCase):
    """The round of the boards, with a pretend sender."""

    def go(self, fails):
        sent, ends, restarts = [], [], []
        self.restarts = restarts
        u = updates.Updates.__new__(updates.Updates)
        u.app = types.SimpleNamespace(id="pi-me", updater=types.SimpleNamespace(key="k"))
        u._now, u._end = lambda t: None, lambda *a: ends.append(a)
        old = updates.sender.send, updates.sender.prove, updates.time.sleep

        def send(ip, files, version, key, say, restart=None):
            sent.append((ip, "pi/x" in files, "server.py" in files))
            restarts.append(restart is not None)
            if fails == "lost " + ip:
                raise updates.sender.Failed("Lost the board")
            return "a"
        updates.sender.send, updates.sender.prove = send, lambda ip, slot, say: ip != fails
        updates.time = types.SimpleNamespace(sleep=lambda s: None)
        try:
            u._all([("plasma-1", "One", "1", False), ("plasma-2", "Two", "2", True), ("pi-me", "Pi", "3", False)],
                   {"version": "2", "files": {"a": b"", "server.py": b""}, "pi": {"pi/x": b""}}, lambda f, *a: f(*a), None)
        finally:
            updates.sender.send, updates.sender.prove = old[:2]
            updates.time = time
        return sent, ends

    def test_order_and_stopping(self):
        self.assertEqual(self.go(None)[0], [("1", False, True), ("2", False, False), ("3", True, True)])
        self.assertEqual(self.restarts, [True, True, False])    # the Pi does not restart itself first
        sent, ends = self.go("1")
        self.assertEqual(len(sent), 1)
        self.assertIn("One was not updated: it went back to its old version. Nothing else", ends[0][0])
        sent, ends = self.go("lost 2")
        self.assertEqual(len(sent), 2)
        self.assertEqual(ends, [("Two was not updated: Lost the board. One went well; the rest were left alone.", "2")])

    def test_numbers(self):
        self.assertGreater(updates.number("0.10.0"), updates.number("0.9.12"))
        self.assertEqual(updates.number("x"), (0,))



if __name__ == "__main__":
    unittest.main()
