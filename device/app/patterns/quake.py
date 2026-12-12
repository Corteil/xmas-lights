"""The failing fluorescent tube from the game Quake.

The game gave each lamp a string of letters, from a (dark) to m (normal), and
stepped through it ten times a second. This is its own string for the tube.

It runs at the game's own speed (its owner's choice), which at times is four flashes
in a second. That is past the limit of three the other patterns keep to, as
faster flashing can cause seizures. So it has no SPEED, and is not in Party mix,
which would let it go faster still, or come on unasked.
"""
import fx

NAME = "Quake flicker"
GROUP = "Halloween"
COLOURS = ((235, 255, 160),)
TUBE = "mmamammmmmammamamaaamammma"
STEP = 100


def make(colours, n, size=None, mm=100):
    def draw(buf, t):
        k = t // STEP
        colour = colours[k // len(TUBE) % len(colours)]     # the next one each time round
        fx.fill(buf, n, *(colour if TUBE[k % len(TUBE)] == "m" else (0, 0, 0)))
    return draw
