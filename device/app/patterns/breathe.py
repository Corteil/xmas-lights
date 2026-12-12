"""Slow fade up and down, moving to the next colour while dark."""
import fx

NAME = "Breathe"
COLOURS = ((255, 0, 0), (0, 255, 0), (255, 190, 110))
PERIOD = 4096
SPEED = ("Breathing speed", PERIOD)


def make(colours, n, size=None, mm=100):
    def draw(buf, t):
        colour = colours[t // PERIOD % len(colours)]
        phase = t % PERIOD * 256 // PERIOD
        level = 255 - fx.SIN[(phase + 64) & 255]
        fx.fill(buf, n, *fx.scale(colour, level))
    return draw
