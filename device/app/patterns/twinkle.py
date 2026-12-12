"""Random lights fading in and out."""
import fx

NAME = "Twinkle"
COLOURS = ((255, 190, 110), (255, 220, 190))
SPEED = ("Twinkle speed", 0)


def make(colours, n, size=None, mm=100):
    pal = fx.bands(colours, 2)
    back = fx.scale(colours[0], 70)

    def draw(buf, t):
        fx.fill(buf, n, *back)
        fx.sparkle(buf, pal, n, t, 110)
    return draw
