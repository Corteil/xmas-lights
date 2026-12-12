"""Dim blue with white flakes that flash and melt away."""
import fx

NAME = "Snow"
COLOURS = ((10, 40, 90), (235, 245, 255))
SPEED = ("Snowflake speed", 0)


def make(colours, n, size=None, mm=100):
    pal = fx.palette([(0, colours[-1])])
    back = colours[0]

    def draw(buf, t):
        fx.fill(buf, n, *back)
        fx.sparkle(buf, pal, n, t, 45, True)
    return draw
