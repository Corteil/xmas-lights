"""The Plasma Stick's version: a client, without the server's files."""
import asyncio
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "tools"), os.path.join(ROOT, "device", "app")]
import push  # noqa: E402
from board import SERVER_FILES  # noqa: E402

# Runs in a program of its own, in which the server's files do not exist.
INSIDE = r'''
import asyncio, json, os, sys, types
sys.path[:0] = [sys.argv[1], os.path.join(sys.argv[2], "tests", "shim")]
import micropython, gc, time
time.ticks_ms = lambda: time.monotonic_ns() // 1000000
time.ticks_diff = lambda a, b: a - b
asyncio.sleep_ms = lambda ms: asyncio.sleep(ms / 1000)
gc.mem_free = lambda: 50000
sys.modules["plasma"] = types.SimpleNamespace(WS2812=lambda *a, **k: types.SimpleNamespace(update=lambda: None))
import board
board.small = lambda: True
board.is_2350 = lambda: False
import app as lights, web, update, sender, fleet
fleet.CALL = 100

class Sock:
    def __init__(self): self.got, self.out = [], []
    def sendto(self, d, a): self.out.append(json.loads(d))
    def recvfrom(self, n):
        if not self.got: raise OSError
        return self.got.pop(0)

async def ask(port, method, path, body=None, kind="application/json"):
    r, w = await asyncio.open_connection("127.0.0.1", port)
    d = b"" if body is None else body if isinstance(body, bytes) else json.dumps(body).encode()
    w.write(("%s %s HTTP/1.1\r\nContent-Length: %d\r\nContent-Type: %s\r\n\r\n" % (method, path, len(d), kind)).encode() + d)
    head, _, out = (await r.read()).decode().partition("\r\n\r\n")
    w.close()
    return int(head.split()[1]), out, head

async def main():
    root, sock, out = sys.argv[3], Sock(), {}
    with open(root + "/config.json", "w") as f:
        json.dump(dict(board.DEFAULTS, name="Long", role="server"), f)      # as if it had been one
    a = lights.App(sock, root, "plasma-000009", key="the key")
    a.net = types.SimpleNamespace(ip="10.0.0.9", joins=1, rssi=lambda: -50, status="online", rename=lambda h: None)
    out["role"] = [a.cfg["role"], a.fleet.is_server(), type(a.fleet).__name__]
    jobs = [asyncio.create_task(j) for j in (a.lights(lambda: None), a.fleet.run(), a.schedules())]
    s = await web.start(a, "/nowhere", 0, "127.0.0.1")
    port = s.sockets[0].getsockname()[1]
    out["alone"] = (await ask(port, "GET", "/"))[:2]
    sock.got.append((json.dumps({"t": "server", "id": "pi-1", "term": 5, "ip": "10.0.0.1"}).encode(), ("10.0.0.1", 50505)))
    await asyncio.sleep(0.5)
    out["status"] = a.status()
    out["here"] = [m["id"] for m in sock.out if m["t"] == "here"][:1]
    out["page"] = (await ask(port, "GET", "/"))[2].split("\r\n")[:2]
    for n, (what, data) in enumerate((("state", {"pattern": "tree", "on": True}), ("promote", 9), ("identify", None), ("restart!", None))):
        sock.out.clear()
        sock.got.append((json.dumps({"t": "do", "what": what, "data": data, "n": n + 1}).encode(), ("10.0.0.1", 50505)))
        await asyncio.sleep(0.3)
        out[what] = [m for m in sock.out if m["t"] not in ("here",)][:1]
    out["report"] = json.loads((await ask(port, "GET", "/api/report"))[1])["state"]["pattern"]
    out["no"] = [(await ask(port, *q))[0] for q in (("GET", "/api/boards"), ("POST", "/api/state", {"on": False}), ("GET", "/api"), ("POST", "/api/config", {}))]
    a.updater.running("a")
    done = []
    a.updater.reset = lambda: done.append(1)
    files = {"app.py": b"# new", "patterns/x.py": b"X = 1" * 900}
    slot = await asyncio.to_thread(sender.send, "127.0.0.1:%d" % port, files, "9.9.9", "the key", lambda *a, **k: None)
    await asyncio.sleep(1.5)
    out["update"] = [slot, done, open(root + "/app_b/app.py").read()]
    a.fleet.shared.set("settings", {"password": True})
    out["shut"] = (await ask(port, "GET", "/api/report"))[0]
    out["modules"] = sorted(m for m in sys.modules if getattr(sys.modules[m], "__file__", None) and sys.modules[m].__file__.startswith(sys.argv[1]))
    print("RESULT" + json.dumps(out), flush=True)
    os._exit(0)
asyncio.run(main())
'''


class Stick(unittest.TestCase):
    def test_what_is_sent(self):
        files = push.package()
        self.assertEqual(set(SERVER_FILES) - set(files), set())
        self.assertIs(push.for_board(files, {"board": "Plasma 2350 W"}), files)
        less = push.for_board(files, {"board": "Plasma Stick 2040 W"})
        self.assertEqual(set(files) - set(less), set(SERVER_FILES))

    def test_it_runs_without_the_rest(self):
        with tempfile.TemporaryDirectory() as t:
            for name, data in push.for_board(push.package(), {"board": "Plasma Stick 2040 W"}).items():
                os.makedirs(os.path.dirname(t + "/app/" + name), exist_ok=True)
                with open(t + "/app/" + name, "wb") as f:
                    f.write(data)
            for n in ("sender.py",):
                with open(os.path.join(ROOT, "pi", n)) as f, open(t + "/" + n, "w") as g:
                    g.write(f.read())
            with open(t + "/inside.py", "w") as f:
                f.write(INSIDE)
            r = subprocess.run([sys.executable, "-B", t + "/inside.py", t + "/app", ROOT, t], capture_output=True, text=True, timeout=60)
            self.assertIn("RESULT", r.stdout, r.stdout[-500:] + r.stderr[-3000:])
            o = json.loads(r.stdout.split("RESULT")[1])
        self.assertEqual(o["role"], ["client", False, "Fleet"])
        self.assertEqual(o["alone"], [200, "The server of the lights was not found."])
        self.assertEqual((o["status"], o["here"]), ("client", ["plasma-000009"]))
        self.assertEqual(o["page"], ["HTTP/1.1 302 Found", "Content-Type: text/html"])
        self.assertEqual(o["state"][0]["report"]["state"]["pattern"], "tree")
        self.assertIn("too small", o["promote"][0]["error"])
        self.assertIn("cannot do", o["restart!"][0]["error"])
        self.assertNotIn("error", o["identify"][0])
        self.assertEqual((o["report"], o["no"], o["shut"]), ("tree", [404] * 4, 404))
        self.assertEqual(o["update"], ["a", [1], "# new"])
        self.assertEqual([m for m in o["modules"] if m + ".py" in SERVER_FILES], [])


if __name__ == "__main__":
    unittest.main()
