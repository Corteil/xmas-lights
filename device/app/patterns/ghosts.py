"""Pale shapes that drift and sway along a dim purple string."""
import fx

NAME = "Ghosts"
LINE = True
GROUP = "Halloween"
COLOURS = ((24, 0, 48), (200, 225, 255))
GAP = 5000      # mm from one ghost to the next
SPEED = ("Ghost movement", 0)


def make(colours, n, size=None, mm=100):
    back = colours[0]
    pal = fx.palette([(0, back), (90, back), (128, colours[-1]), (166, back), (255, back)])
    step = 65536 * mm // GAP

    def draw(buf, t):
        sway = fx.SIN[(t >> 5) & 255] * 40
        fx.wave(buf, pal, n, (sway - t * 3) & 0xFFFF, step)
    return draw
