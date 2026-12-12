import asyncio
import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "tests", "shim"), os.path.join(ROOT, "device", "app"), os.path.join(ROOT, "alexa")]

import pretend  # noqa: E402
import alexa  # noqa: E402
import api  # noqa: E402
import broker  # noqa: E402
import fleet  # noqa: E402
import lambda_function as skill  # noqa: E402
import link  # noqa: E402
import patterns  # noqa: E402
import state  # noqa: E402


class Iot:
    """What the skill sees of AWS IoT."""

    def __init__(self, b):
        self.b = b

    def read(self, topic):
        return self.b.kept.get(topic)

    def send(self, topic, payload):
        self.b.send(topic, payload.encode())


def say(namespace, name, who=None, payload=None, **header):
    d = {"header": dict({"namespace": namespace, "name": name, "payloadVersion": "3", "messageId": "m",
                         "correlationToken": "token"}, **header), "payload": payload or {}}
    if who:
        d["endpoint"] = {"endpointId": who, "scope": {"type": "BearerToken", "token": "x"}, "cookie": {}}
    return skill.lambda_handler({"directive": d}, None)


def values(r):
    return {p["name"]: p["value"] for p in r["context"]["properties"]}


class Colour(unittest.TestCase):
    def test_one_colour_is_shown_and_kept(self):
        s = state.State(None)
        s.change({"colour": "#00FF00"})             # already in Solid's list
        self.assertEqual((s.data["pattern"], s.current()["pick"], len(s.current()["colours"])), ("solid", 3, 8))
        for c in ("#010203", "#040506", "#070809"):
            s.change({"colour": c, "on": True})
            now = s.current()
            self.assertEqual(now["colours"][now["pick"]], c)
        self.assertEqual(len(now["colours"]), 10)
        for bad in ("green", None, 3):
            with self.assertRaises(ValueError):
                s.change({"colour": bad})


class Voice(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.old = fleet.CALL, fleet.GONE, link.WAIT
        fleet.CALL, fleet.GONE, link.WAIT = 150, 700, 0.04
        self.net = pretend.Network()
        self.boards = [pretend.Board(self.net, k + 1, name=n, role="client" if k else "server")
                       for k, n in enumerate(("Tree", "Window", "Stars 2"))]
        for b in self.boards:
            b.start(1797000000)
        self.a = self.boards[0].app
        self.cloud = await broker.Broker().start()
        skill.iot = Iot(self.cloud)

        async def opener(host):
            return await asyncio.open_connection("127.0.0.1", self.cloud.port)
        self.link = alexa.Link(self.a, "x", opener)
        self.task = asyncio.create_task(self.link.run())
        await self.until(lambda: len(self.told().get("lights", ())) == 4 and all(x["up"] for x in self.told()["lights"]))

    async def asyncTearDown(self):
        self.task.cancel()
        for b in self.boards:
            b.stop()
        self.cloud.stop()
        fleet.CALL, fleet.GONE, link.WAIT = self.old

    def told(self):
        return json.loads(self.cloud.kept.get("xmas/state", b"{}"))

    async def until(self, test, seconds=12):
        for _ in range(int(seconds * 50)):
            if test():
                return
            await asyncio.sleep(0.02)
        self.fail("waited too long")

    def now(self, key="pattern"):
        return [b.app.state.current()[key] for b in self.boards]

    async def test_discovery(self):
        await api.handle(self.a, "POST", "/api/groups", [{"name": "Front", "boards": [self.boards[1].id]}])
        await self.until(lambda: len(self.told()["lights"]) == 5)
        r = say("Alexa.Discovery", "Discover")["event"]
        self.assertEqual(r["header"]["name"], "Discover.Response")
        e = r["payload"]["endpoints"]
        self.assertEqual([x["friendlyName"] for x in e], ["Christmas lights", "Front", "Stars 2", "Tree", "Window"])
        modes = [c for c in e[0]["capabilities"] if c["interface"] == "Alexa.ModeController"][0]
        self.assertEqual(len(modes["configuration"]["supportedModes"]), len(patterns.ORDER))
        self.assertLess(len(json.dumps(r)), 100000)

    async def test_commands(self):
        ids = [b.id for b in self.boards]
        r = say("Alexa.ModeController", "SetMode", ids[0], {"mode": "Pattern.candy_cane"}, instance=skill.PATTERN)
        self.assertEqual(values(r)["mode"], "Pattern.candy_cane")
        self.assertEqual(r["event"]["header"]["correlationToken"], "token")
        await self.until(lambda: self.now() == ["candy_cane", "warm_white", "warm_white"])
        r = say("Alexa.ColorController", "SetColor", ids[2], {"color": {"hue": 240, "saturation": 1, "brightness": 1}})
        self.assertEqual(values(r)["color"], {"hue": 240, "saturation": 1, "brightness": 1})
        await self.until(lambda: self.now() == ["candy_cane", "warm_white", "solid"])
        s = self.boards[2].app.state.current()
        self.assertEqual(s["colours"][s["pick"]], "#0000ff")
        say("Alexa.ColorController", "SetColor", "all", {"color": {"hue": 120, "saturation": 1, "brightness": 1}})
        await self.until(lambda: self.now() == ["solid"] * 3)
        for s in (b.app.state.current() for b in self.boards):
            self.assertEqual(s["colours"][s["pick"]], "#00ff00")
        say("Alexa.PowerController", "TurnOff", "all")
        await self.until(lambda: self.now("on") == [False] * 3)
        await self.until(lambda: not any(x["on"] for x in self.told()["lights"]))
        self.assertEqual(values(say("Alexa", "ReportState", "all"))["powerState"], "OFF")
        say("Alexa.BrightnessController", "SetBrightness", ids[1], {"brightness": 40})
        await self.until(lambda: self.now("on") == [False, True, False] and self.now("brightness")[1] == 40)
        await self.until(lambda: [x for x in self.told()["lights"] if x["id"] == ids[1]][0]["bri"] == 40)
        r = say("Alexa.BrightnessController", "AdjustBrightness", ids[1], {"brightnessDelta": -25})
        self.assertEqual(values(r)["brightness"], 15)
        await self.until(lambda: self.now("brightness")[1] == 15)
        r = say("Alexa.ColorTemperatureController", "SetColorTemperature", ids[1], {"colorTemperatureInKelvin": 2700})
        self.assertEqual(values(r)["colorTemperatureInKelvin"], 2700)
        await self.until(lambda: self.now()[1] == "solid")

    async def test_errors(self):
        def kind(*a, **k):
            return say(*a, **k)["event"]["payload"]["type"]
        me = self.boards[0].id
        self.assertEqual(kind("Alexa.PowerController", "TurnOn", "gone"), "NO_SUCH_ENDPOINT")
        self.assertEqual(kind("Alexa.ModeController", "SetMode", me, {"mode": "Pattern.x"}, instance=skill.PATTERN),
                         "INVALID_VALUE")
        self.assertEqual(kind("Alexa.Other", "Do", me), "INVALID_DIRECTIVE")
        self.assertEqual(kind("Alexa.BrightnessController", "SetBrightness", me), "INVALID_DIRECTIVE")
        self.boards[1].stop()
        await self.until(lambda: not [x for x in self.told()["lights"] if x["id"] == self.boards[1].id][0]["up"])
        self.assertEqual(kind("Alexa.PowerController", "TurnOn", self.boards[1].id), "ENDPOINT_UNREACHABLE")
        before = self.a.state.current()
        for junk in (b"", b"{", b"3", b"[]", b'{"to":"all"}', b'{"to":"all","set":3}', b'{"to":3,"set":{"on":true}}',
                     b'{"to":"all","set":{"on":5}}', b'{"to":"nope","set":{"on":true}}', b"\xff\xfe"):
            self.cloud.send("xmas/do", junk)
        await asyncio.sleep(0.5)
        self.assertEqual(self.a.state.current(), before)
        self.assertEqual(self.link.status, "connected")

    async def test_link_lost(self):
        me = self.boards[0].id
        alexa_wait = [c for c in self.cloud.clients.values()][0]
        alexa_wait.close()                      # the internet drops
        await self.until(lambda: self.cloud.kept["xmas/online/" + me] == b"0")
        r = say("Alexa.PowerController", "TurnOn", me)
        self.assertEqual(r["event"]["payload"]["type"], "BRIDGE_UNREACHABLE")
        self.assertEqual(values(say("Alexa", "ReportState", me))["connectivity"], {"value": "UNREACHABLE"})
        await api.handle(self.a, "POST", "/api/boards/all/state", {"pattern": "snow"})
        self.assertEqual(self.now(), ["snow"] * 3)      # the web page does not mind
        await self.until(lambda: self.cloud.kept["xmas/online/" + me] == b"1", 20)
        await self.until(lambda: self.told()["lights"][0]["pat"] == "snow")

    async def test_only_the_server_connects(self):
        self.boards[1].app.fleet.promote()
        await self.until(lambda: not self.a.fleet.is_server())
        await self.until(lambda: self.link.status == "standing by")
        self.assertEqual(self.cloud.kept["xmas/online/" + self.boards[0].id], b"0")


class Never(unittest.TestCase):
    def test_before_the_lights_have_connected(self):
        skill.iot = Iot(broker.Broker())
        self.assertEqual(say("Alexa.Discovery", "Discover")["event"]["payload"], {"endpoints": []})
        self.assertEqual(say("Alexa.PowerController", "TurnOn", "x")["event"]["payload"]["type"], "BRIDGE_UNREACHABLE")
        r = say("Alexa.Authorization", "AcceptGrant", payload={"grant": {}, "grantee": {}})
        self.assertEqual(r["event"]["header"]["name"], "AcceptGrant.Response")


if __name__ == "__main__":
    unittest.main()
