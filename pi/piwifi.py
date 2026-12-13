"""Changing the Pi's Wi-Fi from the web page, through NetworkManager. It keeps
the networks and their passwords. If a new one does not work out, the Pi goes
back to the one before."""
import asyncio
import subprocess
import time

import host
import wifi

PART = "802-11-wireless"


async def run(*command, say=None, wait=20):
    """(how it ended, what it printed)"""
    r = await asyncio.to_thread(subprocess.run, command, input=say, capture_output=True, text=True, timeout=wait)
    return r.returncode, r.stdout


async def rows(fields, *what):
    """nmcli's answer, split into fields. The last one may have colons in it."""
    out = (await run("nmcli", "-t", "-e", "no", "-f", fields, *what, wait=40))[1]
    n = fields.count(",")
    return [r.split(":", n) for r in out.split("\n") if r.count(":") >= n and r]


BROKEN = (OSError, ValueError, IndexError, subprocess.SubprocessError)


class Net(wifi.Wifi, host.Net):
    def __init__(self, hostname, app):
        wifi.Wifi.__init__(self, app)
        host.Net.__init__(self, hostname)
        self._names, self._looked, self._sae, self._jobs = [], None, (), set()

    def _start(self, job):
        t = asyncio.get_running_loop().create_task(job)
        self._jobs.add(t)               # or it might be thrown away half done
        t.add_done_callback(self._jobs.discard)

    def names(self):
        return self._names

    def look(self):
        was = self.ip
        host.Net.look(self)
        if self._looked is None or self.ip != was or time.monotonic() - self._looked > 60:
            self._looked = time.monotonic()
            self._start(self._which())

    async def _which(self):
        """The network we are on, and those the system knows."""
        try:
            out = (await run("iw", "dev", "wlan0", "link"))[1]
            self.ssid = ([r.split("SSID: ", 1)[1] for r in out.split("\n") if "SSID: " in r] or [None])[0]
            self._names = list(await self._profiles())
        except BROKEN as e:
            print("which Wi-Fi", repr(e))

    async def _profiles(self):
        """{network: the system's id for it}"""
        out = {}
        for uuid, kind in await rows("UUID,TYPE", "con", "show"):
            if kind == PART:
                name = (await run("nmcli", "-e", "no", "-g", PART + ".ssid", "con", "show", uuid))[1].rstrip("\n")
                out.setdefault(name, uuid)
        return out

    async def look_round(self):
        found = await rows("SIGNAL,SECURITY,SSID", "dev", "wifi", "list", "ifname", "wlan0", "--rescan", "yes")
        self._sae = {n for _, lock, n in found if "WPA3" in lock and "WPA2" not in lock}
        return [(n, int(s) // 2 - 100, lock not in ("", "--")) for s, lock, n in found]

    async def _store(self, ssid, password):
        """Returns its id. The password goes in through a pipe, out of sight."""
        out = (await run("nmcli", "con", "add", "type", "wifi", "ifname", "wlan0", "con-name", "lights " + ssid,
                         "ssid", ssid, "connection.autoconnect-priority", "-1"))[1]
        uuid = out.rsplit("(", 1)[-1].split(")")[0]
        if len(uuid) != 36:
            raise ValueError("not stored")
        if password:
            part = PART + "-security."
            await run("nmcli", "con", "edit", uuid, say="set %skey-mgmt %s\nset %spsk %s\nsave persistent\nquit\n" % (
                part, "sae" if ssid in self._sae else "wpa-psk", part, password))
        return uuid

    def save(self, ssid, password):
        if ssid == self.ssid:
            raise ValueError("the board is on that network now: use Join")
        self._start(self._save(ssid, password))

    async def _save(self, ssid, password):
        try:
            old = (await self._profiles()).get(ssid)
            await self._store(ssid, password)
            if old:
                await run("nmcli", "con", "delete", old)
            await self._which()
        except BROKEN as e:
            print("saving Wi-Fi", repr(e))

    def begin(self):
        self._start(self._try())

    async def _try(self):
        ssid, password = self.trial
        old = earlier = made = None
        good, why = False, "the Pi could not store it"
        try:
            await asyncio.sleep(2)              # let the answer go out
            old = ([u for u, d in await rows("UUID,DEVICE", "con", "show", "--active") if d == "wlan0"] or [None])[0]
            earlier = (await self._profiles()).get(ssid)
            if password is not None or not earlier:
                made = await self._store(ssid, password)
            why = "it was not found, or the password is wrong"
            if not (await run("nmcli", "-w", "45", "con", "up", made or earlier, wait=60))[0]:
                self.look()
                why = "the other lights were not found on it"
                good = await self.prove(lambda: self.ip is not None)
            if good and made:
                await run("nmcli", "con", "modify", made, "connection.autoconnect-priority", "1")
                if earlier:
                    await run("nmcli", "con", "delete", earlier)
        except BROKEN as e:
            print("changing Wi-Fi", repr(e))
        if not good:
            for _ in range(5):                  # back, whatever else goes wrong
                try:
                    if not old or not (await run("nmcli", "-w", "45", "con", "up", old, wait=60))[0]:
                        break
                except BROKEN as e:
                    print("going back", repr(e))
                await asyncio.sleep(5)
            if made:
                try:
                    await run("nmcli", "con", "delete", made)
                except BROKEN as e:
                    print("forgetting Wi-Fi", repr(e))
        self.look()
        await self._which()
        self.ended(good, why)
        if good:
            self.app.restart_soon("wifi")         # as the boards do, to start afresh on it
