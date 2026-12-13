import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "tests", "shim"), os.path.join(ROOT, "device", "app")]

import micropython  # noqa: E402,F401  (sets up ptr8 and ptr16)
import board  # noqa: E402
import fx  # noqa: E402
import leds  # noqa: E402
import patterns  # noqa: E402

COUNTS = (1, 2, 50, 66, 303)
TIMES = [0, 1, 15, 16, 999, 4095, 4096, 61234, 3600000, 0x3FFFFFFF]


def frame(key, n, t, colours=None):
    buf = bytearray(n * 3)
    patterns.make(key, n, colours)(buf, t)
    return bytes(buf)


def strip(n, order="RGB", limit=1500):
    class Fake:
        def update(self):
            pass
    leds.Leds._made = False
    old = leds.Leds._driver
    leds.Leds._driver = lambda self, kind: Fake()
    try:
        return leds.Leds(n, order, limit_ma=limit)
    finally:
        leds.Leds._driver = old


class Patterns(unittest.TestCase):
    def test_every_file_is_listed(self):
        files = {f[:-3] for f in os.listdir(os.path.join(ROOT, "device/app/patterns"))
                 if f.endswith(".py") and f != "__init__.py"}
        self.assertEqual(files, set(patterns.ORDER))
        self.assertEqual(len(patterns.ORDER), 24)

    def test_all_lengths_and_times(self):
        # bytearray refuses anything outside 0-255, so overflow fails here
        for key in patterns.ORDER:
            for n in COUNTS:
                for t in TIMES:
                    with self.subTest(key=key, n=n, t=t):
                        self.assertEqual(len(frame(key, n, t)), n * 3)

    def test_odd_colour_lists(self):
        white, black = (255, 255, 255), (0, 0, 0)
        for key in patterns.ORDER:
            for colours in ([white], [black, white], [white] * 10):
                for t in TIMES:
                    frame(key, 66, t, colours)

    def test_same_time_gives_same_frame(self):
        # boards stay in step, whatever they showed before
        for key in patterns.ORDER:
            draw = patterns.make(key, 66)
            buf = bytearray(66 * 3)
            for t in range(0, 70000, 777):
                draw(buf, t)
            draw(buf, 5000)
            self.assertEqual(bytes(buf), frame(key, 66, 5000), key)

    def test_moving_patterns_move_and_all_light_up(self):
        for key in patterns.ORDER:
            frames = {frame(key, 66, t) for t in range(0, 12000, 100)}
            self.assertTrue(any(any(f) for f in frames), key)
            if key in ("solid", "warm_white", "cheerlights"):
                self.assertEqual(len(frames), 1)
            else:
                # these two step between a few fixed frames
                few = {"chase": 3, "red_green": 2, "tree": 6, "lightning": 3, "quake": 2}
                self.assertGreaterEqual(len(frames), few.get(key, 11), key)

    def test_speed_is_explained(self):
        for key in patterns.ORDER:
            m = patterns.load(key)
            if key in ("warm_white", "quake", "cheerlights", "solid"):
                self.assertIsNone(patterns.speed_of(m))     # the first mode: steady
                continue
            for c in getattr(m, "CHOICES", ((None,),)):
                got = patterns.speed_of(m, c[0])
                if got:
                    name, ms = got
                    self.assertTrue(name and ms >= 0)

    def test_red_green_alternates_and_swaps(self):
        g, r = (0, 255, 0), (255, 0, 0)
        for t, pair in ((0, (g, r)), (999, (g, r)), (1000, (r, g)), (2000, (g, r))):
            f = frame("red_green", 303, t)
            for i in range(303):
                self.assertEqual(tuple(f[i * 3:i * 3 + 3]), pair[i % 2], (t, i))

    def test_no_sudden_jumps(self):
        # smooth patterns must not flash between two frames 33 ms apart
        for key in ("breathe", "rainbow", "twinkle", "aurora", "candle"):
            last = frame(key, 50, 0)
            for t in range(33, 20000, 33):
                now = frame(key, 50, t)
                step = max(abs(a - b) for a, b in zip(now, last))
                self.assertLess(step, 90, (key, t))
                last = now

    def test_tree_every_led_changes_together(self):
        n, seen, last = 303, set(), None
        for k in range(40):
            f = frame("tree", n, k * 2000)
            self.assertEqual(f, frame("tree", n, k * 2000 + 1999))     # steady between changes
            now = [f[i * 3:i * 3 + 3] for i in range(n)]
            seen.update(now)
            self.assertGreater(len(set(now)), 7)
            if last:
                self.assertFalse([i for i in range(n) if now[i] == last[i]], k)
            last = now
        self.assertEqual(len(seen), 8)

    def test_flashing_is_never_too_fast(self):
        """At full speed, no light comes on more than 3 times in any second."""
        def on_times(draw):
            buf, n, last, out = bytearray(50 * 3), 50, None, [[] for _ in range(50)]
            for ms in range(0, 60000, 10):
                draw(buf, patterns.scaled(ms, patterns.speed_factor(100)))
                now = [sum(buf[i * 3:i * 3 + 3]) for i in range(n)]
                for i in range(n):
                    if last and now[i] > last[i] + 60:
                        out[i].append(ms)
                last = now
            return out
        black, white = (0, 0, 0), (255, 255, 255)
        for draw in (patterns.make("lightning", 50), patterns.make("solid", 50, [white], None, 100, black, "flash")):
            times = on_times(draw)
            self.assertTrue(any(times))
            for one in times:
                for a, b in zip(one, one[3:]):
                    self.assertGreater(b - a, 1000)

    def test_quake_is_the_games_own_string(self):
        seen = "".join("m" if any(frame("quake", 5, k * 100 + 50)) else "a" for k in range(52))
        self.assertEqual(seen, "mmamammmmmammamamaaamammma" * 2)
        self.assertNotIn("quake", patterns.load("party").SHOWS["all"])

    def test_solid_flashes_to_the_second_colour(self):
        draw, buf = patterns.make("solid", 2, [(9, 8, 7)], None, 100, (1, 2, 3), "flash"), bytearray(6)
        for t, want in ((0, (9, 8, 7)), (999, (9, 8, 7)), (1000, (1, 2, 3)), (1999, (1, 2, 3)), (2000, (9, 8, 7))):
            draw(buf, t)
            self.assertEqual(bytes(buf), bytes(want * 2))

    def test_eyes_come_in_pairs(self):
        seen = 0
        for t in range(0, 60000, 500):
            f = frame("eyes", 90, t)
            lit = [i for i in range(90) if any(f[i * 3:i * 3 + 3])]
            self.assertEqual(len(lit) % 2, 0)
            seen += len(lit)
        self.assertGreater(seen, 100)

    def test_rainbow_length(self):
        def same(size, gap):
            buf = bytearray(303 * 3)
            patterns.make("rainbow", 303, None, size)(buf, 0)
            return max(abs(a - b) for a, b in zip(buf[:3], buf[gap * 3:gap * 3 + 3]))
        self.assertLess(same(10, 10), 12)       # repeats every 10 LEDs
        self.assertLess(same(302, 302), 12)     # one rainbow fills the string
        self.assertGreater(same(302, 151), 100)

    def test_same_real_speed_and_length_whatever_the_spacing(self):
        # LED 30 at 100 mm and LED 20 at 150 mm are both 3 m along
        for key in ("rainbow", "candy_cane", "aurora"):
            for t in range(0, 20000, 1234):
                a, b = bytearray(303 * 3), bytearray(303 * 3)
                patterns.make(key, 303, None, None, 100)(a, t)
                patterns.make(key, 303, None, None, 150)(b, t)
                for metre in (0, 3, 9, 15):
                    i, j = metre * 10 * 3, metre * 20 // 3 * 3
                    d = max(abs(x - y) for x, y in zip(a[i:i + 3], b[j:j + 3]))
                    self.assertLess(d, 60, (key, t, metre))

    def test_comet_moves_at_one_real_speed(self):
        def head(mm, t):
            buf = bytearray(100 * 3)
            patterns.make("comet", 100, ((255, 255, 255),), None, mm)(buf, t)
            return max(range(4900 // mm), key=lambda i: buf[i * 3]) * mm
        for mm in (50, 100, 150):
            self.assertLess(abs(head(mm, 1000) - head(mm, 400) - 1406), 160, mm)

    def test_every_pattern_at_odd_spacings(self):
        for key in patterns.ORDER:
            for mm in (5, 33, 150, 1000):
                for n in (1, 50, 303):
                    buf = bytearray(n * 3)
                    draw = patterns.make(key, n, None, None, mm)
                    for t in TIMES:
                        draw(buf, t)

    def test_speed(self):
        self.assertEqual([patterns.speed_factor(s) for s in (0, 25, 50, 75, 100)],
                         [64, 128, 256, 512, 1024])


class Strip(unittest.TestCase):
    def test_black_is_off(self):
        s = strip(50)
        patterns.make("solid", 50, [(0, 0, 0)])(s.buf, 0)
        s.show(100)
        self.assertEqual(sum(s.wire), 0)

    def test_colour_orders_match_the_driver(self):
        # byte positions read from a real board on 2026-12-12
        for order, want in (("RGB", [255, 0, 0]), ("GRB", [0, 255, 0]), ("BGR", [0, 0, 255])):
            s = strip(1, order, limit=5000)
            s.buf[0] = 255
            s.show(100)
            self.assertEqual(list(s.wire[:3]), want, order)

    def test_power_limit(self):
        for n in (50, 303):
            s = strip(n, limit=1500)
            fx.fill(s.buf, n, 255, 255, 255)
            s.show(100)
            self.assertLessEqual(s.ma, 1500)
            self.assertGreater(s.ma, 1350)
            real = 100 + n + sum(s.wire) * 20 / 255
            self.assertLessEqual(real, 1500)

    def test_never_over_the_limit_whatever_the_rounding(self):
        for n in (50, 66, 303):
            for limit in range(500, 3001, 170):
                for v in (30, 90, 170, 255):
                    s = strip(n, limit=limit)
                    fx.fill(s.buf, n, v, v, v // 2)
                    s.show(100)
                    self.assertLessEqual(100 + n + sum(s.wire) * 20 / 255, limit)

    def test_presets_differ_even_on_a_long_string(self):
        s = strip(303, limit=1500)
        seen = []
        for percent in (30, 60, 100):
            fx.fill(s.buf, 303, 255, 190, 110)
            s.show(percent)
            seen.append(sum(s.wire))
        self.assertGreater(seen[0], 0)
        self.assertGreater(seen[1], seen[0] * 2)
        self.assertGreater(seen[2], seen[1] * 2)

    def test_limit_below_idle_is_dark_not_a_crash(self):
        s = strip(303, limit=100)
        fx.fill(s.buf, 303, 255, 255, 255)
        s.show(100)
        self.assertEqual(sum(s.wire), 0)

    def test_dim_pattern_is_not_limited(self):
        s = strip(50)
        fx.fill(s.buf, 50, 60, 0, 0)
        self.assertEqual(s.level_for(100), leds.FULL)

    def test_brightness_ends(self):
        s = strip(50)
        fx.fill(s.buf, 50, 9, 9, 9)
        self.assertEqual(s.level_for(0), 0)
        self.assertGreaterEqual(s.level_for(1), 1)

    def test_only_one_driver(self):
        strip(5)
        with self.assertRaises(RuntimeError):
            leds.Leds(5)


class Settings(unittest.TestCase):
    def test_save_load_and_damage(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "config.json")
            self.assertEqual(board.load(p), board.DEFAULTS)
            board.save({"leds": 303, "order": "GRB"}, p)
            cfg = board.load(p)
            self.assertEqual((cfg["leds"], cfg["order"], cfg["limit_ma"]), (303, "GRB", 1500))
            with open(p, "w") as f:
                f.write('{"leds": 3')
            self.assertEqual(board.load(p), board.DEFAULTS)


if __name__ == "__main__":
    unittest.main()
