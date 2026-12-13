"""What has happened to the lights lately, for the Status tab."""
import json
import os

import schedule
import when


class Events:
    def __init__(self, app, most=30, path=None):
        self.app = app
        self.most = most
        self.path = path            # only a Raspberry Pi keeps them in a file
        self.rows = []              # [utc or None, our ms, text]
        self.unsaved = False
        self._saved = 0
        self._running = None        # ids of the schedules on now
        if path:
            try:
                with open(path) as f:
                    self.rows = [[r[0], None, r[1]] for r in json.load(f)][-most:]
            except (OSError, ValueError, TypeError, IndexError):
                pass

    def add(self, text):
        self.rows.append([self.app.utc(), self.app.ms(), text])
        del self.rows[:-self.most]
        self.unsaved = True

    def list(self):
        """[time or None, text], the newest first."""
        utc, ms, out = self.app.utc(), self.app.ms(), []
        for r in reversed(self.rows):
            if r[0] is None and utc and r[1] is not None:
                r[0] = utc - (ms - r[1]) // 1000        # the time was not known then
            out.append([r[0], r[2]])
        return out

    def save(self):
        if self.path and self.unsaved:
            self.unsaved = False
            rows = [r for r in reversed(self.list()) if r[0]]
            with open(self.path + ".new", "w") as f:
                json.dump(rows, f)
            os.rename(self.path + ".new", self.path)

    def tick(self):
        """Notes schedules starting and ending. Called every second or so."""
        app = self.app
        if self.path and self.unsaved and app.ms() - self._saved > 60000:
            self._saved = app.ms()
            self.save()
        utc = app.utc()
        if utc is None or not app.fleet.is_server():
            self._running = None
            return
        lists = app.fleet.shared
        place = lists.get("place")
        today = when.local_day(utc, place)
        now = {}
        self._lasting = set()
        for s in lists.get("schedules"):
            if s["end"] is None:
                self._lasting.add(s["id"])      # it never "ends"
            if s["use"]:
                once = schedule.dated(s)
                for day in ((once,) if once is not None else (today - 1, today, today + 1)):
                    if schedule.runs_on(s, day):
                        start, end = schedule.span(s, day, place)
                        if start <= utc < end:
                            now[s["id"]] = ", ".join(app.fleet.name_of(w) for w in s["who"])
        if self._running is not None:
            for k in now:
                if k not in self._running:
                    self.add("Schedule started: " + now[k])
            for k in self._running:
                if k not in now and k not in self._lasting:
                    self.add("Schedule ended: " + self._running[k])
        self._running = now
