"""Writes the settings files for a new Pi, or changes just what was asked on one
that has them. Only for install.sh, which gives the update key on stdin."""
import json
import os
import secrets
import sys

NAMES = {"hat": "Unicorn", "phat": "Unicorn", "hd": "Unicorn", "mini": "Unicorn", "string": "Pi", "none": "Server"}


def read(path):
    try:
        with open(path) as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def write(path, d, mode=0o644):
    f = os.open(path + ".new", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    os.fchmod(f, mode)
    with open(f, "w") as f:
        json.dump(d, f)
    os.replace(path + ".new", path)


def settle(data, hats, leds="", count="", name="", role="", set_="", key=""):
    cfg = read(data + "/config.json")
    new = not cfg
    if new:
        leds = leds or "hat"
        cfg = {"name": name or NAMES[leds], "role": "client", "order": "RGB", "string": "other",
               "spacing_mm": 100, "limit_ma": 700, "status_light": 0}
    was = hats.chosen(data)
    if leds:
        write(data + "/pi.json", dict({"leds": leds}, **({"count": int(count)} if leds == "string" else {})))
    if new or leds and hats.chosen(data) != was:
        cfg["leds"] = hats.chosen(data)[1]
    if name:
        cfg["name"] = name[:24]
    if set_:
        set_ = "" if set_ == "-" else set_
        if set_ != cfg.get("set", ""):
            cfg["set"], cfg["term"] = set_, 0
            for n in () if new else ("groups", "boards", "place", "schedules", "settings", "server"):
                try:                    # these belong to the old set
                    os.remove(data + "/" + n + ".json")
                except OSError:
                    pass
    if role:
        cfg["role"] = role
    write(data + "/config.json", cfg)
    have = read(data + "/secrets.json").get("UPDATE_KEY")
    if not key and not have:
        key = secrets.token_hex(32)
        open(data + "/new-key", "w").close()
    if key:
        write(data + "/secrets.json", {"UPDATE_KEY": key}, 0o600)


if __name__ == "__main__":
    folder, source, *rest = sys.argv[1:]
    sys.path.insert(0, source + "/app/pi")
    import hats
    settle(folder, hats, *rest, key=sys.stdin.read().strip())
