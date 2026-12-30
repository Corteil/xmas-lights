"""White drips running down, each icicle in its own time."""
import fx

NAME = "Icicles"
DROPS = True
COLOURS = ((220, 240, 255), (40, 110, 255))
LENGTH = 1100   # mm in each icicle
SPEED = ("Drip speed", 3072)


def make(colours, n, size=None, mm=100):
    pal = fx.palette([(0, colours[0]), (255, colours[-1])])
    back = fx.scale(colours[-1], 45)
    length = max(3, (LENGTH + mm // 2) // mm)
    tail = max(256, 800 * 256 // mm)

    def draw(buf, t):
        fx.fill(buf, n, *back)
        for k, first in enumerate(range(0, n, length)):
            count = min(length, n - first)
            # runs down in about 1.2 s, then waits
            head = (t + fx.RND[k * 7 & 1023] * 12) % 3072 * 200 // mm
            if head < length * 256 + tail:
                fx.streak(buf, pal, first, count, head, tail)
    return draw
