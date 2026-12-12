"""Green, red, green, red... with every light swapping colour each second."""
import fx

NAME = "Red and green"
COLOURS = ((0, 255, 0), (255, 0, 0))
PERIOD = 1000
SPEED = ("Colour swap speed", PERIOD)


def make(colours, n, size=None, mm=100):
    count = len(colours)
    pal = fx.bands(colours, 2)
    step = 65536 // count

    def draw(buf, t):
        # start in the middle of a band, so rounding never shows on long strings
        band = t // PERIOD % count
        fx.wave(buf, pal, n, band * step + step // 2, step)
    return draw
