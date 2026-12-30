"""The predefined patterns. Each file here has:

NAME      shown in the app
COLOURS   default colours, or () if it does not use any
make(colours, n, size, mm) -> draw(buf, t)

mm is the distance between LEDs. Patterns that move use it, so they travel at
the same real speed on every string. If the pattern has a length to choose:

SIZE      (usual, smallest, largest) in 100 mm steps
SIZE_NAME what the app calls it

PICK = True means one colour is shown at a time: make() gets that one first.

SPEED = (name, ms) is what the speed slider changes. ms is the time between
changes at normal speed, or 0 if that means nothing. Leave SPEED out if the
pattern does not move or must keep its own speed: the app then hides the slider
and the speed setting does nothing.

FLASH = True means it can flash to a second colour: make() then takes second,
which is None when it is steady. GROUP puts it under a heading in the app.
SPEEDS = {choice: (name, ms)} instead of SPEED gives each choice its own speed,
kept apart (state.py); SIZE_FOR = (choice, ...) the choices that use SIZE.
CHOICES = ((key, name), ...) is a list to choose from, the usual one first:
make() then takes choice, a key. CHOICE_NAME is what the app calls it.

On a panel (panel.py) every LED has its own light, unless there is LINE = True:
the pattern then moves across it as a whole. LINE = (choice, ...) is for those
choices only. DROPS = True runs down each column; it has a LENGTH in mm.

draw fills the RGB buffer for time t (ms, already scaled by the speed setting).
To add a pattern, add a file and put its name in ORDER.
"""

ORDER = (
    "warm_white", "solid", "breathe", "rainbow", "candy_cane", "tree",
    "red_green", "twinkle", "snow", "candle", "fire", "comet", "chase",
    "icicles", "aurora", "party", "cheerlights",
    "halloween", "pumpkin", "eyes", "ghosts", "brew", "lightning", "quake",
)


def load(key):
    if key not in ORDER:
        raise ValueError("no pattern " + str(key))
    return getattr(__import__("patterns." + key), key)


def make(key, n, colours=None, size=None, mm=100, second=None, choice=None, panel=None):
    m = load(key)
    colours = tuple(colours) if colours else m.COLOURS
    if hasattr(m, "SIZE"):
        size = size or m.SIZE[0]
    kw = {}
    if second:
        kw["second"] = second
    if choice:
        kw["choice"] = choice
    if panel is None:
        return m.make(colours, n, size, mm, **kw)
    if hasattr(m, "PANEL"):
        return m.make(colours, n, size, mm, panel=panel, **kw)
    line = getattr(m, "LINE", ())
    how = "wire"
    if line is True or (line and (choice or m.CHOICES[0][0]) in line):
        how = "line"
    elif hasattr(m, "DROPS"):
        how, mm = "drops", max(1, m.LENGTH // panel.h)      # one to each column
    return panel.draw(lambda n, mm: m.make(colours, n, size, mm, **kw), how, mm)


def speed_of(m, choice=None):
    """(name, ms) of what the speed setting changes, or None if nothing. A
    pattern with SPEEDS has one for each choice, each with its own setting."""
    if hasattr(m, "SPEEDS"):
        return m.SPEEDS.get(choice or m.CHOICES[0][0])
    return getattr(m, "SPEED", None)


def speed_factor(speed):
    """Speed 0-100 to a multiplier in 1/256ths: quarter speed to four times."""
    return int(256 * 2 ** ((speed - 50) / 25))


def scaled(ms, factor):
    return (ms * factor >> 8) & 0x3FFFFFFF
