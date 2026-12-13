"""Pretend boards for tests and the simulator: many Apps in one program, on a
pretend network that can lose, delay and repeat messages."""
import asyncio
import gc
import os
import random
import sys
import tempfile
import time
import types

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "device", "app"))
import micropython  # noqa: E402,F401

time.ticks_ms = lambda: time.monotonic_ns() // 1000000
time.ticks_diff = lambda a, b: a - b
asyncio.sleep_ms = lambda ms: asyncio.sleep(ms / 1000)
gc.mem_free = lambda: 200000


class Strip:
    def __init__(self, *a, **k):
        pass

    def update(self):
        pass


sys.modules["plasma"] = types.SimpleNamespace(WS2812=Strip)
import app as lights  # noqa: E402
import board  # noqa: E402
import leds  # noqa: E402

board.is_2350 = lambda: True


class Network:
    def __init__(self, lose=0.0, delay=0.0, repeat=0.0, seed=1):
        self.lose, self.delay, self.repeat = lose, delay, repeat
        self.socks = {}
        self.random = random.Random(seed)
        self.sent = 0

    def put(self, sock, data, source):
        self.sent += 1
        if self.random.random() < self.lose:
            return
        for _ in range(2 if self.random.random() < self.repeat else 1):
            asyncio.get_running_loop().call_later(
                self.random.random() * self.delay, sock.queue.append, (data, source))


class Sock:
    def __init__(self, net, address):
        self.net, self.address, self.queue, self.on = net, address, [], True
        self.deaf = False       # misses messages to everyone, as on some mesh Wi-Fi
        net.socks[address] = self

    def sendto(self, data, address):
        if len(data) > 1472:
            raise AssertionError("message too big: %d" % len(data))
        if not self.on:
            raise OSError
        to = list(self.net.socks.values()) if address[0] == "255.255.255.255" else [self.net.socks.get(address)]
        for s in to:
            if s and s.on and not (s.deaf and len(to) > 1):
                self.net.put(s, data, self.address)

    def recvfrom(self, size):
        if not self.queue or not self.on:
            raise OSError
        return self.queue.pop(0)


class Board:
    """One pretend board. Its files stay in self.root between starts."""

    def __init__(self, net, number, root=None, ip=None, **cfg):
        self.id = "plasma-%06x" % number
        self.address = ("10.0.0.%d" % number, 50505)
        self.ip = ip or self.address[0]
        self.net = net
        self.tmp = tempfile.TemporaryDirectory(prefix="lights-")
        self.root = self.tmp.name
        self.tasks = []
        if cfg:
            board.save(dict(board.DEFAULTS, **cfg), self.root + board.CONFIG)

    def start(self, utc=None):
        leds.Leds._made = False
        self.sock = Sock(self.net, self.address)
        self.app = lights.App(self.sock, self.root, self.id)
        self.app.net = types.SimpleNamespace(ip=self.ip, joins=1, rssi=lambda: -50,
                                             status="online", rename=lambda h: None)
        self.tasks = [asyncio.create_task(self.app.lights(lambda: None)),
                      asyncio.create_task(self.app.fleet.run())]
        if utc:
            self.app.set_utc(utc, 0)
        return self.app

    def stop(self):
        self.sock.on = False
        for t in self.tasks:
            t.cancel()

    def picture(self):
        """The LEDs as the eye sees them: gamma undone, in red, green, blue order."""
        L = self.app.leds
        n = leds.MOST if self.app._find else L.n
        at = [L._order & 3, L._order >> 2 & 3, L._order >> 4 & 3]
        return "".join("%02x" % round((L.wire[i * 4 + c] / 255) ** (1 / 2.2) * 255)
                       for i in range(n) for c in at)
