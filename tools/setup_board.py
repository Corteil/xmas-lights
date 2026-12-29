#!/usr/bin/env python3
"""Install the lights app on a board over USB.

  setup_board.py                          list the boards plugged in
  setup_board.py 3fa92c --name Dots --leds 50 --order RGB --role server

The first argument is the end of the board's ID. Settings not given are kept.
"""
import argparse
import glob
import json
import push
import os
import secrets
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEV = os.path.join(ROOT, "device")
PORTS = "/dev/serial/by-id/usb-MicroPython_Board_in_FS_mode_*-if00"


def boards():
    return {os.path.basename(p).split("_")[-1][:-5]: p for p in glob.glob(PORTS)}


def mp(serial, *args, timeout=90, check=True):
    r = subprocess.run(["mpremote", "connect", "id:" + serial, *args],
                       capture_output=True, text=True, timeout=timeout)
    if check and r.returncode:
        sys.exit("mpremote failed:\n" + (r.stderr or r.stdout)[-800:])
    return r.stdout


def wait_for(serial):
    time.sleep(2)
    end = time.time() + 30
    while serial not in boards():
        if time.time() > end:
            sys.exit("The board did not come back")
        time.sleep(0.5)
    time.sleep(1.5)


a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
a.add_argument("board", nargs="?")
a.add_argument("--name")
a.add_argument("--leds", type=int)
a.add_argument("--order")
a.add_argument("--string", choices=("dots", "stars", "strip", "other"))
a.add_argument("--spacing", type=int, dest="spacing_mm", help="mm between LEDs")
a.add_argument("--limit-ma", type=int, dest="limit_ma")
a.add_argument("--role", choices=("server", "client"))
a.add_argument("--set", help="which set of lights, if there is more than one on this Wi-Fi")
o = a.parse_args()
if not o.board:
    for s in boards():
        print("plasma-" + s[-6:])
    sys.exit()
match = [s for s in boards() if s.endswith(o.board.replace("plasma-", "").lower())]
if len(match) != 1:
    sys.exit("No board, or more than one, ends in " + o.board)
serial = match[0]
if not os.path.exists(DEV + "/secrets.py"):
    sys.exit("Copy device/secrets.example.py to device/secrets.py and fill it in")

with open(DEV + "/secrets.py") as f:
    if "UPDATE_KEY" not in f.read():
        with open(DEV + "/secrets.py", "a") as g:
            g.write('UPDATE_KEY = "%s"\n' % secrets.token_hex(32))
        print("Made a new update key in device/secrets.py: every board needs it")

machine = mp(serial, "exec", "import sys; print(sys.implementation._machine)")
if "Plasma" not in machine:
    sys.exit("That is not a Plasma board on the Pimoroni firmware")
# Restart held at the prompt: a running watchdog cannot be stopped any other way.
mp(serial, "exec", "--no-follow", "open('/hold','w').close(); import machine; machine.reset()", check=False)
wait_for(serial)
mp(serial, "exec", """
import os
for f in ('/hold', '/boot.json'):
    try: os.remove(f)
    except OSError: pass
for d in ('/app_a', '/app_a/patterns', '/app_a/www'):
    try: os.mkdir(d)
    except OSError: pass
""")
app = DEV + "/app"
# a Plasma Stick has no room for the server's part
leave = push.SERVER_FILES if "2040" in machine else ()
if leave:
    mp(serial, "exec", "import os\nfor f in %r:\n    try: os.remove('/app_a/' + f)\n    except OSError: pass" % (leave,))
page = os.path.join(tempfile.mkdtemp(prefix="setup-"), "index.html.gz")
with open(app + "/www/index.html", "rb") as f, open(page, "wb") as g:
    g.write(push.pack_page(f.read()))
mp(serial, "cp", *[f for f in sorted(glob.glob(app + "/*.py")) if os.path.basename(f) not in leave], ":/app_a/",
   "+", "cp", *sorted(glob.glob(app + "/patterns/*.py")), ":/app_a/patterns/",
   *(() if leave else ("+", "cp", page, ":/app_a/www/")),
   "+", "cp", DEV + "/secrets.py", DEV + "/main.py", ":/")
new = {k: v for k, v in vars(o).items() if k != "board" and v is not None}
out = mp(serial, "exec", """
import sys, json
sys.path.insert(0, '/app_a')
import board, state
new = json.loads(%r)
old = board.load()
cfg = state.check_config(old, new)
if 'set' in new and state.set_name(new['set']) != old['set']:
    import os, shared
    cfg['set'], cfg['term'] = state.set_name(new['set']), 0
    for n in list(shared.NAMES) + ['server']:       # these belong to the old set
        try: os.remove('/' + n + '.json')
        except OSError: pass
if 'role' in new: cfg['role'] = new['role']
board.save(cfg)
print(cfg)
""" % json.dumps(new))
print(out.strip())
mp(serial, "exec", "--no-follow", "f = open('/why','w'); f.write('asked'); f.close(); import machine; machine.reset()", check=False)
print("Installed. http://plasma-%s.local" % serial[-6:])
