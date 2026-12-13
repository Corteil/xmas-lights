"""Schedules made of events (0.9.13)."""
import asyncio
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_phase4 as p4  # noqa: E402
from test_phase4 import EVERY, LONDON, at, make, uk  # noqa: E402

import api  # noqa: E402
import checks  # noqa: E402
import server  # noqa: E402
import schedule  # noqa: E402


def ev(do, t, **k):
    e = dict(t, do=do, **k)
    if do == "on" and "look" not in e:
        e["look"] = {"pattern": "tree"}
    return e


def plan(*events, **k):
    s = {"id": 1, "use": True, "who": ["all"], "days": EVERY, "dates": None, "rev": 1, "events": list(events)}
    s.update(k)
    return s


def check(*s, place=None):
    return checks.check_schedules(list(s), [], 5, place or {}, {"plasma-1"}, [])


def follows(schedules, *t):
    """(pattern or None for off, running) the lights follow at this time."""
    found = schedule.latest(schedules, "me", [], {}, uk(*t))
    if not found:
        return None
    e = schedule.events(found[1])[found[3]]
    return (e["look"]["pattern"] if e["do"] == "on" else None), found[5]


class Events(unittest.TestCase):
    def test_three_events(self):
        s = plan(ev("on", at(17), look={"pattern": "fire"}), ev("on", at(0), look={"pattern": "candy_cane"}),
                 ev("off", at(1)))
        self.assertEqual(follows([s], 2026, 12, 12, 16, 59), (None, False))
        self.assertEqual(follows([s], 2026, 12, 12, 17), ("fire", True))
        self.assertEqual(follows([s], 2026, 12, 12, 23, 59), ("fire", True))
        self.assertEqual(follows([s], 2026, 12, 13, 0, 30), ("candy_cane", True))
        self.assertEqual(follows([s], 2026, 12, 13, 1), (None, False))
        u = schedule.upcoming(s, {}, uk(2026, 12, 12, 23))
        self.assertEqual(u, {"last": [uk(2026, 12, 12, 17), 0], "next": [uk(2026, 12, 13, 0), 1], "on": True})

    def test_shorter_one_inside_hands_back(self):
        # two schedules: Fire until 00:00 and Candy cane until 01:00, both from 17:00
        fire = make(id=1, start=at(17), end=at(0), look={"pattern": "fire"})
        cane = make(id=2, start=at(17), end=at(1), look={"pattern": "candy_cane"})
        self.assertEqual(follows([fire, cane], 2026, 12, 12, 18), ("candy_cane", True))
        self.assertEqual(follows([fire, cane], 2026, 12, 13, 0, 30), ("candy_cane", True))
        self.assertEqual(follows([fire, cane], 2026, 12, 13, 1), (None, False))
        inner = plan(ev("on", at(20), look={"pattern": "snow"}), ev("off", at(21)), id=3)
        self.assertEqual(follows([fire, inner], 2026, 12, 12, 20, 30), ("snow", True))
        self.assertEqual(follows([fire, inner], 2026, 12, 12, 21, 30), ("fire", True))

    def test_one_event(self):
        s = plan(ev("off", at(1)))
        self.assertEqual(follows([s], 2026, 12, 12, 1), (None, True))
        self.assertEqual(follows([s], 2026, 12, 12, 9), (None, False))

    def test_once_with_dates_on_each_event(self):
        s = plan(ev("on", dict(at(18), date="2026-12-24")), ev("off", dict(at(2), date="2026-12-27")))
        self.assertEqual(follows([s], 2026, 12, 26, 12), ("tree", True))
        self.assertEqual(follows([s], 2026, 12, 27, 2), (None, False))
        self.assertIsNone(follows([s], 2026, 12, 20))

    def test_old_schedules_read_as_events(self):
        self.assertEqual(schedule.events(make(first="off", start=at(1), end=at(6), look={"pattern": "snow"})),
                         [ev("off", at(1)), ev("on", at(6), look={"pattern": "snow"})])
        self.assertEqual(schedule.events(make(end=None)), [ev("on", at(18))])


class Checks(unittest.TestCase):
    def test_kept_with_fields_for_old_boards(self):
        got = check(plan(ev("off", at(1)), ev("on", at(6), look={"pattern": "snow"}), ev("off", at(9))))[0]
        self.assertEqual([e["do"] for e in got["events"]], ["off", "on", "off"])
        self.assertNotIn("look", got["events"][0])
        self.assertEqual((got["first"], got["start"], got["end"], got["look"]),
                         ("off", at(1), at(6), {"pattern": "snow"}))
        one = check(plan(ev("off", at(1))))[0]
        self.assertEqual((one["first"], one["end"]), ("off", None))
        same = check(plan(ev("on", at(17)), ev("on", at(0))))[0]
        self.assertIsNone(same["end"])                  # 0.9.12 would switch off at the second
        skip = check(plan(ev("on", at(17)), ev("on", at(0)), ev("off", at(1))))[0]
        self.assertEqual(skip["end"], at(1))            # 0.9.12 does 17:00 to 01:00

    def test_old_ones_from_the_cli_still_save(self):
        got = check(make(end=at(1)))[0]
        self.assertEqual(got["events"], [ev("on", at(18)), ev("off", at(1))])

    def test_dates_only_when_once(self):
        got = check(plan(ev("on", at(18)), ev("off", dict(at(1), date="2026-12-26"))))[0]
        self.assertNotIn("date", got["events"][1])
        once = check(plan(ev("on", dict(at(18), date="2026-12-24")), ev("off", at(1))))[0]
        self.assertEqual(once["events"][0]["date"], "2026-12-24")

    def test_refusals(self):
        for bad in (plan(), plan(*[ev("on", at(h)) for h in range(7)]), plan(ev("maybe", at(1))),
                    plan(ev("on", at(1), look={})), plan(ev("on", at(25))), plan("x"),
                    plan(ev("on", dict(at(18), date="2026-12-24")), ev("off", dict(at(17), date="2026-12-24"))),
                    plan(ev("on", dict(at(18), date="2026-12-24")), ev("off", dict(at(1), date="2026-12-23")))):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                check(bad)
        check(plan(*[ev("on", at(h)) for h in range(6)]))
        check(plan(ev("on", {"at": "sunset", "min": -30}), ev("off", at(0))), place=LONDON)


class Runner(unittest.IsolatedAsyncioTestCase):
    setUp, asyncTearDown, go, start, save, now = (p4.Running.setUp, p4.Running.asyncTearDown, p4.Running.go,
                                                  p4.Running.start, p4.Running.save, p4.Running.now)

    async def test_events_change_the_lights(self):
        await self.start()
        self.go(2026, 12, 12, 12)
        await self.save(plan(ev("on", at(17), look={"pattern": "fire"}),
                             ev("on", at(0), look={"pattern": "candy_cane"}), ev("off", at(1)), id=None))
        self.assertEqual(self.now(), [(True, "warm_white")])
        for t, want in (((2026, 12, 12, 17), (True, "fire")), ((2026, 12, 13, 0), (True, "candy_cane")),
                        ((2026, 12, 13, 1), (False, "candy_cane"))):
            self.go(*t)
            self.assertEqual(self.now(), [want], t)
        a = self.boards[0].app
        for t in ((2026, 12, 14, 0, 59, 59), (2026, 12, 14, 1, 0, 0)):
            self.go(*t)
            a.events.tick()
        self.assertEqual(a.events.list()[0][1], "Schedule off: All lights")

    async def test_after_an_update_from_0912(self):
        await self.start()
        b = self.boards[0]
        self.go(2026, 12, 12, 12)
        await self.save(make())
        self.go(2026, 12, 12, 19)
        b.app.state.change({"pattern": "fire"})
        b.app.state.save()
        with open(b.app.runner.path, "w") as f:
            json.dump([1, 20434, 1], f)                 # what 0.9.12 left
        b.stop(), b.start()
        self.go(2026, 12, 12, 19, 5)
        self.assertEqual(self.now(), [(True, "fire")])  # not put back to tree
        self.go(2026, 12, 12, 23)
        self.assertEqual(self.now(), [(False, "fire")])


class PutRight(unittest.IsolatedAsyncioTestCase):
    setUp, go, start, save, now = (p4.Running.setUp, p4.Running.go, p4.Running.start,
                                   p4.Running.save, p4.Running.now)

    async def asyncSetUp(self):
        self.old_server = server.GRACE
        server.GRACE = 400

    async def asyncTearDown(self):
        server.GRACE = self.old_server
        await p4.Running.asyncTearDown(self)

    async def wait(self, want, secs=4):
        for _ in range(int(secs / 0.05)):
            if self.now() == want:
                return True
            await asyncio.sleep(0.05)
        return False

    async def test_a_board_that_missed_it_is_put_right(self):
        await self.start(2)
        a, b = self.boards
        self.go(2026, 12, 12, 12)
        await self.save(make(look={"pattern": "fire", "brightness": 80}))
        self.go(2026, 12, 12, 18, on=[a])               # b misses it
        self.assertTrue(await self.wait([(True, "fire"), (True, "fire")]), self.now())
        self.assertEqual(b.app.state.data["brightness"], 80)
        self.assertIn("Put right: B2 had missed its schedule", [e[1] for e in a.app.events.list()])
        self.go(2026, 12, 12, 23, on=[a])               # and off
        self.assertTrue(await self.wait([(False, "fire"), (False, "fire")]), self.now())

    async def test_a_change_by_hand_is_left_alone(self):
        await self.start(2)
        a, b = self.boards
        self.go(2026, 12, 12, 12)
        await self.save(make(look={"pattern": "fire"}))
        self.go(2026, 12, 12, 18)
        await api.handle(a.app, "POST", "/api/boards/%s/state" % b.id, {"pattern": "snow"})
        self.assertFalse(await self.wait([(True, "fire"), (True, "fire")], 1.5))
        self.assertEqual(self.now(), [(True, "fire"), (True, "snow")])


class Lost(unittest.IsolatedAsyncioTestCase):
    setUp, asyncTearDown, start = p4.Running.setUp, p4.Running.asyncTearDown, p4.Running.start

    async def test_a_board_that_misses_calls_to_everyone_finds_the_server(self):
        await self.start(2)
        a, b = self.boards
        self.assertTrue(b.app.fleet.server_alive())
        b.stop()
        b.start()
        b.sock.deaf = True
        for _ in range(100):
            if b.app.fleet.server_alive():
                break
            await asyncio.sleep(0.05)
        self.assertTrue(b.app.fleet.server_alive())
        self.assertTrue(a.app.fleet.online(b.id))


    async def test_with_no_address_kept_it_asks_everyone(self):
        await self.start(2)
        a, b = self.boards
        b.stop()
        os.remove(b.root + "/server.json")
        b.start()
        b.sock.deaf = True
        for _ in range(100):
            if b.app.fleet.server_alive():
                break
            await asyncio.sleep(0.05)
        self.assertTrue(b.app.fleet.server_alive())


    async def test_a_board_that_hears_nothing_knows(self):
        import fleet
        old, fleet.DEAF = fleet.DEAF, 1500
        self.addCleanup(setattr, fleet, "DEAF", old)
        await self.start(3)
        a, b, c = self.boards
        await asyncio.sleep(1)
        self.assertFalse(any(x.app.fleet.deaf() for x in self.boards))
        b.sock.recvfrom = lambda size: (_ for _ in ()).throw(OSError())     # nothing comes in
        await asyncio.sleep(2)
        self.assertTrue(b.app.fleet.deaf())
        self.assertFalse(c.app.fleet.deaf())
        a.stop()                                    # no server: c still hears b asking
        await asyncio.sleep(2)
        self.assertFalse(c.app.fleet.deaf())
        self.assertFalse(a.app.fleet.deaf())        # a server is never deaf


    async def test_a_board_whose_reports_do_not_arrive_knows(self):
        import fleet
        old, fleet.CUT = fleet.CUT, 1500
        self.addCleanup(setattr, fleet, "CUT", old)
        await self.start(2)
        a, b = self.boards
        await asyncio.sleep(0.5)
        self.assertFalse(b.app.fleet.cut_off())
        send = b.sock.sendto
        b.sock.sendto = lambda data, address: None if address == a.address else send(data, address)
        await asyncio.sleep(2.5)
        self.assertTrue(b.app.fleet.cut_off())      # it hears a's calls, but no answers
        b.sock.sendto = send
        await asyncio.sleep(0.5)
        self.assertFalse(b.app.fleet.cut_off())
        b.sock.sendto = lambda data, address: None
        a.stop()                                    # the server gone: not cut off
        await asyncio.sleep(2.5)
        self.assertFalse(b.app.fleet.cut_off())


    async def test_a_client_note_goes_to_the_server(self):
        await self.start(2)
        a, b = self.boards
        b.app.fleet.note("Update to 9 started on B2 (was 1)")
        for _ in range(40):
            if any("B2" in e[1] for e in a.app.events.list()):
                break
            await asyncio.sleep(0.05)
        self.assertEqual(a.app.events.list()[0][1], "Update to 9 started on B2 (was 1)")


if __name__ == "__main__":
    unittest.main()
