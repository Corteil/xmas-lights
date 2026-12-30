"""The LEDs a Raspberry Pi can have: any of Pimoroni's Unicorn HATs, a string, or none.

<root>/pi.json says which: {"leds": "hat"}, with "count" too for a string.
pi/install.sh writes it, and the web page can change it. A Pi without the file
has the original 8x8 HAT.

Each class takes the place of plasma.WS2812: `buffer` has 4 bytes for each LED,
red, green, blue and a spare that is always 0. The app has already done
brightness and gamma. The HD and Mini are used as one string that goes back
and forth.
"""
import fcntl
import importlib.util
import json
import os
import struct
import types

PIN = 18                # the string's data, and what the HAT and pHAT use
STRING_MOST = 2000      # 60 ms to send, so 16 pictures a second at best
PIO = "/dev/pio0"       # a Pi 5 has this, and needs another driver for the same LEDs
PANEL_MA = 700          # to start with, for what the Pi itself powers


class WS:
    """The Unicorn HAT and pHAT, and strings: WS2812 on GPIO 18. Up to a Pi 4."""

    def __init__(self, count, *a, buffer=None, **k):
        try:
            from rpi_ws281x import PixelStrip
        except ImportError:
            raise RuntimeError("the driver is missing: update the Pi, then run the installer again") from None
        self.wire, self.count = buffer, count
        # 800 kHz, DMA 10
        self.strip = PixelStrip(count, PIN, 800000, 10, False, 255, 0)
        self.strip.begin()

    def update(self):
        w, put = self.wire, self.strip.setPixelColor
        for i in range(self.count):
            o = i * 4
            put(i, w[o] << 16 | w[o + 1] << 8 | w[o + 2])
        self.strip.show()


class WS5:
    """The same LEDs on a Pi 5, by Adafruit's driver for its PIO chip."""

    def __init__(self, count, *a, buffer=None, **k):
        from adafruit_raspberry_pi5_neopixel_write import neopixel_write
        self.wire, self.out, self.write = buffer, bytearray(count * 3), neopixel_write
        self.pin = types.SimpleNamespace(id=PIN)        # all it asks of a pin

    def update(self):
        out, end = self.out, len(self.out) // 3 * 4
        out[0::3], out[1::3], out[2::3] = self.wire[1:end:4], self.wire[0:end:4], self.wire[2:end:4]
        self.write(self.pin, out)


def ws(*a, **k):
    return (WS5 if os.path.exists(PIO) else WS)(*a, **k)


class Spi:
    """Sends to one of the system's SPI sockets. Nothing to install."""

    MODE, SPEED = 0x40016B01, 0x40046B04        # from linux/spi/spidev.h

    def __init__(self, path, speed):
        try:
            self.f = os.open(path, os.O_RDWR)
        except FileNotFoundError:
            raise RuntimeError("SPI is off: run the installer again, or raspi-config") from None
        fcntl.ioctl(self.f, self.MODE, b"\0")
        fcntl.ioctl(self.f, self.SPEED, struct.pack("=I", speed))

    def send(self, data):
        os.write(self.f, data)


class HD:
    """Unicorn HAT HD and Ubercorn: 16x16, behind a chip that wants every LED each time."""

    def __init__(self, *a, buffer=None, spi=Spi, **k):
        self.wire = buffer
        self.out = bytearray(1 + 768)
        self.out[0] = 0x72              # start of a picture
        self.spi = spi("/dev/spidev0.0", 9000000)

    def update(self):
        out = self.out
        for c in range(3):
            one = self.wire[c::4]
            for y in range(16):
                row = one[y * 16:y * 16 + 16]
                at = 1 + y * 48
                out[at + c:at + 48:3] = row[::-1] if y & 1 else row
        self.spi.send(out)


# Where the red, green and blue of each LED are in the Mini's two chips, a column
# of 7 at a time. From Pimoroni's unicornhatmini library (MIT licence).
MINI = (
    (139, 138, 137), (223, 222, 221), (167, 166, 165), (195, 194, 193), (111, 110, 109), (55, 54, 53),
    (83, 82, 81), (136, 135, 134), (220, 219, 218), (164, 163, 162), (192, 191, 190), (108, 107, 106),
    (52, 51, 50), (80, 79, 78), (113, 115, 114), (197, 199, 198), (141, 143, 142), (169, 171, 170),
    (85, 87, 86), (29, 31, 30), (57, 59, 58), (116, 118, 117), (200, 202, 201), (144, 146, 145),
    (172, 174, 173), (88, 90, 89), (32, 34, 33), (60, 62, 61), (119, 121, 120), (203, 205, 204),
    (147, 149, 148), (175, 177, 176), (91, 93, 92), (35, 37, 36), (63, 65, 64), (122, 124, 123),
    (206, 208, 207), (150, 152, 151), (178, 180, 179), (94, 96, 95), (38, 40, 39), (66, 68, 67),
    (125, 127, 126), (209, 211, 210), (153, 155, 154), (181, 183, 182), (97, 99, 98), (41, 43, 42),
    (69, 71, 70), (128, 130, 129), (212, 214, 213), (156, 158, 157), (184, 186, 185), (100, 102, 101),
    (44, 46, 45), (72, 74, 73), (131, 133, 132), (215, 217, 216), (159, 161, 160), (187, 189, 188),
    (103, 105, 104), (47, 49, 48), (75, 77, 76), (363, 362, 361), (447, 446, 445), (391, 390, 389),
    (419, 418, 417), (335, 334, 333), (279, 278, 277), (307, 306, 305), (360, 359, 358), (444, 443, 442),
    (388, 387, 386), (416, 415, 414), (332, 331, 330), (276, 275, 274), (304, 303, 302), (337, 339, 338),
    (421, 423, 422), (365, 367, 366), (393, 395, 394), (309, 311, 310), (253, 255, 254), (281, 283, 282),
    (340, 342, 341), (424, 426, 425), (368, 370, 369), (396, 398, 397), (312, 314, 313), (256, 258, 257),
    (284, 286, 285), (343, 345, 344), (427, 429, 428), (371, 373, 372), (399, 401, 400), (315, 317, 316),
    (259, 261, 260), (287, 289, 288), (346, 348, 347), (430, 432, 431), (374, 376, 375), (402, 404, 403),
    (318, 320, 319), (262, 264, 263), (290, 292, 291), (349, 351, 350), (433, 435, 434), (377, 379, 378),
    (405, 407, 406), (321, 323, 322), (265, 267, 266), (293, 295, 294), (352, 354, 353), (436, 438, 437),
    (380, 382, 381), (408, 410, 409), (324, 326, 325), (268, 270, 269), (296, 298, 297),
)
HALF = 28 * 8           # bytes in each chip


class Mini:
    """Unicorn HAT Mini: 17x7, on two Holtek HT16D35 chips with 64 levels."""

    LEVELS = bytes(min(63, (v + 3) >> 2) for v in range(256))       # the dimmest stay lit

    def __init__(self, *a, buffer=None, spi=Spi, **k):
        self.wire = buffer
        # for each byte in the chips, the byte in `wire` it comes from: 3 is a spare, always 0
        self.source = [3] * (2 * HALF)
        for i in range(119):
            x, y = divmod(i, 7)
            for c, at in enumerate(MINI[x * 7 + (6 - y if x & 1 else y)]):
                self.source[at] = i * 4 + c
        self.chips = [spi("/dev/spidev0.%d" % n, 600000) for n in (0, 1)]
        for chip in self.chips:
            for command in (b"\xcc",                # start afresh
                            b"\x37\x3f",            # full brightness: the app does the dimming
                            b"\x20\x00",            # no scrolling
                            b"\x35\x00",            # off, while it is set up
                            b"\x80\x00" + bytes(HALF),
                            b"\x41\xff", b"\x42\xff\xff\xff\xff",      # use all the rows and columns
                            b"\x35\x03"):           # on
                chip.send(command)

    def update(self):
        w = self.wire
        out = bytes([w[i] for i in self.source]).translate(self.LEVELS)
        self.chips[0].send(b"\x80\x00" + out[:HALF])
        self.chips[1].send(b"\x80\x00" + out[HALF:])


class Nothing:
    """No LEDs: only the server, or the page."""

    def __init__(self, *a, **k):
        pass

    def update(self):
        pass


# LEDs, driver, and mA for the power limit: each LED idle, and one colour of one
# at full. WS2812 as on the boards. The HD can take 1.2 A in all, from its
# circuit diagram. The Mini's is a safe guess: 45 mA a column, lit 1/8 of the time.
KINDS = {
    "hat": (64, ws, 1, 20),
    "phat": (32, ws, 1, 20),
    "hd": (256, HD, 0, 2),
    "mini": (119, Mini, 0, 6),
    "string": (STRING_MOST, ws, 1, 20),
    "none": (1, Nothing, 0, 0),
}


# How each one is wired: see panel.py. The first two are from Pimoroni's unicornhat
# library; the others are how the classes above use them.
WIRED = {
    "hat": (8, 8, True, True),          # wide, high, along the columns, back and forth
    "phat": (8, 4, False, False),
    "hd": (16, 16, False, True),
    "mini": (17, 7, True, True),
}


def layout(kind):
    if kind not in WIRED:
        return None
    w, h, columns, zigzag = WIRED[kind]
    return {"w": w, "h": h, "from": "tl", "columns": columns, "zigzag": zigzag, "move": "right",
            "fill": "led", "wide": 1}


fault = ""              # why the LEDs did not start


def driver(kind):
    """What makes the driver. If it will not start, the Pi carries on without
    LEDs, so that the page is still there to choose others."""
    def make(*a, **k):
        global fault
        try:
            return KINDS[kind][1](*a, **k)
        except Exception as e:
            fault = str(e) or repr(e)
            print("the LEDs did not start:", repr(e))
            return Nothing()
    return make


def ready(model, using=None):
    """The kinds this Pi is set up for. install.sh sees to the rest.
    using is the kind it has now, if that started: the headphones' driver can be
    there and do no harm, as on a Zero W."""
    pin = ("hat", "phat", "string")
    out = ["none"]
    if os.path.exists("/dev/spidev0.0"):
        out[:0] = ["hd", "mini"] if os.path.exists("/dev/spidev0.1") else ["hd"]
    if any(m in model for m in ("Raspberry Pi 5", "Pi 500", "Compute Module 5")):
        can = importlib.util.find_spec("adafruit_raspberry_pi5_neopixel_write") and os.path.exists(PIO)
    else:
        can = importlib.util.find_spec("rpi_ws281x") and not os.path.exists("/sys/module/snd_bcm2835")
    if can or using in pin:
        out[:0] = pin
    return out


def change(root, cfg, kind, count=None):
    """Have these LEDs from the next start. Returns the settings to go with them."""
    if kind not in KINDS:
        raise ValueError("no such kind of LEDs")
    most = KINDS[kind][0]
    if kind == "string":
        if isinstance(count, bool) or not isinstance(count, int) or not 1 <= count <= most:
            raise ValueError("a string has 1 to %d LEDs" % most)
        most = count
    was = chosen(root)
    with open(root + "/pi.json.new", "w") as f:
        json.dump(dict({"leds": kind}, **({"count": count} if kind == "string" else {})), f)
    os.replace(root + "/pi.json.new", root + "/pi.json")
    cfg = dict(cfg)
    if kind == "string" or (kind, most) != was or "leds" not in cfg:
        cfg["leds"] = most
        m = cfg.get("matrix")
        if kind != "string" or was[0] != "string" or m and m["w"] * m["h"] != most:
            cfg["matrix"] = layout(kind)
    if was[0] == "string" and kind != "string":     # it had its own supply: a panel has the Pi's
        cfg["limit_ma"] = min(cfg.get("limit_ma", PANEL_MA), PANEL_MA)
    return cfg


def chosen(root):
    """(kind, most LEDs)"""
    try:
        with open(root + "/pi.json") as f:
            d = json.load(f)
        kind, count = d["leds"], d.get("count")
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        kind = count = None
    if kind not in KINDS:
        kind = "hat"
    most = KINDS[kind][0]
    if kind == "string" and isinstance(count, int) and 1 <= count <= most:
        most = count
    return kind, most
