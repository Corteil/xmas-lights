"""Steady fairy lights."""
import fx

NAME = "Warm white"
COLOURS = ((255, 190, 110),)


def make(colours, n, size=None, mm=100):
    r, g, b = colours[0]

    def draw(buf, t):
        fx.fill(buf, n, r, g, b)
    return draw
