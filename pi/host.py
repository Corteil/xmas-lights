"""Runs the lights app on a Raspberry Pi, in place of a Plasma board.

The app is the same one the boards have. This stands in for what MicroPython
and the board give it: the clock, the LEDs (hats.py), the network, and the
watchdog (systemd's).
"""
import asyncio
import builtins
import gc
import json
import os
import signal
import socket
import subprocess
import sys
import time
import traceback
import types

NTP_DONE = "/run/systemd/timesync/synchronized"


# -- MicroPython's extras

def _micropython():
    m = types.ModuleType("micropython")
    m.viper = m.native = lambda f: f
    m.const = lambda x: x
    sys.modules["micropython"] = m
    builtins.ptr8 = builtins.ptr16 = None       # only used as type names
    time.ticks_ms = lambda: time.monotonic_ns() // 1000000
    time.ticks_diff = lambda a, b: a - b
    asyncio.sleep_ms = lambda ms: asyncio.sleep(ms / 1000)
    gc.mem_free = free_memory


def _line(path, start):
    try:
        with open(path) as f:
            for line in f:
                if line.strip().startswith(start):
                    return line.split()
    except OSError:
        pass
    return None


def free_memory():
    found = _line("/proc/meminfo", "MemAvailable")
    return int(found[1]) * 1024 if found else 0


def model():
    try:
        with open("/proc/device-tree/model") as f:
            return f.read().strip("\0\n").split(" Rev")[0]
    except OSError:
        return "Raspberry Pi"


def ident():
    found = _line("/proc/cpuinfo", "Serial")
    return "pi-" + (found[-1] if found else socket.gethostname())[-6:]


# -- the network, which the system looks after

class Net:
    def __init__(self, hostname):
        self.hostname = hostname
        self.status, self.ip, self.joins, self.address = "joining", None, 0, None
        self._name = None           # the program that gives out the .local name
        self._told = None

    def rename(self, hostname):
        self.hostname = hostname

    def rssi(self):
        try:
            with open("/proc/net/wireless") as f:
                rows = f.read().splitlines()[2:]
            return int(float(rows[0].split()[3])) if rows else None     # None on a cable
        except (OSError, ValueError, IndexError):
            return None

    def look(self):
        """Our address: the one the system would use to reach the internet. Sends nothing."""
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect(("192.0.2.1", 9))
            ip = s.getsockname()[0]
        except OSError:
            ip = None
        finally:
            s.close()
        if ip != self.ip:
            self.ip = ip
            if ip:
                self.joins += 1
                self._no_power_saving()
                print("online", ip, flush=True)
        self.status = "online" if ip else "no_wifi"

    def _no_power_saving(self):
        try:                        # it can add a tenth of a second or more
            subprocess.run(["iw", "dev", "wlan0", "set", "power_save", "off"],
                           timeout=5, capture_output=True)
        except (OSError, subprocess.SubprocessError):
            pass

    def publish(self):
        """Keep hostname.local pointing here. Tries again if another board still has it."""
        want = (self.hostname, self.ip) if self.ip else None
        running = self._name is not None and self._name.poll() is None
        if want == self._told and (running or not want):
            return
        self.close()
        self._told = want
        if want:
            try:
                self._name = subprocess.Popen(
                    ["avahi-publish", "-a", "-R", self.hostname + ".local", self.ip],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except OSError:
                pass

    async def check_name(self):
        """Is the name really given out? If the Wi-Fi has only just come back, the
        program above can run for ever without doing so."""
        told = self._told
        if not told:
            return
        try:
            r = await asyncio.to_thread(subprocess.run, ["avahi-resolve", "-4", "-n", told[0] + ".local"],
                                        capture_output=True, text=True, timeout=15)
        except (OSError, subprocess.SubprocessError):
            return
        if told == self._told and told[1] not in r.stdout.split():
            print("the name", told[0], "was not given out: trying again", flush=True)
            self.close()
            self._told = None

    def close(self):
        if self._name and self._name.poll() is None:
            self._name.terminate()
            self._name.wait()
        self._name = None

    async def run(self):
        k = 0
        while True:
            self.look()
            if k % 5 == 0:
                self.publish()
            if k % 30 == 14:
                await self.check_name()
            k += 1
            await asyncio.sleep(2)


class Watchdog:
    """systemd restarts us if this is not fed."""

    def __init__(self):
        self.to = os.environ.get("NOTIFY_SOCKET")
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) if self.to else None
        self.last = 0

    def say(self, text):
        if self.sock:
            try:
                self.sock.sendto(text.encode(), self.to.replace("@", "\0", 1))
            except OSError:
                pass

    def feed(self):
        if time.monotonic() - self.last > 2:
            self.last = time.monotonic()
            self.say("WATCHDOG=1")


async def clock(app):
    """The system keeps the time. Use it once it has been set from the internet."""
    while True:
        good = os.path.exists(NTP_DONE)
        if good:
            app.set_utc(int(time.time()), 0)
        await asyncio.sleep(600 if good else 5)


# -- starting

kind = "hat"


def prepare(driver=None, root=None):
    """Call before anything in the app is imported."""
    global kind
    import hats
    kind, most = hats.chosen(root or os.environ.get("XMAS_ROOT", "/var/lib/xmas-lights"))
    idle, channel = hats.KINDS[kind][2:]
    driver = driver or hats.driver(kind)
    _micropython()
    sys.modules["plasma"] = types.SimpleNamespace(WS2812=driver)
    import board
    import leds
    leds.MOST, leds.IDLE_MA, leds.CHANNEL_MA = most, idle, channel
    if kind == "string":
        leds.MOST_MA = 100000       # it has a supply of its own
    board.board_id = ident
    board.is_2350 = lambda: False
    board.model = model


def wait_for_messages(link):
    """The boards look for messages 100 times a second, which would keep a Pi Zero
    busy with nothing to do. Here the system can say when there is one."""
    look = link.run

    async def run():
        come = asyncio.Event()
        try:
            asyncio.get_running_loop().add_reader(link.sock.fileno(), come.set)
        except (AttributeError, OSError, ValueError, TypeError):
            return await look()                 # a pretend one, in the tests
        while True:
            await come.wait()
            come.clear()                        # and again at once if some are left
            for _ in range(8):
                try:
                    data, address = link.sock.recvfrom(1472)
                except OSError:
                    break
                link.take(data, address)
    link.run = run


async def main(root, slot, key, port=80, ssdp=True):
    import app as lights
    import fleet
    import hue
    import link
    import cheer
    import patterns
    import web
    web.KEEP = 40                   # a Pi has no shortage of connections
    wdt = Watchdog()
    app = lights.App(link.open_socket(), root, key=key)
    if os.cpu_count() == 1:         # a Zero or Pi 1: leave half of it for the page and the boards
        app.rest = 1
    app.updater.reset = lambda: stop(app, 0)
    app.power_off = lambda: power_off(app)
    lamps(app, root)
    app.updater.running(slot)
    import board
    import events
    app.events = events.Events(app, 100, root + "/events.json")
    app.why = board.read_why(root + "/why") or ("update" if app.updater.trial else
                                                    "power" if time.monotonic() < 180 else "froze")
    app.events.add("%s started%s" % (app.cfg["name"] or app.id, fleet.WHY.get(app.why, "")))
    import debuglog
    app.log = debuglog.Log(root + "/log")
    app.log.add("event", "%s %s version %s started (%s), process %d" % (
        app.id, app.cfg["name"], lights.VERSION, app.why, os.getpid()))
    listen = debuglog.attach(app, app.log, os.path.join(os.path.dirname(os.path.abspath(__file__)), "log.html"))
    wait_for_messages(app.fleet.link)
    hue.POLL = 200                  # an Echo waits a second or more
    if kind == "none":
        lights.FRAME_MS = 250       # nothing to see, but it feeds the watchdog
    import updates
    releases = updates.attach(app, root, port)
    share_cli(root, slot)
    import piwifi
    app.net = piwifi.Net(app.hostname(), app)
    app.net.look()
    print(app.id, app.cfg["name"], "version", lights.VERSION, flush=True)
    for s in (signal.SIGTERM, signal.SIGINT):
        asyncio.get_running_loop().add_signal_handler(s, asked, app)
    for name in patterns.ORDER:
        patterns.load(name)
    await web.start(app, root + "/app_" + slot + "/www", port)
    jobs = [listen, releases, app.lights(wdt.feed), app.net.run(), app.fleet.run(), app.schedules(), clock(app),
            app.updater.run(lambda: app.net.status == "online"), cheer.run(app)]
    if ssdp:
        jobs.append(app.hue.run(hue.open_socket))
    wdt.say("READY=1")
    try:
        await asyncio.gather(*jobs)     # these never end: if one fails, start again
    except Exception:
        with open(root + "/error.txt", "w") as f:
            traceback.print_exc(file=f)
        traceback.print_exc()
        board.write_why("error", root + "/why")
        stop(app, 1)


def lamps(app, root):
    """Which LEDs, and changing them from the page."""
    import board
    import hats
    import leds
    app.lamps = {"kind": kind, "kinds": hats.ready(model(), None if hats.fault else kind), "most_ma": leds.MOST_MA}
    if hats.fault:
        app.lamps["fault"] = hats.fault[:100]

    def change(data):
        if data["kind"] in hats.KINDS and data["kind"] not in app.lamps["kinds"]:
            raise ValueError("this Pi is not set up for those LEDs: run the installer on it again")
        if app.updater.busy or app.updater.trial:
            raise ValueError("an update is going on: try again in a few minutes")
        # only saved: the LEDs there are now stay as they are until the restart
        board.save(hats.change(root, app.cfg, data["kind"], data["count"]), root + board.CONFIG)
        app.restart_soon()
    app.change_lamps = change


def share_cli(root, slot):
    """The xmas command that came with this version, where /usr/local/bin/xmas looks for it.

    The app's own folder is for root only; systemd makes /run/xmas-lights for us.
    """
    try:
        with open(root + "/app_" + slot + "/pi/xmas", "rb") as f:
            data = f.read()
        out = os.environ.get("RUNTIME_DIRECTORY", "/run/xmas-lights") + "/xmas"
        with open(out + ".new", "wb") as f:
            f.write(data)
        os.chmod(out + ".new", 0o644)
        os.replace(out + ".new", out)
    except OSError:
        pass                # set up before 0.9.22: setup_pi.py's copy is used


def asked(app):
    """The system wants us to stop: not a fault, so say so at the next start."""
    import board
    if not os.path.exists(app.root + "/why"):
        board.write_why("asked", app.root + "/why")
    stop(app, 0)


def power_off(app):
    """Shut the Pi down: systemd then stops us (lights off, settings kept) on the way."""
    import board
    board.write_why("off", app.root + "/why")
    app.log.add("event", "shutting down, as asked")
    r = subprocess.run(["systemctl", "--no-block", "poweroff"], capture_output=True, text=True)
    if r.returncode:
        os.remove(app.root + "/why")
        app.events.add("%s could not shut down: %s" % (app.cfg["name"] or app.id, (r.stderr or "").strip()[:80]))
    else:
        app.events.add("%s is shutting down" % (app.cfg["name"] or app.id))


def stop(app, code):
    """Lights off, settings kept, and out. systemd starts us again after an update."""
    try:
        app.state.save()
        app.events.save()
        app.leds.off()
        time.sleep(0.02)
        app.net.close()
        app.log.add("event", "stopping")
        app.log.flush()
    except Exception as e:
        print("stopping", repr(e))
    sys.stdout.flush()
    os._exit(code)


def read_key(root):
    try:
        with open(root + "/secrets.json") as f:
            return json.load(f)["UPDATE_KEY"]
    except (OSError, ValueError, KeyError):
        return ""
