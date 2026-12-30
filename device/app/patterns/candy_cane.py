"""Red and white bands, moving or still."""
import fx

NAME = "Candy cane"
LINE = True
COLOURS = ((255, 0, 0), (255, 220, 190))
BAND = 500      # mm in each band
CHOICES = (("chase", "Chase"), ("still", "Still"))
CHOICE_NAME = "Mode"
SPEEDS = {"chase": ("Stripe movement", 0)}


def make(colours, n, size=None, mm=100, choice="chase"):
    pal = fx.bands(colours, 24)
    step = 65536 * mm // (BAND * len(colours))
    move = 20 if choice == "chase" else 0

    def draw(buf, t):
        fx.wave(buf, pal, n, -t * move & 0xFFFF, step)
    return draw
