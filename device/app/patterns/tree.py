"""Every LED a random colour, all changing together at a set time."""
import fx

NAME = "Christmas tree"
COLOURS = ((255, 0, 0), (255, 90, 0), (255, 200, 0), (0, 255, 0),
           (0, 0, 255), (75, 0, 200), (190, 0, 255), (255, 255, 255))
PERIOD = 2000       # ms between changes, at normal speed
SPEED = ("Colour change speed", PERIOD)


def choose(i, k, count):
    """Colour number for LED i in step k, never the same two steps running."""
    if not k & 1:
        return fx.rnd(i, k) % count
    before = fx.rnd(i, k - 1) % count
    after = fx.rnd(i, k + 1) % count
    c = fx.rnd(i, k) % count
    if count > 2:
        while c == before or c == after:
            c = (c + 1) % count
    elif count == 2 and c == before:
        c = 1 - c
    return c


def make(colours, n, size=None, mm=100):
    count = len(colours)
    now = bytearray(n * 3)
    shown = [None]

    def draw(buf, t):
        k = t // PERIOD
        if k != shown[0]:
            # worked out once per change, then just copied
            shown[0] = k
            for i in range(n):
                o = i * 3
                now[o], now[o + 1], now[o + 2] = colours[choose(i, k, count)]
        buf[:n * 3] = now
    return draw
