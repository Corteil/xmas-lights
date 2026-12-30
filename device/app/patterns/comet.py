"""Bright heads with fading tails, one every 5 metres."""
import fx

NAME = "Comet"
LINE = True
COLOURS = ((255, 255, 255), (60, 120, 255))
SPACING = 5000      # mm
TAIL = 1800
SPEED = ("Comet speed", 0)


def make(colours, n, size=None, mm=100):
    pal = fx.palette([(0, colours[0]), (255, colours[-1])])
    # all in 1/256 LED
    gap = SPACING * 256 // mm
    tail = max(256, TAIL * 256 // mm)
    # enough comets that one leaves as the next arrives
    loop = (n * 256 + tail + gap - 1) // gap * gap

    def draw(buf, t):
        fx.fill(buf, n, 0, 0, 0)
        for first in range(0, loop, gap):
            head = (t * 600 // mm + first) % loop
            fx.streak(buf, pal, 0, n, head, tail)
    return draw
