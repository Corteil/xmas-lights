"""Schedules: checks on them, when each one runs, and running them.

A schedule looks like this, with minutes counted from midnight, or from sunset
or sunrise (minus is before):

{"id": 1, "use": true, "who": ["all"], "days": [0, 1, 2, 3, 4, 5, 6],
 "dates": ["12-01", "01-06"], "start": {"at": "sunset", "min": -15},
 "end": {"at": "time", "min": 1380}, "look": {"pattern": "tree", ...}}

"first" says what happens at "start": "on" (the default) puts the look on,
"off" switches the lights off, and then "end" does the other.
"end" can be None: then the lights stay as "start" left them, until changed by
hand or by another schedule. So {"first": "off", "end": None} only switches off.
An "end" at or before "start" on the clock is the next day.
Either time can have a "date": "2026-12-24". A schedule whose start has a date
runs once, on that date, and its days and dates are not used.
"""
import json
import os

import when

AT = ("time", "sunset", "sunrise")
MOST = 20
STAY = 60           # seconds a schedule with no off time counts as running


def month_day(text):
    if (not isinstance(text, str) or len(text) != 5 or text[2] != "-"
            or not (text[:2] + text[3:]).isdigit()):
        raise ValueError("dates look like 12-25")
    m, d = int(text[:2]), int(text[3:])
    if not 1 <= m <= 12 or not 1 <= d <= (31, 29, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)[m - 1]:
        raise ValueError("there is no date " + text)
    return m * 100 + d


def full_date(text):
    """Day number of a date like 2026-12-24."""
    if not isinstance(text, str) or len(text) != 10 or text[4] != "-" or text[7] != "-":
        raise ValueError("dates look like 2026-12-24")
    try:
        y, m, d = int(text[:4]), int(text[5:7]), int(text[8:])
        month_day(text[5:])
    except ValueError:
        raise ValueError("there is no date " + text)
    if not 2000 <= y <= 2200:
        raise ValueError("there is no date " + text)
    return when.day_number(y, m, d)


def dated(s):
    """The day number a once-only schedule runs on, or None."""
    d = s["start"].get("date")
    return None if d is None else full_date(d)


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
    once = dated(s)
    if once is not None:
        return day == once
    if when.weekday(day) not in s["days"]:
        return False
    if s["dates"]:
        _, m, d = when.date(day)
        now, first, last = m * 100 + d, month_day(s["dates"][0]), month_day(s["dates"][1])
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
    """(on, off) for a schedule starting on this day. One with no off time is
    "running" for its first minute only, long enough to switch the lights on."""
    start = _at(s["start"], day, place)
    if s["end"] is None:
        return start, start + STAY
    if s["end"].get("date"):
        return start, _at(s["end"], full_date(s["end"]["date"]), place)
    end = _at(s["end"], day, place)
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
        once = dated(s)
        for day in ((once,) if once is not None else (today - 1, today, today + 1)):
            if runs_on(s, day):
                start, end = span(s, day, place)
                if start <= utc < end and (best is None or (start, k) > best):
                    best, found = (start, k), (s, day)
    return found


def upcoming(s, place, utc):
    """(on, off) that is running or comes next, or None. off is None for a
    schedule with no off time."""
    today = when.local_day(utc, place)
    once = dated(s)
    for day in ([once] if once is not None else range(today - 1, today + 367)):
        if runs_on(s, day):
            start, end = span(s, day, place)
            if end > utc:
                return start, None if s["end"] is None else end
    return None


def turn(s, way):
    return dict(s["look"], on=True) if way == "on" else {"on": False}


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
            change = turn(now[0], now[0].get("first", "on"))
        else:
            # It has ended: the other way round. But if it was deleted, switched off,
            # no longer for this board or has no end, leave the lights as they are.
            change = None
            for s in schedules:
                if (s["id"] == self.last[0] and s["use"] and s["end"] is not None
                        and covers(s, app.id, groups)):
                    change = turn(s, "off" if s.get("first", "on") == "on" else "on")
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
