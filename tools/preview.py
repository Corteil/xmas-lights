#!/usr/bin/env python3
"""See the patterns on the Pi, without a board.

  preview.py                 list the patterns
  preview.py rainbow         play one in the terminal (Ctrl-C to stop)
  preview.py --sheet out.png picture of them all: LEDs across, time down
"""
import argparse
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "tests", "shim"), os.path.join(ROOT, "device", "app")]
import micropython  # noqa: E402,F401
import patterns  # noqa: E402


def sheet(path, n, seconds):
    from PIL import Image, ImageDraw
    rows, px = int(seconds * 15), 6
    w, h = n * px, rows * 2
    out = Image.new("RGB", (w * 2 + 30, (h + 24) * ((len(patterns.ORDER) + 1) // 2) + 10), (30, 30, 30))
    d = ImageDraw.Draw(out)
    for k, key in enumerate(patterns.ORDER):
        draw, buf = patterns.make(key, n), bytearray(n * 3)
        img = Image.new("RGB", (n, rows))
        for y in range(rows):
            draw(buf, y * 1000 // 15)
            img.paste(Image.frombytes("RGB", (n, 1), bytes(buf)), (0, y))
        x, y = 10 + (k % 2) * (w + 10), 20 + (k // 2) * (h + 24)
        d.text((x, y - 14), patterns.load(key).NAME, fill=(255, 255, 255))
        out.paste(img.resize((w, h), Image.NEAREST), (x, y))
    out.save(path)


def play(key, n, speed):
    draw, buf = patterns.make(key, n), bytearray(n * 3)
    f, start = patterns.speed_factor(speed), time.time()
    try:
        while True:
            draw(buf, patterns.scaled(int((time.time() - start) * 1000), f))
            print("\r" + "".join("\x1b[38;2;%d;%d;%dm●" % tuple(buf[i:i + 3])
                                 for i in range(0, n * 3, 3)), end="\x1b[0m", flush=True)
            time.sleep(1 / 30)
    except KeyboardInterrupt:
        print()


a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
a.add_argument("pattern", nargs="?")
a.add_argument("--leds", type=int, default=66)
a.add_argument("--speed", type=int, default=50)
a.add_argument("--seconds", type=float, default=6)
a.add_argument("--sheet")
o = a.parse_args()
if o.sheet:
    sheet(o.sheet, o.leds, o.seconds)
elif o.pattern:
    play(o.pattern, o.leds, o.speed)
else:
    for k in patterns.ORDER:
        print("%-12s %s" % (k, patterns.load(k).NAME))
