"""Checks on what the web page sends, before the server keeps it."""
from schedule import AT, MOST, full_date, month_day, span
from state import State


def _moment(t, place):
    if not isinstance(t, dict) or t.get("at") not in AT:
        raise ValueError("a schedule needs a time")
    m = t.get("min")
    low, high = (0, 1439) if t["at"] == "time" else (-360, 360)
    if isinstance(m, bool) or not isinstance(m, int) or not low <= m <= high:
        raise ValueError("that time is not possible")
    if t["at"] != "time" and "lat" not in place:
        raise ValueError("set your location first, to use sunset or sunrise")
    out = {"at": t["at"], "min": m}
    if t.get("date") is not None:
        full_date(t["date"])
        out["date"] = t["date"]
    return out


def check_schedules(new, old, ver, place, boards, groups):
    """A list of schedules from the app, checked. ver marks the ones that changed."""
    if not isinstance(new, list) or len(new) > MOST:
        raise ValueError("there can be up to %d schedules" % MOST)
    before = {s["id"]: s for s in old}
    top = max(before) if before else 0
    targets = {"all"} | set(boards) | {"group:%d" % g["id"] for g in groups}
    out, ids = [], set()
    for s in new:
        if not isinstance(s, dict):
            raise ValueError("that is not a schedule")
        who, days, dates = s.get("who"), s.get("days"), s.get("dates")
        if not isinstance(who, list) or not who:
            raise ValueError("choose which lights the schedule is for")
        sid = s.get("id")
        if sid not in before or sid in ids:
            top += 1
            sid = top
        ids.add(sid)
        known = before.get(sid, {}).get("who", ())
        for w in who:
            # a group deleted since stays in the schedule, and does nothing
            if not isinstance(w, str) or (w not in targets and w not in known):
                raise ValueError("no such board or group")
        if not isinstance(days, list) or not days or any(
                isinstance(d, bool) or not isinstance(d, int) or not 0 <= d <= 6 for d in days):
            raise ValueError("choose at least one day")
        if dates is not None:
            if not isinstance(dates, list) or len(dates) != 2:
                raise ValueError("give a first and a last date")
            for d in dates:
                month_day(d)
        look = s.get("look")
        if not isinstance(look, dict) or "pattern" not in look:
            raise ValueError("choose a pattern")
        look = {k: look[k] for k in ("pattern", "brightness", "speed", "colours", "size", "pick",
                                     "flash", "second", "choice")
                if look.get(k) is not None}
        State(None).change(look)        # the same checks as any other change
        first = s.get("first", "on")
        if first not in ("on", "off"):
            raise ValueError("a schedule turns the lights on or off first")
        item = {"id": sid, "use": s.get("use") is not False, "who": who, "first": first,
                "days": sorted(set(days)), "dates": dates, "start": _moment(s.get("start"), place),
                "end": None if s.get("end") is None else _moment(s["end"], place), "look": look}
        if item["end"] and "date" in item["end"]:
            if "date" not in item["start"]:
                raise ValueError("give the first time a date too")
            on, off = span(item, full_date(item["start"]["date"]), place)
            if off <= on:
                raise ValueError("the second time is before the first")
        was = before.get(sid)
        item["rev"] = was["rev"] if was and all(was.get(k) == item[k] for k in item) else ver
        out.append(item)
    return out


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
