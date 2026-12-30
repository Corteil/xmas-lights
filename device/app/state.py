"""What the lights are doing, and checks on everything the app sends."""
import json
import os

import patterns
from leds import MOST, MOST_MA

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


def _flash_mode(m):
    """Does the pattern flash as one of its modes, rather than with a switch?"""
    return hasattr(m, "CHOICES") and any(c[0] == "flash" for c in m.CHOICES)


class State:
    """on, pattern and brightness, plus speed, colours and size kept per pattern."""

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
            if "speed" in saved:
                # the speed of patterns not yet set: not the current pattern's
                self.data["speed"] = _whole(saved.pop("speed"), 0, 100, "speed")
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
                on = _flag(new["flash"], "flash")
                if _flash_mode(m):
                    # the Flash mode: on picks it, off goes back to Steady
                    if on:
                        look["choice"] = "flash"
                    elif look.get("choice") == "flash":
                        look["choice"] = m.CHOICES[0][0]
                    look.pop("flash", None)
                else:
                    look["flash"] = on
            if new.get("second") is not None:
                rgb(new["second"])
                look["second"] = new["second"]
            elif "second" in new:
                look.pop("second", None)
        if "speed" in new and not hasattr(m, "SPEEDS"):                     # from the file
            look["speed"] = _whole(new["speed"], 0, 100, "speed")
        if isinstance(new.get("speeds"), dict) and hasattr(m, "SPEEDS"):     # from the file
            look["speeds"] = {k: _whole(v, 0, 100, "speed") for k, v in new["speeds"].items() if k in m.SPEEDS}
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
        speed = None if "speed" not in new else _whole(new["speed"], 0, 100, "speed")
        m = patterns.load(data["pattern"])
        if any(k in new for k in ("colours", "size", "pick", "flash", "second", "choice")):
            self._set_look(data["pattern"], {k: new[k] for k in new if k != "speed"})
        if speed is not None:
            # Each pattern keeps its own speed, and each choice of one with SPEEDS.
            # data["speed"] stays as the speed of those not yet set.
            look = dict(self.looks.get(data["pattern"], {}))
            if hasattr(m, "SPEEDS"):
                speeds = dict(look.get("speeds", {}))
                speeds[look.get("choice", m.CHOICES[0][0])] = speed
                look["speeds"] = speeds
            else:
                look["speed"] = speed
            self.looks[data["pattern"]] = look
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
        if hasattr(m, "SPEEDS"):
            out["speed"] = look.get("speeds", {}).get(out["choice"], self.data["speed"])
        else:
            out["speed"] = look.get("speed", self.data["speed"])
        if hasattr(m, "FLASH"):
            out["flash"] = out["choice"] == "flash" if _flash_mode(m) else look.get("flash", False)
            out["second"] = look.get("second", "#000000")
        return out

    def make(self, n, mm=100, panel=None):
        now = self.current()
        colours = [rgb(c) for c in now["colours"]]
        pick = now.get("pick", 0)
        return patterns.make(now["pattern"], n, colours[pick:] + colours[:pick],
                             now.get("size"), mm,
                             rgb(now["second"]) if now.get("flash") else None, now.get("choice"), panel)

    def save(self):
        out = dict(self.data)
        out["looks"] = self.looks
        with open(self.path + ".new", "w") as f:
            json.dump(out, f)
        os.rename(self.path + ".new", self.path)


def set_name(name):
    """Which set of lights: a short word, as it becomes part of the page's address."""
    name = name.strip().lower() if isinstance(name, str) else None
    if name is None or len(name) > 16 or name[:1] == "-" or name[-1:] == "-":
        raise ValueError("the set's name can be up to 16 letters, numbers and dashes")
    if name == "lights":
        raise ValueError("xmas-lights is the usual set's page: choose another name")
    for c in name:
        if c not in "abcdefghijklmnopqrstuvwxyz0123456789-":
            raise ValueError("the set's name can only have letters, numbers and dashes")
    return name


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
    if "matrix" in new:         # a panel, which says how many LEDs there are: see panel.py
        if new["matrix"] is None:
            cfg["matrix"] = None
        else:
            import panel
            cfg["matrix"] = m = panel.check(new["matrix"], MOST)
            cfg["leds"] = m["w"] * m["h"]
    m = cfg.get("matrix")
    if m and cfg["leds"] != m["w"] * m["h"]:
        raise ValueError("the panel is %d x %d: change its layout first" % (m["w"], m["h"]))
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
        cfg["limit_ma"] = _whole(new["limit_ma"], 300, MOST_MA, "the max current (in mA)")
    if "status_light" in new:
        cfg["status_light"] = _whole(new["status_light"], 0, 100, "the status light")
    if "status_sleep" in new:
        cfg["status_sleep"] = _flag(new["status_sleep"], "status_sleep")
    return cfg
