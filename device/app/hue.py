"""Alexa without an account: the server board answers like a Philips Hue hub.

An Echo on the same network finds it when asked to discover devices. Each board
and group, all of them together, and each pattern, is then a light it can use.

The Echo calls out (SSDP) and reads /description.xml. The rest is the part of
the Hue API that it uses, under /api/<any name>/lights.
"""
import asyncio
import binascii
import json
import math

import alexa
import patterns

ANYONE = "239.255.255.250"
PORT = 1900
# One hub for all the boards, so it stays the same if another becomes the server.
# Each other set of lights has its own.
MAC = "026c69676874"
USER = "xmaslightsxmaslightsxmaslightsxmaslights"
OURS = ("boards", "update")     # /api/<these>/... belong to the web page
HOLD = 6000             # ms to report what was asked, while the boards catch up
POLL = 20               # ms between looks for a search

ABOUT = """<?xml version="1.0" encoding="UTF-8" ?>
<root xmlns="urn:schemas-upnp-org:device-1-0">
<specVersion><major>1</major><minor>0</minor></specVersion>
<URLBase>http://%s:80/</URLBase>
<device>
<deviceType>urn:schemas-upnp-org:device:Basic:1</deviceType>
<friendlyName>X-mass Lights (%s:80)</friendlyName>
<manufacturer>Royal Philips Electronics</manufacturer>
<manufacturerURL>http://www.philips.com</manufacturerURL>
<modelDescription>Philips hue Personal Wireless Lighting</modelDescription>
<modelName>Philips hue bridge 2015</modelName>
<modelNumber>BSB002</modelNumber>
<modelURL>http://www.meethue.com</modelURL>
<serialNumber>%s</serialNumber>
<UDN>uuid:%s</UDN>
<presentationURL>index.html</presentationURL>
</device>
</root>
"""


# -- colours

def _hex(r, g, b):
    return "#%02x%02x%02x" % tuple(max(0, min(255, int(x * 255 + 0.5))) for x in (r, g, b))


def from_hs(hue, sat):
    """Hue 0-65535 and saturation 0-254, at full brightness."""
    h, s = (hue % 65536) / 65536 * 6, min(254, sat) / 254
    out = []
    for at in (0, 2, 4):        # red, green and blue, a third of the way round each
        away = abs((h - at + 3) % 6 - 3)
        out.append(1 - s * (1 - max(0, min(1, 2 - away))))
    return _hex(*out)


def to_hs(text):
    r, g, b = (int(text[i:i + 2], 16) for i in (1, 3, 5))
    top, low = max(r, g, b), min(r, g, b)
    if top == low:
        return 0, 0
    d = top - low
    h = ((g - b) / d) % 6 if top == r else (b - r) / d + 2 if top == g else (r - g) / d + 4
    return int(h / 6 * 65536) % 65536, int(d / top * 254 + 0.5)


def from_xy(x, y):
    y = max(y, 0.01)
    X, Z = x / y, (1 - x - y) / y
    # for the red, green and blue of a Hue bulb, so that red comes out as plain red
    lin = (X * 1.8325 - 0.3840 + Z * -0.3284,
           X * -0.7374 + 1.6540 + Z * 0.0431,
           X * 0.0955 - 0.2149 + Z * 1.0322)
    top = max(lin)
    out = []
    for v in lin:
        v = max(0, v / top)         # full brightness, and screen colours
        out.append(12.92 * v if v <= 0.0031308 else 1.055 * v ** (1 / 2.4) - 0.055)
    return _hex(*out)


def from_ct(mired):
    """White, from the Hue scale: 153 is cold, 500 is warm."""
    t = 10000 / max(100, min(600, mired))
    if t <= 66:
        r = 255
        g = 99.47 * math.log(t) - 161.12
        b = 0 if t <= 19 else 138.52 * math.log(t - 10) - 305.04
    else:
        r = 329.7 * (t - 60) ** -0.1332
        g = 288.12 * (t - 60) ** -0.0755
        b = 255
    return _hex(r / 255, g / 255, b / 255)


def to_bri(percent):
    return max(1, (percent * 254 + 50) // 100)


def to_percent(bri):
    return max(1, min(100, (bri * 100 + 127) // 254))


# -- the hub

def wanted(path):
    """Is this request for the hub, not for our own page?"""
    if path in ("/description.xml", "/api", "/api/"):
        return True
    p = path.split("/")
    return len(p) > 2 and p[1] == "api" and (p[2] == USER or p[2][:4] == "xmas" or len(p) > 3 and p[2] not in OURS)


def names(set_):
    """(MAC, bridge id, UUID) of the hub for this set of lights."""
    mac = MAC
    if set_:
        mac = "026c%08x" % (binascii.crc32(set_.encode()) & 0xFFFFFFFF)
    return mac, (mac[:6] + "fffe" + mac[6:]).upper(), "2f402f80-da50-11e1-9b23-" + mac


def failed(address, kind, text):
    return [{"error": {"type": kind, "address": address, "description": text}}]


class Hue:
    def __init__(self, app):
        self.app = app
        self.status = "ready: ask Alexa to discover devices"
        self.log = []           # the last few things an Echo did, to help find faults
        self.echos = {}         # address -> times it has looked at the lights
        self.web = None
        self._have = None       # (time, lights): two Echos ask for each light in turn
        self._asked = {}        # id -> (time, how it was left)

    def note(self, *what):
        what = " ".join(str(w) for w in what)
        if self.log and self.log[-1].split(" ", 1)[1] == what:
            return              # the same again
        self.log.append("%d %s" % (self.app.ms() // 1000, what))
        del self.log[:-20]

    def about(self):
        now = self.app.ms() // 1000
        return {"status": self.status, "log": self.log, "web": self.web, "now": now,
                "echos": {k: [self.echos[k][0], now - self.echos[k][1]] for k in self.echos},
                "join": self.app.auth.echo_wait()}

    def lights(self):
        """{number: light}. The numbers never change, as an Echo remembers them."""
        rows = alexa.snapshot(self.app)["lights"]
        set_, mine = self.app.fleet.settings(), self.app.cfg["set"]
        everything = set_["alexa_name"]     # not "lights": Alexa takes that as part of the command
        for r in rows:
            if r["id"] == "all":
                r["name"] = everything
            elif r["id"].startswith("group:") and everything.lower() not in r["name"].lower():
                # groups are often named after a room, and Alexa has rooms of its own
                r["name"] += " " + everything.lower()
        used = {r["name"].lower() for r in rows}
        everyone = [r for r in rows if r["id"] != "all" and not r["id"].startswith("group:")]
        for key in patterns.ORDER if set_["alexa_patterns"] else ():
            name = patterns.load(key).NAME.replace("'", "")
            if key == "solid" or name.lower() in used:
                continue        # asking for a colour gives Solid
            lit = [r for r in everyone if r.get("on") and r["pat"] == key]
            if mine:            # the other sets have patterns too
                name = mine.replace("-", " ") + " " + name.lower()
            rows.append({"id": "pattern:" + key, "name": name, "up": True, "on": bool(lit),
                         "bri": lit[0]["bri"] if lit else 60})
        out = {}
        for r in rows:
            # the name counts for "all", so that an Echo sees a new name as a new light
            key = everything if r["id"] == "all" else r["id"]
            if key.startswith("group:"):
                key += everything
            if mine:
                key = mine + "/" + key
            out[str(binascii.crc32(key.encode()) & 0xFFFFFF)] = r
        return out

    def _show(self, number, r):
        state = {"on": bool(r.get("on")), "bri": to_bri(r.get("bri", 60)), "alert": "none",
                 "mode": "homeautomation", "reachable": r["up"]}
        colour = not r["id"].startswith("pattern:")
        if colour:
            h, s = to_hs(r.get("col") or "#ffb060")
            state.update({"hue": h, "sat": s, "effect": "none", "xy": [0.4, 0.4], "ct": 366, "colormode": "hs"})
        asked = self._asked.get(r["id"])
        if asked:
            if self.app.ms() - asked[0] < HOLD:
                state.update(asked[1])
            else:
                del self._asked[r["id"]]
        n = int(number)
        return {"state": state, "type": "Extended color light" if colour else "Dimmable light",
                "name": r["name"], "modelid": "LCT015" if colour else "LWB010",
                "manufacturername": "Philips", "productname": "Hue color lamp" if colour else "Hue white lamp",
                "uniqueid": "00:17:88:01:00:%02x:%02x:%02x-0b" % (n >> 16, n >> 8 & 255, n & 255),
                "swversion": "1.46.13_r26312"}

    def _names(self):
        return names(self.app.cfg["set"])

    def _about(self):
        mac, bridge, _ = self._names()
        return {"name": "X-mass Lights", "datastoreversion": "70", "swversion": "1941132080",
                "apiversion": "1.41.0", "mac": ":".join(mac[i:i + 2] for i in range(0, 12, 2)),
                "bridgeid": bridge, "factorynew": False, "replacesbridgeid": None,
                "modelid": "BSB002", "starterkitid": ""}

    async def _set(self, number, r, body, address):
        new, hold = {}, {}
        for k in ("on", "bri", "hue", "sat", "xy", "ct"):
            if k in body:
                hold[k] = body[k]
        if "on" in body:
            new["on"] = body["on"] is True
        if "bri" in body:
            if body["bri"] < 1:
                new["on"] = hold["on"] = False
            else:
                new["brightness"] = to_percent(body["bri"])
        if r["id"].startswith("pattern:"):
            pass
        elif "xy" in body:
            new["colour"] = from_xy(body["xy"][0], body["xy"][1])
            hold["colormode"] = "xy"
        elif "ct" in body:
            new["colour"] = from_ct(body["ct"])
            hold["colormode"] = "ct"
        elif "hue" in body or "sat" in body:
            h, s = to_hs(r.get("col") or "#ffffff")
            new["colour"] = from_hs(body.get("hue", h), body.get("sat", s))
            hold["colormode"] = "hs"
        if not new:
            return failed(address, 6, "nothing to change")
        if "on" not in new:
            new["on"] = hold["on"] = True
        to = [r["id"]]
        if to[0].startswith("pattern:"):
            key = to[0][8:]
            if new["on"]:
                to, new["pattern"] = ["all"], key
            else:               # turn off only the boards showing it
                to = [b["id"] for b in self.app.fleet.overview()["boards"]
                      if b["online"] and b["state"]["pattern"] == key]
        self.note(r["name"], json.dumps(body)[:100])
        self.app.events.add("Alexa: %s %s" % (r["name"], "off" if new.get("on") is False else
                                              "%d%%" % new["brightness"] if "brightness" in new else
                                              "colour " + new["colour"] if "colour" in new else "on"))
        self._asked[r["id"]] = (self.app.ms(), hold)
        result = []

        async def do():
            try:
                for who in to:
                    await self.app.fleet.tell(who, "state", dict(new))
            except Exception as e:
                result.append(str(e) or repr(e))
        job = asyncio.create_task(do())
        start = self.app.ms()   # an Echo will not wait long for a slow board
        while not job.done() and self.app.ms() - start < 700:
            await asyncio.sleep_ms(20)
        if result:
            self._asked.pop(r["id"], None)
            self.note("not done:", result[0])
            return failed(address, 201, result[0])
        self._have = None
        return [{"success": {"%s/%s" % (address, k): body[k]}} for k in hold if k in body]

    async def handle(self, method, path, body, who=""):
        """(status, kind, answer): text, or something to send as JSON."""
        json_, f = "application/json", self.app.fleet
        if method == "GET":     # they look all the time, so only count those
            if len(self.echos) > 20:
                self.echos = {}
            self.echos[who] = [self.echos.get(who, [0])[0] + 1, self.app.ms() // 1000]
        if not f.is_server() or not f.settings()["alexa"]:
            return 404, json_, {"error": "not here"}
        auth = self.app.auth
        if path == "/description.xml":
            ip = self.app.ip()
            mac, _, uuid = self._names()
            return 200, "text/xml", ABOUT % (ip, ip, mac, uuid)
        p = path.strip("/").split("/")[2:]
        if method == "POST" and not p:
            if not auth.echo_may_join():
                self.note(who, "was not let in")
                return 200, json_, failed("", 101, "link button not pressed")
            self.note(who, "joined")
            return 200, json_, [{"success": {"username": f.settings().get("echo") or USER}}]
        if p == ["config"]:
            return 200, json_, self._about()
        if not auth.echo_known(path.split("/")[2]):
            return 200, json_, failed("/", 1, "unauthorized user")
        if not p or p[0] != "lights":
            if not p and len(path) > 5:
                return 200, json_, {"lights": {n: self._show(n, r) for n, r in self.lights().items()},
                                    "groups": {}, "config": self._about()}
            return 200, json_, {}
        now = self.app.ms()
        if not self._have or now - self._have[0] > 500:
            self._have = now, self.lights()
        have = self._have[1]
        if len(p) == 1:
            self.status = "found by an Echo"
            return 200, json_, {n: self._show(n, r) for n, r in have.items()}
        r = have.get(p[1])
        if not r:
            return 200, json_, failed("/lights/" + p[1], 3, "resource not available")
        if len(p) == 2:
            return 200, json_, self._show(p[1], r)
        address = "/lights/%s/state" % p[1]
        if method == "PUT" and p[2] == "state":
            try:
                return 200, json_, await self._set(p[1], r, body, address)
            except (TypeError, ValueError, IndexError, KeyError):
                return 200, json_, failed(address, 7, "invalid value")
        return 200, json_, failed(address, 4, "method not available")

    # -- being found

    def replies(self, data):
        """What to answer to a search, if anything."""
        try:
            text = data.decode().lower()
        except (ValueError, UnicodeError):
            return []
        if not text.startswith("m-search") or "ssdp:discover" not in text:
            return []
        want = ""
        for line in text.split("\r\n"):
            if line.startswith("st:"):
                want = line[3:].strip()
        _, bridge, uuid = self._names()
        kinds = ("upnp:rootdevice", "urn:schemas-upnp-org:device:basic:1", "uuid:" + uuid)
        if want != "ssdp:all":
            kinds = [k for k in kinds if k == want]
        return ["HTTP/1.1 200 OK\r\nHOST: %s:%d\r\nEXT:\r\nCACHE-CONTROL: max-age=100\r\n"
                "LOCATION: http://%s:80/description.xml\r\nSERVER: Hue/1.0 UPnP/1.0 IpBridge/1.41.0\r\n"
                "hue-bridgeid: %s\r\nST: %s\r\nUSN: uuid:%s%s\r\n\r\n"
                % (ANYONE, PORT, self.app.ip(), bridge, k, uuid, "" if k.startswith("uuid") else "::" + k)
                for k in kinds]

    async def run(self, opener):
        sock, joins = None, 0
        while True:
            net = self.app.net
            if net.joins != joins and net.status == "online":
                # after joining the Wi-Fi again, the group must be joined again
                if sock:
                    sock.close()
                    sock = None
                try:
                    sock, joins = opener(net.ip), net.joins
                except OSError as e:
                    print("hue", repr(e))
                    await asyncio.sleep(10)
            for _ in range(8 if sock else 0):
                try:
                    data, address = sock.recvfrom(600)
                except OSError:
                    break
                if self.app.fleet.is_server() and self.app.ip() and self.app.fleet.settings()["alexa"]:
                    out = self.replies(data)
                    if out:
                        self.note(address[0], "search")
                    for reply in out:
                        try:
                            sock.sendto(reply.encode(), address)
                        except OSError:
                            pass
            await asyncio.sleep_ms(POLL)


def open_socket(ip):
    import socket
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind(("0.0.0.0", PORT))
    a, b = (bytes(int(x) for x in t.split(".")) for t in (ANYONE, ip))
    s.setsockopt(0, getattr(socket, "IP_ADD_MEMBERSHIP", 1024), a + b)
    s.setblocking(False)
    return s
