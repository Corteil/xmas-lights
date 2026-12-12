"""A bubbling green and purple cauldron."""
import fx

NAME = "Witches' brew"
GROUP = "Halloween"
COLOURS = ((30, 255, 0), (0, 110, 20), (120, 0, 200))
SPEED = ("Bubbling speed", 0)


def make(colours, n, size=None, mm=100):
    last = max(1, len(colours) - 1)
    pal = fx.palette([(i * 255 // last, colours[i]) for i in range(len(colours))])
    bubbles = fx.palette([(0, colours[0])])

    def draw(buf, t):
        fx.curtain(buf, pal, n, t * 2, mm)
        fx.sparkle(buf, bubbles, n, t * 2, 40, True)
    return draw
