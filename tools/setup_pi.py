#!/usr/bin/env python3
"""Put the lights on a Raspberry Pi, over SSH, with the same update key as the boards.

  setup_pi.py pi@lights.local                     set it up, or bring it up to date
  setup_pi.py pi@lights.local --name Unicorn      the name on the page and for Alexa
  setup_pi.py pi@lights.local --leds hd           for other LEDs than the 8x8 Unicorn HAT
  setup_pi.py pi@lights.local --leds none --server      no LEDs, just the web page and server

LEDs: hat (Unicorn HAT), phat (Unicorn pHAT), hd (Unicorn HAT HD, Ubercorn),
mini (Unicorn HAT Mini), string (WS2812 on GPIO 18, with --count) or none.
pi/install.sh does the work. It can also be run on the Pi itself, with no
other computer: see README.md.

The Pi can be a fresh card: README.md says what to choose when making it. This
computer must be able to log in to it with a key (ssh-copy-id). Settings, groups
and schedules already on the Pi are kept. Afterwards tools/push.py updates it
over the network, like the boards.

For hat, phat and string it turns off the headphone socket, which uses the same
hardware.
"""
import argparse
import getpass
import io
import os
import shlex
import subprocess
import sys
import tarfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import push  # noqa: E402

INSTALL = r"""
new=$(mktemp -d); trap 'rm -rf "$new"' EXIT
tar -xzf - -C "$new" && bash "$new"/install.sh --from "$new" --key-file "$new"/key """


def bundle(key):
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as t:
        def add(path, data):
            info = tarfile.TarInfo(path)
            info.size, info.mode = len(data), 0o600 if path == "key" else 0o644
            t.addfile(info, io.BytesIO(data))
        for n, data in dict(push.package(), **push.pi_package()).items():
            add("app/" + n, data)
        for n in ("start.py", "xmas-lights.service", "xmas", "install.sh", "settle.py"):
            with open(os.path.join(ROOT, "pi", n), "rb") as f:
                add(n, f.read())
        vendor = os.path.join(ROOT, "pi", "vendor")
        for n in os.listdir(vendor):
            with open(os.path.join(vendor, n), "rb") as f:
                add("vendor/" + n, f.read())
        add("key", key.encode())
    return out.getvalue()


def wanted(o):
    """For install.sh. With no --leds: as it is now, or a HAT on a new Pi."""
    out = ["--leds", o.leds] if o.leds else ["--usual", "hat"]
    for k in ("count", "name", "set"):
        if getattr(o, k):
            out += ["--" + k, str(getattr(o, k))]
    return out + (["--server"] if o.server else [])


def ssh(host, command, data=None, **k):
    return subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", host, command],
                          input=data, **k)


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("host")
    a.add_argument("--name")
    a.add_argument("--leds", choices=("hat", "phat", "hd", "mini", "string", "none"))
    a.add_argument("--count", type=int, help="LEDs in a string, up to 300")
    a.add_argument("--set", help="which set of lights, if there is more than one on this Wi-Fi")
    a.add_argument("--server", action="store_true", help="make it the server")
    o = a.parse_args()
    if o.leds == "string" and not o.count:
        a.error("--leds string needs --count")
    if ssh(o.host, "true").returncode:
        sys.exit("Cannot log in to %s. Run: ssh-copy-id %s" % (o.host, o.host))
    sudo, first = "sudo -n", b""
    if ssh(o.host, "sudo -n true", stderr=subprocess.DEVNULL).returncode:
        # Only passed on to sudo there: not kept, and not on any command line.
        sudo = "sudo -S -k -p ''"
        if not sys.stdin.isatty():
            sys.exit("The Pi needs its password for this: run it in a terminal")
        for left in (2, 1, 0):
            first = getpass.getpass("Password for %s: " % o.host).encode() + b"\n"
            if not ssh(o.host, sudo + " true", first, stderr=subprocess.DEVNULL).returncode:
                break
            print("  that is not right")
        else:
            sys.exit("Nothing has been changed")
    push.check_page(os.path.join(push.APP, "www", "index.html"))
    script = sudo + " bash -c " + shlex.quote(INSTALL + shlex.join(wanted(o)))
    if ssh(o.host, script, first + bundle(push.read_key())).returncode:
        sys.exit("Not finished: see above. It is safe to run this again")
    print("  waiting for the lights to start")
    for _ in range(40):
        time.sleep(4)
        r = ssh(o.host, "systemctl is-active xmas-lights", capture_output=True)
        if r.stdout.startswith(b"active"):
            print("Done. Look for it on the lights page")
            return
    sys.exit("It has not started. On the Pi: journalctl -u xmas-lights")


if __name__ == "__main__":
    main()
