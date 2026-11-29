"""daily.py / payout.py / publish_banners.py: the day-index logic, the allocation under the cap, the prompt text."""

import pathlib
import sys
import tempfile
import unittest
from datetime import date, datetime, timezone
from decimal import Decimal as D

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import config  # noqa: E402
from daily import actions_for, active_share, new_optins  # noqa: E402
from ops_common import Ops, day_index, end_date, start_date  # noqa: E402
from payout import allocate, key_for  # noqa: E402
from publish_banners import payload, prompt_text  # noqa: E402


class DayIndex(unittest.TestCase):
    def test_cycle_1_calendar(self):
        self.assertEqual(start_date(), date(2026, 11, 29))
        self.assertEqual(end_date(), date(2026, 12, 19))
        self.assertEqual(day_index(date(2026, 11, 29)), 1)
        self.assertEqual(day_index(date(2026, 12, 5)), 7)
        self.assertEqual(day_index(date(2026, 12, 8)), 10)
        self.assertEqual(day_index(date(2026, 12, 15)), 17)
        self.assertEqual(day_index(date(2026, 12, 19)), 21)
        self.assertEqual(day_index(date(2026, 12, 20)), 22)
        self.assertEqual(day_index(date(2026, 12, 21)), 23)

    def test_actions_fire_on_the_right_days_and_nowhere_else(self):
        end = day_index(end_date())  # 21
        fired, done = {}, set()  # a run every day: each one-off is recorded the day it fires (progress.json)
        for d in range(1, 26):
            fired[d] = actions_for(d, end, frozenset(done))
            done |= {a for a in fired[d] if a.startswith(("day7", "prompts"))}
        self.assertEqual(fired[7], ["day7_active_share"])
        self.assertEqual(fired[10], ["prompts_day10"])
        self.assertEqual(fired[17], ["prompts_day17"])
        self.assertEqual(fired[21], [])
        self.assertEqual(fired[22], ["payout", "close"])  # END + 1: pay, close into the history, roll or set closed
        self.assertEqual(fired[23], ["payout", "close"])  # idempotent catch-up if the day before was paused
        for d in (1, 2, 3, 4, 5, 6, 8, 9, 11, 12, 13, 14, 15, 16, 18, 19, 20, 21):
            self.assertEqual(fired[d], [], d)


class Enrolment(unittest.TestCase):
    def test_active_share(self):
        cs = [{"tier": "$100", "qualifying_trades": "0", "qualifying_trades_t12": "2"}, {"tier": "$500", "qualifying_trades": "0", "qualifying_trades_t12": "0"}, {"tier": "below $100", "qualifying_trades": "5"}]
        self.assertEqual(active_share(cs), (1, 2))

    def test_new_optins_only_adds_new_eligible(self):
        day0 = datetime(2026, 12, 4, 21, 0, tzinfo=timezone.utc)  # 12-05 00:00 server
        dec = [{"user_id": "1", "eligible": "y"}, {"user_id": "2", "eligible": "n"}, {"user_id": "3", "eligible": "y"}]
        self.assertEqual(new_optins({"1"}, dec, day0), [{"user_id": "3", "opted_in_at": "2026-12-04T21:00:00+00:00"}])


class Allocation(unittest.TestCase):
    def rows(self):
        return [
            {"user_id": "6", "reward_usd": "717.00", "last_qualifying_close": "2026-12-10T10:00:00+00:00"},
            {"user_id": "2", "reward_usd": "287.00", "last_qualifying_close": "2026-12-03T10:00:00+00:00"},
            {"user_id": "691", "reward_usd": "107.00", "last_qualifying_close": "2026-12-18T10:00:00+00:00"},
            {"user_id": "103", "reward_usd": "14.00", "last_qualifying_close": "2026-12-01T10:00:00+00:00"},
            {"user_id": "149", "reward_usd": "14.00", "last_qualifying_close": "2026-12-19T20:00:00+00:00"},
        ]

    def test_completion_order_and_cap(self):
        paid, waiting = allocate(self.rows(), D("1500"))
        self.assertEqual([r["user_id"] for r in paid], ["103", "2", "6", "691", "149"])
        self.assertEqual(paid[-1]["cumulative_usd"], "1139.00")
        self.assertEqual(waiting, [])

    def test_cap_sends_the_rest_to_the_waiting_list(self):
        paid, waiting = allocate(self.rows(), D("1000"))
        self.assertEqual([r["user_id"] for r in paid], ["103", "2"])  # 14 + 287 = 301; the next (717) would breach
        self.assertEqual([r["user_id"] for r in waiting], ["6", "691", "149"])
        self.assertLessEqual(sum(D(r["reward_usd"]) for r in paid), D("1000"))

    def test_key(self):
        self.assertEqual(key_for("42"), "growth:lotreward:42:2026-11-29")


class Prompts(unittest.TestCase):
    def test_text_and_payload(self):
        row = {"user_id": "7", "tier_reached": "", "next_tier": "1", "lots_to_next_tier": "1.36", "days_left": "11", "lots_per_day_needed": "0.12", "qualifying_trades": "2"}
        self.assertEqual(prompt_text(row), ("Lot Rewards: 1.36 lots to tier 1", "11 days left · 0.12 lots/day needed · 2 qualifying trades so far"))
        pl = payload(row, 10, "2026-12-08")
        self.assertEqual(pl["email"], False)
        self.assertEqual(pl["dedupeKey"], "lotreward:prompt:day10:7:2026-12-08")
        self.assertEqual(pl["userId"], 7)


class Markers(unittest.TestCase):
    def test_pause_and_done(self):
        with tempfile.TemporaryDirectory() as d:
            ops = Ops(pathlib.Path(d))
            self.assertFalse(ops.paused())
            ops.set_pause("test")
            self.assertTrue(ops.paused())
            ops.pause.unlink()
            self.assertFalse(ops.paused())


if __name__ == "__main__":
    unittest.main()
