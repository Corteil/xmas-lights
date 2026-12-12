"""Red and orange flames."""
import fx

NAME = "Fire"
COLOURS = ((120, 0, 0), (255, 60, 0), (255, 190, 40))
SPEED = ("Flame speed", 0)


def make(colours, n, size=None, mm=100):
    last = len(colours)
    pal = fx.palette([(0, (0, 0, 0))] + [((i + 1) * 255 // last, colours[i]) for i in range(last)])

    def draw(buf, t):
        fx.flicker(buf, pal, n, t * 5 // 2)
    return draw
