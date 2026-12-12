#!/usr/bin/env python3
"""Remove the web page's password, if it has been forgotten.

  forget_password.py                          the server is found by its name
  forget_password.py --server 192.168.1.50

It needs the update key in device/secrets.py. The page is then open to
everybody on the network until a new password is set, under Settings.
"""
import argparse

import push


def forget(ip, key):
    push.call(ip, "/api/settings", {"forget": True}, key=key)


if __name__ == "__main__":
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--server", default="xmas-lights.local")
    o = a.parse_args()
    forget(o.server, push.read_key())
    print("The password has been removed. Set a new one on the page, under Settings.")
