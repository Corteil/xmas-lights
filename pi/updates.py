"""New versions from GitHub, for the Pi and then for all the boards.

A release has one file, update.bin: a signature on the first line and the new
version after it. The signing key is only on its maker's computer, so a file put
on GitHub by anybody else is refused. tools/release.py makes them.

One board goes first. If it works, the others follow one at a time, and the Pi
last. At the first one that fails it all stops.
"""
import asyncio
import base64
import json
import os
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request

import sender
from board import SERVER_FILES

HERE = os.path.dirname(os.path.abspath(__file__))
PAGE = "https://github.com/Corteil/xmas-lights/releases/latest/download/update.bin"
MOST = 4000000
EVERY = 86400           # seconds between looks


def number(version):
    """"0.9.10" -> (0, 9, 10)"""
    try:
        return tuple(int(x) for x in version.split("."))
    except (AttributeError, ValueError):
        return (0,)


def open_bundle(data, public=HERE + "/release.pub"):
    """Check the signature before anything else is believed."""
    first, _, rest = data.partition(b"\n")
    with tempfile.TemporaryDirectory() as t:
        with open(t + "/body", "wb") as f:
            f.write(rest)
        try:
            with open(t + "/sig", "wb") as f:
                f.write(base64.b64decode(first, validate=True))
            good = subprocess.run(["openssl", "pkeyutl", "-verify", "-pubin", "-inkey", public, "-rawin",
                                   "-in", t + "/body", "-sigfile", t + "/sig"],
                                  capture_output=True, timeout=20).returncode == 0
        except (ValueError, OSError, subprocess.SubprocessError):
            good = False
    if not good:
        raise ValueError("the new version is not signed by its maker, so it was not used")
    b = json.loads(rest)
    for part in ("files", "pi"):
        b[part] = {n: base64.b64decode(d) for n, d in b[part].items()}
    return b


class Updates:
    def __init__(self, app, root, port=80):
        self.app, self.root, self.port = app, root, port
        self.url = os.environ.get("XMAS_UPDATES", PAGE)
        self.public = os.environ.get("XMAS_UPDATES_KEY", HERE + "/release.pub")
        self.saved = {"auto": False, "hour": 4, "checked": 0, "failed": "", "day": "", "github": "", "github_date": 0}
        try:
            with open(root + "/updates.json") as f:
                self.saved.update({k: v for k, v in json.load(f).items() if k in self.saved})
        except (OSError, ValueError, AttributeError):
            pass
        self.bundle = None
        self.working = ""           # what it is doing now
        self.said = ""              # how the last try ended
        self.bad = False
        self.lock = asyncio.Lock()
        try:
            with open(root + "/update.bin", "rb") as f:
                self.bundle = open_bundle(f.read(), self.public)
        except (OSError, ValueError, KeyError, TypeError):
            pass

    def save(self):
        with open(self.root + "/updates.json.new", "w") as f:
            json.dump(self.saved, f)
        os.rename(self.root + "/updates.json.new", self.root + "/updates.json")

    def mine(self):
        import app
        return app.VERSION

    def behind(self):
        """Boards online with an older version than the one fetched: the Pi last."""
        if not self.bundle:
            return []
        f, new = self.app.fleet, number(self.bundle["version"])
        if new < number(self.mine()):
            return []
        out = [(who, b[2]["name"] or who, b[2]["info"]["ip"], "2040" in b[2]["info"].get("board", "")) for who, b in f.boards.items()
               if f.online(who) and number(b[2]["info"]["version"]) < new and b[2]["info"]["ip"]]
        out.sort(key=lambda b: (b[0].startswith("pi-"), b[1]))
        if new > number(self.mine()):
            out.append((self.app.id, self.app.cfg["name"] or self.app.id, "127.0.0.1:%d" % self.port, False))
        return out

    def about(self):
        new = self.bundle and number(self.bundle["version"]) > number(self.mine())
        return {"mine": self.mine(), "new": self.bundle["version"] if new else None,
                "notes": self.bundle.get("notes", "")[:2000] if new else "",
                "behind": [b[1] for b in self.behind()], "working": self.working, "said": self.said, "bad": self.bad,
                "auto": self.saved["auto"], "hour": self.saved["hour"], "checked": self.saved["checked"],
                "github": self.saved["github"], "github_date": self.saved["github_date"]}

    # -- looking

    def _fetch(self):
        q = urllib.request.Request(self.url, headers={"User-Agent": "xmas-lights", "Cache-Control": "no-cache"})
        with urllib.request.urlopen(q, timeout=30) as r:
            data = r.read(MOST + 1)
            made = r.headers.get("Last-Modified")     # when the release file was put on GitHub
        if len(data) > MOST:
            raise ValueError("the new version is too big")
        b = open_bundle(data, self.public)
        self.saved["github"] = b["version"]      # the newest release, even if it is older
        try:
            import email.utils
            self.saved["github_date"] = int(email.utils.parsedate_to_datetime(made).timestamp())
        except (TypeError, ValueError, IndexError):
            self.saved["github_date"] = 0
        have = self.bundle["version"] if self.bundle else self.mine()
        if number(b["version"]) < max(number(have), number(self.mine())):
            return None             # an old one again
        with open(self.root + "/update.bin.new", "wb") as f:
            f.write(data)
        os.rename(self.root + "/update.bin.new", self.root + "/update.bin")
        return b

    async def check(self):
        async with self.lock:
            self.working = "Looking on GitHub…"
            try:
                b = await asyncio.to_thread(self._fetch)
                had = self.bundle and self.bundle["version"]
                self.bundle = b or self.bundle
                new = number(self.bundle["version"]) > number(self.mine()) if self.bundle else False
                self.said, self.bad = ("" if new else "This is the newest version."), False
                if new and had != self.bundle["version"]:
                    self.app.events.add("Version %s is available" % self.bundle["version"])
                self.saved["checked"] = int(time.time())
                self.save()
            except urllib.error.HTTPError as e:
                self.said, self.bad = ("Nothing has been released yet." if e.code == 404
                                       else "GitHub answered with error %d." % e.code), e.code != 404
            except (OSError, ValueError, KeyError, TypeError) as e:
                self.said = ("Cannot reach GitHub. Try again later." if isinstance(e, OSError) else
                             "Not used: %s." % e)
                self.bad = True
                print("updates", repr(e))
            finally:
                self.working = ""

    # -- putting it on

    def start(self):
        if self.lock.locked() or self.working:
            raise ValueError("it is busy already")
        if self.app.updater.trial:
            raise ValueError("the last update is still on trial: try again in a minute")
        todo = self.behind()
        if not todo:
            raise ValueError("everything is up to date")
        self.working, self.said, self.bad = "Starting…", "", False
        self.app.events.add("Updating %d board%s to version %s"
                            % (len(todo), "" if len(todo) == 1 else "s", self.bundle["version"]))
        loop = asyncio.get_running_loop()
        tell = lambda f, *a: loop.call_soon_threadsafe(f, *a)  # noqa: E731
        threading.Thread(target=self._all, args=(todo, self.bundle, tell, loop), daemon=True).start()

    def _restart(self, who, loop):
        """In the thread: restart a board that will not start the update, and
        wait for it to come back. Its address, or None."""
        since = time.time()
        try:
            asyncio.run_coroutine_threadsafe(self.app.fleet.tell(who, "restart", None), loop).result(30)
        except Exception as e:      # offline, or it did not answer
            print("restart for update", who, repr(e))
            return None
        f = self.app.fleet

        def find():
            b = f.boards.get(who)
            if b and f.online(who):
                return b[2]["info"]["ip"], b[2]["info"]["uptime"]
            return None
        return sender.back(find, since, print)

    def _all(self, todo, b, tell, loop):
        """In its own thread. The Pi restarts at the end of its own turn, which ends this."""
        done = []
        for k, (who, name, ip, kind) in enumerate(todo):
            head = "%s (%d of %d)" % (name, k + 1, len(todo))

            def say(text="", **more):
                tell(self._now, head + ": " + (text.strip() or "checking"))
            files = dict(b["files"], **b["pi"]) if who.startswith("pi-") else b["files"]
            if kind:            # a Plasma Stick has no use for the server's part
                files = {n: d for n, d in files.items() if n not in SERVER_FILES}
            say("starting")

            def again(who=who, name=name):
                tell(self.app.events.add, name + " would not start the update: restarting it first")
                return self._restart(who, loop)
            try:
                slot = sender.send(ip, files, b["version"], self.app.updater.key, say,
                                   None if who == self.app.id else again)
                good = who == self.app.id or sender.prove(ip, slot, say)
                why = "it went back to its old version"
            except (Exception, SystemExit) as e:
                good, why = False, str(e) or repr(e)
            if not good:
                return tell(self._end, "%s was not updated: %s. %s" % (
                    name, why.rstrip(". "), "Nothing else was changed." if not done else
                    "%s went well; the rest were left alone." % ", ".join(done)), b["version"])
            done.append(name)
        if todo[-1][0] != self.app.id:
            tell(self._end, "Updated: %s." % ", ".join(done), "")
        else:
            tell(self._now, "%s is restarting…" % todo[-1][1])
            time.sleep(60)          # still here?
            tell(self._end, "%s did not restart" % todo[-1][1], b["version"])

    def _now(self, text):
        self.working = text

    def _end(self, text, failed):
        self.working, self.said, self.bad = "", text, bool(failed)
        self.saved["failed"] = failed       # not tried again by itself
        self.save()
        self.app.events.add(text)

    # -- from the page

    async def handle(self, body):
        what = body.get("do") if isinstance(body, dict) else None
        if what == "check":
            if self.lock.locked() or self.working:
                raise ValueError("it is busy already")
            self.working = "Looking on GitHub…"         # it can take longer than a page may wait
            self._task = asyncio.create_task(self.check())
        elif what == "install":
            self.start()
        elif what == "auto":
            on, hour = body.get("on"), body.get("hour")
            if not isinstance(on, bool) or isinstance(hour, bool) or not isinstance(hour, int) or not 0 <= hour <= 23:
                raise ValueError("choose on or off, and an hour")
            self.saved.update(auto=on, hour=hour)
            self.save()
        else:
            raise ValueError("no such thing to do")
        return 200, self.about()

    async def run(self):
        """Looks once a day. Puts it on by itself only if that is switched on."""
        if self.app.updater.failed and self.bundle and number(self.bundle["version"]) > number(self.mine()):
            self._end("%s went back to its old version: the update did not work"
                      % (self.app.cfg["name"] or self.app.id), self.bundle["version"])
        await asyncio.sleep(90)
        while True:
            try:
                now, s = time.localtime(), self.saved
                if self.app.fleet.is_server() and not self.working:
                    day = time.strftime("%Y-%m-%d", now)
                    turn = s["auto"] and now.tm_hour == s["hour"] and s["day"] != day and not self.app.updater.trial
                    if turn or time.time() - s["checked"] > EVERY:
                        await self.check()
                        if self.bad:
                            s["checked"] = int(time.time()) - EVERY + 3600      # again in an hour
                    if turn:
                        s["day"] = day
                        self.save()
                        if self.behind() and self.bundle["version"] != s["failed"]:
                            self.start()
            except Exception as e:
                print("updates", repr(e))
            await asyncio.sleep(60)


def attach(app, root, port):
    """Join it to the API. Returns what to run."""
    import api
    u = app.updates = Updates(app, root, port)
    handle = api.handle

    async def _handle(app_, method, path, body):
        if path == "/api/updates":
            return await u.handle(body) if method == "POST" else (200, u.about())
        out = await handle(app_, method, path, body)
        if path == "/api/status" and out[0] == 200 and app.fleet.is_server():
            out[1]["update"] = u.about()
        return out
    api.handle = _handle
    return u.run()
