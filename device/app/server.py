"""What only the server does: the list of boards, passing changes on to them,
groups, schedules and settings. The Plasma Stick is too small to be the server,
so it does not have this file, nor the others in board.SERVER_FILES.
"""
import asyncio

import fleet
import patterns
import schedule
import wifi
import when
from checks import check_groups, check_place, check_schedules, check_settings
from link import EVERYONE
from shared import SECRET, usual
from state import hexed, set_name

LOOK = ("pattern", "colours", "size", "pick", "flash", "second", "choice")
# After a schedule event the server checks each board is showing it, and puts it
# right if not: from GRACE ms after the event, for up to WINDOW seconds.
GRACE = 20000
WINDOW = 180
TRIES = 3


class Server(fleet.Fleet):
    """Any board that could become the server has this, client or not."""

    def message(self, m, address):
        self._heard = self.now
        if m["t"] == "here":
            if self.is_server():
                self._heard_board(m, address)
            return None
        if m["t"] == "note":
            if self.is_server() and isinstance(m.get("text"), str):
                self.app.events.add(m["text"][:120])
            return None
        if m["t"] == "where":
            if self.is_server() and m.get("id") != self.app.id:
                self.link.send(address, self._call())
            return None
        return super().message(m, address)

    def _heard_board(self, m, address):
        who, report = m["id"], m["report"]
        if who == self.app.id:
            return
        b = self.boards.get(who)
        if not b or who in self._gone or m.get("lost"):
            # it may have missed the calls to everyone: call it on its own
            self.link.send(address, self._call())
        if b:
            self._compare(who, report)
            b[0], b[1], b[2] = address, self.now, report
        else:
            self.boards[who] = [address, self.now, report, asyncio.Lock()]
        self.link.send(address, {"t": "time", "id": self.app.id, "sent": m["sent"],
                                 "clock": self.app.clock(), "utc": self.app.utc(),
                                 "cheer": hexed(patterns.load("cheerlights").colour())})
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
            say("%s restarted%s" % (name, fleet.WHY.get(new.get("why"), "")))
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
            if who not in self._gone and self.now - b[1] >= fleet.GONE:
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

    # -- for the web page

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
        return b is not None and self.now - b[1] < fleet.GONE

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
        if what == "state":
            for b in who:
                self._hand[b] = self.now     # by hand: the schedule checks leave it be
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
                raise ValueError("update that board first" if r["error"] in ("cannot do set", "cannot do lamps") else r["error"])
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
        start = usual(self.app.cfg["set"])
        if any(have.get(k, start.get(k)) != out[k] for k in out):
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
        lists.set("schedules", check_schedules(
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
                s["soon"] = schedule.upcoming(s, place, utc)
        for s in rows:
            s["events"] = schedule.events(s)
        return out

    def check_set(self, body):
        """{"set": name, "server": true if it is to lead that set}"""
        body = body if isinstance(body, dict) else {}
        name = set_name(body.get("set"))
        if name == self.app.cfg["set"]:
            raise ValueError("it is in that set already")
        return {"set": name, "server": body.get("server") is True}

    def hide(self, who, on):
        """Leave a board out of the lists on the page, or not. Kept here and not
        on the board, as the one to hide is often unplugged."""
        if not isinstance(on, bool):
            raise ValueError("hide must be true or false")
        if self.members(who) != [who]:
            raise ValueError("only one board at a time")
        have = self.shared.get("settings")
        away = have.get("hidden", [])
        if (who in away) != on:
            away = away + [who] if on else [b for b in away if b != who]
            self.shared.set("settings", dict(have, hidden=away))

    def forget(self, who):
        if self.online(who):
            raise ValueError("that board is online")
        known = dict(self.shared.get("boards"))
        if who not in known:
            raise ValueError("no such board")
        del known[who]
        self.boards.pop(who, None)
        self.hide(who, False)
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
        away = self.settings().get("hidden", ())
        for b in boards:
            if b["id"] in away:
                b["hidden"] = True
        boards.sort(key=lambda b: (b["name"] or b["id"]).lower())
        return {"me": self.app.id, "server": True, "boards": boards,
                "groups": self.shared.get("groups")}

    def follow(self):
        """Check that each board shows the schedule event it should, soon after
        the event, and put it right if it missed it."""
        utc = self.app.utc()
        if utc is None or not self.is_server():
            return
        lists = self.shared
        sched, groups, place = lists.get("schedules"), lists.get("groups"), lists.get("place")
        hand, now, watch = self._hand, self.now, self._follow
        for who in list(self.boards):
            found = schedule.latest(sched, who, groups, place, utc)
            if not found or utc - found[0] > WINDOW or not self.online(who):
                watch.pop(who, None)
                continue
            u, s, day, i, ts, live = found
            key = [s["id"], day, i, s.get("rev")]
            w = watch.get(who)
            if not w or w["key"] != key:
                # from when it happened, or from now for one just saved
                w = watch[who] = {"key": key, "since": now - max(0, utc - u) * 1000, "tries": 0, "done": False,
                                  "want": schedule.turn(schedule.events(s)[i])}
            b = self.boards[who]
            if (w["done"] or hand.get(who, -1) >= w["since"] or now - w["since"] < GRACE
                    or b[1] < w["since"] + GRACE // 2 or who in self._busy):
                continue
            if self._shows(b[2]["state"], w["want"]):
                w["done"] = True
            elif w["tries"] < TRIES and not w.get("asking"):
                w["tries"] += 1
                w["since"] = now            # give it time to answer before looking again
                if w["tries"] == 1:
                    self.app.events.add("Put right: %s had missed its schedule" % (b[2]["name"] or who))
                asyncio.create_task(self._put_right(who, w))

    @staticmethod
    def _shows(state, want):
        if not want["on"]:
            return not state.get("on")
        return (state.get("on") and state.get("pattern") == want["pattern"]
                and state.get("brightness") == want.get("brightness", state.get("brightness")))

    async def _put_right(self, who, w):
        w["asking"] = True
        try:
            await self._ask(who, "state", w["want"])
        except Exception as e:      # offline or gone: looked at again next time
            print("put right", who, repr(e))
        w["asking"] = False

    def _call(self):
        return {"t": "server", "id": self.app.id, "term": self.term, "ip": self.app.ip(),
                "cheer": hexed(patterns.load("cheerlights").colour())}

    def tick(self):
        if not self.is_server():
            return super().tick()
        if self.now >= self._followed:
            self._followed = self.now + 1000
            self.follow()
        if self.now < self._next:
            return
        self._next = self.now + fleet.CALL
        self.watch()
        if self._calls:
            self._calls -= 1
            self._next = self.now + 400
        self.link.send(EVERYONE, self._call())
        if self.shared.get("boards").get(self.app.id) != self.app.cfg["name"]:
            self.remember(self.app.id, self.app.cfg["name"])
