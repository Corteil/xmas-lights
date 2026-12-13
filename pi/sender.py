"""Sends a new version to a board, and sees whether it works. Used by the Pi
itself (updates.py) and by tools/push.py. These calls wait, so the Pi makes
them from a thread of their own."""
import hashlib
import http.client
import json
import time

import update


class Busy(Exception):
    pass


class Failed(SystemExit):
    """With a reason to show. Ends a tool that does not catch it."""


def call(ip, path, body=None, raw=None, timeout=20, key=None):
    extra = {"Connection": "close"}
    if key:                     # gets past the page's password, if there is one
        extra["X-Lights-Proof"] = update.sign(key, [call(ip, "/api/update")["nonce"] + "\n" + path.partition("?")[0]])
    host, _, port = ip.partition(":")
    c = http.client.HTTPConnection(host, int(port or 80), timeout=timeout)
    try:
        if raw is not None:
            c.request("POST", path, raw, dict(extra, **{"Content-Type": "application/octet-stream"}))
        elif body is not None:
            c.request("POST", path, json.dumps(body), dict(extra, **{"Content-Type": "application/json"}))
        else:
            c.request("GET", path, headers=extra)
        r = c.getresponse()
        out = json.loads(r.read())
    finally:
        c.close()
    if r.status == 500:
        raise Busy
    if r.status != 200:
        raise Failed("The board said: " + out.get("error", str(r.status)))
    return out


TROUBLE = (OSError, ValueError, http.client.HTTPException, Busy)


BEGIN_TRIES, PAUSE = 12, 2


def _begin(ip, version, listing, key):
    """Start the update. None if the board will not, after a few tries."""
    for tries in range(BEGIN_TRIES):
        try:
            was = call(ip, "/api/update")
            if not was["ready"]:
                raise Failed("This board has no update key. Run tools/setup_board.py on it once, over USB")
            sig = update.sign(key, update.words(was["nonce"], version, listing))
            call(ip, "/api/update/begin", {"version": version, "files": listing, "signature": sig})
            return was
        except TROUBLE:
            # it was short of memory just then, or the Wi-Fi dropped
            time.sleep(PAUSE)
    return None


def send(ip, files, version, key, say=print, restart=None):
    """Send and start an update. Returns the folder the board ran from before.
    restart(), if given, restarts a board that will not start the update and
    returns its address once it is back; then it is tried once more."""
    listing = {n: [len(d), hashlib.sha256(d).hexdigest()] for n, d in files.items()}
    was = _begin(ip, version, listing, key)
    if was is None and restart:
        say("  it will not start the update: restarting it first")
        ip = restart()
        was = ip and _begin(ip, version, listing, key)
    if not was:
        raise Failed("The board will not start the update. Nothing on it has changed")
    for k, n in enumerate(sorted(files)):
        say("\r  sending %d of %d   " % (k + 1, len(files)), end="", flush=True)
        for tries in range(5):
            try:
                call(ip, "/api/update/file?" + n, raw=files[n], timeout=40)
                break
            except TROUBLE:
                if tries == 4:
                    raise Failed("Lost the board. Nothing on it has changed: try again")
                time.sleep(2 + 2 * tries)
    say()
    try:
        call(ip, "/api/update/finish", {}, timeout=40)
    except TROUBLE:
        pass            # the answer was lost: prove() sees whether it started
    return was["slot"]


def back(find, since, say=print, wait=180):
    """After asking a board to restart: its address once it is back, or None.
    find() gives (address, uptime in seconds) from the server's list, or None."""
    end = time.time() + wait
    time.sleep(5)
    while time.time() < end:
        got = find()
        if got and got[1] < time.time() - since + 5:     # started since we asked
            try:
                call(got[0], "/api/update", timeout=4)
                say("  it is back")
                return got[0]
            except TROUBLE:
                pass
        time.sleep(3)
    return None


def prove(ip, slot, say=print):
    """Wait for the new version to be kept. False if the board went back."""
    end, seen, still = time.time() + 600, False, 0
    time.sleep(3)
    while time.time() < end:
        try:
            now = call(ip, "/api/update", timeout=4)
        except TROUBLE:
            time.sleep(1)
            continue
        if now["slot"] == slot:
            still += 1
            if now["failed"] or still > 30:     # went back, or never started it
                return False
        elif not now["trial"]:
            return True
        elif not seen:
            seen = True
            say("  started, on trial for a minute")
        time.sleep(2)
    return False
