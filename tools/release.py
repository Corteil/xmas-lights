#!/usr/bin/env python3
"""Make a release on GitHub, which the Raspberry Pi then finds by itself.

  release.py "What is new"         make, sign and publish it
  release.py --dry "What is new"   only make and check the file, in dist/

Before this: change VERSION in device/app/app.py, commit and push. The signing
key is private/release.key. Keep a copy somewhere safe: without it a new key is
needed, and tools/setup_pi.py must be run again for the Pi to accept it.
"""
import argparse
import base64
import json
import os
import subprocess
import sys
import tempfile

import push
import updates

KEY = os.path.join(push.ROOT, "private", "release.key")


def bundle(version, notes, files, pi, key=KEY):
    body = json.dumps({"version": version, "notes": notes,
                       "files": {n: base64.b64encode(d).decode() for n, d in files.items()},
                       "pi": {n: base64.b64encode(d).decode() for n, d in pi.items()}}).encode()
    with tempfile.TemporaryDirectory() as t:
        with open(t + "/body", "wb") as f:
            f.write(body)
        sig = subprocess.run(["openssl", "pkeyutl", "-sign", "-inkey", key, "-rawin", "-in", t + "/body"],
                             check=True, capture_output=True).stdout
    return base64.b64encode(sig) + b"\n" + body


def run(*a):
    return subprocess.run(a, cwd=push.ROOT, check=True, capture_output=True, text=True).stdout.strip()


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("notes")
    a.add_argument("--dry", action="store_true")
    o = a.parse_args()
    push.check_page(os.path.join(push.APP, "www", "index.html"))
    files, pi = push.package(), push.pi_package()
    version = push.version_of(files)
    if not o.dry:
        if run("git", "status", "--porcelain"):
            sys.exit("Commit everything first")
        run("git", "fetch", "-q", "--tags")
        if run("git", "rev-parse", "HEAD") != run("git", "rev-parse", "@{upstream}"):
            sys.exit("Push first")
        old = [t[1:] for t in run("git", "tag").split() if t.startswith("v")]
        if old and updates.number(version) <= max(updates.number(t) for t in old):
            sys.exit("Version %s is not newer than the last release: change VERSION in app.py" % version)
    print("Running the tests")
    if subprocess.run([sys.executable, "-B", "-W", "ignore", "-m", "unittest", "discover", "-s", "tests"],
                      cwd=push.ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode:
        sys.exit("The tests fail, so nothing was released")
    path = os.path.join(push.ROOT, "dist", "update.bin")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    data = bundle(version, o.notes, files, pi)
    updates.open_bundle(data)               # as the Pi will
    with open(path, "wb") as f:
        f.write(data)
    print("%s: version %s, %d KB" % (path, version, len(data) // 1024))
    if not o.dry:
        print(run("gh", "release", "create", "v" + version, path, "--title", "Version " + version,
                  "--notes", o.notes, "--target", run("git", "rev-parse", "HEAD")))


if __name__ == "__main__":
    main()
