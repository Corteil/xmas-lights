"""LEDs in rows and columns: where each one is, and how patterns go across them.

The patterns are made for one long line. For a panel they draw into a line that
is then copied to the LEDs:
- patterns that move (LINE in their file) draw one line across the panel, and
  every row or column shows the same, so a rainbow crosses it
- the icicles (DROPS) have one in each column, running down
- the others have a light of their own for every LED, going back and forth

The setting is {"w": 16, "h": 16, "from": "tl", "columns": false, "zigzag": true,
"move": "right"}: the first LED is in the top left corner (tl, tr, bl or br), and
the wire goes along the rows, turning back at the end of each.

"fill" is "led", or "columns" or "rows" to give each colour a whole one, "wide" of
them together: behind a diffuser, single LEDs of many colours only mix to white.
"""
from array import array

import fx

CORNERS = ("tl", "tr", "bl", "br")
MOVES = ("right", "left", "down", "up", "diagonal", "wire")
FILLS = ("led", "columns", "rows")
WIDEST = 16


def check(new, most):
    """The setting, or ValueError."""
    if not isinstance(new, dict):
        raise ValueError("the panel's layout must be a JSON object, or null for none")
    out = {}
    for k, what in (("w", "columns"), ("h", "rows")):
        v = new.get(k)
        if isinstance(v, bool) or not isinstance(v, int) or not 1 <= v <= most:
            raise ValueError("a panel needs a whole number of " + what)
        out[k] = v
    if out["w"] * out["h"] > most:
        raise ValueError("%d x %d is more than the %d LEDs there can be" % (out["w"], out["h"], most))
    for k, usual, have in (("from", "tl", CORNERS), ("move", "right", MOVES), ("fill", "led", FILLS)):
        out[k] = new.get(k, usual)
        if out[k] not in have:
            raise ValueError("%s must be one of: %s" % (k, ", ".join(have)))
    for k, usual in (("columns", False), ("zigzag", True)):
        out[k] = new.get(k, usual)
        if not isinstance(out[k], bool):
            raise ValueError(k + " must be true or false")
    out["wide"] = new.get("wide", 1)
    if isinstance(out["wide"], bool) or not isinstance(out["wide"], int) or not 1 <= out["wide"] <= WIDEST:
        raise ValueError("each colour can be 1 to %d wide" % WIDEST)
    return out


class Panel:
    def __init__(self, d):
        self.w, self.h, self.move = d["w"], d["h"], d["move"]
        self.corner, self.columns, self.zigzag = d["from"], d["columns"], d["zigzag"]
        self.n = self.w * self.h
        self.fill, self.wide = d.get("fill", "led"), d.get("wide", 1)

    def at(self, i):
        """(column, row) of LED i, from 0 at the top left."""
        line, k = divmod(i, self.h if self.columns else self.w)
        if self.zigzag and line & 1:
            k = (self.h if self.columns else self.w) - 1 - k
        x, y = (line, k) if self.columns else (k, line)
        return (self.w - 1 - x if self.corner[1] == "r" else x,
                self.h - 1 - y if self.corner[0] == "b" else y)

    def _place(self, how, x, y, wide):
        w, h = self.w, self.h
        if wide > 1:            # counted in stripes from the left or the top
            x, y, w, h = x // wide, y // wide, (w + wide - 1) // wide, (h + wide - 1) // wide
        if how == "wire":
            return y * w + (w - 1 - x if y & 1 else x)
        if how == "drops":
            return x * h + y
        return {"right": x, "left": w - 1 - x, "down": y, "up": h - 1 - y, "diagonal": x + y}[how]

    def draw(self, make, how, mm):
        """make(n, mm) gives a pattern for a line. how: line, drops or wire."""
        wide = 1
        if self.fill == "columns" and how != "drops":       # those are in columns already
            how, wide = "left" if how == "line" and self.move == "left" else "right", self.wide
        elif self.fill == "rows":
            how, wide = "up" if how == "line" and self.move == "up" else "down", self.wide
        elif how == "line":
            how = self.move
        n = {"right": self.w, "left": self.w, "down": self.h, "up": self.h, "diagonal": self.w + self.h - 1}.get(how, self.n)
        n = (n + wide - 1) // wide
        source = array("H", (self._place(how, *self.at(i), wide) for i in range(self.n)))
        line = bytearray(n * 3)
        draw, count = make(n, mm * wide), self.n

        def go(buf, t):
            draw(line, t)
            fx.spread(buf, line, source, count)
        return go

    def show(self, buf):
        """To check the setting: the top row red, the left column blue, their corner white."""
        for i in range(self.n):
            x, y = self.at(i)
            buf[i * 3:i * 3 + 3] = bytes((0 if y else 255, 0 if x or y else 255, 0 if x else 255))
