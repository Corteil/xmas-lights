"""Boards working together: one server, any number of clients.

The server calls out every few seconds. Each client reports to it, and gets the
shared clock back. Changes go from the server to the boards, and are repeated
until answered. Every change of server raises `term`; the highest wins.

This is the part every board has. What the server does is in server.py.
"""
import asyncio
import json

from link import EVERYONE, Link
import patterns
from state import rgb
from shared import Shared, usual

WHY = {"power": " (power came on)", "froze": ": it had stopped working", "error": " after an error",
       "update": " for an update", "asked": ", as asked", "wifi": " to change its Wi-Fi",
       "cut_off": ": its reports were not reaching the server", "off": " after being shut down"}
SERVER_FILE = "/server.json"   # where the server was last heard
DEAF = 120000           # ms with nothing heard before a client joins the Wi-Fi again
CUT = 120000            # ms hearing the server, but no answer to its reports: the same
CALL = 5000             # ms between calls, and between reports
GONE = 16000            # ms without a word before a board counts as offline
MOVED = 120000          # ms for a board to find the server of the set it was moved to


class Fleet:
    def __init__(self, app, sock, root=""):
        self.app = app
        self.shared = Shared(root)
        self.link = Link(sock, self.message)
        self.link.use(app.cfg["set"])
        self._from = None       # moved to another set, but its server not heard yet: (the old set, until when)
        self.boards = {}        # server: id -> [address, last heard, report, lock]
        self.server = None      # client: {"id", "address", "seen", "ip"}
        self.term = app.cfg["term"]
        self._next = 0
        self._calls = 0
        self._times = []
        self._busy = set()
        self._gone = set()      # server: boards it has noted as offline
        self._hand = {}         # server: id -> when its lights were last changed by hand
        self._follow = {}       # server: id -> the schedule event it is checked against
        self._followed = 0
        self._root = root
        self._heard = 0         # when any message last came in
        self._answered = 0      # client: when the server last answered a report
        self.mends = 0          # client: Wi-Fi joins since the last answer (net.py)
        self._last = None       # client: the server's address last time, kept in a file
        try:
            with open(root + SERVER_FILE) as f:
                a = json.load(f)
            self._last = (a[0], a[1])
        except (OSError, ValueError, TypeError, IndexError):
            pass

    @property
    def now(self):
        return self.app.ms()

    def is_server(self):
        return self.app.cfg["role"] == "server"

    def status(self):
        if self.is_server():
            return "server"
        return "client" if self.server_alive() else "no_server"

    def server_alive(self):
        return self.server is not None and self.now - self.server["seen"] < GONE

    # -- messages

    def deaf(self):
        """A client that has heard nothing at all for a while, not even other
        boards asking where the server is: its Wi-Fi only works one way."""
        return not self.is_server() and self.now - self._heard > DEAF

    def note(self, text):
        """Something for the server's list of what has happened."""
        if self.is_server():
            self.app.events.add(text)
        elif self.server:
            self.link.send(self.server["address"], {"t": "note", "id": self.app.id, "text": text[:120]})

    def cut_off(self):
        """A client that hears the server's calls, but whose reports are not
        answered: what it sends does not get through. With the server down its
        calls stop too, so this is not that."""
        return not self.is_server() and self.server_alive() and self.now - self._answered > CUT

    def joined(self):
        """The Wi-Fi has just been joined: start the clocks again."""
        self._heard = self._answered = self.now

    def message(self, m, address):
        self._heard = self.now
        kind = m["t"]
        if kind == "do":
            return self.perform(m["what"], m.get("data"))
        if kind == "server":
            self._heard_server(m, address)
        elif kind == "time" and self.server and m["id"] == self.server["id"]:
            self.server["seen"] = self.now
            self._answered = self.now
            self.mends = 0
            self._cheer(m)
            self._set_clock(m["sent"], m["clock"])
            if m.get("utc"):
                self.app.set_utc(m["utc"], 1)
        return None

    def _heard_server(self, m, address):
        who, term = m["id"], m["term"]
        if who == self.app.id:
            return
        if self.is_server():
            if (term, who) < (self.term, self.app.id):
                self._next = 0          # tell the other one straight away
                return
            print("giving way to server", who)
            self.app.set_role("client", term)
            self.boards = {}
        elif self.server_alive() and who != self.server["id"] and term <= self.term:
            return                      # an old server that has not stood down yet
        if not self.server or self.server["id"] != who:
            self._times = []
            self._next = 0
        if term > self.term:
            self.app.set_role("client", term)
        self.term = max(self.term, term)
        self._from = None
        self.server = {"id": who, "address": address, "seen": self.now, "ip": m.get("ip")}
        self._cheer(m)
        if address != self._last:
            # so a board that misses the server's calls can still find it
            self._last = address
            try:
                with open(self._root + SERVER_FILE, "w") as f:
                    json.dump(list(address), f)
            except OSError:
                pass

    @staticmethod
    def _cheer(m):
        """The CheerLights colour, from the server."""
        try:
            patterns.load("cheerlights").take(rgb(m["cheer"]))
        except (KeyError, ValueError):
            pass

    def _set_clock(self, sent, clock):
        """The quickest of the last few answers gives the best time."""
        there_and_back = self.now - sent
        if there_and_back < 0 or there_and_back > 2000:
            return
        self._times.append((there_and_back, clock + there_and_back // 2 - self.now))
        self._times = self._times[-6:]
        self.app.set_clock(min(self._times)[1])

    # -- things a board does when asked, by itself or by the server

    def perform(self, what, data):
        app = self.app
        out = {}
        try:
            if what == "state":
                app.state.change(data)
                app.state_changed()
            elif what == "config":
                app.change_config(data)
            elif what == "identify":
                app.identify()
            elif what == "find":
                app.find(data)
            elif what == "test":
                app.test(data)
            elif what == "promote":
                self.promote(data)
            elif what == "lamps":
                if not app.change_lamps:
                    raise ValueError("only a Raspberry Pi has a choice of LEDs")
                app.change_lamps(data)
            elif what == "set":
                self.change_set(data)
            elif what == "restart":
                app.restart_soon()
            elif what == "shutdown":
                app.shut_down_soon()
            elif what == "wifi":
                if not hasattr(app.net, "take"):
                    raise ValueError("this board cannot change its Wi-Fi")
                return {"wifi": app.net.take(data)}
            elif what == "write":
                self.shared.take(data)
                return {"ok": True}
            elif what == "read":
                return {"doc": self.shared.parts(data["name"])[data["part"]]}
            else:
                raise ValueError("cannot do " + str(what))
        except ValueError as e:
            out["error"] = str(e)
        out["report"] = app.report()
        return out

    def promote(self, term=None):
        raise ValueError("a Plasma Stick is too small to be the server")

    def settings(self):
        return dict(usual(self.app.cfg["set"]), **self.shared.get("settings"))

    # -- more than one set of lights on the same Wi-Fi

    def change_set(self, data):
        """Leave this set of lights for another, as a client or as its server."""
        name, server = data["set"], data.get("server") is True
        if name == self.app.cfg["set"]:
            raise ValueError("it is in that set already")
        if server and not self.app.full:
            raise ValueError("a Plasma Stick is too small to be the server")
        if self.app.updater.busy or self.app.updater.trial:
            raise ValueError("an update is going on: try again in a few minutes")
        old = self.app.cfg["set"]

        async def go():
            await asyncio.sleep_ms(1000)        # let the answer go out
            self.enter(name)
            if server:
                self.promote()
            else:
                self._from = old, self.now + MOVED
        asyncio.create_task(go())

    def enter(self, name):
        """Start again in this set. What the old one shared stays behind."""
        self.app.cfg = dict(self.app.cfg, set=name)
        self.link.use(name)
        self.link.latest = {}
        self.shared.clear()
        self.server = self._last = self._from = None
        self.boards = {}
        self._gone, self._follow, self._hand, self._times, self.term = set(), {}, {}, [], 0
        self._next = 0
        self.joined()
        self.app.set_role("client", 0)      # keeps the set as well
        if self.app.net:
            self.app.net.rename(self.app.hostname())

    # -- calling out and reporting

    def tick(self):
        if self._from and self.now > self._from[1]:
            print("no server found in that set: going back")
            self.enter(self._from[0])
        if self.now < self._next:
            return
        self._next = self.now + CALL
        lost = not self.server_alive()
        if lost:
            # The server answers this on its own, for a board that misses its calls.
            self.link.send(EVERYONE, {"t": "where", "id": self.app.id})
        to = self._last if lost and self._last else self.server and self.server["address"]
        if to:
            # When lost, to where the server was: it answers with its call.
            self.link.send(to, {
                "t": "here", "id": self.app.id, "sent": self.now, "lost": lost,
                "lists": self.shared.versions(), "report": self.app.report()})

    async def run(self):
        asyncio.create_task(self.link.run())
        while True:
            self.tick()
            await asyncio.sleep_ms(50)
