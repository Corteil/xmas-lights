# Starts the lights from /app_a or /app_b. Only ever changed over USB, so a bad
# update over Wi-Fi cannot stop a board from going back to the version before.
#
# /boot.json: "good" is the folder that works. "try" is a new one on trial, with
# "left" starts to prove itself; the app makes it good once it is running well.
# A file called /hold makes it stop once at the prompt, for the setup tool.
import json
import os
import sys


def read():
    try:
        with open("/boot.json") as f:
            b = json.load(f)
        if b["good"] in ("a", "b"):
            return b
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return {"good": "a"}


def write(b):
    with open("/boot.json.new", "w") as f:
        json.dump(b, f)
    os.rename("/boot.json.new", "/boot.json")


def choose(b):
    """Returns (folder to run, what to write first or None)."""
    if b.get("try") not in ("a", "b"):
        return b["good"], None
    left = b.get("left", 0)
    if left > 0:
        return b["try"], {"good": b["good"], "try": b["try"], "left": left - 1}
    return b["good"], {"good": b["good"], "failed": b["try"]}


def start():
    slot, change = choose(read())
    if change:
        write(change)
    if change and "try" in change:
        from machine import WDT
        WDT(timeout=8300)       # in case the new version hangs while loading
    sys.path.insert(0, "/app_" + slot)
    try:
        import app
        app.run()
    except Exception as e:
        import machine
        import time
        with open("/error.txt", "w") as f:
            sys.print_exception(e, f)
        sys.print_exception(e)
        time.sleep(2)
        machine.reset()


if __name__ == "__main__":
    try:
        os.remove("/hold")
    except OSError:
        start()
