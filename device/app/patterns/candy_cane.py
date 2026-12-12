"""Moving red and white bands."""
import fx

NAME = "Candy cane"
COLOURS = ((255, 0, 0), (255, 220, 190))
BAND = 500      # mm in each band
SPEED = ("Stripe movement", 0)


def make(colours, n, size=None, mm=100):
    pal = fx.bands(colours, 24)
    step = 65536 * mm // (BAND * len(colours))

    def draw(buf, t):
        fx.wave(buf, pal, n, -t * 20 & 0xFFFF, step)
    return draw
