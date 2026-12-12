"""Glowing orange, like a candle inside a pumpkin."""
import fx

NAME = "Pumpkin"
GROUP = "Halloween"
COLOURS = ((255, 60, 0), (255, 130, 10))
SPEED = ("Flicker speed", 0)


def make(colours, n, size=None, mm=100):
    pal = fx.palette([(0, fx.scale(colours[0], 50)), (110, colours[0]), (255, colours[-1])])

    def draw(buf, t):
        fx.flicker(buf, pal, n, t * 3 // 4)
    return draw
