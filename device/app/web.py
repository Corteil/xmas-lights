"""A small web server: the page, and the JSON API."""
import asyncio
import gc
import json

import api
import hue

REASONS = {200: "OK", 302: "Found", 400: "Bad Request", 401: "Unauthorized", 404: "Not Found", 413: "Too Large",
           415: "Use JSON", 500: "Error"}
MAX_BODY = 12000
IDLE = 7            # seconds a connection is kept for the next request
KEEP = 3            # the board has only 5 connections: past this, close each time
open_now = 0
counts = [0, 0, 0]      # connections, requests, most open at once


# Memory gets scattered into small pieces after a while, above all on the
# Stick. So long requests go into a buffer made at the start, and long replies
# are sent a bit at a time.
_buffer = bytearray(6000)
_in_use = False


class Reader:
    """Takes in all that has arrived at once. A board's own readline lets the
    lights draw before each line, which made a request take a quarter second."""

    def __init__(self, r):
        self.r = r
        self.have = b""

    async def readline(self):
        while True:
            at = self.have.find(b"\n") + 1
            if not at:
                part = await self.r.read(512)
                if part:
                    self.have += part
                    if len(self.have) > 4000:
                        raise EOFError          # nobody sends a line this long
                    continue
                at = len(self.have)
            line, self.have = self.have[:at], self.have[at:]
            return line

    async def read(self, n):
        if self.have:
            part, self.have = self.have[:n], self.have[n:]
            return part
        return await self.r.read(n)

    async def readexactly(self, n):
        out = b""
        while len(out) < n:
            part = await self.read(n - len(out))
            if not part:
                raise EOFError
            out += part
        return out


async def _read_json(r, length):
    global _in_use
    if length < 500 or length > len(_buffer) or _in_use:
        gc.collect()
        return json.loads((await r.readexactly(length)).decode() if length else "")
    _in_use = True
    try:
        at = 0
        while at < length:
            part = await r.read(min(1024, length - at))
            if not part:
                raise EOFError
            _buffer[at:at + len(part)] = part
            at += len(part)
        view = memoryview(_buffer)[:length]
        try:
            return json.loads(view)
        except TypeError:                   # ordinary Python wants a copy
            return json.loads(bytes(view))
    finally:
        _in_use = False


def _pieces(o, deep=3):
    """JSON text in short pieces."""
    if deep and o and isinstance(o, dict):
        mark = "{"
        for k in o:
            yield mark + json.dumps(k) + ": "
            yield from _pieces(o[k], deep - 1)
            mark = ", "
        yield "}"
    elif deep and o and isinstance(o, (list, tuple)):
        mark = "["
        for x in o:
            yield mark
            yield from _pieces(x, deep - 1)
            mark = ", "
        yield "]"
    else:
        yield json.dumps(o)


async def _reply(w, status, kind, obj, keep, extra=""):
    # Work it out once for the length, so it must not change until it is sent.
    now = [p.encode() for p in (_pieces(obj) if kind == "application/json" else (obj,))]
    # The heading goes with the first of it: a second small packet waits for an
    # answer to the first, about a quarter of a second.
    some = (("HTTP/1.1 %d %s\r\nContent-Type: %s\r\nContent-Length: %d\r\n"
             "Cache-Control: no-cache\r\nConnection: %s\r\n%s\r\n"
             % (status, REASONS[status], kind, sum(len(p) for p in now),
                "keep-alive" if keep else "close", extra)).encode())
    for p in now:
        if len(some) + len(p) > 700:
            w.write(some)
            await w.drain()
            some = b""
        some += p
    w.write(some)
    await w.drain()


async def _page(w, path, keep):
    packed = ""
    try:
        f = open(path + ".gz", "rb")        # what the setup tool installs: a third of the size
        packed = "Content-Encoding: gzip\r\n"
    except OSError:
        f = open(path, "rb")
    with f:
        size = f.seek(0, 2)
        f.seek(0)
        w.write(("HTTP/1.1 200 OK\r\nContent-Type: text/html; charset=utf-8\r\n"
                 "Content-Length: %d\r\nCache-Control: no-cache\r\n"
                 "%sConnection: %s\r\n\r\n"
                 % (size, packed, "keep-alive" if keep else "close")).encode())
        while True:
            part = f.read(1024)
            if not part:
                break
            w.write(part)
            await w.drain()


async def _serve(app, line, r, w, www):
    """Answer one request. True if the connection can be used again."""
    line = line.decode().split()
    if len(line) < 2:
        return False
    counts[1] += 1
    method = line[0]
    path, _, query = line[1].partition("?")
    cookies = proof = ""
    length, kind, keep = 0, "", line[-1] == "HTTP/1.1" and open_now <= KEEP
    for _ in range(60):
        h = (await r.readline()).decode().strip()
        if not h:
            break
        name, _, value = h.partition(":")
        name = name.lower()
        if name == "content-length":
            length = int(value) if value.strip().isdigit() else 0
        elif name == "content-type":
            kind = value.strip().lower()
        elif name == "cookie":
            cookies = value
        elif name == "x-lights-proof":
            proof = value.strip()
        elif name == "connection" and value.strip().lower() == "close":
            keep = False
    if method == "GET" and path in ("/", "/index.html"):
        f = app.fleet
        if not f.is_server() and f.server_alive() and f.server["ip"] and query != "stay":
            w.write(("HTTP/1.1 302 Found\r\nLocation: http://%s/\r\nContent-Length: 0\r\n"
                     "Cache-Control: no-store\r\nConnection: close\r\n\r\n" % f.server["ip"]).encode())
            await w.drain()
            return False
        await _page(w, www + "/index.html", keep)
        return keep

    async def send(status, obj, extra=""):
        await _reply(w, status, "application/json", obj, keep, extra)
        return keep

    body = None
    if app.hue and hue.wanted(path):
        # An Echo, which takes us for a Hue hub. It does not always say it sends JSON.
        # A web page cannot use this on the sly: browsers ask before a PUT.
        if length > 2000:
            return False
        keep = False            # two Echos would soon hold all the connections there are
        if length:
            try:
                body = json.loads((await r.readexactly(length)).decode())
            except ValueError:
                return await send(400, {"error": "that is not JSON"})
        try:
            who = w.get_extra_info("peername")[0]
        except Exception:
            who = ""
        status, kind, out = await app.hue.handle(method, path, body, who)
        await _reply(w, status, kind, out, keep)
        return keep
    if not app.auth.allowed(path, cookies, proof):
        keep = keep and length < 2000
        if length and keep:
            await r.readexactly(length)
        return await send(401, {"error": "log in first", "login": True})
    if method == "POST" and path == "/api/update/file":
        try:
            await app.updater.file(query, length, lambda n: asyncio.wait_for(r.read(n), 8))
        except ValueError as e:
            keep = False
            return await send(400, {"error": str(e)})
        return await send(200, {"ok": True})
    if length > MAX_BODY:
        keep = False
        # Take in some of it, or the phone never sees the answer.
        for _ in range(16):
            part = await r.read(1024)
            length -= len(part)
            if not part or length <= 0:
                break
        return await send(413, {"error": "too much data"})
    if method != "POST" and length:
        await r.readexactly(length)
    if method == "POST":
        # Asking for JSON stops other web sites posting to the lights.
        if not kind.startswith("application/json"):
            await r.readexactly(length)
            return await send(415, {"error": "send application/json"})
        try:
            body = await _read_json(r, length)
        except ValueError:
            return await send(400, {"error": "that is not JSON"})
    try:
        if path == "/api/login":
            if method == "POST" and app.auth.on():
                await app.auth.right(body.get("password") if isinstance(body, dict) else None)
                return await send(200, {"ok": True}, "Set-Cookie: %s\r\n" % app.auth.cookie())
            return await send(200, {"on": app.auth.on()})
        if path == "/api/settings" and method == "POST" and isinstance(body, dict):
            if body.get("forget"):      # only from this house's tools
                if not app.auth.proved(path, proof):
                    raise ValueError("that needs the update key")
                app.fleet.shared.set("settings", {k: v for k, v in app.fleet.shared.get("settings").items()
                                                  if k not in ("hash", "salt", "password")})
                return await send(200, app.fleet.public_settings())
            status, out = await api.handle(app, method, path, body)
            # whoever changes the password stays logged in
            return await send(status, out, "Set-Cookie: %s\r\n" % app.auth.cookie() if app.auth.on() else "")
        status, out = await api.handle(app, method, path, body)
    except ValueError as e:
        status, out = 400, {"error": str(e)}
    except Exception as e:
        print("web", method, path, repr(e))
        status, out = 500, {"error": "something went wrong on the board"}
    return await send(status, out)


async def _next(r, first):
    """The first line of the next request, or nothing if it is time to close."""
    for k in range(IDLE * 2):
        try:
            return await asyncio.wait_for(r.readline(), 0.5)
        except asyncio.TimeoutError:
            if open_now > KEEP and (not first or k > 3):
                break               # somebody else needs the place
    return b""


async def start(app, www, port=80, host="0.0.0.0"):
    app.hue.web = counts
    async def client(r, w):
        global open_now
        r = Reader(r)
        open_now += 1
        counts[0] += 1
        counts[2] = max(counts[2], open_now)
        try:
            w.s.setsockopt(6, 1, 1)     # TCP_NODELAY: send short packets at once
        except (AttributeError, OSError, ValueError):
            pass
        try:
            first = True
            while True:
                line = await _next(r, first)
                first = False
                if not line or not await asyncio.wait_for(_serve(app, line, r, w, www), 90 if b"/api/update" in line else 8):
                    break
        except Exception as e:      # a dropped phone must never stop the lights
            if not isinstance(e, (OSError, EOFError, asyncio.TimeoutError)):
                print("web", repr(e))
        open_now -= 1
        try:
            w.close()
            await w.wait_closed()
        except Exception:
            pass
    return await asyncio.start_server(client, host, port)
