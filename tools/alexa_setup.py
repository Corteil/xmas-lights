#!/usr/bin/env python3
"""Set up Alexa for the lights. alexa/GUIDE.md has all the steps.

  alexa_setup.py keys                    make the keys, and the script for AWS
  alexa_setup.py install FILE BOARD...   put the link on boards, over USB

FILE is lights-alexa.json from AWS; BOARD is the end of a board's ID. Put it on
the server, and on any other 2350 W that might take over from it.
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PRIVATE = os.path.join(ROOT, "alexa", "private")
KEY = os.path.join(PRIVATE, "lights.key")
AMAZON = "/etc/ssl/certs/Amazon_Root_CA_1.pem"


def openssl(*args, **k):
    r = subprocess.run(["openssl", *args], capture_output=True, **k)
    if r.returncode:
        sys.exit("openssl: " + r.stderr.decode())
    return r.stdout


def keys():
    os.umask(0o077)
    os.makedirs(PRIVATE, exist_ok=True)
    if not os.path.exists(KEY):
        openssl("ecparam", "-name", "prime256v1", "-genkey", "-noout", "-out", KEY)
    csr = openssl("req", "-new", "-key", KEY, "-subj", "/CN=xmas-lights").decode()
    with open(os.path.join(ROOT, "alexa", "aws_setup.py")) as f:
        text = f.read()
    with open(os.path.join(ROOT, "alexa", "lambda_function.py")) as f:
        text = text.replace("@CSR@", csr).replace("@CODE@", repr(f.read()))
    out = os.path.join(PRIVATE, "aws_setup.py")
    with open(out, "w") as f:
        f.write(text)
    print("The private key stays here, in alexa/private.\nUpload this to AWS CloudShell: " + out)


def mp(serial, *args, check=True):
    r = subprocess.run(["mpremote", "connect", "id:" + serial, *args], capture_output=True, text=True, timeout=60)
    if check and r.returncode:
        sys.exit("mpremote failed:\n" + (r.stderr or r.stdout)[-600:])
    return r.stdout


def boards():
    import serial.tools.list_ports
    return [p.serial_number for p in serial.tools.list_ports.comports()
            if p.vid == 0x2E8A and p.pid == 5 and p.serial_number]


def install(name, wanted):
    with open(name) as f:
        given = json.load(f)
    box = tempfile.mkdtemp(prefix="alexa-")
    paths = [os.path.join(box, "alexa." + e) for e in ("json", "crt", "key", "ca")]
    with open(paths[0], "w") as f:
        json.dump({"host": given["host"]}, f)
    openssl("x509", "-outform", "DER", "-out", paths[1], input=given["certificate"].encode())
    openssl("ec", "-in", KEY, "-outform", "DER", "-out", paths[2])
    openssl("x509", "-in", AMAZON, "-outform", "DER", "-out", paths[3])
    # the certificate must be for our key
    a = openssl("x509", "-in", paths[1], "-inform", "DER", "-noout", "-pubkey")
    if a != openssl("ec", "-in", KEY, "-pubout"):
        sys.exit("That certificate is not for the key in alexa/private")
    for end in wanted:
        match = [s for s in boards() if s.endswith(end.replace("plasma-", "").lower())]
        if len(match) != 1:
            sys.exit("No board on USB, or more than one, ends in " + end)
        serial = match[0]
        if "2350" not in mp(serial, "exec", "import sys; print(sys.implementation._machine)"):
            print(end, "is not a Plasma 2350 W: the link needs more memory than it has")
            continue
        mp(serial, "exec", "--no-follow", "open('/hold','w').close(); import machine; machine.reset()", check=False)
        time.sleep(5)
        # alexa.json last: without it the others are not used
        mp(serial, "cp", *paths[1:], paths[0], ":/")
        mp(serial, "exec", "import os\ntry: os.remove('/hold')\nexcept OSError: pass")
        mp(serial, "exec", "--no-follow", "import machine; machine.reset()", check=False)
        print("plasma-" + serial[-6:], "has the Alexa link")
    for p in paths:
        os.remove(p)


a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
a.add_argument("job", choices=("keys", "install"))
a.add_argument("rest", nargs="*")
o = a.parse_args()
if o.job == "keys":
    keys()
elif len(o.rest) < 2:
    sys.exit(__doc__)
else:
    install(o.rest[0], o.rest[1:])
