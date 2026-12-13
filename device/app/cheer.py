"""Reads the CheerLights colour from the internet, on the server, while a board
shows the CheerLights pattern. The colour goes to the boards with the server's
calls (fleet.py)."""
import asyncio
import sys

import patterns
from state import rgb

HOST = "api.thingspeak.com"
PATH = "/channels/1417/field/2/last.txt"     # the colour as #rrggbb
EVERY = 30          # seconds between looks: the feed asks for no more than this


def parse(data):
    """The colour from the whole HTTP answer, or None."""
    head, _, body = data.partition(b"\r\n\r\n")
    if not head.startswith(b"HTTP/1.") or head[9:12] != b"200":
        return None
    try:
        return rgb(body.strip().decode()[:7].lower())
    except (ValueError, UnicodeError):
        return None


async def fetch(app):
    host = HOST
    if sys.implementation.name == "micropython":
        # the built-in look-up would stop the lights while it waits
        import timesync
        found = await timesync.lookup(app.net.dns(), HOST)
        if not found:
            return None
        host = found[0]
    r, w = await asyncio.wait_for(asyncio.open_connection(host, 80), 10)
    try:
        w.write(b"GET " + PATH.encode() + b" HTTP/1.0\r\nHost: " + HOST.encode()
                + b"\r\nUser-Agent: xmas-lights\r\n\r\n")
        await w.drain()
        data = b""
        while len(data) < 4096:
            got = await asyncio.wait_for(r.read(1024), 10)
            if not got:
                break
            data += got
    finally:
        w.close()
    return parse(data)


def wanted(app):
    """Is any board showing CheerLights?"""
    f = app.fleet
    if app.state.data["on"] and app.state.data["pattern"] == "cheerlights":
        return True
    return any(f.online(who) and b[2]["state"].get("on") and b[2]["state"].get("pattern") == "cheerlights"
               for who, b in f.boards.items())


async def run(app):
    m = patterns.load("cheerlights")
    while True:
        wait = 5
        if app.fleet.is_server() and app.net.status == "online" and wanted(app):
            try:
                c = await fetch(app)
            except Exception as e:      # no answer, or the internet is down
                print("cheerlights", repr(e))
                c = None
            if c:
                if c != m.colour():
                    app.events.add("CheerLights is now " + "#%02x%02x%02x" % c)
                m.take(c)
                wait = EVERY
            else:
                wait = 60
        await asyncio.sleep(wait)
