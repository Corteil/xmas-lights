#!/usr/bin/env python3
"""Put the lights on a Raspberry Pi (up to a Pi 4) with a Unicorn HAT, over SSH.

  setup_pi.py pi@lights.local                     set it up, or bring it up to date
  setup_pi.py pi@lights.local --name Unicorn      the name on the page and for Alexa

The Pi can be a fresh card: README.md says what to choose when making it. This
computer must be able to log in to it with a key (ssh-copy-id). Settings, groups
and schedules already on the Pi are kept. Afterwards tools/push.py updates it
over the network, like the boards.

It turns off the headphone socket, which uses the same hardware as the HAT.
"""
import argparse
import getpass
import io
import json
import os
import subprocess
import sys
import tarfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import push  # noqa: E402

INSTALL = r"""
set -e
say() { echo "  $*"; }
new=$(mktemp -d); trap 'rm -rf "$new"' EXIT
tar -xzf - -C "$new"
grep -aq "Raspberry Pi" /proc/device-tree/model || { echo "That is not a Raspberry Pi"; exit 1; }
if grep -aq "Raspberry Pi 5\|Pi 500\|Compute Module 5" /proc/device-tree/model; then
  echo "The Unicorn HAT's driver does not work on a Pi 5"; exit 1; fi
[ "$(df --output=avail -m / | tail -1)" -gt 300 ] || { echo "The card has less than 300 MB free"; exit 1; }
here=/opt/xmas-lights; data=/var/lib/xmas-lights
need=""
for p in avahi-daemon avahi-utils openssl ca-certificates python3-venv python3-dev gcc libc6-dev iw; do
  dpkg -s $p 2>/dev/null | grep -q "^Status: install ok installed" || need="$need $p"; done
if [ -n "$need" ]; then
  say "installing$need"
  for k in 1 2 3; do apt-get -qq -o DPkg::Lock::Timeout=600 update && break; sleep 10; done
  DEBIAN_FRONTEND=noninteractive apt-get -qq -y -o DPkg::Lock::Timeout=600 install --no-install-recommends $need >/dev/null; fi
mkdir -p $here; install -d -m 700 $data
if ! $here/env/bin/python -c "import rpi_ws281x" 2>/dev/null; then
  say "building the HAT's driver"
  rm -rf $here/env; python3 -m venv $here/env
  $here/env/bin/pip -q install --disable-pip-version-check "$new"/vendor/*.tar.gz; fi
systemctl stop xmas-lights 2>/dev/null || true
cp "$new"/start.py $here/; rm -f $here/host.py $here/debuglog.py $here/log.html
install -m 644 "$new"/xmas $here/xmas
cat > /usr/local/bin/xmas <<'END'
#!/bin/sh
# The copy the running version brought (each update has one), else setup_pi.py's
f=/run/xmas-lights/xmas; [ -r $f ] || f=/opt/xmas-lights/xmas
exec python3 "$f" "$@"
END
chmod 755 /usr/local/bin/xmas
printf asked > $data/why
cp "$new"/xmas-lights.service /etc/systemd/system/
rm -rf $data/app_a $data/boot.json; cp -r "$new"/app $data/app_a
install -m 600 "$new"/secrets.json $data/secrets.json
[ -e $data/config.json ] || cp "$new"/config.json $data/config.json
chown -R root:root $here $data
"""
FINISH = r"""
systemctl daemon-reload; systemctl -q enable xmas-lights
boot=/boot/firmware/config.txt; [ -e $boot ] || boot=/boot/config.txt
if grep -q "^dtparam=audio=on" $boot; then
  [ -e $boot.before-lights ] || cp $boot $boot.before-lights
  sed -i 's/^dtparam=audio=on/dtparam=audio=off/' $boot; fi
if lsmod | grep -q "^snd_bcm2835"; then say "restarting the Pi"; (sleep 1; reboot) >/dev/null 2>&1 &
else systemctl restart xmas-lights; fi
"""


def bundle(name, key):
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as t:
        def add(path, data):
            info = tarfile.TarInfo(path)
            info.size, info.mode = len(data), 0o600 if path == "secrets.json" else 0o644
            t.addfile(info, io.BytesIO(data))
        for n, data in dict(push.package(), **push.pi_package()).items():
            add("app/" + n, data)
        for n in ("start.py", "xmas-lights.service", "xmas"):
            with open(os.path.join(ROOT, "pi", n), "rb") as f:
                add(n, f.read())
        vendor = os.path.join(ROOT, "pi", "vendor")
        for n in os.listdir(vendor):
            with open(os.path.join(vendor, n), "rb") as f:
                add("vendor/" + n, f.read())
        add("secrets.json", json.dumps({"UPDATE_KEY": key}).encode())
        add("config.json", json.dumps({
            "name": name, "role": "client", "leds": 64, "order": "RGB", "string": "other",
            "spacing_mm": 100, "limit_ma": 700, "status_light": 0}).encode())
    return out.getvalue()


def ssh(host, command, data=None, **k):
    return subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", host, command],
                          input=data, **k)


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("host")
    a.add_argument("--name", default="Unicorn")
    o = a.parse_args()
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
    script = sudo + " bash -c " + "'" + (INSTALL + FINISH).replace("'", "'\\''") + "'"
    if ssh(o.host, script, first + bundle(o.name, push.read_key())).returncode:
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
