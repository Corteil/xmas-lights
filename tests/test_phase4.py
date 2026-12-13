import asyncio
import datetime as dt
import os
import sys
import unittest
import zoneinfo

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "tests", "shim"), os.path.join(ROOT, "device", "app")]

import pretend  # noqa: E402
import api  # noqa: E402
import fleet  # noqa: E402
import link  # noqa: E402
import schedule  # noqa: E402
import shared  # noqa: E402
import checks  # noqa: E402
import timesync  # noqa: E402
import when  # noqa: E402

UK = zoneinfo.ZoneInfo("Europe/London")
LONDON = {"lat": 51.5, "lon": -0.13}
EVERY = [0, 1, 2, 3, 4, 5, 6]


def uk(*a):
    return int(dt.datetime(*a, tzinfo=UK).timestamp())


def shifts(tz, first=2026, years=20):
    """What the web page works out from the phone's time zone."""
    z = zoneinfo.ZoneInfo(tz)
    out, t = [], int(dt.datetime(first, 1, 1, tzinfo=dt.timezone.utc).timestamp())
    for h in range(years * 366 * 24):
        o = int(dt.datetime.fromtimestamp(t + h * 3600, z).utcoffset().total_seconds() // 60)
        if not out or out[-1][1] != o:
            out.append([t + h * 3600 if out else 0, o])
    return out


def make(**k):
    s = {"id": 1, "use": True, "who": ["all"], "days": EVERY, "dates": None, "rev": 1,
         "start": {"at": "time", "min": 18 * 60}, "end": {"at": "time", "min": 23 * 60},
         "look": {"pattern": "tree"}}
    s.update(k)
    return s


def at(h, m=0):
    return {"at": "time", "min": h * 60 + m}


class Dates(unittest.TestCase):
    def test_day_numbers(self):
        epoch = dt.date(1970, 1, 1).toordinal()
        for n in range(20000, 40000, 7):
            d = dt.date.fromordinal(n + epoch)
            self.assertEqual(when.date(n), (d.year, d.month, d.day))
            self.assertEqual(when.day_number(d.year, d.month, d.day), n)
            self.assertEqual(when.weekday(n), d.weekday())

    def test_uk_summer_time(self):
        for h in range(0, 24 * 366 * 3):
            t = uk(2026, 1, 1) + h * 3600
            want = dt.datetime.fromtimestamp(t, UK).utcoffset().total_seconds() // 60
            self.assertEqual(when.offset(t, {}), want)

    def test_other_time_zones(self):
        for tz in ("America/Los_Angeles", "Australia/Sydney", "Asia/Kolkata"):
            place = {"shifts": shifts(tz, years=3)}
            z = zoneinfo.ZoneInfo(tz)
            for h in range(0, 24 * 700, 5):
                t = uk(2026, 2, 1) + h * 3600
                want = dt.datetime.fromtimestamp(t, z).utcoffset().total_seconds() // 60
                self.assertEqual(when.offset(t, place), want, tz)

    def test_sunset_against_published_times(self):
        # London, from the almanac, to the minute: (date, sunrise, sunset), local time
        for d, rise, down in (((2026, 12, 21), (8, 4), (15, 53)), ((2026, 6, 21), (4, 43), (21, 21)),
                              ((2026, 3, 20), (6, 4), (18, 13)), ((2026, 9, 23), (6, 48), (18, 57))):
            day = when.day_number(*d)
            self.assertLess(abs(when.sun(day, LONDON, True) - uk(*d, *down)), 180, d)
            self.assertLess(abs(when.sun(day, LONDON, False) - uk(*d, *rise)), 180, d)

    def test_no_sunset_in_the_far_north(self):
        north = {"lat": 69.6, "lon": 19.0, "shifts": shifts("Europe/Oslo", years=2)}
        day = when.day_number(2026, 12, 21)
        self.assertIsNone(when.sun(day, north, True))
        start, end = schedule.times(make(start={"at": "sunset", "min": -30}), day, north)
        self.assertTrue(0 < end - start < 86400)


class Times(unittest.TestCase):
    def on(self, s, *t, place=None):
        """Is a schedule running: between its first and last event."""
        found = schedule.latest([s] if isinstance(s, dict) else s, "me", [], place or {}, uk(*t))
        return bool(found and found[5])

    def test_plain_evening(self):
        s = make()
        self.assertFalse(self.on(s, 2026, 12, 12, 17, 59, 59))
        self.assertTrue(self.on(s, 2026, 12, 12, 18, 0))
        self.assertTrue(self.on(s, 2026, 12, 12, 22, 59, 59))
        self.assertFalse(self.on(s, 2026, 12, 12, 23, 0))

    def test_past_midnight_belongs_to_the_day_it_started(self):
        s = make(days=[5], end=at(1, 30))                      # Saturdays
        self.assertTrue(self.on(s, 2026, 12, 13, 1, 0))        # Sunday, 1 am
        self.assertFalse(self.on(s, 2026, 12, 12, 1, 0))       # Saturday, 1 am
        self.assertFalse(self.on(s, 2026, 12, 13, 18, 30))

    def test_dates_over_new_year(self):
        s = make(dates=["12-01", "01-06"], end=at(1))
        for t, want in (((2026, 11, 30, 19), False), ((2026, 12, 1, 19), True), ((2026, 12, 31, 23, 59), True),
                        ((2027, 1, 1, 0, 30), True), ((2027, 1, 6, 19), True), ((2027, 1, 7, 0, 30), True),
                        ((2027, 1, 7, 19), False)):
            self.assertEqual(self.on(s, *t), want, t)

    def test_off_time_at_or_before_on_time_is_the_next_day(self):
        s = make(start=at(22), end=at(2))
        self.assertTrue(self.on(s, 2026, 12, 12, 23, 59))
        self.assertTrue(self.on(s, 2026, 12, 13, 0, 0))
        self.assertTrue(self.on(s, 2026, 12, 13, 1, 59))
        self.assertFalse(self.on(s, 2026, 12, 13, 2, 0))
        start, end = schedule.times(make(start=at(18), end=at(18)), when.day_number(2026, 12, 12), {})
        self.assertEqual(end - start, 24 * 3600)

    def test_no_off_time(self):
        s = make(end=None)
        self.assertTrue(self.on(s, 2026, 12, 12, 18, 0))
        self.assertFalse(self.on(s, 2026, 12, 12, 18, 1))      # it has done its job by then
        self.assertEqual(schedule.upcoming(s, {}, uk(2026, 12, 12, 12))["next"], [uk(2026, 12, 12, 18), 0])

    def test_once_on_set_dates(self):
        s = make(start=dict(at(18), date="2026-12-24"), end=dict(at(1), date="2026-12-26"), days=[0])
        self.assertFalse(self.on(s, 2026, 12, 24, 17, 59))
        for d in ((2026, 12, 24, 18), (2026, 12, 25, 12), (2026, 12, 26, 0, 59)):
            self.assertTrue(self.on(s, *d), d)                 # whatever the days say
        self.assertFalse(self.on(s, 2026, 12, 26, 1))
        self.assertFalse(self.on(s, 2027, 12, 24, 19))         # once only
        self.assertEqual(schedule.upcoming(s, {}, uk(2026, 12, 1)), {"last": None, "next": [uk(2026, 12, 24, 18), 0], "on": False})
        self.assertEqual(schedule.upcoming(s, {}, uk(2026, 12, 25)), {"last": [uk(2026, 12, 24, 18), 0], "next": [uk(2026, 12, 26, 1), 1], "on": True})
        self.assertIsNone(schedule.upcoming(s, {}, uk(2026, 12, 27))["next"])
        short = make(start=dict(at(22), date="2026-12-31"), end=at(1))     # no date on the second: next 01:00
        self.assertTrue(self.on(short, 2027, 1, 1, 0, 30))
        self.assertFalse(self.on(short, 2027, 1, 1, 1))

    def test_clock_changes(self):
        s = make()
        for d in ((2026, 3, 28), (2026, 3, 29), (2026, 10, 24), (2026, 10, 25)):
            self.assertTrue(self.on(s, *d, 18, 1))
            self.assertFalse(self.on(s, *d, 17, 59))
        start, end = schedule.times(make(end=at(8)), when.day_number(2026, 10, 24), {})
        self.assertEqual(end - start, 15 * 3600)       # 18:00 to 08:00, plus the extra hour

    def test_before_and_after_sunset(self):
        day = when.day_number(2026, 12, 12)
        down = when.sun(day, LONDON, True)
        for minutes in (-45, 0, 30):
            s = make(start={"at": "sunset", "min": minutes})
            self.assertEqual(schedule.times(s, day, LONDON)[0], down + minutes * 60)
        until = make(start=at(22), end={"at": "sunrise", "min": -10})
        self.assertEqual(schedule.times(until, day, LONDON)[1], when.sun(day + 1, LONDON, False) - 600)

    def test_sunset_far_from_greenwich(self):
        for tz, lat, lon in (("America/Los_Angeles", 34.07, -118.4), ("Australia/Sydney", -33.9, 151.2),
                             ("Pacific/Auckland", -36.8, 174.8)):
            place = {"lat": lat, "lon": lon, "shifts": shifts(tz, years=2)}
            day = when.day_number(2026, 12, 12)
            t = dt.datetime.fromtimestamp(when.sun(day, place, True), zoneinfo.ZoneInfo(tz))
            self.assertEqual((t.year, t.month, t.day), (2026, 12, 12), tz)
            self.assertTrue(16 <= t.hour <= 20, (tz, t))

    def test_latest_start_wins(self):
        a, b = make(id=1), make(id=2, start=at(20), end=at(21))
        def which(h):
            return schedule.latest([a, b], "me", [], {}, uk(2026, 12, 12, h, 30))[1]["id"]
        self.assertEqual([which(h) for h in (19, 20, 21)], [1, 2, 1])

    def test_upcoming(self):
        s = make(dates=["12-01", "12-31"], days=[0])
        start, _ = schedule.upcoming(s, {}, uk(2027, 1, 5))["next"]
        self.assertEqual(dt.datetime.fromtimestamp(start, UK), dt.datetime(2027, 12, 6, 18, tzinfo=UK))
        self.assertIsNone(schedule.upcoming(make(dates=["02-29", "02-29"]), {}, uk(2026, 5, 1))["next"])

    def test_refusals(self):
        def check(place={}, **k):
            return checks.check_schedules([make(**k)], [], 5, place, {"plasma-1"}, [{"id": 3, "name": "G", "boards": []}])
        self.assertEqual(check(who=["group:3", "plasma-1"])[0]["rev"], 5)
        self.assertEqual(check(first="off", end=None)[0]["first"], "off")
        self.assertEqual(check()[0]["first"], "on")
        check(start=dict(at(18), date="2026-12-24"), end=dict(at(1), date="2026-12-26"))
        for bad in (dict(first="maybe"), dict(start=dict(at(18), date="2026-12-32")), dict(start=dict(at(18), date="24/12/2026")),
                    dict(start=dict(at(18), date="2026-12-24"), end=dict(at(17), date="2026-12-24")),
                    dict(who=[]), dict(who=["nope"]), dict(who=[[]]), dict(days=[]), dict(days=[7]), dict(days=3),
                    dict(dates=["12-32", "01-01"]), dict(dates=["1-1", "2-2"]), dict(dates=["12-01"]),
                    dict(start=at(24)), dict(start=None), dict(start={"at": "noon", "min": 0}),
                    dict(end={"at": "sunset", "min": 0}), dict(look={}), dict(look={"pattern": "gone"}),
                    dict(look={"pattern": "snow", "brightness": 0})):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                check(**bad)
        check(LONDON, end={"at": "sunset", "min": -360})
        with self.assertRaises(ValueError):
            check(LONDON, end={"at": "sunset", "min": -361})

    def test_place(self):
        good = {"lat": 51.50123, "lon": -0.1276, "name": "X", "tz": "Europe/London", "shifts": [[0, 0], [5, 60]]}
        self.assertEqual(checks.check_place(good)["lat"], 51.5)
        self.assertEqual(checks.check_place({}), {})
        for k, v in (("lat", 91), ("lat", "51"), ("lon", None), ("shifts", []), ("shifts", [[5, 0], [5, 60]]),
                     ("shifts", [[0, 9999]]), ("name", "x" * 41)):
            with self.subTest(k=k, v=v), self.assertRaises(ValueError):
                checks.check_place(dict(good, **{k: v}))


class Running(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.old = fleet.CALL, fleet.GONE, link.WAIT
        fleet.CALL, fleet.GONE, link.WAIT = 150, 700, 0.04

    async def asyncTearDown(self):
        fleet.CALL, fleet.GONE, link.WAIT = self.old
        for b in self.boards:
            b.stop()

    def go(self, *t, on=None):
        for b in on or self.boards:
            b.app._utc = (uk(*t), b.app.ms(), 0)
            b.app.runner.tick()

    async def start(self, count=1):
        net = pretend.Network()
        self.boards = [pretend.Board(net, k + 1, name="B%d" % (k + 1), role="client" if k else "server")
                       for k in range(count)]
        for b in self.boards:
            b.start()
        f = self.boards[0].app.fleet
        for _ in range(200):
            if len(f.shared.get("boards")) == count:
                return
            await asyncio.sleep(0.02)
        self.fail("not found")

    async def save(self, *schedules):
        f = self.boards[0].app.fleet
        await api.handle(self.boards[0].app, "POST", "/api/schedules", list(schedules))
        for _ in range(300):
            if all(b.app.fleet.shared.docs == f.shared.docs for b in self.boards if b.sock.on):
                return
            await asyncio.sleep(0.02)
        self.fail("not copied")

    def now(self):
        return [(b.app.state.data["on"], b.app.state.data["pattern"]) for b in self.boards]

    async def test_on_by_hand_and_off(self):
        await self.start()
        a = self.boards[0].app
        self.go(2026, 12, 12, 12)
        await self.save(make(look={"pattern": "tree", "brightness": 80}))
        self.go(2026, 12, 12, 17, 59)
        self.assertEqual(self.now(), [(True, "warm_white")])
        self.go(2026, 12, 12, 18)
        self.assertEqual(self.now(), [(True, "tree")])
        self.assertEqual(a.state.data["brightness"], 80)
        a.state.change({"pattern": "snow"})             # by hand
        self.go(2026, 12, 12, 20)
        self.assertEqual(self.now(), [(True, "snow")])
        self.go(2026, 12, 12, 23)
        self.assertEqual(self.now(), [(False, "snow")])
        a.state.change({"on": True})                    # on again by hand
        self.go(2026, 12, 13, 2)
        self.assertEqual(self.now(), [(True, "snow")])
        self.go(2026, 12, 13, 18)
        self.assertEqual(self.now(), [(True, "tree")])

    async def test_no_off_time_stays_on(self):
        await self.start()
        self.go(2026, 12, 12, 12)
        await self.save(make(end=None, look={"pattern": "tree"}))
        self.assertIsNone(self.boards[0].app.fleet.shared.get("schedules")[0]["end"])
        self.go(2026, 12, 12, 18)
        self.assertEqual(self.now(), [(True, "tree")])
        for t in ((2026, 12, 12, 18, 2), (2026, 12, 12, 23, 30), (2026, 12, 13, 9)):
            self.go(*t)
            self.assertEqual(self.now(), [(True, "tree")])
        self.boards[0].app.state.change({"on": False})          # off by hand
        self.go(2026, 12, 13, 12)
        self.assertEqual(self.now(), [(False, "tree")])
        self.go(2026, 12, 13, 18)                                # and on again the next evening
        self.assertEqual(self.now(), [(True, "tree")])
        self.assertNotIn("Schedule ended", " ".join(str(e) for e in self.boards[0].app.events.list()))

    async def test_off_first_then_on(self):
        await self.start()
        a = self.boards[0].app
        self.go(2026, 12, 12, 12)
        await self.save(make(first="off", start=at(1), end=at(6, 30), look={"pattern": "snow"}))
        self.go(2026, 12, 13, 0, 59)
        self.assertEqual(self.now(), [(True, "warm_white")])
        self.go(2026, 12, 13, 1)
        self.assertEqual(self.now(), [(False, "warm_white")])
        self.go(2026, 12, 13, 6, 30)
        self.assertEqual(self.now(), [(True, "snow")])
        a.state.change({"pattern": "fire"})
        self.go(2026, 12, 13, 12)
        self.assertEqual(self.now(), [(True, "fire")])

    async def test_off_only(self):
        await self.start()
        self.go(2026, 12, 12, 12)
        await self.save(make(first="off", start=at(1), end=None))
        self.go(2026, 12, 13, 1)
        self.assertEqual(self.now(), [(False, "warm_white")])
        self.boards[0].app.state.change({"on": True})
        self.go(2026, 12, 13, 9)
        self.assertEqual(self.now(), [(True, "warm_white")])     # left alone until the next 01:00
        self.go(2026, 12, 14, 1)
        self.assertEqual(self.now(), [(False, "warm_white")])

    async def test_power_cut(self):
        await self.start()
        b = self.boards[0]
        self.go(2026, 12, 12, 12)
        await self.save(make())
        self.go(2026, 12, 12, 18)
        b.app.state.change({"pattern": "fire"})
        b.app.state.save()
        b.stop(), b.start()
        self.assertIsNone(b.app.utc())
        b.app.runner.tick()                             # no time yet: carries on as it was
        self.go(2026, 12, 12, 19)                       # same evening: the change by hand is kept
        self.assertEqual(self.now(), [(True, "fire")])
        b.stop(), b.start()
        self.go(2026, 12, 13, 3)                        # off while it should have ended
        self.assertFalse(b.app.state.data["on"])
        b.app.state.save()
        b.stop(), b.start()
        self.go(2026, 12, 13, 19)                       # off while it should have started
        self.assertEqual(self.now(), [(True, "tree")])

    async def test_power_cut_just_after_it_starts(self):
        await self.start()
        b = self.boards[0]
        self.go(2026, 12, 12, 12)
        await self.save(make())
        self.go(2026, 12, 12, 18)
        b.stop(), b.start()
        self.go(2026, 12, 12, 18, 1)
        self.assertEqual(self.now(), [(True, "tree")])

    async def test_groups_and_server_off(self):
        await self.start(3)
        a, b, c = self.boards
        await api.handle(a.app, "POST", "/api/groups", [{"name": "Two", "boards": [b.id, c.id]}])
        self.go(2026, 12, 12, 12)
        await self.save(make(who=["group:1"]), make(id=2, who=[a.id], look={"pattern": "comet"}))
        a.stop()
        self.go(2026, 12, 12, 18, on=[b, c])
        self.assertEqual(self.now()[1:], [(True, "tree")] * 2)
        self.go(2026, 12, 12, 23, on=[b, c])
        self.assertEqual([x[0] for x in self.now()[1:]], [False, False])

    async def test_new_group_does_not_get_an_old_groups_schedule(self):
        await self.start()
        a = self.boards[0]
        async def groups(*g):
            return (await api.handle(a.app, "POST", "/api/groups", list(g)))[1]
        old = (await groups({"name": "Old", "boards": [a.id]}))[0]
        self.go(2026, 12, 12, 12)
        await self.save(make(who=["group:%d" % old["id"]]))
        self.assertEqual(await groups(), [])
        new = (await groups({"name": "New", "boards": [a.id]}))[0]
        self.assertNotEqual(new["id"], old["id"])
        self.go(2026, 12, 12, 19)
        self.assertEqual(self.now(), [(True, "warm_white")])
        # the schedule for the old group can still be changed or deleted
        s = a.app.fleet.shared.get("schedules")[0]
        await self.save(dict(s, use=False))
        await self.save()

    async def test_editing_while_it_runs(self):
        await self.start()
        self.go(2026, 12, 12, 19)
        await self.save(make())
        self.go(2026, 12, 12, 19, 1)
        self.assertEqual(self.now(), [(True, "tree")])       # starts at once
        s = self.boards[0].app.fleet.shared.get("schedules")[0]
        await self.save(dict(s, events=[dict(s["events"][0], look={"pattern": "snow"}), s["events"][1]]))
        self.go(2026, 12, 12, 19, 2)
        self.assertEqual(self.now(), [(True, "snow")])
        await self.save()                                   # deleted: lights stay as they are
        self.go(2026, 12, 12, 19, 3)
        self.assertEqual(self.now(), [(True, "snow")])
        self.go(2026, 12, 12, 23, 30)
        self.assertEqual(self.now(), [(True, "snow")])

    async def test_saving_one_does_not_restart_another(self):
        await self.start()
        self.go(2026, 12, 12, 19)
        await self.save(make())
        self.go(2026, 12, 12, 19, 1)
        self.boards[0].app.state.change({"pattern": "fire"})
        s = self.boards[0].app.fleet.shared.get("schedules")[0]
        await self.save(s, make(id=None, start=at(6), end=at(7)))
        self.go(2026, 12, 12, 19, 2)
        self.assertEqual(self.now(), [(True, "fire")])

    async def test_clients_get_the_time_from_the_server(self):
        await self.start(2)
        a, b = self.boards
        a.app.set_utc(uk(2026, 12, 12, 12), 0)
        for _ in range(100):
            if b.app.utc():
                break
            await asyncio.sleep(0.02)
        self.assertLess(abs(b.app.utc() - a.app.utc()), 3)
        b.app.set_utc(5, 2)                             # a phone does not override it
        self.assertGreater(b.app.utc(), 1000)

    async def test_overview(self):
        await self.start()
        f = self.boards[0].app
        self.assertIsNone((await api.handle(f, "GET", "/api/schedules", None))[1]["utc"])
        self.go(2026, 12, 12, 12)
        await api.handle(f, "POST", "/api/place", dict(LONDON, name="London", tz="Europe/London", shifts=[[0, 0]]))
        await self.save(make(start={"at": "sunset", "min": -30}))
        o = (await api.handle(f, "GET", "/api/schedules", None))[1]
        self.assertEqual(o["list"][0]["soon"]["next"][0], o["sunset"] - 1800)
        self.assertNotIn("shifts", o["place"])


class Internet(unittest.TestCase):
    def test_dns_and_time_answers(self):
        q = timesync.question(b"ab", "pool.ntp.org")
        reply = q[:6] + b"\x00\x02" + q[8:] + b"\xc0\x0c\x00\x05\x00\x01\x00\x00\x00\x09\x00\x02\xc0\x0c" \
            + b"\xc0\x0c\x00\x01\x00\x01\x00\x00\x00\x09\x00\x04\x01\x02\x03\x04"
        self.assertEqual(timesync.answers(reply), ["1.2.3.4"])
        for cut in range(len(reply)):
            timesync.answers(reply[:cut])               # never fails
        t = uk(2026, 12, 12, 12)
        good = b"\x24\x02" + bytes(38) + (t + 2208988800).to_bytes(4, "big") + bytes(4)
        self.assertEqual(timesync.seconds(good), t)
        self.assertIsNone(timesync.seconds(b"\x24\x00" + good[2:]))     # server says it is not set
        self.assertIsNone(timesync.seconds(good[:47]))


if __name__ == "__main__":
    unittest.main()
