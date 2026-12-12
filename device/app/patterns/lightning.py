"""A dark stormy sky, with a strike of one to three flashes now and then.

Never more than three flashes in any second, even at full speed, as faster
flashing can cause seizures. Keep CYCLE and LATEST as they are for that.
"""
import fx

NAME = "Lightning"
GROUP = "Halloween"
COLOURS = ((6, 4, 30), (225, 235, 255))
CYCLE = 8192
LATEST = 2800       # the latest a strike starts in its cycle
FLASHES = ((0, 255), (230, 170), (520, 255))     # start and brightness
FADE = 200
SPEED = ("Strike speed", CYCLE)


def make(colours, n, size=None, mm=100):
    back, bolt = colours[0], colours[-1]

    def draw(buf, t):
        fx.fill(buf, n, *back)
        k, f = t // CYCLE, t % CYCLE
        f -= fx.rnd(1, k) * LATEST // 255
        level = 0
        for start, bright in FLASHES[:1 + fx.rnd(2, k) % 3]:
            d = f - start
            if 0 <= d < FADE:
                left = FADE - d
                level = bright * left * left // (FADE * FADE)
        if not level:
            return
        r, g, b = [back[i] + (bolt[i] - back[i]) * level // 255 for i in range(3)]
        # one strike in four lights the whole sky, the others a part of it
        size = n if fx.rnd(3, k) < 64 else max(1, n * (70 + fx.rnd(4, k) // 2) // 255)
        first = (n - size) * fx.rnd(5, k) // 255
        fx.fill(memoryview(buf)[first * 3:(first + size) * 3], size, r, g, b)
    return draw
