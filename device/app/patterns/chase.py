"""Classic theatre chase: one lit, two dark."""
import fx

NAME = "Theatre chase"
LINE = True
COLOURS = ((255, 190, 110),)
SPEED = ("Chase speed", 0)


def make(colours, n, size=None, mm=100):
    count = len(colours)
    step = max(1, 160 * mm // 100)

    def draw(buf, t):
        fx.fill(buf, n, 0, 0, 0)
        move = t // step
        for i in range(move % 3, n, 3):
            o = i * 3
            buf[o], buf[o + 1], buf[o + 2] = colours[(i - move) // 3 % count]
    return draw
