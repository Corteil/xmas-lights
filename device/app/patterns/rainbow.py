"""Rainbow moving along the string."""
import fx

NAME = "Rainbow"
LINE = True
COLOURS = ((255, 0, 0), (255, 200, 0), (0, 255, 0), (0, 200, 255), (0, 0, 255), (255, 0, 200))
SIZE = (50, 5, 1000)     # one full rainbow, in 100 mm steps
SIZE_NAME = "Rainbow length"
SPEED = ("Rainbow movement", 0)


def make(colours, n, size=None, mm=100):
    pal = fx.blend(colours)
    step = max(1, 65536 * mm // ((size or SIZE[0]) * 100))

    def draw(buf, t):
        fx.wave(buf, pal, n, -t * 13 & 0xFFFF, step)
    return draw
