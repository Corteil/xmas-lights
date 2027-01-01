"""The lights app: animation, Wi-Fi, web page and status light."""
import asyncio
import gc
import os
import time

try:
    from machine import WDT
    # Loading takes a slow board about as long as the watchdog allows for all of
    # it, so tell it after each part that we are getting on.
    loading = WDT(timeout=8300).feed
except ImportError:             # not a board
    def loading():
        pass

import board
loading()
import fleet
loading()
import fx
loading()
import leds
loading()
import patterns
loading()
import schedule
loading()
import state
loading()
import update
loading()
import web
loading()
if not board.small():
    import answers
    loading()
    import auth
    import events
    loading()
    import hue
    loading()
    import server
    loading()

VERSION = "0.9.27"
FRAME_MS = 25
SAVE_AFTER = 5000
FIND_FOR = 60000
IDENTIFY_FOR = 4000
HERE = __file__.rsplit("/", 1)[0]


class Nothing:
    """In place of the list of events: only the server's is ever seen."""

    def add(self, text):
        pass

    def tick(self):
        pass


class App:
    def __init__(self, sock, root="", ident=None, key=""):
        self.root = root
        self.id = ident or board.board_id()
        self.cfg = board.load(root + board.CONFIG)
        self.full = None if board.small() else answers.answer       # can it be the server?
        if not self.full:
            self.cfg["role"] = "client"
        self.state = state.State(root + "/state.json")
        self.leds = leds.Leds(self.cfg["leds"], self.cfg["order"],
                              self.cfg["kind"], self.cfg["limit_ma"])
        self.net = None
        self.draw = None
        self.up_ms = 0              # time of this frame
        self._last = time.ticks_ms()
        self._offset = 0            # from this board's time to the shared clock
        self._offset_goal = 0
        self.frames = 0
        self.lamps = {}             # on a Raspberry Pi: which LEDs it has, and could have
        self.rest = 0               # after each frame, wait at least this many times what it took
        self.slowest = 0
        self._save_state = 0        # up_ms when a save is due, or 0
        self._find = None
        self._find_until = 0
        self._test = None           # 0 red, 1 green, 2 blue
        self._test_until = 0
        self._identify_until = 0
        self.fleet = (server.Server if self.full else fleet.Fleet)(self, sock, root)
        self.events = events.Events(self) if self.full else Nothing()
        self.why = ""               # for the last start: see board.read_why
        self.change_lamps = None    # set on a Raspberry Pi, which can have several kinds of LEDs
        self.power_off = None       # set on a Raspberry Pi, which must be shut down before unplugging
        if self.full:
            self.auth = auth.Auth(self)
            self.alexa = None           # the link, if this board has the keys for one
            self.hue = hue.Hue(self)    # or Alexa on the same network, with no account
        self._utc = None            # (seconds since 1970, our ms then, how good)
        self.updater = update.Updater(self, key, root)
        self.runner = schedule.Runner(self, root + "/running.json")

    # -- called by the API and the fleet

    def ip(self):
        return self.net.ip if self.net else None

    def report(self):
        """All about this board, for the server and the web page."""
        out = {k: self.cfg[k] for k in ("name", "role", "set", "leds", "order", "string", "spacing_mm", "matrix", "limit_ma",
                                        "status_light", "status_sleep")}
        out["state"] = self.state.current()
        out["info"] = self.info()
        return out

    def ms(self):
        """Time since starting, right now rather than at the last frame."""
        return self.up_ms + time.ticks_diff(time.ticks_ms(), self._last)

    def clock(self):
        return self.ms() + self._offset

    def set_clock(self, offset):
        self._offset_goal = offset
        if abs(offset - self._offset) > 300:
            self._offset = offset

    def utc(self):
        """Seconds since 1970, or None if the time is not known yet."""
        if self._utc is None:
            return None
        return self._utc[0] + (self.ms() - self._utc[1]) // 1000

    def set_utc(self, seconds, rank):
        """rank: 0 from the internet, 1 from the server, 2 from a phone.

        A worse source is only used until a better one has been heard.
        """
        if self._utc is None or rank <= self._utc[2]:
            self._utc = (seconds, self.ms(), rank)

    def time_from(self):
        return ("internet", "server", "phone")[self._utc[2]] if self._utc else None

    def version(self):
        return VERSION

    def restart(self, why):
        board.write_why(why, self.root + "/why")
        getattr(self.net, "leave", int)()
        self.updater.reset()

    def restart_soon(self, why="asked"):
        if self.updater.busy or self.updater.trial:
            raise ValueError("an update is going on: try again in a few minutes")

        async def go():
            await asyncio.sleep_ms(1000)        # let the answer go out
            self.restart(why)
        self.state.save()
        asyncio.create_task(go())

    def shut_down_soon(self):
        if not self.power_off:
            raise ValueError("only a Raspberry Pi shuts down: a board can just be unplugged")
        if self.updater.busy or self.updater.trial:
            raise ValueError("an update is going on: try again in a few minutes")

        async def go():
            await asyncio.sleep_ms(1000)        # let the answer go out
            self.power_off()
        self.state.save()
        asyncio.create_task(go())

    async def schedules(self):
        while True:
            self.runner.tick()
            self.events.tick()
            await asyncio.sleep_ms(1000)

    def set_role(self, role, term):
        changed = role != self.cfg["role"]
        self.cfg = dict(self.cfg, role=role, term=term)
        board.save(self.cfg, self.root + board.CONFIG)
        if changed and self.net:
            self.net.rename(self.hostname())

    def hostname(self):
        return self.fleet.settings()["host"] if self.cfg["role"] == "server" else self.id

    def info(self):
        out = {
            "board": board.model(),
            "version": VERSION, "slot": self.updater.slot,
            "trial": self.updater.trial, "failed": self.updater.failed, "uptime": self.up_ms // 1000,
            "why": self.why,
            "ip": self.ip(),
            "signal": self.net.rssi() if self.net else None,
            "ssid": getattr(self.net, "ssid", None),
            "joins": self.net.joins if self.net else 0,
            "alexa": (self.alexa or self.hue).status if self.fleet.is_server() else None,
            "memory": gc.mem_free(), "ma": self.leds.ma, "most_leds": leds.MOST,
            "slowest_ms": self.slowest, "clock": self.clock(),
            "first_led": "%02x%02x%02x" % tuple(self.leds.buf[:3]),
        }
        out.update(self.lamps)
        return out

    def state_changed(self):
        self.draw = None
        self._save_state = self.up_ms + SAVE_AFTER

    def change_config(self, new):
        cfg = state.check_config(self.cfg, new)
        board.save(cfg, self.root + board.CONFIG)
        self.cfg = cfg
        self.leds.setup(cfg["leds"], cfg["order"], cfg["limit_ma"])
        self.draw = None

    def identify(self):
        self._identify_until = self.up_ms + IDENTIFY_FOR

    def find(self, led):
        """Light LED number `led` (from 1) to find the end of the string."""
        self._find = None if led is None else max(1, min(leds.MOST, led))
        self._find_until = self.up_ms + FIND_FOR

    def test(self, colour):
        """Light the whole string red (0), green (1) or blue (2), to check the order.
        3 shows a panel's top row and left column."""
        if colour == 3 and not self.panel():
            raise ValueError("this board has no panel")
        self._test = colour
        self._test_until = self.up_ms + FIND_FOR

    def panel(self):
        """The LEDs in rows and columns, or None for a string."""
        m = self.cfg.get("matrix")
        if not m or m["w"] * m["h"] != self.leds.n:
            return None
        import panel                # not in the Stick's memory unless it has one
        return panel.Panel(m)

    # -- the animation

    def frame(self):
        L = self.leds
        if self._find and self.up_ms < self._find_until:
            # One bright LED, past the set count if need be.
            keep, L.n = L.n, leds.MOST
            fx.fill(L.buf, L.n, 0, 0, 0)
            o = (self._find - 1) * 3
            L.buf[o] = L.buf[o + 1] = L.buf[o + 2] = 200
            fx.output(L.buf, L.wire, leds.GAMMA, L.n, leds.FULL, L._order)
            L._strip.update()
            L.n = keep
            return
        if self._find:              # time is up, or the app let go
            self._find = None
            L.setup(self.cfg["leds"], self.cfg["order"], self.cfg["limit_ma"])
        if self._test is not None and self.up_ms < self._test_until:
            p = self.panel() if self._test == 3 else None
            if p:
                p.show(L.buf)
            else:
                fx.fill(L.buf, L.n, *[255 if i == self._test else 0 for i in range(3)])
            L.show(60)
            return
        if self.up_ms < self._identify_until:
            on = (self._identify_until - self.up_ms) // 250 & 1
            v = 255 if on else 0
            fx.fill(L.buf, L.n, v, v, v)
            L.show(60)
            return
        if not self.state.data["on"]:
            L.off()
            return
        if self.draw is None:
            self.draw = self.state.make(L.n, self.cfg["spacing_mm"], self.panel())
            now = self.state.current()
            fixed = patterns.speed_of(patterns.load(now["pattern"]), now.get("choice")) is None
            self.factor = 256 if fixed else patterns.speed_factor(now["speed"])
        self.draw(L.buf, patterns.scaled(self.clock(), self.factor))
        L.show(self.state.data["brightness"])

    async def lights(self, feed):
        while True:
            now = time.ticks_ms()
            self.up_ms += time.ticks_diff(now, self._last)
            self._last = now
            # ease towards the shared clock, so a correction never shows
            self._offset += max(-2, min(2, self._offset_goal - self._offset))
            if self._find is None and self._find_until:
                self._find_until = 0
                self.leds.setup(self.cfg["leds"], self.cfg["order"], self.cfg["limit_ma"])
            try:
                self.frame()
            except Exception as e:
                # A bad pattern must not stop the board: go back to plain lights.
                print("pattern", self.state.data["pattern"], repr(e))
                self.state.data["pattern"] = "warm_white"
                self.state.looks.pop("warm_white", None)
                self.draw = None
            self.frames += 1
            if self.frames > 100:       # drawing only, not the odd save to flash
                self.slowest = max(self.slowest, time.ticks_diff(time.ticks_ms(), now))
            if self._save_state and self.up_ms >= self._save_state:
                self._save_state = 0
                try:
                    self.state.save()
                except OSError as e:
                    print("save", repr(e))
            feed()
            took = time.ticks_diff(time.ticks_ms(), now)
            await asyncio.sleep_ms(max(1, FRAME_MS - took, took * self.rest))

    def status(self):
        if self.up_ms < self._identify_until:
            return "identify"
        if self.updater.busy:
            return "update"
        if not self.net or self.net.status != "online":
            return self.net.status if self.net else "joining"
        return self.fleet.status()


async def main():
    import machine
    wdt = machine.WDT(timeout=8000)
    import link
    import net
    wdt.feed()
    import secrets
    import status
    wdt.feed()
    app = App(link.open_socket(), key=getattr(secrets, "UPDATE_KEY", ""))
    app.updater.reset = machine.reset
    app.updater.running(HERE[-1])
    app.why = board.read_why() or ("update" if app.updater.trial else board.reset_cause())
    app.events.add("%s started%s" % (app.cfg["name"] or app.id, fleet.WHY.get(app.why, "")))
    if board.button_held():
        app.fleet.promote()
    app.net = net.Net(app.hostname(), app)
    print(app.id, app.cfg["name"], "version", VERSION)
    asyncio.create_task(app.lights(wdt.feed))
    asyncio.create_task(status.run(app.status, lambda: app.cfg, board.is_2350()))
    asyncio.create_task(app.net.run(secrets.WIFI_SSID, secrets.WIFI_PASSWORD))
    for key in patterns.ORDER:      # ready for the pattern list, a bit at a time
        patterns.load(key)
        await asyncio.sleep_ms(30)
    asyncio.create_task(app.fleet.run())
    asyncio.create_task(app.schedules())
    if app.full:
        import timesync
        asyncio.create_task(timesync.run(app))
        import cheer
        asyncio.create_task(cheer.run(app))
        asyncio.create_task(app.hue.run(hue.open_socket))
    listening = await web.start(app, HERE + "/www")
    asyncio.create_task(app.updater.run(lambda: app.net.status == "online"))
    if app.full:
        try:
            os.stat("/alexa.json")
            import alexa
            asyncio.create_task(alexa.run(app))
        except OSError:
            pass                    # not set up on this board
    while True:
        gc.collect()
        await asyncio.sleep(10)


def run():
    def broken(loop, context):
        # A part of the app has died: say why, then restart.
        import machine
        import sys
        with open("/error.txt", "w") as f:
            sys.print_exception(context["exception"], f)
        sys.print_exception(context["exception"])
        board.write_why("error")
        machine.reset()
    loop = asyncio.get_event_loop()
    loop.set_exception_handler(broken)
    loop.run_until_complete(main())
