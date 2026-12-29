#!/usr/bin/env python3
"""Update boards over Wi-Fi.

  push.py                    list the boards and their versions
  push.py Stars              update one, by name or ID
  push.py --all              update them all, one at a time, the server last

Each board goes back to its old version by itself if the new one does not work.
--server gives the address of the server, if xmas-lights.local is not found.
"""
import argparse
import gzip
import http.client
import os
import runpy
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP = os.path.join(ROOT, "device", "app")
PI = os.path.join(ROOT, "pi")
PI_FILES = ("host.py", "hats.py", "debuglog.py", "log.html", "sender.py", "updates.py", "piwifi.py", "release.pub", "xmas")
sys.path[:0] = [APP, PI]
from board import SERVER_FILES  # noqa: E402
from sender import Busy, back, call, prove, send  # noqa: E402


def boards_at(server, key):
    return call(server, "/api/boards", key=key)["boards"]


def pack_page(data):
    """The page as a board keeps it: without indents and lines of comment."""
    lines = [line.strip() for line in data.decode().split("\n")]
    return gzip.compress("\n".join(x for x in lines if x and not x.startswith("//")).encode(), 9, mtime=0)


def check_page(path):
    """Never send a page whose script does not start. Skipped without Chromium."""
    browser = shutil.which("chromium") or shutil.which("chromium-browser")
    if not browser:
        return
    with open(path) as f:
        page = f.read()
    # Run the real page, with nobody to answer it, and see that it gets to the end.
    page = page.replace("<script>", "<script>window.onerror=(m,u,l)=>{window.pageError=window.pageError||m+' (line '+l+')'}"
                                    "</script><script>", 1)
    page = page.replace("</body>", "<p id=checked></p><script>document.getElementById('checked').textContent="
                                   "'result: '+(window.pageError||'fine')</script></body>")
    with tempfile.TemporaryDirectory() as d:
        with open(d + "/t.html", "w") as f:
            f.write(page)
        out = subprocess.run([browser, "--headless", "--disable-gpu", "--user-data-dir=" + d + "/c", "--dump-dom",
                              "file://" + d + "/t.html"], capture_output=True, text=True, timeout=60).stdout
    result = out.split('id="checked">result: ')[-1].split("<")[0] if 'id="checked">result' in out else "it did not run"
    if result != "fine":
        raise SystemExit("The page has a mistake in its script: " + result)


def read_key():
    key = runpy.run_path(os.path.join(ROOT, "device", "secrets.py")).get("UPDATE_KEY")
    if not key:
        raise SystemExit("There is no UPDATE_KEY in device/secrets.py")
    return key


def package(folder=APP):
    files = {}
    for where, dirs, names in os.walk(folder):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for n in names:
            with open(os.path.join(where, n), "rb") as f:
                data = f.read()
            name = os.path.relpath(os.path.join(where, n), folder).replace(os.sep, "/")
            if name.endswith(".html"):
                name, data = name + ".gz", pack_page(data)
            elif name.endswith(".py"):
                compile(data, name, "exec")         # never send a file that cannot run
            files[name] = data
    return files


def for_board(files, info):
    """Leave out what a Plasma Stick has no use for."""
    if "2040" not in info.get("board", ""):
        return files
    return {n: d for n, d in files.items() if n not in SERVER_FILES}


def pi_package():
    """What a Raspberry Pi gets as well."""
    files = {}
    for n in PI_FILES:
        with open(os.path.join(PI, n), "rb") as f:
            files["pi/" + n] = f.read()
        if n.endswith(".py"):
            compile(files["pi/" + n], n, "exec")
    return files


def version_of(files):
    return files["app.py"].decode().split('VERSION = "')[1].split('"')[0]


def restart(server, key, who):
    """Ask the server to restart a board (it can reach it when its web page is
    stuck), and wait for it to come back. Its address, or None."""
    since = time.time()
    try:
        call(server, "/api/boards/%s/restart" % who, {}, key=key)
    except (OSError, Busy, http.client.HTTPException, SystemExit) as e:
        print("  could not ask for a restart:", e)
        return None

    def find():
        try:
            for b in boards_at(server, key):
                if b["id"] == who and b["online"]:
                    return b["info"]["ip"], b["info"]["uptime"]
        except (OSError, Busy, http.client.HTTPException):
            pass
        return None
    return back(find, since)


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("board", nargs="*")
    a.add_argument("--all", action="store_true")
    a.add_argument("--server", default="xmas-lights.local")
    o = a.parse_args()
    key = read_key()
    for left in range(5, -1, -1):       # it can be busy for a moment
        try:
            boards = boards_at(o.server, key)
            break
        except (OSError, Busy, http.client.HTTPException) as e:
            if not left:
                raise SystemExit("Cannot reach the server at %s (%r). Try --server and its address" % (o.server, e))
            time.sleep(2)
    on = [b for b in boards if b["online"]]
    if not o.board and not o.all:
        for b in boards:
            print("%-14s %s  %s" % (b["id"], b["name"], b["info"]["version"] + "  " + b["info"]["ip"]
                                    if b["online"] else "offline"))
        return
    if not o.all:
        want = [w.lower() for w in o.board]
        on = [b for b in on if b["name"].lower() in want or b["id"] in want or b["id"].split("-")[-1] in want]
        if len(on) != len(want):
            raise SystemExit("Not all of those boards are online")
    on.sort(key=lambda b: b["role"] == "server")
    check_page(os.path.join(APP, "www", "index.html"))
    files = package()
    version = version_of(files)
    print("Version %s, %d files, %d KB" % (version, len(files), sum(map(len, files.values())) // 1024))
    for b in on:
        print("%s (%s), now %s" % (b["name"], b["id"], b["info"]["version"]))
        more = pi_package() if b["id"].startswith("pi-") else {}
        slot = send(b["info"]["ip"], dict(for_board(files, b["info"]), **more), version, key,
                    restart=lambda b=b: restart(o.server, key, b["id"]))
        if not prove(b["info"]["ip"], slot):
            raise SystemExit("  The new version did not work, and the board has gone back to the old one. Stopped.")
        print("  done")


if __name__ == "__main__":
    main()
