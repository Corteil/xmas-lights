"""Schedules: checks on them, when each one runs, and running them.

A schedule is a list of events, each turning the lights on (with a look) or
off, with minutes counted from midnight, or from sunset or sunrise (minus is
before):

{"id": 1, "use": true, "who": ["all"], "days": [0, 1, 2, 3, 4, 5, 6],
 "dates": ["12-01", "01-06"],
 "events": [{"do": "on", "at": "sunset", "min": -15, "look": {"pattern": "tree"}},
            {"do": "off", "at": "time", "min": 1380}]}

The events happen in order: one at or before the one above it on the clock is
the next day. A schedule whose first event has a "date": "2026-12-24" runs once,
from that date, and its days and dates are not used; its other events may have
dates too, or follow on from the one above.

Schedules from 0.9.12 and before have "first", "start", "end" and "look"
instead of events: events() reads them. The server still writes those too, made
from the first two events, for boards that have not updated yet.
"""
import json
import os

import when

AT = ("time", "sunset", "sunrise")
MOST = 20
EVENTS = 6
STAY = 60           # seconds a schedule with one event counts as running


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


def events(s):
    """The events of a schedule, old or new."""
    ev = s.get("events")
    if ev is not None:
        return ev
    first = s.get("first", "on")
    other = "off" if first == "on" else "on"
    out = []
    for way, t in ((first, s.get("start")), (other, s.get("end"))):
        if t:
            e = dict(t, do=way)
            if way == "on":
                e["look"] = s["look"]
            out.append(e)
    return out


def dated(s):
    """The day number a once-only schedule starts on, or None."""
    d = events(s)[0].get("date")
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


def times(s, day, place):
    """When each event happens, for a schedule that starts on this day."""
    out = []
    for e in events(s):
        if e.get("date"):
            d = full_date(e["date"])
        elif out:
            d = when.local_day(out[-1], place)
        else:
            d = day
        u = _at(e, d, place)
        while out and u <= out[-1] and not e.get("date"):
            d += 1
            u = _at(e, d, place)
        out.append(u)
    return out


_cache = {"place": None, "map": {}}
BACK = 7            # days looked back for the latest event


def _times(s, day, place):
    """times(), kept: working out sunsets every second is too slow for the Stick."""
    if _cache["place"] is not place or len(_cache["map"]) > 300:
        _cache["place"], _cache["map"] = place, {}
    key = (s.get("id"), s.get("rev"), day)
    if key[0] is None or key[1] is None:
        return times(s, day, place)
    got = _cache["map"].get(key)
    if got is None:
        got = _cache["map"][key] = times(s, day, place)
    return got


def runs(s, place, utc):
    """[(day, times)] of the times it has started lately, and the next."""
    once = dated(s)
    if once is not None:
        return [(once, _times(s, once, place))]
    today = when.local_day(utc, place)
    return [(d, _times(s, d, place)) for d in range(today - BACK, today + 2) if runs_on(s, d)]


def running(ts, utc):
    """Is it between its first and last event? One with a single event counts as
    running for its first minute, long enough to do it."""
    return ts[0] <= utc < (ts[-1] if len(ts) > 1 else ts[0] + STAY)


def latest(schedules, who, groups, place, utc):
    """Which event the lights on this board should follow now:
    (utc of the event, schedule, day, index, times, running) or None.

    While schedules are running (between their first and last event), the one
    that started last is in charge, at its latest event; of two that started at
    the same moment, the later in the list. When none is running, it is the end
    of the one that ended last."""
    best = found = None
    ended = done = None
    for k, s in enumerate(schedules):
        if not s["use"] or not covers(s, who, groups):
            continue
        for day, ts in runs(s, place, utc):
            if running(ts, utc):
                if best is None or (ts[0], k) > best:
                    i = max(j for j, u in enumerate(ts) if u <= utc)
                    best, found = (ts[0], k), (ts[i], s, day, i, ts, True)
            elif ts[-1] <= utc and utc - ts[-1] < BACK * 86400:
                if ended is None or (ts[-1], k) > ended:
                    ended, done = (ts[-1], k), (ts[-1], s, day, len(ts) - 1, ts, False)
    return found or done


def upcoming(s, place, utc):
    """For the web page: {"last": [utc, index], "next": [utc, index], "on": running},
    last and next None when there is none."""
    last = nxt = None
    on = False
    once = dated(s)
    today = when.local_day(utc, place)
    days = [once] if once is not None else range(today - BACK, today + 367)
    for day in days:
        if not runs_on(s, day):
            continue
        ts = _times(s, day, place) if day <= today + 1 else times(s, day, place)
        for i, u in enumerate(ts):
            if u <= utc:
                if last is None or u >= last[0]:
                    last = [u, i]
            elif nxt is None or u < nxt[0]:
                nxt = [u, i]
        on = on or running(ts, utc)
        if nxt is not None and day > today + 1:
            break
    return {"last": last, "next": nxt, "on": on}


def turn(e):
    return dict(e["look"], on=True) if e["do"] == "on" else {"on": False}


class Runner:
    """Acts only when an event happens, so changes by hand last until the next one."""

    def __init__(self, app, path):
        self.app = app
        self.path = path
        # [id, day, index, rev, utc] of the event last acted on; "old" from 0.9.12
        self.last = None
        try:
            with open(path) as f:
                last = json.load(f)
            if isinstance(last, list) and len(last) == 5:
                self.last = last
            elif isinstance(last, list) and len(last) == 3:
                self.last = "old"
        except (OSError, ValueError):
            pass

    def tick(self):
        app, utc = self.app, self.app.utc()
        if utc is None:
            return
        lists = app.fleet.shared
        found = latest(lists.get("schedules"), app.id, lists.get("groups"), lists.get("place"), utc)
        key = None
        if found:
            u, s, day, i, ts, live = found
            key = [s["id"], day, i, s.get("rev"), u]
        last = self.last
        if key == last:
            return
        change = None
        if found and last != "old":
            e = events(s)[i]
            if last and last[:3] == key[:3]:
                # the same event, edited: again if it is still running
                act = live
            else:
                # one that has happened since, or one in a schedule that is running
                # now; not the old end of one that a delete or a new schedule brings back
                act = (last is not None and u > last[4]) or live
            if act:
                change = turn(e)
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
