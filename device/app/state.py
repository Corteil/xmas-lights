"""What the lights are doing, and checks on everything the app sends."""
import json
import os

import patterns
from leds import MOST

DEFAULTS = {"on": True, "pattern": "warm_white", "brightness": 60, "speed": 50}
ORDERS = ("RGB", "RBG", "GRB", "GBR", "BRG", "BGR")
MAX_COLOURS = 10
STRINGS = ("dots", "stars", "strip", "other")


def _whole(value, low, high, what):
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise ValueError("%s must be a whole number from %d to %d" % (what, low, high))
    return value


def _flag(value, what):
    if not isinstance(value, bool):
        raise ValueError(what + " must be true or false")
    return value


def rgb(text):
    """'#ff8000' -> (255, 128, 0)"""
    if not isinstance(text, str) or len(text) != 7 or text[0] != "#":
        raise ValueError("colours look like #ff8000")
    for c in text[1:]:
        if c not in "0123456789abcdefABCDEF":
            raise ValueError("colours look like #ff8000")
    return tuple(int(text[i:i + 2], 16) for i in (1, 3, 5))


def hexed(colour):
    return "#%02x%02x%02x" % tuple(colour)


class State:
    """on, pattern, brightness and speed, plus colours and size kept per pattern."""

    def __init__(self, path="/state.json"):
        self.path = path
        self.data = dict(DEFAULTS)
        self.looks = {}
        if path is None:            # only used to check changes
            return
        try:
            with open(path) as f:
                saved = json.load(f)
            looks = saved.pop("looks", {})
            for key in looks if isinstance(looks, dict) else ():
                try:
                    self._set_look(key, looks[key])
                except (ValueError, AttributeError, TypeError):
                    pass
            self.change(saved)
        except (OSError, ValueError, AttributeError, TypeError):
            pass

    def _set_look(self, key, new):
        m = patterns.load(key)
        look = dict(self.looks.get(key, {}))
        if "colours" in new:
            colours = new["colours"]
            if colours is None or (colours == [] and not m.COLOURS):
                look.pop("colours", None)
            else:
                if not isinstance(colours, list) or not 1 <= len(colours) <= MAX_COLOURS:
                    raise ValueError("give 1 to %d colours" % MAX_COLOURS)
                if not m.COLOURS:
                    raise ValueError(m.NAME + " has no colours to set")
                for c in colours:
                    rgb(c)
                look["colours"] = colours
        if "size" in new:
            size = new["size"]
            if size is None:
                look.pop("size", None)
            elif not hasattr(m, "SIZE"):
                raise ValueError(m.NAME + " has no size to set")
            else:
                look["size"] = _whole(size, m.SIZE[1], m.SIZE[2], "size")
        if "pick" in new:
            if not hasattr(m, "PICK"):
                raise ValueError(m.NAME + " shows all its colours")
            count = len(look.get("colours") or m.COLOURS)
            look["pick"] = _whole(new["pick"], 0, count - 1, "pick")
        if "flash" in new or "second" in new:
            if not hasattr(m, "FLASH"):
                raise ValueError(m.NAME + " cannot flash")
            if "flash" in new:
                look["flash"] = _flag(new["flash"], "flash")
            if new.get("second") is not None:
                rgb(new["second"])
                look["second"] = new["second"]
            elif "second" in new:
                look.pop("second", None)
        if "choice" in new:
            if not hasattr(m, "CHOICES"):
                raise ValueError(m.NAME + " has nothing to choose")
            if new["choice"] not in [c[0] for c in m.CHOICES]:
                raise ValueError("no such choice")
            look["choice"] = new["choice"]
        self.looks[key] = look

    def _one_colour(self, new):
        new = dict(new)
        colour = new.pop("colour")
        rgb(colour)
        colour = colour.lower()
        have = self.looks.get("solid", {}).get("colours") or [
            hexed(c) for c in patterns.load("solid").COLOURS]
        have = [c.lower() for c in have]
        if colour not in have:
            have = have[:MAX_COLOURS - 1] + [colour]
        new.update({"pattern": "solid", "colours": have, "pick": have.index(colour), "flash": False})
        return new

    def change(self, new):
        """Apply a change. All of it is checked first, so it is all or nothing."""
        if not isinstance(new, dict):
            raise ValueError("send a JSON object")
        if "colour" in new:             # one colour, from Alexa: show it with Solid
            new = self._one_colour(new)
        data = dict(self.data)
        if "on" in new:
            data["on"] = _flag(new["on"], "on")
        if "pattern" in new:
            patterns.load(new["pattern"])
            data["pattern"] = new["pattern"]
        if "brightness" in new:
            data["brightness"] = _whole(new["brightness"], 1, 100, "brightness")
        if "speed" in new:
            data["speed"] = _whole(new["speed"], 0, 100, "speed")
        if any(k in new for k in ("colours", "size", "pick", "flash", "second", "choice")):
            self._set_look(data["pattern"], new)
        self.data = data

    def current(self):
        """The state as the app sees it."""
        m = patterns.load(self.data["pattern"])
        look = self.looks.get(self.data["pattern"], {})
        out = dict(self.data)
        out["colours"] = look.get("colours") or [hexed(c) for c in m.COLOURS]
        if hasattr(m, "SIZE"):
            out["size"] = look.get("size") or m.SIZE[0]
        if hasattr(m, "PICK"):
            # the list may have got shorter since
            out["pick"] = look.get("pick", 0) % len(out["colours"])
        if hasattr(m, "CHOICES"):
            out["choice"] = look.get("choice", m.CHOICES[0][0])
        if hasattr(m, "FLASH"):
            out["flash"] = look.get("flash", False)
            out["second"] = look.get("second", "#000000")
        return out

    def make(self, n, mm=100):
        now = self.current()
        colours = [rgb(c) for c in now["colours"]]
        pick = now.get("pick", 0)
        return patterns.make(now["pattern"], n, colours[pick:] + colours[:pick],
                             now.get("size"), mm,
                             rgb(now["second"]) if now.get("flash") else None, now.get("choice"))

    def save(self):
        out = dict(self.data)
        out["looks"] = self.looks
        with open(self.path + ".new", "w") as f:
            json.dump(out, f)
        os.rename(self.path + ".new", self.path)


def check_config(old, new):
    """Settings with a change applied, or ValueError."""
    if not isinstance(new, dict):
        raise ValueError("send a JSON object")
    cfg = dict(old)
    if "name" in new:
        name = new["name"]
        if not isinstance(name, str) or len(name.strip()) > 24:
            raise ValueError("the name can be up to 24 letters")
        for c in name:
            if ord(c) < 32:
                raise ValueError("the name has a character that cannot be used")
        cfg["name"] = name.strip()
    if "leds" in new:
        cfg["leds"] = _whole(new["leds"], 1, MOST, "the LED count")
    if "order" in new:
        if new["order"] not in ORDERS:
            raise ValueError("no such colour order")
        cfg["order"] = new["order"]
    if "string" in new:
        if new["string"] not in STRINGS:
            raise ValueError("no such string type")
        cfg["string"] = new["string"]
    if "spacing_mm" in new:
        cfg["spacing_mm"] = _whole(new["spacing_mm"], 5, 1000, "the LED spacing (in mm)")
    if "limit_ma" in new:
        cfg["limit_ma"] = _whole(new["limit_ma"], 300, 3000, "the max current (in mA)")
    if "status_light" in new:
        cfg["status_light"] = _whole(new["status_light"], 0, 100, "the status light")
    if "status_sleep" in new:
        cfg["status_sleep"] = _flag(new["status_sleep"], "status_sleep")
    return cfg
