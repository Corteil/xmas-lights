"""Boards working together: one server, any number of clients.

The server calls out every few seconds. Each client reports to it, and gets the
shared clock back. Changes go from the server to the boards, and are repeated
until answered. Every change of server raises `term`; the highest wins.
"""
import asyncio

import schedule
import wifi
import when
from link import EVERYONE, Link
from shared import SECRET, SETTINGS, Shared, check_groups, check_place, check_settings

WHY = {"power": " (power came on)", "froze": ": it had stopped working", "error": " after an error",
       "update": " for an update", "asked": ", as asked", "wifi": " to change its Wi-Fi"}
CALL = 5000             # ms between calls, and between reports
GONE = 16000            # ms without a word before a board counts as offline
LOOK = ("pattern", "colours", "size", "pick", "flash", "second", "choice")


class Fleet:
    def __init__(self, app, sock, root=""):
        self.app = app
        self.shared = Shared(root)
        self.link = Link(sock, self.message)
        self.boards = {}        # server: id -> [address, last heard, report, lock]
        self.server = None      # client: {"id", "address", "seen", "ip"}
        self.term = app.cfg["term"]
        self._next = 0
        self._calls = 0
        self._times = []
        self._busy = set()
        self._gone = set()      # server: boards it has noted as offline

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

    def message(self, m, address):
        kind = m["t"]
        if kind == "do":
            return self.perform(m["what"], m.get("data"))
        if kind == "server":
            self._heard_server(m, address)
        elif kind == "here" and self.is_server():
            self._heard_board(m, address)
        elif kind == "time" and self.server and m["id"] == self.server["id"]:
            self.server["seen"] = self.now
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
        self.server = {"id": who, "address": address, "seen": self.now, "ip": m.get("ip")}

    def _set_clock(self, sent, clock):
        """The quickest of the last few answers gives the best time."""
        there_and_back = self.now - sent
        if there_and_back < 0 or there_and_back > 2000:
            return
        self._times.append((there_and_back, clock + there_and_back // 2 - self.now))
        self._times = self._times[-6:]
        self.app.set_clock(min(self._times)[1])

    def _heard_board(self, m, address):
        who, report = m["id"], m["report"]
        if who == self.app.id:
            return
        b = self.boards.get(who)
        if b:
            self._compare(who, report)
            b[0], b[1], b[2] = address, self.now, report
        else:
            self.boards[who] = [address, self.now, report, asyncio.Lock()]
        self.link.send(address, {"t": "time", "id": self.app.id, "sent": m["sent"],
                                 "clock": self.app.clock(), "utc": self.app.utc()})
        theirs = m["lists"]
        mine = self.shared.versions()
        if all(theirs.get(k, 0) <= mine[k] for k in mine):
            self.remember(who, report["name"])
            mine = self.shared.versions()
        # a board on an older version may not have all the lists
        if who not in self._busy and any(theirs[k] != mine[k] for k in mine if k in theirs):
            self._busy.add(who)
            asyncio.create_task(self._level(who, theirs))

    def _compare(self, who, new):
        """Note what has happened to a board since it was last heard."""
        gone = who in self._gone
        self._gone.discard(who)
        name, new, old = new["name"] or who, new["info"], self.boards[who][2]["info"]
        say = self.app.events.add
        if new["uptime"] < old["uptime"]:
            say("%s restarted%s" % (name, WHY.get(new.get("why"), "")))
        elif gone:
            say(name + " is answering again")
        if new["version"] != old["version"]:
            say("%s now has version %s" % (name, new["version"]))
        if old.get("ssid") and new.get("ssid") not in (None, old["ssid"]):
            say("%s is now on the Wi-Fi %s" % (name, new["ssid"]))
        if new.get("failed") and not old.get("failed"):
            say(name + " went back to its old version: the update did not work")

    def watch(self):
        """Note boards that have stopped answering."""
        for who, b in self.boards.items():
            if who not in self._gone and self.now - b[1] >= GONE:
                self._gone.add(who)
                self.app.events.add((b[2]["name"] or who) + " stopped answering")

    def remember(self, who, name):
        known = self.shared.get("boards")
        if known.get(who) != name:
            known = dict(known)
            known[who] = name
            self.shared.set("boards", known)

    async def _level(self, who, theirs):
        """Bring this board's and the server's lists to the newest version."""
        try:
            for name, mine in self.shared.versions().items():
                if name not in theirs:
                    continue
                have = theirs[name]
                if have > mine:
                    part, of = 0, 1
                    while part < of:
                        r = await self._ask(who, "read", {"name": name, "part": part})
                        if not r or "doc" not in r:
                            return
                        of = r["doc"]["of"]
                        self.shared.take(r["doc"])
                        part += 1
                elif have < mine:
                    for p in self.shared.parts(name):
                        if not await self._ask(who, "write", p):
                            return
        finally:
            self._busy.discard(who)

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
            elif what == "restart":
                app.restart_soon()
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
        """Become the server."""
        term = max(term or 0, self.term + (0 if self.is_server() else 1))
        if self.is_server() and term <= self.term:
            return
        self.term = term
        self.server = None
        self.boards = {}
        self._gone = set()
        self._next = 0
        self._calls = 4             # a few quick calls, so everyone moves over
        self.app.set_role("server", term)
        self.remember(self.app.id, self.app.cfg["name"])
        self.app.events.add((self.app.cfg["name"] or self.app.id) + " became the server")

    # -- the server's side of the app

    async def _ask(self, who, what, data):
        if who == self.app.id:
            return self.perform(what, data)
        b = self.boards[who]
        async with b[3]:            # one at a time, so changes arrive in order
            r = await self.link.ask(b[0], {"t": "do", "what": what, "data": data})
        if r:
            b[1] = self.now
            if "report" in r:
                if who in self.boards:
                    self._compare(who, r["report"])
                b[2] = r["report"]
        return r

    def online(self, who):
        if who == self.app.id:
            return True
        b = self.boards.get(who)
        return b is not None and self.now - b[1] < GONE

    def members(self, target):
        known = self.shared.get("boards")
        if target == "all":
            return sorted(set(known) | set(self.boards) | {self.app.id})
        if target.startswith("group:"):
            for g in self.shared.get("groups"):
                if str(g["id"]) == target[6:]:
                    return g["boards"]
            raise ValueError("no such group")
        if target == self.app.id or target in known or target in self.boards:
            return [target]
        raise ValueError("no such board")

    async def tell(self, target, what, data):
        """Pass something on to a board, a group or all. Returns who missed it."""
        who = self.members(target)
        live = [b for b in who if self.online(b)]
        if not live:
            raise ValueError("that board is offline" if len(who) == 1 else "no board there is online")
        missed = [b for b in who if b not in live]
        first = []
        if what == "state" and isinstance(data, dict) and target not in who and any(k in data for k in LOOK + ("colour",)):
            # Boards keep their own colours for each pattern. Let one work out
            # the new look, then give the whole of it to the rest.
            lead = self.app.id if self.app.id in live else live[0]
            r = await self._ask(lead, what, data)
            if not r:
                missed.append(lead)
            elif "error" in r:
                raise ValueError(r["error"])
            else:
                state = r["report"]["state"]
                data = dict(data)
                data.pop("colour", None)
                for k in LOOK + ("speed",):
                    if k in state:
                        data[k] = state[k]
                    else:
                        data.pop(k, None)
            first = [lead]
        rest = [b for b in live if b not in first]
        answers = await asyncio.gather(*[self._ask(b, what, data) for b in rest]) if rest else []
        for b, r in zip(rest, answers):
            if not r:
                missed.append(b)
            elif "error" in r:
                raise ValueError(r["error"])
            elif what == "config" and self.is_server():
                self.remember(b, r["report"]["name"])
        return missed

    async def wifi(self, target, body):
        """Look, scan or join for one board, or save a network on them all."""
        body = body if isinstance(body, dict) else {}
        do = body.get("do")
        if do in ("join", "save"):
            ssid, password = wifi.check(body)
            if not self.app.updater.key:
                raise ValueError("the boards have no update key to keep the password safe with")
            if do == "save" and password is None:
                raise ValueError("type the password")
            plain = {"ssid": ssid, "password": password}
        data = {"do": do}
        who = self.members(target)
        if do != "save" and len(who) != 1:
            raise ValueError("only one board at a time")
        missed, out = [], None
        for b in who:
            if do in ("join", "save"):
                data = {"do": do, "sealed": wifi.seal(self.app.updater.key, plain)}
            r = await self._ask(b, "wifi", data) if self.online(b) else None
            if r and "error" in r and do == "save" and len(who) > 1:
                r = {"wifi": None} if "use Join" in r["error"] else None
            if not r:
                missed.append(b)
            elif "error" in r:
                raise ValueError("update that board first" if r["error"].startswith("cannot do") else r["error"])
            else:
                out = r["wifi"]
        if do != "save" and missed:
            raise ValueError("that board did not answer")
        return {"missed": missed, "wifi": out}

    def check_name(self, who, name):
        if not isinstance(name, str) or not name.strip():
            return                  # the board itself checks the rest
        name = name.strip().lower()
        taken = {n.lower() for b, n in self.shared.get("boards").items() if b != who}
        taken |= {g["name"].lower() for g in self.shared.get("groups")} | {"all"}
        if name in taken:
            raise ValueError("that name is already used")

    def set_groups(self, new):
        known = dict(self.shared.get("boards"))
        known[self.app.id] = self.app.cfg["name"]
        self.shared.set("groups", check_groups(
            new, self.shared.get("groups"), known, self.shared.get("schedules")))

    def name_of(self, who):
        if who == "all":
            return "All lights"
        if who.startswith("group:"):
            for g in self.shared.get("groups"):
                if str(g["id"]) == who[6:]:
                    return g["name"]
            return "(deleted group)"
        return self.shared.get("boards").get(who) or who

    def settings(self):
        return dict(SETTINGS, **self.shared.get("settings"))

    def public_settings(self):
        """Without the secrets."""
        s = self.settings()
        out = {k: s[k] for k in s if k not in SECRET}
        out["has_password"] = bool(s.get("hash"))
        return out

    async def set_settings(self, new):
        if not isinstance(new, dict):
            raise ValueError("send a JSON object")
        names = {n.lower() for n in self.shared.get("boards").values()}
        names |= {g["name"].lower() for g in self.shared.get("groups")}
        out = check_settings(new, names)
        out.update(await self.app.auth.change(new))
        have = self.shared.get("settings")
        if any(have.get(k, SETTINGS.get(k)) != out[k] for k in out):
            self.shared.set("settings", dict(have, **out))
        if self.app.net:
            self.app.net.rename(self.app.hostname())

    def full_status(self):
        """For the Status tab: what the list of boards does not say."""
        ago = {who: (self.now - b[1]) // 1000 for who, b in self.boards.items()}
        ago[self.app.id] = 0
        return {"ago": ago, "events": self.app.events.list(), "utc": self.app.utc(),
                "time_from": self.app.time_from(), "alexa": self.app.hue.about()}

    def set_place(self, new):
        self.shared.set("place", check_place(new))

    def set_schedules(self, new):
        lists = self.shared
        known = set(lists.get("boards")) | {self.app.id}
        lists.set("schedules", schedule.check(
            new, lists.get("schedules"), lists.versions()["schedules"] + 1,
            lists.get("place"), known, lists.get("groups")))

    def schedules(self):
        """The schedules, and what the app needs to explain them."""
        place, utc = self.shared.get("place"), self.app.utc()
        out = {"utc": utc, "place": {k: place[k] for k in place if k != "shifts"}}
        rows = out["list"] = [dict(s) for s in self.shared.get("schedules")]
        if utc:
            today = when.local_day(utc, place)
            out["offset"] = when.offset(utc, place)
            if place:
                out["sunset"] = when.sun(today, place, True)
                out["sunrise"] = when.sun(today, place, False)
            for s in rows:
                s["next"] = schedule.upcoming(s, place, utc)
        return out

    def forget(self, who):
        if self.online(who):
            raise ValueError("that board is online")
        known = dict(self.shared.get("boards"))
        if who not in known:
            raise ValueError("no such board")
        del known[who]
        self.boards.pop(who, None)
        self.shared.set("boards", known)
        groups = self.shared.get("groups")
        if any(who in g["boards"] for g in groups):
            self.shared.set("groups", [
                {"id": g["id"], "name": g["name"], "boards": [b for b in g["boards"] if b != who]}
                for g in groups])

    def overview(self):
        """Everything the web page shows."""
        if not self.is_server():
            boards = [dict(self.app.report(), id=self.app.id, online=True)]
            return {"me": self.app.id, "server": False, "boards": boards, "groups": []}
        boards = []
        for who in self.members("all"):
            if who == self.app.id:
                boards.append(dict(self.app.report(), id=who, online=True))
            elif who in self.boards:
                boards.append(dict(self.boards[who][2], id=who, online=self.online(who)))
            else:
                boards.append({"id": who, "name": self.shared.get("boards")[who], "online": False})
        boards.sort(key=lambda b: (b["name"] or b["id"]).lower())
        return {"me": self.app.id, "server": True, "boards": boards,
                "groups": self.shared.get("groups")}

    # -- calling out and reporting

    def tick(self):
        if self.now < self._next:
            return
        self._next = self.now + CALL
        if self.is_server():
            self.watch()
            if self._calls:
                self._calls -= 1
                self._next = self.now + 400
            self.link.send(EVERYONE, {"t": "server", "id": self.app.id, "term": self.term,
                                      "ip": self.app.ip()})
            if self.shared.get("boards").get(self.app.id) != self.app.cfg["name"]:
                self.remember(self.app.id, self.app.cfg["name"])
        elif self.server:
            self.link.send(self.server["address"], {
                "t": "here", "id": self.app.id, "sent": self.now,
                "lists": self.shared.versions(), "report": self.app.report()})

    async def run(self):
        asyncio.create_task(self.link.run())
        while True:
            self.tick()
            await asyncio.sleep_ms(50)
