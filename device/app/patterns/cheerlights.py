"""The CheerLights colour: one colour that people all over the world choose,
by posting #cheerlights and a colour. The server reads it from the internet
(cheer.py) and passes it to the boards; a change fades in over two seconds."""
import modes

NAME = "CheerLights"
LINE = ("chase",)
COLOURS = ()
CHOICES = (("steady", "Steady"), ("flash", "Flash"), ("chase", "Chase"), ("random", "Random"))
CHOICE_NAME = "Mode"
# Each mode keeps its own speed (state.py). Flash: two a second at most, at full
# speed, as for Solid: over three can cause seizures.
SPEEDS = {"flash": ("Flash speed", 2000), "chase": ("Chase speed", 120), "random": ("Change speed", 600)}
SIZE = (5, 1, 50)               # the lit blocks of Chase, in 100 mm steps
SIZE_NAME = "Block length"
SIZE_FOR = ("chase",)
FADE = 2000
WAITING = (255, 190, 110)       # warm white, until the first colour comes

_now = [WAITING, WAITING, None]     # [from, to, when the fade started]
_new = [WAITING]


def take(colour):
    """A colour from the feed, (r, g, b)."""
    _new[0] = tuple(colour)


def colour():
    return _new[0]


def make(colours, n, size=None, mm=100, choice="steady"):
    if choice == "flash":
        return modes.flash(n, _at, SPEEDS["flash"][1])
    if choice == "chase":
        return modes.chase(n, _at, SPEEDS["chase"][1], max(1, (size or SIZE[0]) * 100 // max(1, mm)))
    if choice == "random":
        return modes.sparkle(n, _at, SPEEDS["random"][1])
    return modes.steady(n, _at)


def _at(t):
    """The colour now, fading from the last one."""
    if _new[0] != _now[1]:
        _now[0], _now[1], _now[2] = _shown(t), _new[0], t
    return _shown(t)


def _shown(t):
    a, b, start = _now
    if start is None or t - start >= FADE or t < start:
        return b
    k = (t - start) * 256 // FADE
    return tuple((a[i] * (256 - k) + b[i] * k) >> 8 for i in range(3))
