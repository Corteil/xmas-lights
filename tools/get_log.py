#!/usr/bin/env python3
"""Fetch the whole debug log from the Raspberry Pi into one file.

  get_log.py                              into logs/
  get_log.py --server 192.168.1.50

It works with the page's password on too: it uses the key in device/secrets.py.
"""
import argparse
import os
import time

import push


def fetch(ip, key):
    """All of it as text, the oldest first."""
    out = []
    for name, _ in call(ip, key, "files=1")["files"]:
        text, at = "", 0
        while at is not None:
            r = call(ip, key, "file=%s&at=%d" % (name, at))
            text, at = text + r["text"], r["next"]
        out.insert(0, text)
    return "".join(out)


def call(ip, key, query):
    return push.call(ip, "/api/log?" + query, key=key)


if __name__ == "__main__":
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--server", default="xmas-lights.local")
    o = a.parse_args()
    folder = os.path.join(push.ROOT, "logs")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, time.strftime("%Y-%m-%d-%H%M%S.log"))
    text = fetch(o.server, push.read_key())
    with open(path, "w") as f:
        f.write(text)
    print("%s: %d lines" % (path, text.count("\n")))
