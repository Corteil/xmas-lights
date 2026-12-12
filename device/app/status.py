"""The onboard light shows the network status.

RGB on the 2350 W. The Stick has one colour, on the Wi-Fi chip, so it blinks.
"""
import asyncio

# status: (colour, style, blinks on the Stick)
LOOKS = {
    "joining": ((0, 0, 255), "pulse", "fast"),
    "no_wifi": ((255, 0, 0), "blink", 1),
    "bad_password": ((255, 0, 0), "on", 2),
    "no_server": ((255, 90, 0), "on", 3),
    "client": ((0, 255, 0), "on", "on"),
    "server": ((0, 160, 160), "on", "wink"),
    "update": ((150, 0, 255), "pulse", "faster"),
    "identify": ((255, 255, 255), "flash", "faster"),       # in step with the string
}
GOOD = ("client", "server")
SLEEP_AFTER = 60000


def level(style, ms):
    """0-255 for a style at a time."""
    if style == "pulse":
        p = ms % 1000
        return 40 + (p if p < 500 else 1000 - p) * 215 // 500
    if style == "flash":
        return 255 if ms % 500 < 250 else 0
    if style == "blink":
        return 255 if ms % 1600 < 500 else 0
    return 255


def stick(code, ms):
    """Is the Stick's light on?"""
    if code == "on":
        return True
    if code == "wink":
        return ms % 3000 > 150
    if code == "fast":
        return ms % 300 < 150
    if code == "faster":
        return ms % 120 < 60
    ms %= 2000
    return ms < code * 400 and ms % 400 < 200


def light(status, ms, steady_ms, cfg):
    """(colour after dimming, Stick on or off)"""
    colour, style, code = LOOKS[status]
    if status == "identify":            # bright, even if the light is turned down or off
        return tuple(c * level(style, ms) // 255 for c in colour), stick(code, ms)
    if status in GOOD and cfg["status_sleep"] and steady_ms > SLEEP_AFTER:
        return (0, 0, 0), False
    dim = level(style, ms) * cfg["status_light"]
    if status not in GOOD:
        dim = max(dim, level(style, ms) * 15)      # faults always show
    return tuple(c * dim // 25500 for c in colour), bool(cfg["status_light"] or status not in GOOD) and stick(code, ms)


async def run(get_status, get_cfg, is_rgb):
    from time import ticks_diff, ticks_ms
    if is_rgb:
        from pimoroni import RGBLED
        led = RGBLED("LED_R", "LED_G", "LED_B")
    else:
        from machine import Pin
        led = Pin("LED", Pin.OUT)
    was, last, ms, steady, before = None, None, 0, 0, ticks_ms()
    while True:
        now = ticks_ms()
        step = ticks_diff(now, before)
        before = now
        ms = (ms + step) % 600000
        status = get_status()
        steady = 0 if status != was else min(steady + step, SLEEP_AFTER + 1000)
        was = status
        colour, on = light(status, ms, steady, get_cfg())
        show = colour if is_rgb else on
        if show != last:
            last = show
            if is_rgb:
                led.set_rgb(*colour)
            else:
                led.value(on)
        await asyncio.sleep_ms(40 if is_rgb else 60)
