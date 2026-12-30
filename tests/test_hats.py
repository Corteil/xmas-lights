"""The LEDs a Raspberry Pi can have, with pretend SPI, and the installer's settings."""
import json
import os
import subprocess
import sys
import tempfile
import types
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "pi"), os.path.join(ROOT, "tools")]
import hats  # noqa: E402
import settle  # noqa: E402


class Spi:
    def __init__(self, path, speed):
        self.path, self.sent = path, []

    def send(self, data):
        self.sent.append(bytes(data))


def wire(n):
    """Every LED different: red is its number, green 255 less that, blue 7."""
    return bytearray(b"".join(bytes((i & 255, 255 - (i & 255), 7, 0)) for i in range(n)))


class Panels(unittest.TestCase):
    def test_hd(self):
        h = hats.HD(256, buffer=wire(256), spi=Spi)
        h.update()
        d = h.spi.sent[-1]
        self.assertEqual((h.spi.path, len(d), d[0]), ("/dev/spidev0.0", 769, 0x72))
        at = [tuple(d[1 + k * 3:4 + k * 3]) for k in range(256)]
        self.assertEqual(at[0], (0, 255, 7))
        self.assertEqual(at[15], (15, 240, 7))
        self.assertEqual(at[31], (16, 239, 7))          # back along the second row
        self.assertEqual(at[16], (31, 224, 7))
        self.assertEqual(sorted(a[0] for a in at), list(range(256)))

    def test_mini(self):
        w = bytearray(119 * 4)
        m = hats.Mini(119, buffer=w, spi=Spi)
        self.assertEqual([c.path for c in m.chips], ["/dev/spidev0.0", "/dev/spidev0.1"])
        self.assertEqual(m.chips[0].sent[0], b"\xcc")
        seen = set()
        for i in range(119):
            for c in range(3):
                w[i * 4 + c] = 255
                m.update()
                w[i * 4 + c] = 0
                left, right = [x.sent[-1] for x in m.chips]
                self.assertEqual((len(left), left[:2], right[:2]), (226, b"\x80\0", b"\x80\0"))
                on = [k for k, v in enumerate(left[2:] + right[2:]) if v]
                self.assertEqual(len(on), 1)            # one light for each, and never the same one
                self.assertEqual((left[2:] + right[2:])[on[0]], 63)
                x, y = divmod(i, 7)
                self.assertEqual(on[0], hats.MINI[x * 7 + (6 - y if x & 1 else y)][c])
                seen.add(on[0])
        self.assertEqual(len(seen), 357)

    def test_mini_dim(self):
        self.assertEqual([hats.Mini.LEVELS[v] for v in (0, 1, 4, 5, 255)], [0, 1, 1, 2, 63])

    def test_ws(self):
        done = []

        class Strip:
            def __init__(self, count, pin, *a):
                done.append((count, pin))

            def begin(self):
                pass

            def setPixelColor(self, i, c):
                done.append((i, c))

            def show(self):
                done.append("show")
        old = sys.modules.get("rpi_ws281x")
        sys.modules["rpi_ws281x"] = types.SimpleNamespace(PixelStrip=Strip)
        try:
            hats.WS(2, buffer=bytearray((1, 2, 3, 0, 4, 5, 6, 0))).update()
        finally:
            sys.modules.pop("rpi_ws281x")
            if old:
                sys.modules["rpi_ws281x"] = old
        self.assertEqual(done, [(2, 18), (0, 0x010203), (1, 0x040506), "show"])

    def test_ws_on_a_pi_5(self):
        sent, name = [], "adafruit_raspberry_pi5_neopixel_write"
        sys.modules[name] = types.SimpleNamespace(neopixel_write=lambda pin, d: sent.append((pin.id, bytes(d))))
        self.addCleanup(sys.modules.pop, name)
        self.addCleanup(setattr, hats, "PIO", hats.PIO)
        hats.PIO = "/dev/null"                          # a Pi 5 has the chip
        w = bytearray((1, 2, 3, 0, 4, 5, 6, 0))
        strip = hats.KINDS["string"][1](2, buffer=w)
        self.assertIsInstance(strip, hats.WS5)
        strip.update()
        w[4] = 9
        strip.update()
        self.assertEqual(sent, [(18, bytes((2, 1, 3, 5, 4, 6))), (18, bytes((2, 1, 3, 5, 9, 6)))])  # green goes first

    def test_spi_off(self):
        with self.assertRaisesRegex(RuntimeError, "SPI is off"):
            hats.Spi("/dev/no-such-spi", 1)


class Settings(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.at = t.name

    def read(self, n):
        with open(self.at + "/" + n) as f:
            return json.load(f)

    def test_chosen(self):
        self.assertEqual(hats.chosen(self.at), ("hat", 64))         # a Pi from before there was a choice
        for text, want in (("{", ("hat", 64)), ("[]", ("hat", 64)), ('{"leds": "x"}', ("hat", 64)),
                           ('{"leds": "phat"}', ("phat", 32)), ('{"leds": "hd"}', ("hd", 256)),
                           ('{"leds": "mini"}', ("mini", 119)), ('{"leds": "none"}', ("none", 1)),
                           ('{"leds": "string", "count": 50}', ("string", 50)),
                           ('{"leds": "string", "count": 1500}', ("string", 1500)),
                           ('{"leds": "string", "count": 9999}', ("string", 2000))):
            with open(self.at + "/pi.json", "w") as f:
                f.write(text)
            self.assertEqual(hats.chosen(self.at), want)

    def test_new_then_changed(self):
        settle.settle(self.at, hats, leds="none", role="server")
        c, key = self.read("config.json"), self.read("secrets.json")["UPDATE_KEY"]
        self.assertEqual((c["name"], c["role"], c["leds"], len(key)), ("Server", "server", 1, 64))
        self.assertTrue(os.path.exists(self.at + "/new-key"))
        self.assertEqual(os.stat(self.at + "/secrets.json").st_mode & 0o777, 0o600)
        settle.settle(self.at, hats)                # run again: nothing changes
        self.assertEqual((self.read("config.json"), self.read("secrets.json")["UPDATE_KEY"]), (c, key))
        settle.settle(self.at, hats, leds="hd", name="Hall")
        c = self.read("config.json")
        self.assertEqual((c["name"], c["role"], c["leds"]), ("Hall", "server", 256))
        settle.settle(self.at, hats, leds="string", count="50", key="other")
        self.assertEqual((self.read("config.json")["leds"], self.read("pi.json")), (50, {"leds": "string", "count": 50}))
        self.assertEqual(self.read("secrets.json")["UPDATE_KEY"], "other")

    def test_change(self):
        cfg = {"leds": 64, "limit_ma": 700, "name": "Pi"}
        with self.assertRaises(ValueError):
            hats.change(self.at, cfg, "lava")
        for n in (None, 0, 2001, True, "50"):
            with self.assertRaises(ValueError):
                hats.change(self.at, cfg, "string", n)
        self.assertFalse(os.path.exists(self.at + "/pi.json"))
        cfg = hats.change(self.at, cfg, "string", 1000)
        self.assertEqual((cfg["leds"], hats.chosen(self.at)), (1000, ("string", 1000)))
        cfg = hats.change(self.at, dict(cfg, leds=40, limit_ma=20000), "string", 1000)
        self.assertEqual((cfg["leds"], cfg["limit_ma"]), (1000, 20000))
        cfg = hats.change(self.at, cfg, "hd")           # the Pi's own supply again
        self.assertEqual((cfg["leds"], cfg["limit_ma"], cfg["name"]), (256, 700, "Pi"))
        self.assertEqual(hats.change(self.at, dict(cfg, leds=100), "hd")["leds"], 100)

    def test_no_driver(self):
        self.addCleanup(setattr, hats, "fault", "")
        self.assertIsInstance(hats.driver("none")(1), hats.Nothing)
        self.assertEqual(hats.fault, "")
        if not os.path.exists("/dev/spidev0.0"):
            hats.driver("hd")(256, buffer=wire(256)).update()       # dark, but it goes on
            self.assertIn("SPI is off", hats.fault)

    def test_ready(self):
        real, spec = os.path.exists, hats.importlib.util.find_spec
        self.addCleanup(lambda: (setattr(os.path, "exists", real), setattr(hats.importlib.util, "find_spec", spec)))
        there = {"/dev/spidev0.0", "/dev/spidev0.1"}
        os.path.exists = lambda p: p in there
        hats.importlib.util.find_spec = lambda n: True
        self.assertEqual(set(hats.ready("Raspberry Pi Zero W Rev 1.1")), set(hats.KINDS))
        self.assertEqual(hats.ready("Raspberry Pi 5 Model B"), ["hd", "mini", "none"])      # old software
        there.add("/dev/pio0")
        self.assertEqual(set(hats.ready("Raspberry Pi Compute Module 5 Lite")), set(hats.KINDS))
        there.remove("/dev/pio0")
        there.add("/sys/module/snd_bcm2835")            # the headphone socket is still on
        self.assertEqual(hats.ready("Raspberry Pi 4"), ["hd", "mini", "none"])
        self.assertEqual(hats.ready("Raspberry Pi Zero W", "hd"), ["hd", "mini", "none"])
        self.assertEqual(hats.ready("Raspberry Pi Zero W", "phat"), ["hat", "phat", "string", "hd", "mini", "none"])
        there.clear()
        self.assertEqual(hats.ready("Raspberry Pi 4"), ["hat", "phat", "string", "none"])

    def test_set(self):
        settle.settle(self.at, hats, leds="none", role="server", set_="porch")
        self.assertEqual(self.read("config.json")["set"], "porch")
        with open(self.at + "/groups.json", "w") as f:
            f.write("{}")
        settle.settle(self.at, hats, set_="porch")
        self.assertTrue(os.path.exists(self.at + "/groups.json"))
        settle.settle(self.at, hats, set_="-")          # back to the usual one, without the other's lists
        self.assertEqual(self.read("config.json")["set"], "")
        self.assertFalse(os.path.exists(self.at + "/groups.json"))

    def test_old_pi_is_left_alone(self):
        old = {"name": "Unicorn", "role": "server", "leds": 40, "term": 3}
        with open(self.at + "/config.json", "w") as f:
            json.dump(old, f)
        settle.settle(self.at, hats, key="k")
        self.assertEqual(self.read("config.json"), old)
        self.assertFalse(os.path.exists(self.at + "/pi.json"))

    def test_power(self):
        """All white at 100% stays within the limit, for every kind of LEDs."""
        for kind in hats.KINDS:
            limit = 8000 if kind == "string" else 700       # 2000 LEDs take 2 A only to be dark
            r = subprocess.run([sys.executable, "-B", "-c", """
import sys
sys.path[:0] = [%r, %r]
import json, host
root = %r
json.dump({"leds": %r}, open(root + "/pi.json", "w"))
class Fake:
    def __init__(self, *a, **k): pass
    def update(self): pass
host.prepare(Fake, root)
import leds, fx
L = leds.Leds(leds.MOST, limit_ma=%d)
fx.fill(L.buf, L.n, 255, 255, 255)
L.show(100)
print(leds.MOST, L.ma, L.wire[0])
""" % (ROOT + "/pi", ROOT + "/device/app", self.at, kind, limit)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            most, ma, first = map(int, r.stdout.split())
            self.assertEqual(most, hats.KINDS[kind][0])
            self.assertLessEqual(ma, limit)
            self.assertGreater(first, 2, kind)


class Installer(unittest.TestCase):
    def test_script(self):
        subprocess.run(["bash", "-n", ROOT + "/pi/install.sh"], check=True)
        with open(ROOT + "/pi/install.sh") as f:
            self.assertEqual(f.read().rstrip().split("\n")[-1][:9], 'main "$@"')

    def test_package(self):
        """All that install.sh takes from its folder is sent by setup_pi.py."""
        import io
        import setup_pi
        import tarfile
        with tarfile.open(fileobj=io.BytesIO(setup_pi.bundle("k"))) as t:
            names = t.getnames()
        for n in ("install.sh", "settle.py", "start.py", "xmas", "xmas-lights.service", "key",
                  "app/app.py", "app/pi/hats.py", "app/pi/host.py", "app/www/index.html.gz"):
            self.assertIn(n, names)
        self.assertTrue(any(n.startswith("vendor/") for n in names))


if __name__ == "__main__":
    unittest.main()
