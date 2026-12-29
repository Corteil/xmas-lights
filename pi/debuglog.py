"""The full debug log of a Raspberry Pi: everything that comes in and goes out.

Files are in <root>/log: debug.log is the newest, older ones are packed, and the
oldest go when there are more than KEEP. A thread of its own writes them, so it
also notices, and says where, when the lights themselves have come to a halt.
Nothing in it can be used to get in: passwords, keys and the place are left out.
"""
import asyncio
import collections
import contextvars
import faulthandler
import gzip
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import traceback

SIZE = 5000000          # bytes in a file before it is packed: about a tenth then
KEEP = 60
WRITE = 5               # seconds between writes, to spare the card
LIVE = 5000             # lines in memory, for the page
LONGEST = 2000
STUCK = 3               # seconds without a sign of life
ROOM = 200000000        # bytes to leave free on the card

_SECRET = re.compile(r'("(?:hash|salt|key|echo|password|text|new|old|lat|lon|username)": ?)("(?:[^"\\]|\\.)*"?|-?[\d.]+)')
_ODD = re.compile(r"[\x00-\x1f\x7f-\x9f  ]")


def clean(text):
    """One line, without secrets."""
    if '"lat"' in text:         # a postcode says as much as the numbers do
        text = re.sub(r'("name": ?)"(?!place")(?:[^"\\]|\\.)*"', r'\1"*"', text)
    text = _SECRET.sub(r'\1"*"', text)
    text = re.sub(r"/api/xmas\w*", "/api/*", text)
    text = _ODD.sub(lambda m: " | " if m.group() == "\n" else "?", text)
    return text if len(text) <= LONGEST else text[:LONGEST] + "... (%d)" % len(text)


class Log:
    def __init__(self, folder):
        os.makedirs(folder, 0o700, exist_ok=True)
        self.folder, self.path = folder, folder + "/debug.log"
        self.lines = collections.deque(maxlen=LIVE)     # for the page
        self.number = 0                                 # of the newest line
        self.todo = []
        self.lock = threading.Lock()        # for the lines: held for a moment only
        self.files = threading.Lock()       # for the files
        self.full = False
        self.alive = None                   # when the lights last showed a sign of life
        self.worst = 0                      # the longest wait since the last health line
        self.main = threading.get_ident()
        self._crash()
        threading.Thread(target=self._run, daemon=True).start()

    def add(self, kind, text, bad=False):
        now = time.time()
        line = "%s.%03d %s%-7s %s" % (time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now)),
                                      now % 1 * 1000, "!" if bad else " ", kind, clean(str(text)))
        with self.lock:
            self.number += 1
            self.lines.append(line)
            self.todo.append(line)
            if len(self.todo) > 50000:      # the card is not taking them
                del self.todo[:25000]

    def since(self, number, most=1000):
        """(number of the newest line given, lines after `number`)"""
        with self.lock:
            have = min(len(self.lines), self.number - number) if 0 <= number <= self.number else len(self.lines)
            out = list(self.lines)[len(self.lines) - have:] if have else []
            return self.number, out[-most:]

    # -- files

    def _crash(self):
        """If Python itself falls over, or systemd ends it, where it was goes in here."""
        path = self.folder + "/crash.txt"
        try:
            with open(path) as f:
                said = f.read().strip()
            for row in said.split("\n") if said else ():
                self.add("crash", "last time: " + row, True)
        except OSError:
            pass
        self._crash_file = open(path, "w")
        faulthandler.enable(self._crash_file)

    def names(self):
        """Newest first."""
        old = sorted((n for n in os.listdir(self.folder) if n.endswith(".log.gz")), reverse=True)
        return (["debug.log"] if os.path.exists(self.path) else []) + old

    def about(self):
        return [[n, os.path.getsize(self.folder + "/" + n)] for n in self.names()]

    def read(self, name):
        """A file's text."""
        with self.files:
            if name not in self.names():
                raise ValueError("there is no such file")
            with (gzip.open if name.endswith(".gz") else open)(self.folder + "/" + name, "rb") as f:
                return f.read().decode("utf-8", "replace")

    def flush(self):
        with self.files:
            with self.lock:
                rows, self.todo = self.todo, []
            if not rows:
                return
            self.full = shutil.disk_usage(self.folder).free < ROOM
            if self.full:
                return
            with open(self.path, "a", encoding="utf-8", errors="replace") as f:
                f.write("\n".join(rows) + "\n")
                size = f.tell()
            if size > SIZE:
                self._pack()

    def _pack(self):
        name = "%s/%s.log.gz" % (self.folder, time.strftime("%Y%m%d-%H%M%S"))
        with open(self.path, "rb") as f, gzip.open(name + ".new", "wb", 6) as g:
            shutil.copyfileobj(f, g)
        os.rename(name + ".new", name)
        os.remove(self.path)
        for n in self.names()[KEEP:]:
            os.remove(self.folder + "/" + n)

    def _run(self):
        wrote, told = time.monotonic(), False
        while True:
            time.sleep(0.5)
            now = time.monotonic()
            quiet = now - self.alive if self.alive else 0
            if quiet > STUCK and not told:
                told = True
                at = sys._current_frames().get(self.main)
                self.add("stuck", "nothing has moved for %.1f s. It is at: %s"
                         % (quiet, "".join(traceback.format_stack(at, 8)) if at else "?"), True)
                wrote = 0
            elif told and quiet < 1:
                told = False
                self.add("stuck", "moving again", True)
            if now - wrote >= WRITE:
                wrote = now
                try:
                    self.flush()
                except OSError as e:
                    sys.__stderr__.write("debug log: %r\n" % e)


class Tee:
    """Takes what is printed, for the log as well as the system's journal."""

    def __init__(self, log, to, kind):
        self.log, self.to, self.kind, self.part = log, to, kind, ""

    def write(self, text):
        self.to.write(text)
        rows = (self.part + text).split("\n")
        self.part = rows.pop()
        for r in rows:
            if r.strip():
                self.log.add(self.kind, r, self.kind == "error")
        return len(text)

    def flush(self):
        self.to.flush()


def _read(path):
    try:
        with open(path) as f:
            return f.read()
    except OSError:
        return ""


_query = contextvars.ContextVar("query", default="")
_answer = contextvars.ContextVar("answer", default=None)


def attach(app, log, page):
    """Listen in on every part of the app."""
    import api
    import web
    sys.stdout, sys.stderr = Tee(log, sys.stdout, "print"), Tee(log, sys.stderr, "error")
    link, fleet = app.fleet.link, app.fleet
    traffic = {}                # board -> [asked, asked again, no answer, longest ms]

    def who(address):
        for i, b in list(fleet.boards.items()):
            if b[0] and b[0][0] == address[0]:
                return "%s (%s)" % (b[2]["name"] or i, address[0])
        return "everyone" if address[0] == "255.255.255.255" else address[0]

    # -- messages between the boards
    sock = link.sock

    def usual(data):
        """The reports every few seconds, and the answers. With 25 boards they are
        hundreds of MB a day: too much for a Pi Zero, whose log leaves them out.
        The health lines say how each board is."""
        return few and data[len(link.mark):].startswith((b'{"t": "here"', b'{"t": "time"'))
    few = os.cpu_count() == 1

    class Socket:
        def sendto(self, data, address):
            try:
                n = sock.sendto(data, address)
            except OSError as e:
                log.add("udp >", "%s: not sent, %r: %s" % (who(address), e, data.decode("utf-8", "replace")), True)
                raise
            if not usual(data):
                log.add("udp >", "%s: %s" % (who(address), data.decode("utf-8", "replace")))
            return n

        def recvfrom(self, n):
            data, address = sock.recvfrom(n)
            if link.mine(data) and not usual(data):
                log.add("udp <", "%s: %s" % (who(address), data.decode("utf-8", "replace")))
            return data, address

        def __getattr__(self, name):
            return getattr(sock, name)
    link.sock = Socket()
    ask, send = link.ask, link.send
    tries = {}

    def count(address, message):
        if message.get("t") != "answer" and "n" in message:
            tries[message["n"]] = tries.get(message["n"], 0) + 1
        return send(address, message)

    async def asked(address, message):
        t = time.monotonic()
        answer = await ask(address, message)
        ms, n = int((time.monotonic() - t) * 1000), tries.pop(message.get("n"), 0)
        c = traffic.setdefault(who(address), [0, 0, 0, 0])
        c[0] += 1
        c[1] += max(0, n - 1)
        c[3] = max(c[3], ms)
        if answer is None:
            c[2] += 1
            log.add("udp", "%s: NO ANSWER to %s number %s, asked %d times in %d ms"
                    % (who(address), message.get("t"), message.get("n"), n, ms), True)
        elif n > 1:
            log.add("udp", "%s: answered %s number %s at try %d, after %d ms"
                    % (who(address), message.get("t"), message.get("n"), n, ms), True)
        return answer
    link.send, link.ask = count, asked

    # -- the web page and Alexa
    serve, reply, handle, hub = web._serve, web._reply, api.handle, app.hue.handle

    async def _reply(w, status, kind, obj, keep, extra=""):
        a = _answer.get()
        if a is not None:
            a[0] = status
            if status >= 400:
                a[1] = " " + json.dumps(obj) if isinstance(obj, dict) else ""
        return await reply(w, status, kind, obj, keep, extra)

    async def _serve(app_, line, r, w, www):
        words = line.decode("utf-8", "replace").split()
        path, _, query = (words[1] if len(words) > 1 else "").partition("?")
        _query.set(query)
        a = [200, ""]
        _answer.set(a)
        t = time.monotonic()
        try:
            if path == "/log":
                while (await r.readline()).strip():
                    pass
                with open(page, encoding="utf-8") as f:
                    await reply(w, 200, "text/html; charset=utf-8", f.read(), False)
                return False
            return await serve(app_, line, r, w, www)
        except BaseException as e:
            a[0], a[1] = 0, " broken off: " + (type(e).__name__ if not str(e) else repr(e))
            raise
        finally:
            if path != "/api/log" or a[0] != 200:
                try:
                    peer = w.get_extra_info("peername")[0]
                except Exception:
                    peer = "?"
                log.add("web", "%s %s %s: %s in %d ms%s" % (peer, words[0] if words else "?", path, a[0],
                                                           (time.monotonic() - t) * 1000, a[1]),
                        not 200 <= a[0] < 400 and path != "/favicon.ico")

    async def _handle(app_, method, path, body):
        if path == "/api/log" and method == "GET":
            q = dict(p.partition("=")[::2] for p in _query.get().split("&"))
            if "file" in q:
                text = await asyncio.to_thread(log.read, q["file"])
                at = int(q.get("at", "0"))
                return 200, {"text": text[at:at + 500000], "next": at + 500000 if len(text) > at + 500000 else None}
            if "files" in q:
                await asyncio.to_thread(log.flush)
                return 200, {"files": log.about()}
            number, lines = log.since(int(q.get("after", "0")))
            return 200, {"next": number, "lines": lines, "full": log.full, "board": app.cfg["name"]}
        if method == "POST":
            log.add("api", "%s %s" % (path, json.dumps(body)))
        out = await handle(app_, method, path, body)
        if path == "/api/status" and out[0] == 200:
            out[1]["log"] = True            # the page then shows a link to it
        return out

    async def _hub(method, path, body, peer=""):
        out = await hub(method, path, body, peer)
        if method != "GET":
            log.add("alexa", "%s %s %s %s -> %s" % (peer, method, path, json.dumps(body), json.dumps(out[2])))
        return out
    web._reply, web._serve, api.handle, app.hue.handle = _reply, _serve, _handle, _hub

    note, replies, event = app.hue.note, app.hue.replies, app.events.add

    def _note(*what):
        log.add("alexa", " ".join(str(x) for x in what))
        return note(*what)

    def _replies(data):
        out = replies(data)
        if out:
            log.add("alexa", "a search, %d answers: %s" % (len(out), data.decode("utf-8", "replace")))
        return out

    def _event(text):
        log.add("event", text, any(x in text for x in ("stopped", "error", "went back")))
        return event(text)
    app.hue.note, app.hue.replies, app.events.add = _note, _replies, _event
    asyncio.get_running_loop().set_exception_handler(lambda loop, c: log.add(
        "error", "%s: %s" % (c.get("message"), "".join(traceback.format_exception(c["exception"]))
                             if c.get("exception") else ""), True))

    def health():
        """How the Pi and the boards are doing, once a minute."""
        hot = _read("/sys/class/thermal/thermal_zone0/temp").strip()
        try:
            held = subprocess.run(["vcgencmd", "get_throttled"], capture_output=True, text=True,
                                  timeout=2).stdout.strip().partition("=")[2]
        except (OSError, subprocess.SubprocessError):
            held = ""
        rss = re.search(r"VmRSS:\s*(\d+)", _read("/proc/self/status"))
        air = _read("/proc/net/wireless").splitlines()[2:]
        log.add("health", "%s C, load %s, program %s MB, longest wait %d ms, slowest picture %d ms, connections %s, "
                "throttled %s, card %d MB free" % (
                    int(hot) // 1000 if hot else "?", _read("/proc/loadavg")[:14],
                    int(rss.group(1)) // 1024 if rss else "?", log.worst * 1000, app.slowest, web.counts,
                    held or "?", shutil.disk_usage(log.folder).free // 1000000),
                held not in ("", "0", "0x0") or log.worst > 1)
        log.worst = 0
        if air:
            log.add("health", "Wi-Fi " + " ".join(air[0].split()))
        for i, b in fleet.boards.items():
            n = b[2]["info"]
            log.add("health", "%s: last heard %.1f s ago, signal %s, up %s s, joined %s times, memory %s, slowest picture %s ms, %s mA"
                    % (b[2]["name"] or i, (fleet.now - b[1]) / 1000, n.get("signal"), n.get("uptime"), n.get("joins"),
                       n.get("memory"), n.get("slowest_ms"), n.get("ma")), fleet.now - b[1] > 10000)
        for name, (a, again, lost, ms) in traffic.items():
            log.add("health", "%s: asked %d times, repeated %d, no answer %d, longest %d ms" % (name, a, again, lost, ms),
                    lost > 0)
        traffic.clear()

    async def run():
        n = 0
        while True:
            t = time.monotonic()
            await asyncio.sleep(0.25)
            log.alive = time.monotonic()
            log.worst = max(log.worst, log.alive - t - 0.25)
            n += 1
            if n % 240 == 20:
                try:
                    health()
                except Exception as e:
                    log.add("error", "health: %r" % e, True)
    return run()
