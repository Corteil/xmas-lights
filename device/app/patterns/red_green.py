"""Green, red, green, red... with every light swapping colour each second,\nor the colours running along the string."""
import fx

NAME = "Red and green"
LINE = ("chase",)
COLOURS = ((0, 255, 0), (255, 0, 0))
PERIOD = 1000
CHOICES = (("swap", "Swap"), ("chase", "Chase"))
CHOICE_NAME = "Mode"
SPEEDS = {"swap": ("Colour swap speed", PERIOD), "chase": ("Chase speed", 0)}


def make(colours, n, size=None, mm=100, choice="swap"):
    count = len(colours)
    pal = fx.bands(colours, 2)
    step = 65536 // count
    if choice == "chase":
        def run(buf, t):
            # the colours run along the string, one LED every 120 ms at normal speed
            fx.wave(buf, pal, n, -(t * step // 120) & 0xFFFF, step)
        return run

    def draw(buf, t):
        # start in the middle of a band, so rounding never shows on long strings
        band = t // PERIOD % count
        fx.wave(buf, pal, n, band * step + step // 2, step)
    return draw
