"""Changing the Wi-Fi from the web page. What both kinds of hardware share.

A board keeps the networks it has been told of, the newest first, and the one
from secrets.py. When told to join another it restarts, straight onto that one. If
that fails, or the other lights cannot be found there, it goes back by itself;
and so it does at the next start, should it lose its power meanwhile.

Passwords go between boards sealed with the update key, and are never sent back
to the page.
"""
import asyncio
import json
import os

from update import hexed, sign

MOST = 4                # networks kept
PROVE = 120000          # ms to find the other lights on a new network
ROOM = 900              # letters of the list of networks that fit in a message


def _mix(key, nonce, data):
    out = bytearray()
    for i in range(0, len(data), 32):
        pad = sign(key, ["seal %s %d" % (nonce, i)])
        for k, b in enumerate(data[i:i + 32]):
            out.append(b ^ int(pad[2 * k:2 * k + 2], 16))
    return bytes(out)


def seal(key, data):
    nonce = hexed(os.urandom(12))
    text = hexed(_mix(key, nonce, json.dumps(data).encode()))
    return {"nonce": nonce, "text": text, "mark": sign(key, ["sealed ", nonce, text])}


def unseal(key, s):
    try:
        if key and s["mark"] == sign(key, ["sealed ", s["nonce"], s["text"]]):
            t = s["text"]
            return json.loads(_mix(key, s["nonce"], bytes(int(t[i:i + 2], 16) for i in range(0, len(t), 2))).decode())
    except (KeyError, TypeError, ValueError):
        pass
    raise ValueError("that did not come from the lights")


def check(body):
    """What the page sent, as (name, password or None for one already known)."""
    ssid, password = body.get("ssid"), body.get("password")
    if not isinstance(ssid, str) or not 1 <= len(ssid.encode()) <= 32 or any(ord(c) < 32 for c in ssid):
        raise ValueError("choose a network")
    if password is not None and (not isinstance(password, str) or password and not 8 <= len(password) <= 63
                                 or any(not 32 <= ord(c) < 127 for c in password)):
        raise ValueError("a Wi-Fi password has 8 to 63 letters")
    return ssid, password


class Wifi:
    """Net has this as its base. self.ssid is the network it is on."""

    def __init__(self, app):
        self.app = app
        self.ssid = None
        self.found = []         # [name, signal, needs a password]
        self.scanning = False
        self.trial = None       # (name, password) being tried
        self.said = ""

    def about(self):
        found, size = [], 0
        for f in self.found:
            size += len(json.dumps(f)) + 2
            if size > ROOM:
                break
            found.append(f)
        return {"ssid": self.ssid, "known": self.names(), "found": found, "scanning": self.scanning,
                "joining": self.trial[0] if self.trial else None, "said": self.said}

    def take(self, data):
        """Do what the page asked. The same message can come twice."""
        do = data.get("do") if isinstance(data, dict) else None
        if do == "scan":
            if not self.scanning and not self.trial:
                self.scanning = True
                self._job = asyncio.create_task(self._scan())
        elif do in ("join", "save"):
            ssid, password = check(unseal(self.app.updater.key, data.get("sealed")))
            if do == "save":
                self.save(ssid, password or "")
            elif not self.trial:
                if self.app.updater.busy or self.app.updater.trial:
                    raise ValueError("an update is going on: try again in a few minutes")
                if password is None and ssid not in self.names():
                    raise ValueError("type the password for " + ssid)
                self.said = ""
                self.trial = ssid, password
                self.begin()
        elif do != "look":
            raise ValueError("no such thing to do")
        return self.about()

    async def _scan(self):
        await asyncio.sleep_ms(300)         # let the answer go out first
        try:
            best = {}
            for name, signal, lock in await self.look_round():
                if not name or any(ord(c) < 32 for c in name):
                    continue            # hidden: some send zeros for a name
                if (name not in best or best[name][1] < signal):
                    best[name] = [name, signal, lock]
            self.found = sorted(best.values(), key=lambda f: -f[1])
        except Exception as e:
            print("scan", repr(e))
            self.said = "The scan did not work. Try again."
        self.scanning = False

    def proved(self, since):
        """Are the other lights, or a phone, to be found on this network?"""
        f = self.app.fleet
        if f.is_server():
            return any(b[1] > since for b in f.boards.values())
        return f.server is not None and f.server["seen"] > since

    async def prove(self, still):
        """Wait for that. still() says whether the network is holding."""
        since, f = self.app.ms(), self.app.fleet
        alone = f.is_server() and len(f.shared.get("boards")) < 2       # nobody to wait for
        while self.app.ms() - since < PROVE and still():
            if alone or self.proved(since):
                return True
            await asyncio.sleep_ms(500)
        return False

    def ended(self, good, why=""):
        name = self.trial[0]
        self.trial = None
        self.said = "Joined %s." % name if good else "Not joined to %s: %s. Back on the old Wi-Fi." % (name, why)
        self.app.events.add("%s: %s" % (self.app.cfg["name"] or self.app.id, self.said))
