"""Pairs of eyes that open in the dark, blink and go."""
import fx

NAME = "Spooky eyes"
GROUP = "Halloween"
COLOURS = ((255, 0, 0), (255, 120, 0), (60, 255, 0))
PLACE = 900     # mm of string for each pair
CYCLE = 6144
SPEED = ("Speed the eyes come and go", 0)


def make(colours, n, size=None, mm=100):
    room = max(5, PLACE // mm)
    count = len(colours)

    def draw(buf, t):
        fx.fill(buf, n, 0, 0, 0)
        for s in range((n + room - 1) // room):
            tt = t + fx.RND[s * 7 & 1023] * 24
            k, f = tt // CYCLE, tt % CYCLE
            if fx.rnd(s, k) > 140:
                continue
            stay = 2000 + fx.rnd(s + 300, k) * 12
            blink = f - stay // 2
            if f >= stay or 0 <= blink < 160:
                continue
            level = min(255, f // 2, (stay - f) // 2)
            r, g, b = fx.scale(colours[fx.rnd(s + 600, k) % count], level)
            # two lights with a dark one between
            first = s * room + fx.rnd(s + 900, k) % (room - 2)
            for i in (first, first + 2):
                if i < n:
                    o = i * 3
                    buf[o], buf[o + 1], buf[o + 2] = r, g, b
    return draw
