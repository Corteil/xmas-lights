"""Warm lights, each flickering by itself."""
import fx

NAME = "Candle"
COLOURS = ((255, 150, 50),)
SPEED = ("Flicker speed", 0)


def make(colours, n, size=None, mm=100):
    c = colours[0]
    # mostly bright, with the odd dip
    pal = fx.palette([(0, fx.scale(c, 90)), (70, fx.scale(c, 170)), (255, c)])

    def draw(buf, t):
        fx.flicker(buf, pal, n, t)
    return draw
