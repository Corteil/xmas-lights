"""Ways of showing a colour that several patterns share: steady, flash, chase
and a random sparkle. colour(t) gives the colour at time t, so a colour that
changes (CheerLights fades to a new one) works too."""
import fx


def steady(n, colour):
    def draw(buf, t):
        fx.fill(buf, n, *colour(t))
    return draw


def flash(n, colour, period, second=(0, 0, 0)):
    """Half of each period the colour, half the second colour."""
    half = period // 2

    def draw(buf, t):
        fx.fill(buf, n, *(colour(t) if t % period < half else second))
    return draw


def chase(n, colour, step, block):
    """Blocks of block LEDs, lit and dark in turn, moving one LED each step."""
    return _frames(n, colour, step, lambda i, k: 255 if (i - k) // block % 2 == 0 else 0)


def sparkle(n, colour, step, floor=10):
    """Each LED at a random level, new each step; mostly dim, some bright.
    floor is the dimmest, 0-255."""
    return _frames(n, colour, step, lambda i, k: floor + fx.rnd(i, k) ** 2 * (255 - floor) // 65025)


def _frames(n, colour, step, level):
    frame = bytearray(3 * n)
    made = [None, None]

    def draw(buf, t):
        k, c = t // step, colour(t)
        if made[0] != k or made[1] != c:
            made[0], made[1] = k, c
            r, g, b = c
            for i in range(n):
                v = level(i, k)
                o = 3 * i
                frame[o], frame[o + 1], frame[o + 2] = r * v // 255, g * v // 255, b * v // 255
        buf[0:3 * n] = frame
    return draw
