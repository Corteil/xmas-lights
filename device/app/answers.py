"""What a board that can be the server answers: the page and the whole API.
The Plasma Stick does not have this: see web._little."""
import asyncio
import json

import api
import hue
import web


async def answer(app, method, path, query, more, r, w, www):
    """Answer one request. True if the connection can be used again."""
    length, kind, keep, cookies, proof = more
    if method == "GET" and path in ("/", "/index.html"):
        f = app.fleet
        if not f.is_server() and f.server_alive() and f.server["ip"] and query != "stay":
            w.write(("HTTP/1.1 302 Found\r\nLocation: http://%s/\r\nContent-Length: 0\r\n"
                     "Cache-Control: no-store\r\nConnection: close\r\n\r\n" % f.server["ip"]).encode())
            await w.drain()
            return False
        await web._page(w, www + "/index.html", keep)
        return keep

    async def send(status, obj, extra=""):
        await web._reply(w, status, "application/json", obj, keep, extra)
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
        await web._reply(w, status, kind, out, keep)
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
    if length > web.MAX_BODY:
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
            body = await web._read_json(r, length)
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
