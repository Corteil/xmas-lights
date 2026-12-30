"""The LED string: brightness, gamma, colour order and the power limit."""
from array import array

import fx

GAMMA = array("H", [int((i / 255) ** 2.2 * 65280 + 0.5) for i in range(256)])

# mA: the board itself, each LED idle, and one colour of one LED at full.
BOARD_MA = 100
IDLE_MA = 1
CHANNEL_MA = 20

# The driver is always made for this many, so the count can be changed, or
# searched for, without a restart. Sending 600 takes 18 ms, in the background.
MOST = 600
MOST_MA = 3000      # the highest max current that can be set
FULL = 4096         # brightness level for full power


def pack_order(name):
    """'GRB' -> where red, green and blue go in the driver's memory."""
    return name.index("R") | name.index("G") << 2 | name.index("B") << 4


class Leds:
    """Create this ONCE per start.

    A second plasma driver made while the first exists hangs the board at its
    next restart (found 2026-12-12 on firmware v1.1.0). Count, colour order and
    power limit can be changed at any time with setup(). To change the LED
    type, save the settings and call machine.reset().
    """

    _made = False

    def __init__(self, count, order="RGB", kind="WS2812", limit_ma=1500):
        if Leds._made:
            raise RuntimeError("LED driver already made: save and reset instead")
        Leds._made = True
        self.buf = bytearray(MOST * 3)
        self.wire = bytearray(MOST * 4)
        self.ma = 0
        self.setup(count, order, limit_ma)
        self._strip = self._driver(kind)

    def setup(self, count, order, limit_ma):
        self.n = min(count, MOST)
        self.limit_ma = limit_ma
        self._order = pack_order(order)
        for i in range(len(self.wire)):     # dark past the new end
            self.wire[i] = 0

    def _driver(self, kind):
        if kind != "WS2812":
            raise ValueError("only WS2812 so far")
        import plasma
        return plasma.WS2812(MOST, 0, 0, 15, buffer=self.wire)

    def level_for(self, percent):
        """Brightness 0-100 to a 0-4096 level.

        100 is the most this frame can have within the board's max current, and
        the rest is a share of that, so low and normal always differ from max.
        """
        idle = BOARD_MA + self.n * IDLE_MA
        full = (fx.total(self.buf, GAMMA, self.n) * CHANNEL_MA + 254) // 255
        # less half a step per colour, as output() rounds to the nearest
        room = max(0, self.limit_ma - idle - self.n * 3 * CHANNEL_MA // 510 - 1)
        most = min(FULL, room * FULL // full) if full else FULL
        level = most * percent * percent // 10000
        if percent and most and not level:
            level = 1
        self.ma = idle + full * level // FULL
        return level

    def show(self, percent):
        fx.output(self.buf, self.wire, GAMMA, self.n, self.level_for(percent), self._order)
        self._strip.update()

    def off(self):
        fx.fill(self.buf, self.n, 0, 0, 0)
        self.show(0)
