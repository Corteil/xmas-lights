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


def check_settings(new, names):
    """The plain settings in a change, checked. names are taken by boards and groups."""
    out = {}
    if "host" in new:
        h = new["host"]
        h = h.strip().lower() if isinstance(h, str) else ""
        if not 2 <= len(h) <= 24 or h[0] == "-" or h[-1] == "-" or not all(
                "a" <= c <= "z" or "0" <= c <= "9" or c == "-" for c in h):
            raise ValueError("the page name has 2 to 24 letters, numbers and hyphens")
        out["host"] = h
    if "alexa_name" in new:
        n = new["alexa_name"]
        n = " ".join(n.split()) if isinstance(n, str) else ""
        if not 2 <= len(n) <= 24:
            raise ValueError("the name for Alexa has 2 to 24 letters")
        if any(w in ("light", "lights") for w in n.lower().split()):
            raise ValueError("leave out the word light: Alexa takes it as part of the command")
        if n.lower() in names:
            raise ValueError("the name %s is already used" % n)
        out["alexa_name"] = n
    for k in ("alexa", "alexa_patterns"):
        if k in new:
            if not isinstance(new[k], bool):
                raise ValueError(k + " must be true or false")
            out[k] = new[k]
    return out


def check_place(p):
    """Where the lights are, for sunset and summer time. Empty means not set."""
    if not isinstance(p, dict):
        raise ValueError("that is not a place")
    if not p:
        return {}
    out = {}
    for k, most in (("lat", 90), ("lon", 180)):
        v = p.get(k)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not -most <= v <= most:
            raise ValueError("that is not a place on Earth")
        out[k] = round(v, 2)        # about 1 km: enough for sunset, and more private
    for k in ("name", "tz"):
        v = p.get(k, "")
        if not isinstance(v, str) or len(v) > 40:
            raise ValueError("the place name is too long")
        out[k] = v
    shifts = p.get("shifts")
    if not isinstance(shifts, list) or not 1 <= len(shifts) <= 60:
        raise ValueError("the time zone is missing")
    last = -1
    for s in shifts:
        if (not isinstance(s, list) or len(s) != 2 or not all(isinstance(x, int) for x in s)
                or s[0] <= last or not -900 <= s[1] <= 900):
            raise ValueError("the time zone is wrong")
        last = s[0]
    out["shifts"] = shifts
    return out


def check_groups(new, old, boards, schedules=()):
    """A list of groups from the app, checked. boards is {id: name}.

    A new group never gets a number a schedule still has, from a deleted group.
    """
    if not isinstance(new, list) or len(new) > 16:
        raise ValueError("there can be up to 16 groups")
    used = {g["id"] for g in old}
    top = max(used) if used else 0
    for s in schedules:
        for w in s["who"]:
            if w.startswith("group:"):
                top = max(top, int(w[6:]))
    names = {n.lower() for n in boards.values() if n}
    out, ids = [], set()
    for g in new:
        if not isinstance(g, dict):
            raise ValueError("each group needs a name and boards")
        name, members, gid = g.get("name"), g.get("boards"), g.get("id")
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 24:
            raise ValueError("a group name has 1 to 24 letters")
        name = name.strip()
        if name.lower() in names or name.lower() == "all":
            raise ValueError("the name %s is already used" % name)
        names.add(name.lower())
        if not isinstance(members, list):
            raise ValueError("each group needs a list of boards")
        keep = []
        for b in members:
            if not isinstance(b, str) or b not in boards:
                raise ValueError("no such board in " + name)
            if b not in keep:
                keep.append(b)
        if gid not in used or gid in ids:
            top += 1
            gid = top
        ids.add(gid)
        out.append({"id": gid, "name": name, "boards": keep})
    return out
