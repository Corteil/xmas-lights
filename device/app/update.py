"""Updates over Wi-Fi.

The new version goes into the folder not in use, every file is checked, and it
is then started on trial. It is kept only after running well for a minute;
otherwise main.py goes back to the version before.

An update must be signed with the key in secrets.py. The signature covers a
number this board makes up each time, so an old update cannot be sent again.
"""
import asyncio
import hashlib
import json
import os

PROVE = 60000           # ms of running well before a new version is kept
GIVE_UP = 240000        # ms to manage that
TRIES = 2
MOST = 400000           # bytes in an update


def hexed(b):
    return "".join("%02x" % x for x in b)


def sign(key, pieces):
    """HMAC-SHA256, as hex. Taken in pieces, as memory for it whole may not be free."""
    k = key.encode()
    k = k + bytes(64 - len(k)) if len(k) <= 64 else hashlib.sha256(k).digest() + bytes(32)
    inner = hashlib.sha256(bytes(x ^ 0x36 for x in k))
    for p in pieces:
        inner.update(p.encode())
    inner = inner.digest()
    return hexed(hashlib.sha256(bytes(x ^ 0x5C for x in k) + inner).digest())


def words(nonce, version, files):
    """What is signed. files is {name: [size, sha256]}."""
    yield nonce + "\n" + version
    for n in sorted(files):
        yield "\n%s %d %s" % (n, files[n][0], files[n][1])


def good_name(n):
    if not isinstance(n, str) or not 1 <= len(n) <= 60 or n[0] == "/" or ".." in n:
        return False
    return all(c.isalpha() or c.isdigit() or c in "_./-" for c in n) and n.count("/") <= 2


class Updater:
    def __init__(self, app, key, root=""):
        self.app = app
        self.key = key
        self.root = root
        self.slot = "a"
        self.busy = False
        self.reset = None           # set by the app: restarts the board
        self._new()
        b = self._read()
        self.failed = "failed" in b
        self.trial = False

    def _read(self):
        try:
            with open(self.root + "/boot.json") as f:
                b = json.load(f)
            return b if isinstance(b, dict) else {}
        except (OSError, ValueError):
            return {}

    def _write(self, b):
        with open(self.root + "/boot.json.new", "w") as f:
            json.dump(b, f)
        os.rename(self.root + "/boot.json.new", self.root + "/boot.json")

    def _new(self):
        self.nonce = hexed(os.urandom(12))
        self.files = None
        self.done = set()

    def running(self, slot):
        """Told at the start which folder this is."""
        self.slot = slot
        self.trial = self._read().get("try") == slot

    def about(self):
        return {"nonce": self.nonce, "slot": self.slot, "trial": self.trial,
                "failed": self.failed, "ready": bool(self.key)}

    def _spare(self):
        return self.root + "/app_" + ("b" if self.slot == "a" else "a")

    def _clear(self, path):
        try:
            names = os.listdir(path)
        except OSError:
            return
        for n in names:
            n = path + "/" + n
            try:
                os.remove(n)
            except OSError:
                self._clear(n)
        try:
            os.rmdir(path)
        except OSError:
            pass

    def begin(self, m):
        if not self.key:
            raise ValueError("this board has no update key: set it up over USB")
        if self.trial:
            raise ValueError("the last update is still on trial: try again in a minute")
        try:
            version, files, signature = m["version"], m["files"], m["signature"]
            for n in files:
                size, digest = files[n]
                if not good_name(n) or isinstance(size, bool) or not 0 <= size <= MOST or len(digest) != 64:
                    raise ValueError
            if not isinstance(signature, str) or not isinstance(version, str):
                raise ValueError
        except (KeyError, TypeError, ValueError):
            raise ValueError("that is not an update")
        nonce, self.nonce = self.nonce, hexed(os.urandom(12))      # each number is good for one go
        right = sign(self.key, words(nonce, version, files))
        wrong = len(right) ^ len(signature)
        for a, b in zip(right, signature):
            wrong |= ord(a) ^ ord(b)
        if wrong:
            raise ValueError("the signature is wrong")
        if "app.py" not in files:
            raise ValueError("app.py is missing")
        if sum(files[n][0] for n in files) > MOST:
            raise ValueError("the update is too big")
        self._clear(self._spare())
        os.mkdir(self._spare())
        for n in sorted(files):
            parts = n.split("/")
            for i in range(1, len(parts)):
                try:
                    os.mkdir(self._spare() + "/" + "/".join(parts[:i]))
                except OSError:
                    pass
        self.files, self.done = files, set()
        self.busy = True
        self.since = self.app.ms()
        self.app.fleet.note("Update to %s started on %s (was %s)" % (
            version[:20], self.app.cfg["name"] or self.app.id, self.app.version()))

    async def file(self, name, length, read):
        """Take one file. read(n) gives up to n bytes."""
        if not self.files or name not in self.files:
            raise ValueError("that file is not in the update")
        size, digest = self.files[name]
        if length != size:
            raise ValueError("the size is wrong")
        self.since = self.app.ms()
        h = hashlib.sha256()
        with open(self._spare() + "/" + name, "wb") as f:
            while length:
                part = await read(min(1024, length))
                if not part:
                    raise ValueError("the file was cut short")
                f.write(part)
                h.update(part)
                length -= len(part)
                await asyncio.sleep_ms(1)       # let the lights move
        if hexed(h.digest()) != digest:
            raise ValueError("the file arrived damaged")
        self.done.add(name)

    async def finish(self):
        if not self.files or len(self.done) != len(self.files):
            raise ValueError("some files are missing")
        for n in self.files:            # read back, in case the flash is bad
            h = hashlib.sha256()
            with open(self._spare() + "/" + n, "rb") as f:
                while True:
                    part = f.read(1024)
                    if not part:
                        break
                    h.update(part)
            if hexed(h.digest()) != self.files[n][1]:
                raise ValueError(n + " was not stored correctly")
            await asyncio.sleep_ms(1)
        self.app.state.save()
        self._write({"good": self.slot, "try": "b" if self.slot == "a" else "a", "left": TRIES})
        self.files = None
        asyncio.create_task(self._restart())

    async def _restart(self):
        await asyncio.sleep_ms(1000)            # let the answer go out
        self.app.restart("update")

    async def run(self, well):
        """well() says whether Wi-Fi and the web page are working."""
        since = None
        while True:
            await asyncio.sleep_ms(500)
            now = self.app.ms()
            if self.busy and self.files and now - self.since > 60000:
                self._new()                     # the sender has gone
                self.busy = False
            if not self.trial:
                continue
            since = (since if since is not None else now) if well() else None
            if since is not None and now - since >= PROVE:
                self._write({"good": self.slot})
                self.trial = False
                print("new version kept")
            elif now > GIVE_UP and since is None:
                print("new version not working: going back")
                self.app.restart("update")
