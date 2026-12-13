import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "tests", "shim"), os.path.join(ROOT, "device", "app")]

import micropython  # noqa: E402,F401
import board  # noqa: E402
import state  # noqa: E402
import status  # noqa: E402

PORT = 18080
ME = "/api/boards/plasma-000001"


class Checks(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = self.dir.name + "/state.json"
        self.s = state.State(self.path)

    def tearDown(self):
        self.dir.cleanup()

    def test_bad_changes_are_refused_whole(self):
        before = self.s.current()
        for bad in ({"on": 1}, {"pattern": "nope"}, {"pattern": ["x"]}, {"brightness": 0},
                    {"brightness": 101}, {"brightness": True}, {"speed": 5.5}, {"speed": "9"},
                    {"brightness": 20, "speed": -1}, {"size": 20}, {"colours": []},
                    {"colours": ["red"]}, {"colours": ["#12345g"]}, {"colours": "#ffffff"},
                    {"colours": ["#ffffff"] * 11}, {"pattern": "party", "colours": ["#ffffff"]},
                    {"pattern": "rainbow", "size": 4}, {"pattern": "rainbow", "size": 1001}, [], 3):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.s.change(bad)
            self.assertEqual(self.s.current(), before)

    def test_colours_and_size_are_kept_per_pattern(self):
        self.s.change({"pattern": "rainbow", "size": 303, "colours": ["#ff0000", "#0000FF"]})
        self.s.change({"pattern": "snow"})
        self.assertNotIn("size", self.s.current())
        self.s.save()
        s = state.State(self.path)
        self.assertEqual(s.current()["pattern"], "snow")
        s.change({"pattern": "rainbow"})
        self.assertEqual((s.current()["size"], s.current()["colours"]), (303, ["#ff0000", "#0000FF"]))
        s.change({"size": None, "colours": None})
        self.assertEqual((s.current()["size"], len(s.current()["colours"])), (50, 6))

    def test_solid_steps_through_its_colours(self):
        def first():
            buf = bytearray(3)
            self.s.make(1)(buf, 0)
            return "#%02x%02x%02x" % tuple(buf)
        self.s.change({"pattern": "solid"})
        colours = self.s.current()["colours"]
        for k, c in enumerate(colours):
            self.s.change({"pick": k})
            self.assertEqual(first(), c)
        with self.assertRaises(ValueError):
            self.s.change({"pick": len(colours)})
        self.s.change({"colours": ["#010203", "#040506"]})      # shorter list, pick was 7
        self.assertEqual(self.s.current()["pick"], 1)
        self.assertEqual(first(), "#040506")
        with self.assertRaises(ValueError):
            self.s.change({"pattern": "snow", "pick": 0})

    def test_flash_and_second_colour(self):
        self.s.change({"pattern": "solid"})
        self.assertEqual((self.s.current()["flash"], self.s.current()["second"]), (False, "#000000"))
        self.s.change({"flash": True, "second": "#0000ff", "colours": ["#000000"]})
        self.s.save()
        s = state.State(self.path)
        draw, buf = s.make(1), bytearray(3)
        draw(buf, 0)
        self.assertEqual(bytes(buf), b"\0\0\0")
        draw(buf, 1000)
        self.assertEqual(bytes(buf), b"\0\0\xff")
        s.change({"second": None, "flash": False})
        self.assertEqual((s.current()["flash"], s.current()["second"]), (False, "#000000"))
        for bad in ({"flash": 1}, {"second": "blue"}, {"pattern": "snow", "flash": True}):
            with self.assertRaises(ValueError):
                s.change(bad)

    def test_party_choices(self):
        import patterns
        from patterns import party
        self.s.change({"pattern": "party"})
        self.assertEqual(self.s.current()["choice"], "xmas")
        for choice, show in party.SHOWS.items():
            self.s.change({"choice": choice})
            self.s.save()
            draw = state.State(self.path).make(66)
            for k, key in enumerate(show):
                a, b = bytearray(198), bytearray(198)
                t = k * party.PERIOD + 4321
                draw(a, t)
                patterns.make(key, 66)(b, t)
                self.assertEqual(a, b, (choice, key))
        self.assertEqual(set(party.SHOWS["all"]), set(party.XMAS) | set(party.HALLOWEEN))
        for bad in ({"choice": "easter"}, {"choice": None}, {"choice": []}, {"pattern": "snow", "choice": "all"}):
            with self.assertRaises(ValueError):
                self.s.change(bad)

    def test_damaged_state_file(self):
        for text in ("", "{", "[]", "3", '{"pattern":"gone"}', '{"looks":[1]}',
                     '{"looks":{"gone":{}},"speed":7}'):
            with open(self.path, "w") as f:
                f.write(text)
            cur = state.State(self.path).current()
            self.assertEqual(cur["pattern"], "warm_white", text)
        self.assertEqual(cur["speed"], 7)       # good parts are kept

    def test_config(self):
        ok = state.check_config(board.DEFAULTS, {"name": "  Tree ", "leds": 303, "order": "GRB", "string": "strip", "spacing_mm": 17})
        self.assertEqual((ok["name"], ok["leds"]), ("Tree", 303))
        for bad in ({"leds": 0}, {"leds": 601}, {"order": "XYZ"}, {"limit_ma": 99999}, {"spacing_mm": 0}, {"string": "stairs"},
                    {"name": "x" * 25}, {"name": 3}, {"name": "a\n"}, {"status_sleep": 1}, None):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                state.check_config(board.DEFAULTS, bad)


class Light(unittest.TestCase):
    def test_faults_always_show(self):
        cfg = {"status_light": 0, "status_sleep": True}
        for fault in ("no_wifi", "bad_password", "no_server"):
            seen = [status.light(fault, ms, 999999, cfg) for ms in range(0, 2000, 20)]
            self.assertTrue(any(any(c) for c, _ in seen), fault)
            self.assertTrue(any(on for _, on in seen), fault)
        self.assertEqual(status.light("server", 500, 0, cfg), ((0, 0, 0), False))
        seen = [status.light("identify", ms, 0, cfg) for ms in range(0, 1000, 20)]     # this shows all the same
        self.assertEqual({c for c, _ in seen}, {(255, 255, 255), (0, 0, 0)})
        self.assertEqual({on for _, on in seen}, {True, False})

    def test_sleep_and_blink_counts(self):
        cfg = {"status_light": 100, "status_sleep": True}
        self.assertNotEqual(status.light("client", 0, 100, cfg)[0], (0, 0, 0))
        self.assertEqual(status.light("client", 0, 60001, cfg)[0], (0, 0, 0))
        for count in (1, 2, 3):
            on = [status.stick(count, ms) for ms in range(0, 2000, 10)]
            self.assertEqual(sum(b and not a for a, b in zip([False] + on, on)), count)


class Http(unittest.TestCase):
    """The real app and web server, run by the simulator."""

    @classmethod
    def setUpClass(cls):
        cls.p = subprocess.Popen([sys.executable, "-B", ROOT + "/tools/simulate.py", "--boards", "1", "--leds", "66", "--port", str(PORT)],
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        cls.p.stdout.readline()

    @classmethod
    def tearDownClass(cls):
        cls.p.terminate()
        cls.p.communicate()

    def call(self, path, body=None, kind="application/json", raw=None):
        data = raw if raw is not None else None if body is None else json.dumps(body).encode()
        r = urllib.request.Request("http://127.0.0.1:%d%s" % (PORT, path), data, {"Content-Type": kind})
        try:
            with urllib.request.urlopen(r, timeout=5) as f:
                return f.status, f.read()
        except urllib.error.HTTPError as e:
            with e:
                return e.code, e.read()

    def test_page_and_lists(self):
        code, page = self.call("/")
        self.assertEqual(code, 200)
        self.assertTrue(page.rstrip().endswith(b"</html>"))
        pats = json.loads(self.call("/api/patterns")[1])
        self.assertEqual(len(pats), 24)
        self.assertEqual([p["key"] for p in pats if "size" in p], ["solid", "rainbow", "cheerlights"])
        self.assertEqual(json.loads(self.call("/api/report")[1])["id"], "plasma-000001")

    def test_refusals(self):
        self.assertEqual(self.call("/nope")[0], 404)
        self.assertEqual(self.call("/../config.json")[0], 404)
        self.assertEqual(self.call("/api/state", {"on": False}, kind="text/plain")[0], 415)
        self.assertEqual(self.call("/api/state", raw=b"{")[0], 400)
        self.assertEqual(self.call("/api/state", raw=b" " * 15000)[0], 413)
        code, body = self.call("/api/state", {"speed": 900})
        self.assertEqual(code, 400)
        self.assertIn("speed", json.loads(body)["error"])
        self.assertEqual(self.call(ME + "/find", {"led": "x"})[0], 400)

    def test_connection_is_reused(self):
        import http.client
        c = http.client.HTTPConnection("127.0.0.1", PORT, timeout=5)
        head = {"Content-Type": "application/json"}
        c.connect()
        first = c.sock
        for method, path, body, want in (("GET", "/", None, 200), ("GET", "/api/boards", None, 200),
                                         ("POST", "/api/state", "{", 400), ("GET", "/nope", None, 404),
                                         ("POST", "/api/state", '{"speed": 50}', 200)):
            c.request(method, path, body, head)
            r = c.getresponse()
            r.read()
            self.assertEqual(r.status, want, path)
            self.assertIs(c.sock, first)        # still the same connection
        c.close()

    def test_changes_reach_the_leds(self):
        def leds():
            time.sleep(0.15)
            s = json.loads(self.call("/sim/frame")[1])[0]["leds"]
            return [s[i:i + 6] for i in range(0, len(s), 6)]
        self.assertEqual(self.call("/api/state", {"pattern": "solid", "colours": ["#00ff00"], "on": True,
                                                  "brightness": 100})[0], 200)
        self.assertTrue(all(x[:2] == "00" and x[4:] == "00" and x[2:4] > "80" for x in leds()))
        for order in ("BGR", "GRB"):        # the picture is right whatever the wiring
            self.call("/api/config", {"order": order})
            self.assertEqual(leds()[0][:2], "00")
        self.call("/api/config", {"order": "RGB"})
        for c, where in ((0, (0, 2)), (1, (2, 4)), (2, (4, 6))):
            self.assertEqual(self.call(ME + "/test", {"colour": c})[0], 200)
            x = leds()
            self.assertEqual((len(x), len(set(x))), (66, 1))
            a, b = where
            self.assertGreater(x[0][a:b], "40")
            self.assertEqual((x[0][:a] + x[0][b:]), "0000")
        for bad in (3, "red", True, -1):
            self.assertEqual(self.call(ME + "/test", {"colour": bad})[0], 400)
        self.call(ME + "/test", {"colour": None})
        self.assertEqual(leds()[0][:2], "00")
        self.call(ME + "/find", {"led": 400})
        x = leds()
        self.assertEqual([i + 1 for i, v in enumerate(x) if v != "000000"], [400])
        self.call(ME + "/find", {"led": None})
        self.assertEqual(len(leds()), 66)
        self.assertEqual(self.call("/api/config", {"leds": 30})[0], 200)
        self.assertEqual(len(leds()), 30)
        self.call("/api/config", {"leds": 66})
        self.call("/api/state", {"on": False})
        self.assertEqual(set(leds()), {"000000"})


if __name__ == "__main__":
    unittest.main()
