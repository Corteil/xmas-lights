"""The CheerLights colour: one colour that people all over the world choose,
by posting #cheerlights and a colour. The server reads it from the internet
(cheer.py) and passes it to the boards; a change fades in over two seconds."""
import fx

NAME = "CheerLights"
COLOURS = ()
FADE = 2000
WAITING = (255, 190, 110)       # warm white, until the first colour comes

_now = [WAITING, WAITING, None]     # [from, to, when the fade started]
_new = [WAITING]


def take(colour):
    """A colour from the feed, (r, g, b)."""
    _new[0] = tuple(colour)


def colour():
    return _new[0]


def make(colours, n, size=None, mm=100):
    def draw(buf, t):
        if _new[0] != _now[1]:
            # from wherever the last fade had got to
            _now[0], _now[1], _now[2] = _at(t), _new[0], t
        fx.fill(buf, n, *_at(t))
    return draw


def _at(t):
    a, b, start = _now
    if start is None or t - start >= FADE or t < start:
        return b
    k = (t - start) * 256 // FADE
    return tuple((a[i] * (256 - k) + b[i] * k) >> 8 for i in range(3))
