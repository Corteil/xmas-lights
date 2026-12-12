"""The link to Alexa: an encrypted MQTT connection out to AWS IoT.

Only the server board uses it, and only if it has been given /alexa.json and the
keys, over USB. Nothing else depends on it: if it fails, only voice stops.

xmas/state        what all the lights are doing, kept by AWS for Alexa to read
xmas/online/<id>  1 while this board is connected, 0 set by AWS if it vanishes
xmas/do           commands from Alexa
"""
import asyncio
import json

import patterns
import timesync

FILES = ("/alexa.json", "/alexa.crt", "/alexa.key", "/alexa.ca")
KEEP = 60               # s: how often we must be heard from
SILENT = 150000         # ms with nothing heard before starting again
MOST = 2000             # bytes in a command


class Broken(Exception):
    pass


def short(text):
    b = text.encode()
    return len(b).to_bytes(2, "big") + b


def packet(kind, body=b""):
    out, n = bytearray([kind]), len(body)
    while True:
        out.append(n & 127 | (128 if n > 127 else 0))
        n >>= 7
        if not n:
            return bytes(out) + body


async def receive(r):
    """(first byte, body) of the next message."""
    kind = (await r.readexactly(1))[0]
    n = shift = 0
    while True:
        b = (await r.readexactly(1))[0]
        n |= (b & 127) << shift
        shift += 7
        if b < 128:
            break
        if shift > 21:
            raise Broken("bad length")
    if n > MOST:
        raise Broken("message too long")
    return kind, (await r.readexactly(n) if n else b"")


def snapshot(app):
    """What Alexa needs to know: each board, group, and all of them."""
    view = app.fleet.overview()
    boards = view["boards"]
    sets = [("all", "Christmas lights", boards)] if len(boards) > 1 else []
    for g in view["groups"]:
        sets.append(("group:%d" % g["id"], g["name"], [b for b in boards if b["id"] in g["boards"]]))
    for b in boards:
        sets.append((b["id"], b["name"] or b["id"], [b]))
    out = []
    for who, name, some in sets:
        up = [b["state"] for b in some if b["online"]]
        item = {"id": who, "name": name, "up": bool(up)}
        if up:
            s = up[0]
            for x in up:
                if x["on"]:             # a group is as its first lit board
                    s = x
                    break
            item["on"] = s["on"]
            item["bri"] = s["brightness"]
            item["pat"] = s["pattern"]
            if s["colours"]:
                item["col"] = s["colours"][s.get("pick", 0)]
        out.append(item)
    return {"by": app.id, "lights": out,
            "patterns": [[k, patterns.load(k).NAME] for k in patterns.ORDER]}


async def command(app, data):
    """Do what Alexa asked. Anything odd is ignored."""
    try:
        m = json.loads(data.decode())
        new = {k: m["set"][k] for k in ("on", "brightness", "pattern", "colour") if k in m["set"]}
        if isinstance(m["to"], str) and new:
            await app.fleet.tell(m["to"], "state", new)
    except (ValueError, KeyError, TypeError) as e:
        print("alexa", repr(e))


class Link:
    def __init__(self, app, host, opener):
        self.app = app
        self.host = host
        self.opener = opener
        self.status = "connecting"
        self.heard = 0

    async def _listen(self, r):
        while True:
            kind, body = await receive(r)
            self.heard = self.app.ms()
            if kind & 0xF0 == 0x30:
                at = 2 + (body[0] << 8 | body[1])
                if body[2:at] == b"xmas/do":
                    await command(self.app, body[at + (2 if kind & 6 else 0):])

    async def session(self):
        """Connect and stay connected. Returns when this is no longer the server."""
        me = self.app.id
        online = "xmas/online/" + me
        r, w = await self.opener(self.host)
        listener = None
        try:
            w.write(packet(0x10, short("MQTT") + b"\x04\x26" + KEEP.to_bytes(2, "big")
                           + short("xmas-" + me) + short(online) + short("0")))
            await w.drain()
            kind, body = await asyncio.wait_for(receive(r), 15)
            if kind != 0x20 or body[1]:
                raise Broken("refused")
            w.write(packet(0x82, b"\x00\x01" + short("xmas/do") + b"\x00"))
            w.write(packet(0x31, short(online) + b"1"))
            await w.drain()
            self.heard = sent = self.app.ms()
            listener = asyncio.create_task(self._quiet(self._listen(r)))
            self.status = "connected"
            print("alexa connected")
            last = None
            while self.app.fleet.is_server():
                now = self.app.ms()
                if listener.done():
                    raise Broken("connection closed")
                if now - self.heard > SILENT:
                    raise Broken("nothing heard")
                state = json.dumps(snapshot(self.app))
                if state != last:
                    last, sent = state, now
                    w.write(packet(0x31, short("xmas/state") + state.encode()))
                    await w.drain()
                elif now - sent > KEEP * 500:
                    sent = now
                    w.write(b"\xc0\x00")
                    await w.drain()
                await asyncio.sleep_ms(1500)
            w.write(packet(0x31, short(online) + b"0"))
            w.write(b"\xe0\x00")
            await w.drain()
        finally:
            if listener:
                listener.cancel()
            try:
                w.close()
                await w.wait_closed()
            except Exception:
                pass

    async def _quiet(self, job):
        # so a dropped connection ends the task, not the whole app
        try:
            await job
        except asyncio.CancelledError:
            raise
        except Exception as e:
            print("alexa", repr(e))

    async def run(self):
        wait = 5
        while True:
            if not self.app.fleet.is_server():
                self.status = "standing by"
            elif self.app.net.status == "online" and self.app.utc():
                start = self.app.ms()
                self.status = "connecting"
                try:
                    await self.session()
                    continue
                except asyncio.CancelledError:
                    raise
                except Exception as e:
                    print("alexa", repr(e))
                    self.status = "no link: " + " ".join((str(e) or repr(e)).split())[:60]
                if self.app.ms() - start > 60000:
                    wait = 5
                await asyncio.sleep(wait)
                wait = min(300, wait * 2)
            await asyncio.sleep(2)


def opener(app):
    """Opens the encrypted connection on a real board."""
    import ssl
    import time

    import machine

    def read(name):
        with open(name, "rb") as f:
            return f.read()
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_cert_chain(read(FILES[1]), read(FILES[2]))
    context.load_verify_locations(cadata=read(FILES[3]))
    context.verify_mode = ssl.CERT_REQUIRED     # MicroPython does not check otherwise

    async def connect(host, port=8883):
        # the clock is needed to check Amazon's certificate
        y, mo, d, h, mi, s = time.gmtime(app.utc())[:6]
        machine.RTC().datetime((y, mo, d, 0, h, mi, s, 0))
        host, _, p = host.partition(":")
        found = [host] if host[-1].isdigit() else await timesync.lookup(app.net.dns(), host)
        if not found:
            raise Broken("address not found")
        return await asyncio.wait_for(asyncio.open_connection(
            found[0], int(p or port), ssl=context, server_hostname=host), 20)
    return connect


async def run(app):
    try:
        with open(FILES[0]) as f:
            host = json.load(f)["host"]
        link = Link(app, host, opener(app))
    except (OSError, ValueError, KeyError) as e:
        print("no Alexa link:", repr(e))
        return
    app.alexa = link
    await link.run()
