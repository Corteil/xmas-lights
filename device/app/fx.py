"""Fast drawing helpers shared by the patterns.

Patterns draw into a plain RGB buffer (3 bytes per LED). Everything here is a
pure function of time, so boards that share a clock show the same thing.
Times are integers; `t` is in milliseconds, already scaled by the speed setting.
"""
import math

import micropython


def _random_table():
    # A fixed table, the same on every board.
    x = 12345
    out = bytearray(1024)
    for i in range(1024):
        x = (x * 1103 + 12347) & 0xFFFFF
        out[i] = (x >> 9) & 0xFF
    return out


RND = _random_table()
SIN = bytearray(int(127.5 + 127.5 * math.sin(i * math.pi / 128)) for i in range(256))


def rnd(i, k):
    """Repeatable random byte for LED i in time step k."""
    return RND[(RND[(i + k * 31) & 1023] * 5 + i * 13 + k * 97) & 1023]


def palette(stops):
    """256-colour table from [(position 0-255, (r, g, b)), ...], as bytes."""
    stops = sorted(stops)
    if stops[0][0] > 0:
        stops.insert(0, (0, stops[0][1]))
    if stops[-1][0] < 255:
        stops.append((255, stops[-1][1]))
    out = bytearray(768)
    for (p0, c0), (p1, c1) in zip(stops, stops[1:]):
        span = max(1, p1 - p0)
        for p in range(p0, p1 + 1):
            for c in range(3):
                out[p * 3 + c] = c0[c] + (c1[c] - c0[c]) * (p - p0) // span
    return out


def blend(colours):
    """Palette that goes smoothly through the colours and back to the first."""
    n = len(colours)
    return palette([(i * 255 // n, colours[i % n]) for i in range(n + 1)])


def bands(colours, edge=10):
    """Palette of equal solid bands with slightly soft edges."""
    n = len(colours)
    stops = []
    for i in range(n):
        a, b = i * 256 // n, (i + 1) * 256 // n - 1
        stops.append((a, colours[i]))
        stops.append((max(a + 1, b - edge), colours[i]))
    stops.append((255, colours[0]))
    return palette(stops)


def scale(colour, level):
    """Colour dimmed to level 0-255."""
    return tuple(c * level // 255 for c in colour)


@micropython.viper
def fill(buf: ptr8, n: int, r: int, g: int, b: int):
    i = 0
    end = n * 3
    while i < end:
        buf[i] = r
        buf[i + 1] = g
        buf[i + 2] = b
        i += 3


@micropython.viper
def wave(buf: ptr8, pal: ptr8, n: int, start: int, step: int):
    """Slide a palette along the string. start and step are 8.8 fixed point."""
    i = 0
    o = 0
    pos = start & 0xFFFF
    while i < n:
        p = (pos >> 8) * 3
        buf[o] = pal[p]
        buf[o + 1] = pal[p + 1]
        buf[o + 2] = pal[p + 2]
        pos = (pos + step) & 0xFFFF
        o += 3
        i += 1


@micropython.viper
def _flicker(buf: ptr8, pal: ptr8, rnd: ptr8, n: int, t: int):
    i = 0
    o = 0
    while i < n:
        tt = t + (rnd[i & 1023] << 2)
        k = tt >> 8
        f = tt & 255
        h = i * 13
        a = rnd[(rnd[(i + k * 31) & 1023] * 5 + h + k * 97) & 1023]
        k += 1
        b = rnd[(rnd[(i + k * 31) & 1023] * 5 + h + k * 97) & 1023]
        p = ((a * (256 - f) + b * f) >> 8) * 3
        buf[o] = pal[p]
        buf[o + 1] = pal[p + 1]
        buf[o + 2] = pal[p + 2]
        o += 3
        i += 1


def flicker(buf, pal, n, t):
    """Every LED wanders through the palette by itself; a new target each 256 ms."""
    _flicker(buf, pal, RND, n, t & 0xFFFFFF)


@micropython.viper
def _sparkle(buf: ptr8, pal: ptr8, rnd: ptr8, n: int, t: int, chance: int, snow: int):
    i = 0
    o = 0
    while i < n:
        tt = t + (rnd[(i * 7 + 3) & 1023] << 3)
        k = tt >> 11
        f = (tt >> 3) & 255
        h = rnd[(rnd[(i + k * 31) & 1023] * 5 + i * 13 + k * 97) & 1023]
        if h < chance:
            if snow:
                # quick flash, long melt
                if f < 8:
                    lev = f * 32
                else:
                    lev = 256 - f
            elif f < 128:
                lev = f * 2
            else:
                lev = (255 - f) * 2
            p = rnd[(h * 3 + i * 5 + k) & 1023] * 3
            inv = 256 - lev
            buf[o] = (buf[o] * inv + pal[p] * lev) >> 8
            buf[o + 1] = (buf[o + 1] * inv + pal[p + 1] * lev) >> 8
            buf[o + 2] = (buf[o + 2] * inv + pal[p + 2] * lev) >> 8
        o += 3
        i += 1


def sparkle(buf, pal, n, t, chance, snow=False):
    """Random LEDs fade up and down over what is already drawn.

    chance 0-255 is how many are lit at once; each lasts about 2 seconds.
    """
    _sparkle(buf, pal, RND, n, t & 0xFFFFFF, chance, 1 if snow else 0)


@micropython.viper
def streak(buf: ptr8, pal: ptr8, first: int, count: int, head: int, tail: int):
    """Bright head with a fading tail behind it, added over the background.

    LEDs first to first+count-1 are used. head and tail are in 1/256 LED,
    head counted from `first`.
    """
    i = 0
    o = first * 3
    while i < count:
        d = head - (i << 8)
        lev = 0
        if d >= 0:
            if d < tail:
                lev = 256 - (d << 8) // tail
        elif d > -256:
            lev = 256 + d
        if lev > 0:
            lev = (lev * lev) >> 8
            p = (255 - (lev * 255 >> 8)) * 3
            inv = 256 - lev
            buf[o] = (buf[o] * inv + pal[p] * lev) >> 8
            buf[o + 1] = (buf[o + 1] * inv + pal[p + 1] * lev) >> 8
            buf[o + 2] = (buf[o + 2] * inv + pal[p + 2] * lev) >> 8
        o += 3
        i += 1


@micropython.viper
def _curtain(buf: ptr8, pal: ptr8, sin: ptr8, n: int, a: int, b: int, unit: int):
    i = 0
    o = 0
    while i < n:
        u = i * unit
        x = sin[((a >> 4) + (u * 5 >> 8)) & 255]
        y = sin[((b >> 4) - (u * 3 >> 8)) & 255]
        z = sin[((a >> 5) + (u * 2 >> 8) + (y >> 1)) & 255]
        p = ((x + y) >> 1) * 3
        z = 40 + ((z * 215) >> 8)
        buf[o] = (pal[p] * z) >> 8
        buf[o + 1] = (pal[p + 1] * z) >> 8
        buf[o + 2] = (pal[p + 2] * z) >> 8
        o += 3
        i += 1


def curtain(buf, pal, n, t, mm=100):
    """Slow overlapping waves of colour and brightness."""
    _curtain(buf, pal, SIN, n, (t >> 1) & 0xFFFFFF, (t // 3) & 0xFFFFFF,
             256 * mm // 100)


@micropython.viper
def spread(buf: ptr8, line: ptr8, source: ptr16, n: int):
    """Give LED i the colour of LED source[i] in line."""
    i = 0
    o = 0
    while i < n:
        p = source[i] * 3
        buf[o] = line[p]
        buf[o + 1] = line[p + 1]
        buf[o + 2] = line[p + 2]
        o += 3
        i += 1


@micropython.viper
def total(buf: ptr8, gamma: ptr16, n: int) -> int:
    """Sum of all channels after gamma, 0-255 each. Used for the power limit."""
    i = 0
    end = n * 3
    s = 0
    while i < end:
        s += (gamma[buf[i]] + 255) >> 8      # up, so the limit is never passed
        i += 1
    return s


@micropython.viper
def output(buf: ptr8, wire: ptr8, gamma: ptr16, n: int, level: int, order: int):
    """Copy to the LED driver's memory: gamma, brightness 0-4096, colour order.

    order packs where red, green and blue go: r | g << 2 | b << 4.
    """
    ro = order & 3
    go = (order >> 2) & 3
    bo = (order >> 4) & 3
    i = 0
    o = 0
    w = 0
    while i < n:
        wire[w + ro] = (gamma[buf[o]] * level + 524288) >> 20
        wire[w + go] = (gamma[buf[o + 1]] * level + 524288) >> 20
        wire[w + bo] = (gamma[buf[o + 2]] * level + 524288) >> 20
        o += 3
        w += 4
        i += 1
