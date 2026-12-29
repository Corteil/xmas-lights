"""Lists every board keeps a copy of, so any of them can become the server.

Each has a version number that goes up when the server changes it. Between two
copies, the higher version is right.
"""
import json
import os

NAMES = {"groups": list, "boards": dict, "place": dict, "schedules": list, "settings": dict}
# For the whole system. "hash", "salt", "key" and "echo" are added by auth.py.
SETTINGS = {"host": "xmas-lights", "alexa": True, "alexa_name": "Decorations",
            "alexa_patterns": True, "password": False}


def usual(name):
    """The settings to start with. Each set of lights has its own names, for the
    page and for Alexa, or two servers would both answer to the same ones."""
    if not name:
        return SETTINGS
    return dict(SETTINGS, host="xmas-" + name, alexa_name=name[0].upper() + name[1:].replace("-", " ") + " decorations")


SECRET = ("hash", "salt", "key", "echo")
PART = 500          # characters sent at a time


class Shared:
    def __init__(self, root=""):
        self.root = root
        self.docs = {}
        self._coming = {}
        for name in NAMES:
            self.docs[name] = (0, NAMES[name]())
            try:
                with open(self._path(name)) as f:
                    d = json.load(f)
                if isinstance(d["ver"], int) and isinstance(d["data"], NAMES[name]):
                    self.docs[name] = (d["ver"], d["data"])
            except (OSError, ValueError, KeyError, TypeError):
                pass

    def _path(self, name):
        return self.root + "/" + name + ".json"

    def get(self, name):
        return self.docs[name][1]

    def versions(self):
        return {name: self.docs[name][0] for name in self.docs}

    def set(self, name, data, ver=None):
        ver = self.docs[name][0] + 1 if ver is None else ver
        self.docs[name] = (ver, data)
        path = self._path(name)
        with open(path + ".new", "w") as f:
            json.dump({"ver": ver, "data": data}, f)
        os.rename(path + ".new", path)

    def clear(self):
        """For a board moving to another set of lights: these belong to the old one."""
        self._coming = {}
        for name in NAMES:
            self.docs[name] = (0, NAMES[name]())
            try:
                os.remove(self._path(name))
            except OSError:
                pass

    def parts(self, name):
        """The document cut into messages."""
        ver, data = self.docs[name]
        text = json.dumps(data)
        count = (len(text) + PART - 1) // PART
        return [{"name": name, "ver": ver, "part": i, "of": count,
                 "text": text[i * PART:(i + 1) * PART]} for i in range(count)]

    def take(self, p):
        """Add one part. True once the whole document is in and kept."""
        name, ver = p["name"], p["ver"]
        if name not in self.docs:
            raise ValueError("no such list")
        if ver <= self.docs[name][0]:
            return False
        got = self._coming.get(name)
        if not got or got[0] != ver:
            got = self._coming[name] = (ver, {})
        got[1][p["part"]] = p["text"]
        if len(got[1]) < p["of"]:
            return False
        del self._coming[name]
        data = json.loads("".join(got[1][i] for i in range(p["of"])))
        if not isinstance(data, NAMES[name]):
            raise ValueError("wrong kind of list")
        self.set(name, data, ver)
        return True
