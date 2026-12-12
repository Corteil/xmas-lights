"""The password for the web page, if one is switched on.

It is kept as a salted hash in the list of settings every board has. Logging in
gives the browser a cookie signed with a key that is also in there, so it works
on every board and after a restart. The update tool proves itself with the
update key instead.
"""
import asyncio
import hashlib
import os

from update import hexed, sign

ROUNDS = 600            # each is two hashes. More would hold up a small board too long
DAYS = 90
FREE = 5                # wrong tries before having to wait


def same(a, b):
    """Compare without giving away how much was right."""
    wrong = len(a) ^ len(b)
    for x, y in zip(a, b):
        wrong |= ord(x) ^ ord(y)
    return not wrong


async def stretch(password, salt):
    """PBKDF2-HMAC-SHA256, one block, letting the lights move meanwhile."""
    k = password.encode()
    if len(k) > 64:
        k = hashlib.sha256(k).digest()
    k = k + bytes(64 - len(k))
    inner, outer = bytes(x ^ 0x36 for x in k), bytes(x ^ 0x5C for x in k)

    def mac(d):
        return hashlib.sha256(outer + hashlib.sha256(inner + d).digest()).digest()
    u = mac(bytes(int(salt[i:i + 2], 16) for i in range(0, len(salt), 2)) + b"\0\0\0\1")
    total = int.from_bytes(u, "big")
    for n in range(1, ROUNDS):
        u = mac(u)
        total ^= int.from_bytes(u, "big")
        if n % 25 == 0:
            await asyncio.sleep_ms(1)
    return hexed(total.to_bytes(32, "big"))


class Auth:
    def __init__(self, app):
        self.app = app
        self.wrong = 0
        self.wait_until = 0
        self.echo_until = 0         # an Echo may join until then

    def settings(self):
        return self.app.fleet.settings()

    def on(self):
        s = self.settings()
        return bool(s["password"] and s.get("hash"))

    # -- passwords

    async def right(self, password):
        s = self.settings()
        now = self.app.ms()
        if now < self.wait_until:
            raise ValueError("too many wrong tries: wait %d seconds" % ((self.wait_until - now) // 1000 + 1))
        if isinstance(password, str) and 1 <= len(password) <= 64 and s.get("hash"):
            # counted as wrong until shown right, so many at once gain nothing
            self.wrong += 1
            if self.wrong >= FREE:
                self.wait_until = now + 1000 * min(300, 2 ** (self.wrong - FREE + 1))
            if same(await stretch(password, s["salt"]), s["hash"]):
                self.wrong = self.wait_until = 0
                return
        raise ValueError("that is not the password")

    async def change(self, new):
        """The part of a change of settings that is about the password."""
        s, out = self.settings(), {}
        has = bool(s.get("hash"))
        want = new.get("password", s["password"])
        if not isinstance(want, bool):
            raise ValueError("password must be true or false")
        if "new" in new:
            p = new["new"]
            if not isinstance(p, str) or not 6 <= len(p) <= 64:
                raise ValueError("the password needs 6 to 64 letters")
        if has and ("new" in new or (s["password"] and not want)):
            await self.right(new.get("old"))
        if "new" in new:
            salt = hexed(os.urandom(12))
            out = {"salt": salt, "hash": await stretch(new["new"], salt), "key": hexed(os.urandom(24))}
        elif want and not has:
            raise ValueError("choose a password first")
        if new.get("logout"):
            out["key"] = hexed(os.urandom(24))
        out["password"] = want
        if want and not s["password"]:
            out["echo"] = "xmas" + hexed(os.urandom(16))
            self.let_echo()
        return out

    # -- who may come in

    def cookie(self):
        end = str((self.app.utc() or 0) + DAYS * 86400)
        return ("lights=%s.%s; Max-Age=%d; Path=/; HttpOnly; SameSite=Strict"
                % (end, sign(self.settings()["key"], ["login " + end]), DAYS * 86400))

    def allowed(self, path, cookies, proof):
        if not self.on() or path == "/api/login" or path == "/api/update" or path.startswith("/api/update/"):
            return True             # updates are signed
        if proof:
            return self.proved(path, proof)
        for c in cookies.split(";"):
            name, _, value = c.strip().partition("=")
            if name == "lights":
                end, _, mark = value.partition(".")
                if same(mark, sign(self.settings()["key"], ["login " + end])):
                    utc = self.app.utc()
                    return utc is None or (end.isdigit() and int(end) > utc)
        return False

    def proved(self, path, proof):
        """Made by a tool that has the update key."""
        u = self.app.updater
        return bool(u.key and proof) and same(proof, sign(u.key, [u.nonce + "\n" + path]))

    # -- Echos

    def let_echo(self):
        self.echo_until = self.app.ms() + 300000

    def echo_wait(self):
        return max(0, (self.echo_until - self.app.ms()) // 1000)

    def echo_may_join(self):
        return not self.on() or self.echo_wait() > 0

    def echo_known(self, user):
        return not self.on() or same(user, self.settings().get("echo") or "-")
