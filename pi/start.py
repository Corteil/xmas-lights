#!/usr/bin/env python3
"""Starts the lights on a Raspberry Pi: main.py does this job on the boards.

Two copies of the app are kept, app_a and app_b. An update goes into the one
not in use and has to prove itself, or the next start goes back.
"""
import asyncio
import json
import os
import sys

ROOT = os.environ.get("XMAS_ROOT", "/var/lib/xmas-lights")


def read():
    try:
        with open(ROOT + "/boot.json") as f:
            b = json.load(f)
        if b["good"] in ("a", "b"):
            return b
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return {"good": "a"}


def choose(b):
    """Returns (folder to run, what to write first or None)."""
    if b.get("try") not in ("a", "b"):
        return b["good"], None
    left = b.get("left", 0)
    if left > 0:
        return b["try"], {"good": b["good"], "try": b["try"], "left": left - 1}
    return b["good"], {"good": b["good"], "failed": b["try"]}


if __name__ == "__main__":
    slot, change = choose(read())
    if change:
        with open(ROOT + "/boot.json.new", "w") as f:
            json.dump(change, f)
        os.rename(ROOT + "/boot.json.new", ROOT + "/boot.json")
    sys.dont_write_bytecode = True
    # pi/ in there is the Pi's own part: it is updated, and goes back, with the rest
    sys.path[:0] = [ROOT + "/app_" + slot + "/pi", ROOT + "/app_" + slot]
    import host
    host.prepare()
    asyncio.run(host.main(ROOT, slot, host.read_key(ROOT)))
