"""Changing the Wi-Fi: a board with a pretend radio, and the Pi with a pretend nmcli."""
import asyncio
import json
import os
import sys
import types
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "tests", "shim"), os.path.join(ROOT, "device", "app"), os.path.join(ROOT, "pi")]

AIR = {     # name: (password, signal, can the lights be reached there)
    "Home": ("home password", -55, True), "New": ("new password", -70, True),
    "Guests": ("", -60, False), "Café": ("coffee coffee", -80, True)}


class WLAN:
    PM_NONE = 0

    def __init__(self, sock=None):
        self.on, self.state, self.sock, self.cold = None, 0, sock, 0

    def active(self, on):
        pass

    def config(self, **k):
        pass

    def connect(self, ssid, password):
        have = AIR.get(ssid)
        if self.cold:
            self.cold -= 1                  # as the real one does after a restart
            self.on, self.state = None, -1
            return
        self.on, self.state = (None, -2) if not have else (None, -3) if (password or "") != have[0] else (ssid, 3)
        if self.sock:
            self.sock.on = bool(self.on and have[2])

    def disconnect(self):
        self.on = None
        if self.sock:
            self.sock.on = False

    def isconnected(self):
        return self.on is not None and self.on in AIR

    def status(self, what=None):
        return AIR[self.on][1] if what else self.state

    def ifconfig(self):
        return ("10.0.0.1", "", "", "")

    def scan(self):
        return [(n.encode(), b"", 1, v[1], 3 if v[0] else 0, 1) for n, v in AIR.items()] + [
            (b"Home", b"", 1, -90, 3, 1), (b"", b"", 1, -20, 3, 1), (b"\xff\xfe", b"", 1, -20, 3, 1), (b"\0" * 9, b"", 1, -20, 3, 1)]


WAITING = []


def radio(kind):
    return WAITING.pop(0)


radio.STA_IF = radio.PM_NONE = 0
sys.modules["network"] = types.SimpleNamespace(STA_IF=0, STAT_WRONG_PASSWORD=-3, WLAN=radio,
                                               country=lambda c: None, hostname=lambda n: None)
import pretend  # noqa: E402
import fleet  # noqa: E402
import link  # noqa: E402
import net  # noqa: E402
import wifi  # noqa: E402

net.asyncio = types.SimpleNamespace(sleep=lambda s: asyncio.sleep(min(s, 0.05)), sleep_ms=lambda ms: asyncio.sleep(0.01))


class Sealing(unittest.TestCase):
    def test_sealing(self):
        data = {"ssid": "Café " * 5, "password": "x" * 63}
        s = wifi.seal("key", data)
        self.assertEqual(wifi.unseal("key", json.loads(json.dumps(s))), data)
        self.assertNotIn("xxxx", json.dumps(s))
        self.assertNotEqual(s["text"], wifi.seal("key", data)["text"])
        for bad in (dict(s, text="00" + s["text"][2:]), dict(s, nonce="1"), {}, None, 3):
            with self.assertRaises(ValueError):
                wifi.unseal("key", bad)
        for k in ("other", ""):
            with self.assertRaises(ValueError):
                wifi.unseal(k, s)


class Boards(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.old = fleet.CALL, fleet.GONE, link.WAIT, wifi.PROVE
        fleet.CALL, fleet.GONE, link.WAIT, wifi.PROVE = 150, 700, 0.04, 1500
        self.net = pretend.Network()
        self.boards = [pretend.Board(self.net, k + 1, name=n, role="client" if k else "server")
                       for k, n in enumerate(("Tree", "Window"))]
        self.tasks, self.running, self.resets, self.cold = [], {}, 0, 0
        for b in self.boards:
            b.start(1797000000)
            b.app.updater.key = "the key"
            b.app.updater.reset = lambda b=b: self.reset(b)
            self.run_net(b)
        self.a, self.b = [b.app for b in self.boards]
        await self.until(lambda: len(self.a.fleet.boards) == 1 and self.b.net.ssid == "Home")

    def run_net(self, b):
        n = b.app.net = net.Net("x", b.app)
        radio = WLAN(b.sock)
        radio.cold = self.cold
        WAITING.append(radio)           # run() takes it as soon as it starts
        self.running[b] = asyncio.create_task(n.run("Home", "home password"))
        self.tasks.append(self.running[b])

    def reset(self, b):
        """What a restart does to the Wi-Fi part: all is forgotten but the files."""
        self.resets += 1
        b.sock.on = False
        self.running[b].cancel()
        self.run_net(b)

    async def asyncTearDown(self):
        for t in self.tasks:
            t.cancel()
        for b in self.boards:
            b.stop()
        fleet.CALL, fleet.GONE, link.WAIT, wifi.PROVE = self.old

    async def until(self, test, seconds=10):
        for _ in range(int(seconds * 50)):
            if test():
                return
            await asyncio.sleep(0.02)
        self.fail("waited too long")

    async def ask(self, **body):
        import api
        return (await api.handle(self.a, "POST", "/api/boards/%s/wifi" % body.pop("to", self.b.id), body))[1]

    async def ended(self):
        await self.until(lambda: not self.b.net.trial and self.b.net.ssid)
        await self.until(lambda: self.a.fleet.online(self.b.id) and self.b.net.wlan.isconnected())
        return self.b.net.said

    async def test_scan(self):
        await self.ask(do="scan")
        await self.until(lambda: not self.b.net.scanning)
        w = (await self.ask(do="look"))["wifi"]
        self.assertEqual(w["found"], [["Home", -55, True], ["Guests", -60, False], ["New", -70, True], ["Café", -80, True]])
        self.assertEqual((w["ssid"], w["known"], w["joining"]), ("Home", ["Home"], None))
        self.b.net.found = [["é" * 32, -50, True]] * 40        # long names must still fit in a message
        self.assertLess(len((await self.ask(do="look"))["wifi"]["found"]), 10)

    async def test_join_keep_and_come_back_after_a_restart(self):
        self.cold = 2
        await self.ask(do="join", ssid="New", password="new password")
        self.assertEqual(await self.ended(), "Joined New.")
        self.assertEqual((self.resets, open(self.boards[1].root + "/why").read()), (1, "wifi"))
        self.assertEqual((self.b.net.ssid, self.b.net.names()), ("New", ["New", "Home"]))
        await self.until(lambda: "Window is now on the Wi-Fi New" in [e[1] for e in self.a.events.list()])
        again = net.Net("x", self.b)
        again.first = ("Home", "home password")
        self.assertEqual(again.all(), [["New", "new password"], ["Home", "home password"]])
        # back again, without typing the password
        await self.ask(do="join", ssid="Home")
        self.assertEqual(await self.ended(), "Joined Home.")
        self.assertEqual(self.b.net.ssid, "Home")

    async def test_going_back(self):
        for ssid, word, why in (("New", "wrong password", "the password is wrong"), ("Nowhere", "any password", "not found"),
                                ("Guests", "", "other lights were not found")):
            await self.ask(do="join", ssid=ssid, password=word)
            said = await self.ended()
            self.assertIn(why, said)
            self.assertTrue(said.startswith("Not joined to " + ssid))
            self.assertEqual((self.b.net.ssid, self.b.net.names()), ("Home", ["Home"]))

    async def test_power_lost_while_trying(self):
        await self.ask(do="join", ssid="Guests", password="")
        await self.until(lambda: self.resets == 1 and self.b.net.ssid == "Guests")
        self.assertEqual(self.b.net.trial, ("Guests", ""))
        self.reset(self.boards[1])              # the power goes: it must not try that again
        self.assertIsNone(self.b.net.trial)
        await self.until(lambda: self.b.net.ssid == "Home")
        self.assertEqual(self.b.net.names(), ["Home"])

    async def test_saved_on_all_and_used_when_the_first_goes(self):
        r = await self.ask(do="save", to="all", ssid="New", password="new password")
        self.assertEqual(r["missed"], [])
        self.assertEqual([n.net.names() for n in (self.a, self.b)], [["Home", "New"]] * 2)
        self.assertEqual(self.b.net.ssid, "Home")
        home = AIR.pop("Home")
        try:
            await self.until(lambda: self.a.net.ssid == self.b.net.ssid == "New")
        finally:
            AIR["Home"] = home

    async def test_refused(self):
        for bad in ({"do": "join", "ssid": "New"}, {"do": "join", "ssid": "", "password": "x" * 8}, {"do": "join"},
                    {"do": "join", "ssid": "New", "password": "short"}, {"do": "join", "ssid": "é" * 17, "password": "x" * 8},
                    {"do": "x"}, {}, {"do": "save", "ssid": "New"}, {"do": "scan", "to": "all"},
                    {"do": "join", "to": "all", "ssid": "New", "password": "x" * 8},
                    {"do": "save", "ssid": "Home", "password": "home password"}):
            with self.assertRaises(ValueError, msg=bad):
                await self.ask(**dict(bad))
        self.b.updater.trial = True
        with self.assertRaises(ValueError):
            await self.ask(do="join", ssid="New", password="new password")
        self.assertIsNone(self.b.net.trial)
        # a message made without the key
        r = self.b.fleet.perform("wifi", {"do": "join", "sealed": wifi.seal("guess", {"ssid": "New", "password": "new password"})})
        self.assertIn("error", r)


class OnThePi(unittest.IsolatedAsyncioTestCase):
    """piwifi.py, against something that behaves like nmcli."""

    async def asyncSetUp(self):
        import piwifi
        self.old = piwifi.run, wifi.PROVE
        wifi.PROVE = 1300
        self.con = {"a" * 36: ["Home", "home password", 0]}
        self.up = "a" * 36
        self.lines = []
        piwifi.run = self.nm
        self.piwifi = piwifi
        events = []
        boards = {"x": [None, 0, None]}
        self.app = types.SimpleNamespace(id="pi-1", cfg={"name": "Uni"}, ms=lambda: asyncio.get_running_loop().time() * 1000,
                                         events=types.SimpleNamespace(add=events.append), updater=types.SimpleNamespace(
                                             key="k", busy=False, trial=False))
        self.app.fleet = types.SimpleNamespace(is_server=lambda: True, boards=boards,
                                               shared=types.SimpleNamespace(get=lambda n: {"x": 1, "pi-1": 1}))
        self.restarts = []
        self.app.restart_soon = self.restarts.append
        self.net = piwifi.Net("h", self.app)
        piwifi.host.Net.look = lambda s: setattr(s, "ip", "1")
        self.beat = asyncio.create_task(self._beat(boards))
        self.real_sleep = asyncio.sleep
        piwifi.asyncio = types.SimpleNamespace(sleep=lambda s: asyncio.sleep(0.01), get_running_loop=asyncio.get_running_loop)
        self.net.look()
        await asyncio.sleep(0.05)

    async def _beat(self, boards):
        while True:
            if AIR.get(self.con.get(self.up, ["-"])[0], (0, 0, False))[2]:
                boards["x"][1] = self.app.ms()
            await asyncio.sleep(0.01)

    async def asyncTearDown(self):
        self.beat.cancel()
        self.piwifi.run, wifi.PROVE = self.old
        self.piwifi.asyncio = asyncio

    async def nm(self, *c, say=None, wait=20):
        self.lines.append(c)
        c = [x for x in c if x not in ("-t", "-e", "no", "nmcli", "-w", "45")]
        if c[0] == "iw":
            return 0, "Connected\n\tSSID: %s\n" % self.con[self.up][0]
        if c[:2] == ["con", "add"]:
            u = ("%036d" % len(self.lines))
            self.con[u] = [c[c.index("ssid") + 1], "", int(c[-1])]
            return 0, "Connection 'lights (x)' (%s) successfully added.\n" % u
        if c[:2] == ["con", "edit"]:
            self.con[c[2]][1] = say.split(".psk ")[1].split("\n")[0]
            return 0, ""
        if c[:2] == ["con", "up"]:
            n, p, _ = self.con[c[2]]
            good = n in AIR and AIR[n][0] == p
            self.up = c[2] if good else None
            return 0 if good else 4, ""
        if c[:2] == ["con", "delete"]:
            del self.con[c[2]]
            return 0, ""
        if c[:2] == ["con", "modify"]:
            self.con[c[2]][2] = int(c[-1])
            return 0, ""
        if c[0] == "-g":
            return 0, self.con[c[-1]][0] + "\n"
        if "UUID,TYPE" in c:
            return 0, "".join(u + ":802-11-wireless\n" for u in self.con) + "b:loopback\n"
        if "UUID,DEVICE" in c:
            return 0, "b:lo\n%s:wlan0\n" % self.up
        if "SIGNAL,SECURITY,SSID" in c:
            return 0, "100:WPA2:Home\n60:WPA2:a:b\n50::Guests\n40:WPA3:Newest\n100:WPA2:\n"
        self.fail(c)

    async def join(self, **body):
        self.net.take({"do": "join", "sealed": wifi.seal("k", dict({"password": None}, **body))})
        for _ in range(400):
            if not self.net.trial:
                return self.net.said
            await asyncio.sleep(0.01)
        self.fail("still joining")

    async def test_scan(self):
        self.net.take({"do": "scan"})
        await asyncio.sleep(0.6)
        self.assertEqual(self.net.about()["found"], [["Home", -50, True], ["a:b", -70, True], ["Guests", -75, False], ["Newest", -80, True]])
        self.assertEqual((self.net.about()["ssid"], self.net.about()["known"]), ("Home", ["Home"]))

    async def test_join(self):
        self.assertEqual(await self.join(ssid="New", password="new password"), "Joined New.")
        self.assertEqual(sorted(c[0] for c in self.con.values()), ["Home", "New"])
        self.assertEqual([c[2] for c in self.con.values() if c[0] == "New"], [1])
        self.assertEqual(self.restarts, ["wifi"])
        self.assertNotIn("new password", str(self.lines))           # never on a command line
        self.assertEqual(await self.join(ssid="Home"), "Joined Home.")
        self.assertEqual(self.up, "a" * 36)

    async def test_going_back(self):
        for ssid, word in (("New", "wrong password"), ("Nowhere", "any password"), ("Guests", "")):
            self.assertIn("Not joined to " + ssid, await self.join(ssid=ssid, password=word))
            self.assertEqual((self.up, list(self.con)), ("a" * 36, ["a" * 36]), ssid)

    async def test_save(self):
        for word in ("first password", "new password"):
            self.net.save("New", word)
            await asyncio.sleep(0.1)
        self.assertEqual(sorted(c[:2] for c in self.con.values()), [["Home", "home password"], ["New", "new password"]])
        self.assertEqual(self.up, "a" * 36)


if __name__ == "__main__":
    unittest.main()
