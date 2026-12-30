"""Changes to another pattern every minute."""
import patterns

NAME = "Party mix"
PANEL = True        # make() takes the panel, to pass on
COLOURS = ()
CHOICES = (("xmas", "Christmas"), ("halloween", "Halloween"), ("all", "All"))
CHOICE_NAME = "Patterns"
XMAS = ("rainbow", "candy_cane", "twinkle", "comet", "tree", "fire",
        "icicles", "red_green", "aurora", "chase", "snow")
HALLOWEEN = ("halloween", "pumpkin", "eyes", "ghosts", "brew", "lightning")
SHOWS = {"xmas": XMAS, "halloween": HALLOWEEN, "all": XMAS + HALLOWEEN}
PERIOD = 60000
SPEED = ("Pattern change speed", PERIOD)


def make(colours, n, size=None, mm=100, choice="xmas", panel=None):
    show = SHOWS[choice]
    now = [None, None]

    def draw(buf, t):
        key = show[t // PERIOD % len(show)]
        if key != now[0]:
            now[0], now[1] = key, patterns.make(key, n, None, None, mm, panel=panel)
        now[1](buf, t)
    return draw
