"""The JSON API. Works on any object with the App's fields, so it can be tested."""
import patterns
from state import hexed


def pattern_list():
    out = []
    for key in patterns.ORDER:
        m = patterns.load(key)
        p = {"key": key, "name": m.NAME, "colours": [hexed(c) for c in m.COLOURS]}
        if hasattr(m, "SIZE"):
            p["size"] = m.SIZE
            p["size_name"] = m.SIZE_NAME
        if hasattr(m, "SPEED"):
            p["speed"] = m.SPEED
        if hasattr(m, "SPEEDS"):
            p["speeds"] = m.SPEEDS
        if hasattr(m, "SIZE_FOR"):
            p["size_for"] = m.SIZE_FOR
        if hasattr(m, "PICK"):
            p["pick"] = True
        if hasattr(m, "FLASH"):
            p["flash"] = True
        if hasattr(m, "CHOICES"):
            p["choices"] = m.CHOICES
            p["choice_name"] = m.CHOICE_NAME
        if hasattr(m, "GROUP"):
            p["group"] = m.GROUP
        out.append(p)
    return out


def _answer(r):
    if "error" in r:
        raise ValueError(r["error"])
    return 200, r["report"]


async def handle(app, method, path, body):
    """Returns (status, object). Bad input raises ValueError, sent back as a 400."""
    f = app.fleet
    if method == "GET":
        if path == "/api/boards":
            return 200, f.overview()
        if path == "/api/patterns":
            return 200, pattern_list()
        if path == "/api/groups":
            return 200, f.shared.get("groups")
        if path == "/api/schedules":
            return 200, f.schedules()
        if path == "/api/alexa":
            return 200, app.hue.about()
        if path == "/api/status":
            return 200, f.full_status()
        if path == "/api/settings":
            return 200, f.public_settings()
        if path == "/api/update":
            return 200, app.updater.about()
        if path == "/api/report":
            return 200, dict(app.report(), id=app.id)
    elif method == "POST":
        if path.startswith("/api/boards/"):
            target, _, what = path[12:].partition("/")
            if what == "forget" and f.is_server():
                f.forget(target)
                return 200, {"missed": []}
            if what == "hide" and f.is_server():
                f.hide(target, body.get("hide") if isinstance(body, dict) else None)
                return 200, {"missed": []}
            if what == "wifi":
                if not f.is_server() and target != app.id:
                    raise ValueError("this board is not the server")
                return 200, await f.wifi(target, body)
            if what not in ("state", "config", "identify", "find", "test", "promote", "restart", "shutdown", "set", "lamps"):
                return 404, {"error": "not found"}
            if not f.is_server() and target != app.id:
                raise ValueError("this board is not the server")
            if what == "config" and isinstance(body, dict) and f.is_server():
                if target == "all" or target.startswith("group:"):
                    raise ValueError("settings are for one board at a time")
                f.check_name(target, body.get("name"))
            elif what == "find":
                body = body.get("led") if isinstance(body, dict) else None
                if body is not None and (isinstance(body, bool) or not isinstance(body, int)):
                    raise ValueError("led must be a number, or null to stop")
            elif what == "test":
                body = body.get("colour") if isinstance(body, dict) else None
                if body is not None and (isinstance(body, bool) or body not in (0, 1, 2, 3)):
                    raise ValueError("colour must be 0, 1 or 2, 3 for a panel's layout, or null to stop")
            elif what == "lamps":
                if target == "all" or target.startswith("group:"):
                    raise ValueError("only one board at a time")
                if not isinstance(body, dict) or not isinstance(body.get("kind"), str):
                    raise ValueError("say which kind of LEDs")
                body = {"kind": body.get("kind"), "count": body.get("count")}
            elif what == "set":
                if target == "all" or target.startswith("group:"):
                    raise ValueError("only one board at a time")
                body = f.check_set(body)
                if target == app.id and f.is_server() and any(f.online(b) for b in f.boards):
                    raise ValueError("this is the server here: make another board the server first")
            elif what in ("restart", "shutdown"):
                if target == "all" or target.startswith("group:"):
                    raise ValueError("only one board at a time")
                body = None
            elif what == "promote":
                if target == "all" or target.startswith("group:"):
                    raise ValueError("only one board can be the server")
                body = f.term + 1
            return 200, {"missed": await f.tell(target, what, body)}
        if path == "/api/settings":
            if not f.is_server():
                raise ValueError("this board is not the server")
            await f.set_settings(body)
            return 200, f.public_settings()
        if path == "/api/echo":
            app.auth.let_echo()
            return 200, app.hue.about()
        if path == "/api/groups":
            if not f.is_server():
                raise ValueError("this board is not the server")
            f.set_groups(body)
            return 200, f.shared.get("groups")
        if path in ("/api/schedules", "/api/place"):
            if not f.is_server():
                raise ValueError("this board is not the server")
            if path == "/api/place":
                f.set_place(body)
            else:
                f.set_schedules(body)
            return 200, f.schedules()
        if path == "/api/update/begin":
            app.updater.begin(body)
            return 200, {"ok": True}
        if path == "/api/update/finish":
            await app.updater.finish()
            return 200, {"ok": True}
        if path == "/api/time":
            # from a phone, for a network with no internet
            utc = body.get("utc") if isinstance(body, dict) else None
            if isinstance(utc, bool) or not isinstance(utc, int) or not 1767225600 < utc < 4102444800:
                raise ValueError("that is not a time")
            app.set_utc(utc, 2)
            return 200, f.schedules()
        # this board only, whatever its role
        if path in ("/api/state", "/api/config"):
            return _answer(f.perform(path[5:], body))
    return 404, {"error": "not found"}
