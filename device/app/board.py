"""Which board this is, and its saved settings."""
import json
import os
import sys

CONFIG = "/config.json"

DEFAULTS = {
    "name": "",
    "role": "client",
    "set": "",              # which set of lights it is in, if there are several: see link.py
    "term": 0,
    "leds": 50,
    "order": "RGB",
    "string": "dots",
    "spacing_mm": 100,
    "matrix": None,         # rows and columns, for a panel: see panel.py
    "kind": "WS2812",
    "limit_ma": 1500,
    "status_light": 30,
    "status_sleep": False,
}


def board_id():
    import machine
    return "plasma-" + machine.unique_id().hex()[-6:]


# The Stick's memory and speed are only enough for a client. It is not sent
# these, and the app does not load them there.
SERVER_FILES = ("server.py", "checks.py", "answers.py", "api.py", "auth.py", "hue.py", "alexa.py", "events.py", "cheer.py",
                "timesync.py", "www/index.html.gz")


def small():
    return "2040" in getattr(sys.implementation, "_machine", "")


def is_2350():
    return "2350" in sys.implementation._machine


def read_why(path="/why"):
    """Why the last start happened, if we did it ourselves. Forgets it."""
    try:
        with open(path) as f:
            why = f.read(10)
        os.remove(path)
        return why
    except OSError:
        return ""


def write_why(why, path="/why"):
    try:
        with open(path, "w") as f:
            f.write(why)
    except OSError:
        pass


def reset_cause():
    """For a start we did not do ourselves: the power, or the watchdog."""
    import machine
    return "power" if machine.reset_cause() == machine.PWRON_RESET else "froze"


def model():
    return "Plasma 2350 W" if is_2350() else "Plasma Stick 2040 W"


def button_held():
    """Button A held down while starting makes a 2350 W the server."""
    if not is_2350():
        return False
    import time
    from machine import Pin
    button = Pin("BUTTON_A", Pin.IN, Pin.PULL_UP)
    for _ in range(20):
        if button.value():
            return False
        time.sleep_ms(50)
    return True


def load(path=CONFIG):
    """Saved settings over the defaults. A damaged file gives the defaults."""
    cfg = dict(DEFAULTS)
    try:
        with open(path) as f:
            saved = json.load(f)
        if isinstance(saved, dict):
            cfg.update(saved)
    except (OSError, ValueError):
        pass
    return cfg


def save(cfg, path=CONFIG):
    """Write a new file, then swap it in, so a power cut cannot lose settings."""
    with open(path + ".new", "w") as f:
        json.dump(cfg, f)
    os.rename(path + ".new", path)
