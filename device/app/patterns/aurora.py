"""Slow waves of green, blue and purple."""
import fx

NAME = "Aurora"
LINE = True
COLOURS = ((0, 255, 90), (0, 180, 160), (30, 60, 255), (150, 0, 220))
SPEED = ("Wave movement", 0)


def make(colours, n, size=None, mm=100):
    last = max(1, len(colours) - 1)
    pal = fx.palette([(i * 255 // last, colours[i]) for i in range(len(colours))])

    def draw(buf, t):
        fx.curtain(buf, pal, n, t, mm)
    return draw
