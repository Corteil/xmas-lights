"""The X-mass Lights skill for Alexa: runs on AWS Lambda.

It reads what the lights are doing from AWS IoT, where the server board keeps it
up to date, and sends commands back the same way.
"""
import colorsys
import json
import time
import uuid

TEMPERATURES = ((2400, "#ffb450"), (3000, "#ffbe6e"), (4500, "#ffdcb4"), (6000, "#fff0e1"), (99999, "#f0f5ff"))
PATTERN = "Lights.Pattern"


class Problem(Exception):
    def __init__(self, kind, text):
        super().__init__(text)
        self.kind = kind


class Iot:
    def __init__(self):
        import boto3
        self.client = boto3.client("iot-data")

    def read(self, topic):
        try:
            return self.client.get_retained_message(topic=topic)["payload"]
        except self.client.exceptions.ResourceNotFoundException:
            return None

    def send(self, topic, payload):
        self.client.publish(topic=topic, qos=0, payload=payload)


iot = None


def lights():
    """(state, whether the server board is connected)"""
    raw = iot.read("xmas/state")
    if not raw:
        raise Problem("BRIDGE_UNREACHABLE", "The lights have never connected")
    state = json.loads(raw)
    return state, iot.read("xmas/online/" + state["by"]) == b"1"


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def capability(name, *properties, **more):
    out = {"type": "AlexaInterface", "interface": name, "version": "3"}
    if properties:
        out["properties"] = {"supported": [{"name": p} for p in properties],
                             "proactivelyReported": False, "retrievable": True}
    out.update(more)
    return out


def words(text):
    return {"friendlyNames": [{"@type": "text", "value": {"text": text, "locale": loc}}
                              for loc in ("en-GB", "en-US")]}


def spoken(name):
    return name.replace("'", "")


def endpoint(light, patterns):
    return {
        "endpointId": light["id"], "manufacturerName": "X-mass Lights",
        "friendlyName": light["name"], "description": "X-mass Lights " + light["name"],
        "displayCategories": ["LIGHT"], "cookie": {},
        "capabilities": [
            capability("Alexa"),
            capability("Alexa.PowerController", "powerState"),
            capability("Alexa.BrightnessController", "brightness"),
            capability("Alexa.ColorController", "color"),
            capability("Alexa.ColorTemperatureController", "colorTemperatureInKelvin"),
            capability("Alexa.ModeController", "mode", instance=PATTERN,
                       capabilityResources=words("pattern"),
                       configuration={"ordered": False, "supportedModes": [
                           {"value": "Pattern." + key, "modeResources": words(spoken(name))}
                           for key, name in patterns]}),
            capability("Alexa.EndpointHealth", "connectivity"),
        ]}


def prop(namespace, name, value, **more):
    return dict({"namespace": namespace, "name": name, "value": value,
                 "timeOfSample": now(), "uncertaintyInMilliseconds": 5000}, **more)


def properties(light, kelvin=None):
    up = bool(light.get("up"))
    out = [prop("Alexa.EndpointHealth", "connectivity", {"value": "OK" if up else "UNREACHABLE"})]
    if "on" in light:
        out += [prop("Alexa.PowerController", "powerState", "ON" if light["on"] else "OFF"),
                prop("Alexa.BrightnessController", "brightness", light["bri"]),
                prop("Alexa.ModeController", "mode", "Pattern." + light["pat"], instance=PATTERN)]
        if kelvin:
            out.append(prop("Alexa.ColorTemperatureController", "colorTemperatureInKelvin", kelvin))
        elif light.get("col"):
            r, g, b = (int(light["col"][i:i + 2], 16) / 255 for i in (1, 3, 5))
            h, s, v = colorsys.rgb_to_hsv(r, g, b)
            out.append(prop("Alexa.ColorController", "color", {
                "hue": round(h * 360, 1) % 360, "saturation": round(s, 4), "brightness": round(v, 4)}))
    return out


def change(namespace, name, payload, instance, light, patterns):
    """(what to tell the board, colour temperature if one was set)"""
    if namespace == "Alexa.PowerController" and name in ("TurnOn", "TurnOff"):
        return {"on": name == "TurnOn"}, None
    if namespace == "Alexa.BrightnessController":
        if name == "SetBrightness":
            v = payload["brightness"]
        elif name == "AdjustBrightness":
            v = light["bri"] + payload["brightnessDelta"]
        else:
            raise Problem("INVALID_DIRECTIVE", "Unknown: " + name)
        v = max(0, min(100, int(v)))
        return ({"on": True, "brightness": v} if v else {"on": False}), None
    if namespace == "Alexa.ColorController" and name == "SetColor":
        c = payload["color"]
        rgb = colorsys.hsv_to_rgb(c["hue"] / 360, c["saturation"], c["brightness"])
        return {"on": True, "colour": "#%02x%02x%02x" % tuple(round(x * 255) for x in rgb)}, None
    if namespace == "Alexa.ColorTemperatureController" and name == "SetColorTemperature":
        k = payload["colorTemperatureInKelvin"]
        return {"on": True, "colour": next(c for top, c in TEMPERATURES if k <= top)}, k
    if namespace == "Alexa.ModeController" and name == "SetMode" and instance == PATTERN:
        key = payload["mode"].partition(".")[2]
        if key not in [p[0] for p in patterns]:
            raise Problem("INVALID_VALUE", "No such pattern")
        return {"on": True, "pattern": key}, None
    raise Problem("INVALID_DIRECTIVE", "Unknown: %s %s" % (namespace, name))


def answer(namespace, name, directive, payload=None, context=None):
    header = {"namespace": namespace, "name": name, "payloadVersion": "3", "messageId": str(uuid.uuid4())}
    asked = directive["header"]
    if "correlationToken" in asked:
        header["correlationToken"] = asked["correlationToken"]
    out = {"event": {"header": header, "payload": payload or {}}}
    if "endpoint" in directive:
        out["event"]["endpoint"] = {"endpointId": directive["endpoint"]["endpointId"]}
    if context is not None:
        out["context"] = {"properties": context}
    return out


def handle(directive):
    head = directive["header"]
    namespace, name = head["namespace"], head["name"]
    if namespace == "Alexa.Authorization":
        return answer(namespace, "AcceptGrant.Response", directive)
    if namespace == "Alexa.Discovery":
        try:
            found = [endpoint(x, lights()[0]["patterns"]) for x in lights()[0]["lights"]]
        except Problem:
            found = []
        return answer(namespace, "Discover.Response", directive, {"endpoints": found})
    state, connected = lights()
    light = next((x for x in state["lights"] if x["id"] == directive["endpoint"]["endpointId"]), None)
    if light is None:
        raise Problem("NO_SUCH_ENDPOINT", "Those lights are no longer there")
    if namespace == "Alexa" and name == "ReportState":
        return answer("Alexa", "StateReport", directive, context=properties(dict(light, up=light["up"] and connected)))
    if not connected:
        raise Problem("BRIDGE_UNREACHABLE", "The lights are not connected to the internet")
    if not light["up"]:
        raise Problem("ENDPOINT_UNREACHABLE", "Those lights are off at the plug")
    new, kelvin = change(namespace, name, directive.get("payload", {}), head.get("instance"), light, state["patterns"])
    iot.send("xmas/do", json.dumps({"to": light["id"], "set": new}))
    light = dict(light, on=new["on"], bri=new.get("brightness", light["bri"]), pat=new.get("pattern", light["pat"]))
    if "colour" in new:
        light.update(pat="solid", col=new["colour"])
    return answer("Alexa", "Response", directive, context=properties(light, kelvin))


def lambda_handler(event, context):
    global iot
    iot = iot or Iot()
    directive = event["directive"]
    try:
        return handle(directive)
    except Problem as e:
        kind, text = e.kind, str(e)
    except (KeyError, TypeError, ValueError) as e:
        print("bad directive", directive.get("header"), repr(e))
        kind, text = "INVALID_DIRECTIVE", "That was not understood"
    return answer("Alexa", "ErrorResponse", directive, {"type": kind, "message": text})
