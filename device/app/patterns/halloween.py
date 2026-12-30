"""Moving bands of orange, purple and green with darkness between."""
import fx

NAME = "Halloween"
LINE = True
GROUP = "Halloween"
COLOURS = ((255, 80, 0), (0, 0, 0), (140, 0, 255), (0, 0, 0), (60, 255, 0), (0, 0, 0))
BAND = 400      # mm in each band
SPEED = ("Stripe movement", 0)


def make(colours, n, size=None, mm=100):
    pal = fx.bands(colours, 16)
    step = 65536 * mm // (BAND * len(colours))

    def draw(buf, t):
        fx.wave(buf, pal, n, -t * 8 & 0xFFFF, step)
    return draw
