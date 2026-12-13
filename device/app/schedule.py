"""Schedules: checks on them, when each one runs, and running them.

A schedule looks like this, with minutes counted from midnight, or from sunset
or sunrise (minus is before):

{"id": 1, "use": true, "who": ["all"], "days": [0, 1, 2, 3, 4, 5, 6],
 "dates": ["12-01", "01-06"], "start": {"at": "sunset", "min": -15},
 "end": {"at": "time", "min": 1380}, "look": {"pattern": "tree", ...}}

"end" can be None: the lights come on and stay on until changed by hand or by
another schedule. An off time at or before the on time is the next day.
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
        for day in (today - 1, today, today + 1):
            if runs_on(s, day):
                start, end = span(s, day, place)
                if start <= utc < end and (best is None or (start, k) > best):
                    best, found = (start, k), (s, day)
    return found


def upcoming(s, place, utc):
    """(on, off) that is running or comes next, or None. off is None for a
    schedule with no off time."""
    today = when.local_day(utc, place)
    for day in range(today - 1, today + 367):
        if runs_on(s, day):
            start, end = span(s, day, place)
            if end > utc:
                return start, None if s["end"] is None else end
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
            # It has ended: lights off. But if it was deleted, switched off, no
            # longer for this board or has no off time, leave the lights as they are.
            change = None
            for s in schedules:
                if (s["id"] == self.last[0] and s["use"] and s["end"] is not None
                        and covers(s, app.id, groups)):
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
