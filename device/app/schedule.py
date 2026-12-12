"""Schedules: checks on them, when each one runs, and running them.

A schedule looks like this, with minutes counted from midnight, or from sunset
or sunrise (minus is before):

{"id": 1, "use": true, "who": ["all"], "days": [0, 1, 2, 3, 4, 5, 6],
 "dates": ["12-01", "01-06"], "start": {"at": "sunset", "min": -15},
 "end": {"at": "time", "min": 1380}, "look": {"pattern": "tree", ...}}
"""
import json
import os

import when
from state import State

AT = ("time", "sunset", "sunrise")
MOST = 20


def _month_day(text):
    if (not isinstance(text, str) or len(text) != 5 or text[2] != "-"
            or not (text[:2] + text[3:]).isdigit()):
        raise ValueError("dates look like 12-25")
    m, d = int(text[:2]), int(text[3:])
    if not 1 <= m <= 12 or not 1 <= d <= (31, 29, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)[m - 1]:
        raise ValueError("there is no date " + text)
    return m * 100 + d


def _moment(t, place):
    if not isinstance(t, dict) or t.get("at") not in AT:
        raise ValueError("a schedule needs an on time and an off time")
    m = t.get("min")
    low, high = (0, 1439) if t["at"] == "time" else (-360, 360)
    if isinstance(m, bool) or not isinstance(m, int) or not low <= m <= high:
        raise ValueError("that time is not possible")
    if t["at"] != "time" and "lat" not in place:
        raise ValueError("set your location first, to use sunset or sunrise")
    return {"at": t["at"], "min": m}


def check(new, old, ver, place, boards, groups):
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
                _month_day(d)
        look = s.get("look")
        if not isinstance(look, dict) or "pattern" not in look:
            raise ValueError("choose a pattern")
        look = {k: look[k] for k in ("pattern", "brightness", "speed", "colours", "size", "pick",
                                     "flash", "second", "choice")
                if look.get(k) is not None}
        State(None).change(look)        # the same checks as any other change
        item = {"id": sid, "use": s.get("use") is not False, "who": who,
                "days": sorted(set(days)), "dates": dates, "start": _moment(s.get("start"), place),
                "end": _moment(s.get("end"), place), "look": look}
        was = before.get(sid)
        item["rev"] = was["rev"] if was and all(was.get(k) == item[k] for k in item) else ver
        out.append(item)
    return out


def covers(s, who, groups):
    for w in s["who"]:
        if w == "all" or w == who:
            return True
        if w.startswith("group:"):
            for g in groups:
                if "group:%d" % g["id"] == w and who in g["boards"]:
                    return True
    return False


def runs_on(s, day):
    """Does it start on this local day?"""
    if when.weekday(day) not in s["days"]:
        return False
    if s["dates"]:
        _, m, d = when.date(day)
        now, first, last = m * 100 + d, _month_day(s["dates"][0]), _month_day(s["dates"][1])
        if first <= last:
            return first <= now <= last
        return now >= first or now <= last      # over the new year
    return True


def _at(t, day, place):
    if t["at"] != "time" and "lat" in place:
        utc = when.sun(day, place, t["at"] == "sunset")
        if utc is not None:
            return utc + t["min"] * 60
    # a fixed time, or the far north with no sunset today
    minutes = {"time": 0, "sunset": 960, "sunrise": 480}[t["at"]] + t["min"]
    return when.local_to_utc(day, minutes, place)


def span(s, day, place):
    """(on, off) for a schedule starting on this day."""
    start, end = _at(s["start"], day, place), _at(s["end"], day, place)
    if end <= start:
        end = _at(s["end"], day + 1, place)
    return start, end


def active(schedules, who, groups, place, utc):
    """(schedule, day it started) for this board now, or None. The latest start wins."""
    today = when.local_day(utc, place)
    best, found = None, None
    for k, s in enumerate(schedules):
        if not s["use"] or not covers(s, who, groups):
            continue
        for day in (today - 1, today, today + 1):
            if runs_on(s, day):
                start, end = span(s, day, place)
                if start <= utc < end and (best is None or (start, k) > best):
                    best, found = (start, k), (s, day)
    return found


def upcoming(s, place, utc):
    """(on, off) that is running or comes next, or None."""
    today = when.local_day(utc, place)
    for day in range(today - 1, today + 367):
        if runs_on(s, day):
            start, end = span(s, day, place)
            if end > utc:
                return start, end
    return None


class Runner:
    """Acts only when a schedule starts or ends, so changes by hand last until then."""

    def __init__(self, app, path):
        self.app = app
        self.path = path
        self.last = None            # [id, day, rev] of the schedule last acted on
        try:
            with open(path) as f:
                last = json.load(f)
            if isinstance(last, list) and len(last) == 3:
                self.last = last
        except (OSError, ValueError):
            pass

    def tick(self):
        app, utc = self.app, self.app.utc()
        if utc is None:
            return
        lists = app.fleet.shared
        schedules, groups = lists.get("schedules"), lists.get("groups")
        now = active(schedules, app.id, groups, lists.get("place"), utc)
        key = [now[0]["id"], now[1], now[0]["rev"]] if now else None
        if key == self.last:
            return
        if now:
            change = dict(now[0]["look"], on=True)
        else:
            # It has ended: lights off. But if it was deleted, switched off or no
            # longer for this board, leave the lights as they are.
            change = None
            for s in schedules:
                if s["id"] == self.last[0] and s["use"] and covers(s, app.id, groups):
                    change = {"on": False}
        self.last = key
        if change:
            try:
                app.state.change(change)
                app.state_changed()
                # Before noting it as done, or a power cut now would lose it.
                app.state.save()
            except ValueError as e:
                print("schedule", repr(e))
        with open(self.path + ".new", "w") as f:
            json.dump(key, f)
        os.rename(self.path + ".new", self.path)
