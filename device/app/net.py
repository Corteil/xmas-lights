"""Wi-Fi: join in the background, and keep trying for ever."""
import asyncio
import json
import os

import network
import wifi

JOINING, NO_WIFI, BAD_PASSWORD, ONLINE = "joining", "no_wifi", "bad_password", "online"
WHY = {NO_WIFI: "it was not found, or would not let the board in", BAD_PASSWORD: "the password is wrong"}


class Net(wifi.Wifi):
    def __init__(self, hostname, app):
        super().__init__(app)
        self.hostname = hostname
        self.status = JOINING
        self.ip = None
        self.joins = 0
        self.wlan = None
        self._again = False
        self.path = app.root + "/wifi.json"
        self.known = []                 # [name, password], the first choice first
        self.first = None               # the one from secrets.py
        self.next = app.root + "/wifi_next.json"     # one to try at the next start, once
        try:
            with open(self.path) as f:
                self.known = [[str(n), str(p)] for n, p in json.load(f)][:wifi.MOST]
        except (OSError, ValueError, TypeError):
            pass
        try:
            with open(self.next) as f:
                name, word = json.load(f)
            self.trial = str(name), str(word)
        except (OSError, ValueError, TypeError):
            pass
        try:
            os.remove(self.next)        # before trying it: never twice
        except OSError:
            pass

    def rename(self, hostname):
        """Change the .local name. Needs a moment off the network."""
        if hostname != self.hostname:
            self.hostname = hostname
            self._again = True

    def leave(self):
        """Before a restart: or the router thinks we are still there, and sends us away."""
        try:
            self.wlan.disconnect()
        except Exception:
            pass

    def rssi(self):
        try:
            return self.wlan.status("rssi")
        except Exception:
            return None

    def dns(self):
        return self.wlan.ifconfig()[3]

    # -- the networks it knows

    def all(self):
        have = list(self.known)
        if self.first and self.first[0] not in [k[0] for k in have]:
            have.append(list(self.first))
        return have

    def names(self):
        return [k[0] for k in self.all()]

    def _keep(self, rows):
        self.known = rows[:wifi.MOST]
        with open(self.path + ".new", "w") as f:
            json.dump(self.known, f)
        os.rename(self.path + ".new", self.path)

    def save(self, ssid, password):
        """For when the present one has gone. The present one stays first."""
        rows = [k for k in self.all() if k[0] != ssid]
        if ssid == self.ssid:
            raise ValueError("the board is on that network now: use Join")
        rows.sort(key=lambda k: k[0] != self.ssid)
        self._keep(rows[:1] + [[ssid, password]] + rows[1:])

    def begin(self):
        name, word = self.trial
        if word is None:
            word = [k[1] for k in self.all() if k[0] == name][0]
        with open(self.next, "w") as f:
            json.dump([name, word], f)
        self.app.restart_soon("wifi")

    async def look_round(self):
        # takes two or three seconds, and the lights wait for it
        return [(n.decode("utf-8") if _text(n) else "", signal, bool(lock))
                for n, _, _, signal, lock, _ in self.wlan.scan()]

    # -- joining

    async def _join(self, ssid, password):
        w = self.wlan
        w.connect(ssid, password or None)
        for _ in range(100):            # up to 20 s
            await asyncio.sleep_ms(200)
            if w.isconnected():
                return ONLINE
            s = w.status()
            if s == network.STAT_WRONG_PASSWORD:
                return BAD_PASSWORD
            if s < 0:
                return NO_WIFI
        return NO_WIFI

    async def run(self, ssid, password):
        network.country("GB")
        self.first = ssid, password
        self.wlan = network.WLAN(network.STA_IF)
        wait, turn = 2, 0
        while True:
            self._again = False
            trial, rows = self.trial, self.all()
            turn %= len(rows)
            name, word = rows[turn]
            if trial:
                name, word = trial
            network.hostname(self.hostname)
            self.wlan.active(True)
            self.wlan.config(pm=network.WLAN.PM_NONE)   # power saving gave 3 s delays
            result = await self._join(name, word)
            if trial and result != ONLINE:
                # the first try after a start often fails, though all is well
                for _ in range(2):
                    self.wlan.disconnect()
                    await asyncio.sleep(2)
                    again = await self._join(name, word)
                    if again == ONLINE or result != BAD_PASSWORD:
                        result = again
                    if again == ONLINE:
                        break
            self.status = result
            if result == ONLINE:
                self.ip = self.wlan.ifconfig()[0]
                self.ssid = name
                self.joins += 1
                wait = 2
                print("online", self.ip)
                good = True
                if trial:
                    good = await self.prove(self.wlan.isconnected)
                    if good:
                        self._keep([[name, word]] + [k for k in rows if k[0] != name])
                        turn = 0
                    self.ended(good, "the other lights were not found on it")
                f = self.app.fleet
                f.joined()
                stuck = False
                while good and self.wlan.isconnected() and not self._again:
                    await asyncio.sleep_ms(1000)
                    if f.cut_off():
                        stuck = True            # heard, but not answered
                        break
                    if f.deaf():
                        break                   # nothing heard: join again
                if stuck:
                    f.mends += 1
                    print("reports not answered: joining again", f.mends)
                    if f.mends > 1:
                        self.app.restart("cut_off")     # joining again was not enough
                if self._again:
                    await asyncio.sleep(2)      # let the last messages go out
                print("leaving" if self._again or not good else "Wi-Fi lost")
                self.status, self.ip = NO_WIFI, None
            else:
                print("Wi-Fi:", name, result)
                if trial:
                    self.ended(False, WHY[result])
                    wait = 2
                else:
                    turn += 1
            self.wlan.disconnect()
            self.wlan.active(False)
            await asyncio.sleep(wait)
            if result != ONLINE and not trial and turn % len(rows) == 0:
                wait = min(60, wait * 2)        # only after trying them all


def _text(n):
    try:
        n.decode("utf-8")
        return True
    except (UnicodeError, ValueError):
        return False
