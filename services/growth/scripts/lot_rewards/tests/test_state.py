"""The owner's switch as the runner obeys it: the state matrix (state × day index, API unreachable), the cycle
roll-over, the early-close freeze, the per-cycle ops folder, and the generated rules text (cycle 1 byte-identical to
the published text; the early-termination clause from cycle 2)."""

import json
import os
import pathlib
import sys
import tempfile
import unittest
from datetime import date

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import config  # noqa: E402
from daily import actions_for, plan, status_body  # noqa: E402
from ops_common import CYCLE_FILE_ENV, Cycle, Ops, frozen_end, next_cycle  # noqa: E402
from rules_text import EARLY_CLOSE_CLAUSE, closed_line, rules_md, terms_hash, terms_version  # noqa: E402

END = 21  # cycle 1: 21 days


class StateMatrix(unittest.TestCase):
    def test_running_counts_enrols_prompts_and_rolls_after_the_end(self):
        d7, d10, d17 = frozenset({"day7_active_share"}), frozenset({"day7_active_share", "prompts_day10"}), frozenset({"day7_active_share", "prompts_day10", "prompts_day17"})
        self.assertEqual(plan("running", 1, END), ["count", "enrol"])
        self.assertEqual(plan("running", 7, END), ["count", "enrol", "day7_active_share"])
        self.assertEqual(plan("running", 10, END, done=d7), ["count", "enrol", "prompts_day10"])
        self.assertEqual(plan("running", 17, END, done=d10), ["count", "enrol", "prompts_day17"])
        self.assertEqual(plan("running", 21, END, done=d17), ["count", "enrol"])
        self.assertEqual(plan("running", 22, END, done=d17), ["count", "payout", "close", "roll"])
        self.assertEqual(plan("running", 22, END), ["count", "payout", "close", "roll"], "nothing in-window is sent after the end, done or not")

    def test_closing_runs_the_cycle_to_its_end_then_closes_the_switch_and_starts_nothing(self):
        self.assertEqual(plan("closing", 5, END), ["count", "enrol"])
        self.assertEqual(plan("closing", 10, END, done=frozenset({"day7_active_share"})), ["count", "enrol", "prompts_day10"])
        self.assertEqual(plan("closing", 22, END), ["count", "payout", "close", "set_closed"])
        self.assertNotIn("roll", plan("closing", 22, END))

    def test_closed_now_freezes_counting_no_enrolment_no_prompts_pays_next_day(self):
        self.assertEqual(plan("closed_now", 10, 10), ["count"])  # frozen on day 10: no day-10 prompt
        self.assertEqual(plan("closed_now", 11, 10), ["count", "payout", "close", "set_closed"])
        self.assertEqual(plan("closed_now", 7, 10), ["count"])

    def test_closed_does_nothing_until_the_owner_restarts(self):
        self.assertEqual(plan("closed", 3, END), [])
        self.assertEqual(plan("closed", 30, END), [])
        self.assertEqual(plan("closed", 30, END, cycle_closed=True), [])
        self.assertEqual(plan("running", 30, END, cycle_closed=True), ["start"])
        self.assertEqual(plan("closing", 30, END, cycle_closed=True), [])

    def test_api_unreachable_keeps_counting_never_pays_closes_or_starts(self):
        self.assertEqual(plan(None, 5, END), ["count", "enrol", "warn_api"])
        self.assertEqual(plan(None, 10, END, done=frozenset({"day7_active_share"})), ["count", "enrol", "prompts_day10", "warn_api"])
        self.assertEqual(plan(None, 22, END), ["count", "warn_api"])
        self.assertEqual(plan(None, 30, END, cycle_closed=True), [])

    def test_unknown_state_is_refused(self):
        with self.assertRaises(ValueError):
            plan("paused", 1, END)

    def test_actions_fire_on_the_right_days_and_catch_up_after_the_end(self):
        fired, done = {}, set()
        for d in range(1, 26):
            fired[d] = actions_for(d, END, frozenset(done))
            done |= {a for a in fired[d] if a.startswith(("day7", "prompts"))}
        self.assertEqual(fired[7], ["day7_active_share"])
        self.assertEqual(fired[10], ["prompts_day10"])
        self.assertEqual(fired[17], ["prompts_day17"])
        self.assertEqual(fired[21], [])
        self.assertEqual(fired[22], ["payout", "close"])
        self.assertEqual(fired[23], ["payout", "close"], "a payout postponed by PAUSE or an outage is caught up (idempotent keys)")
        for d in (1, 2, 3, 4, 5, 6, 8, 9, 11, 12, 13, 14, 15, 16, 18, 19, 20, 21):
            self.assertEqual(fired[d], [], d)


class Cycles(unittest.TestCase):
    def test_cycle_1_is_the_default_and_cannot_close_early(self):
        c = Cycle.default()
        self.assertEqual((c.n, c.start, c.end, c.allowEarlyClose, c.postId, c.bannerId, c.dir), (1, "2026-11-29T00:00:00+03:00", "2026-12-19T23:59:59+03:00", False, 3, 4, ""))
        self.assertEqual((c.start_day(), c.end_day(), c.payout_day()), (date(2026, 11, 29), date(2026, 12, 19), date(2026, 12, 20)))

    def test_roll_starts_the_day_after_the_end_for_21_days_same_rules_with_the_clause(self):
        c2 = next_cycle(Cycle.default())
        self.assertEqual((c2.n, c2.start, c2.end), (2, "2026-12-20T00:00:00+03:00", "2027-01-09T23:59:59+03:00"))
        self.assertEqual(c2.rulesVersion, "cycle-1-rules-v1")
        self.assertTrue(c2.allowEarlyClose)
        self.assertEqual(c2.dir, "cycles/2")
        self.assertEqual((c2.postId, c2.bannerId), (3, 4), "the Client Area post and banner are reused: content replaced")
        self.assertEqual((c2.end_day() - c2.start_day()).days + 1, 21)
        c3 = next_cycle(c2)
        self.assertEqual((c3.n, c3.start), (3, "2027-01-10T00:00:00+03:00"))

    def test_restart_from_closed_starts_today(self):
        c = next_cycle(Cycle.default(), start_day=date(2027, 2, 1))
        self.assertEqual((c.start, c.end), ("2027-02-01T00:00:00+03:00", "2027-02-21T23:59:59+03:00"))

    def test_closed_now_freezes_the_end_at_the_instant(self):
        c2 = next_cycle(Cycle.default())
        f = frozen_end(c2, "2026-12-28T14:05:00+03:00")
        self.assertEqual(f.end, "2026-12-28T11:05:00+00:00")
        self.assertEqual(f.closedNowAt, "2026-12-28T14:05:00+03:00")
        self.assertEqual((f.end_day(), f.payout_day()), (date(2026, 12, 28), date(2026, 12, 29)))
        self.assertEqual(f.start, c2.start, "the payout key (start date) does not move")


class OpsFolder(unittest.TestCase):
    def tearDown(self):
        os.environ.pop(CYCLE_FILE_ENV, None)
        import importlib

        importlib.reload(config)

    def test_without_cycle_json_everything_is_cycle_1_at_the_root(self):
        with tempfile.TemporaryDirectory() as d:
            ops = Ops(pathlib.Path(d))
            self.assertEqual(ops.cycle.n, 1)
            self.assertEqual(ops.cdir, pathlib.Path(d))
            self.assertEqual(ops.optins, pathlib.Path(d) / "optins.csv")
            self.assertEqual(ops.log_path.name, "cycle-1-operations.log")
            self.assertEqual(config.CAMPAIGN_END, "2026-12-19T23:59:59+03:00")
            self.assertNotIn(CYCLE_FILE_ENV, os.environ)

    def test_cycle_json_binds_config_and_the_per_cycle_folder(self):
        with tempfile.TemporaryDirectory() as d:
            ops = Ops(pathlib.Path(d))
            ops.write_cycle(next_cycle(ops.cycle))
            self.assertTrue((pathlib.Path(d) / "cycle.json").exists())
            self.assertEqual(ops.cdir, pathlib.Path(d) / "cycles" / "2")
            self.assertEqual(ops.optins.read_text(encoding="utf-8"), "user_id,opted_in_at\n")
            self.assertEqual(ops.log_path.name, "cycle-2-operations.log")
            self.assertEqual(config.CAMPAIGN_START, "2026-12-20T00:00:00+03:00")
            self.assertEqual(config.CYCLE_N, 2)
            self.assertTrue(config.ALLOW_EARLY_CLOSE)
            self.assertEqual(os.environ[CYCLE_FILE_ENV], str(pathlib.Path(d) / "cycle.json"))
            # a second Ops on the same folder reads the same cycle
            again = Ops(pathlib.Path(d))
            self.assertEqual(again.cycle, ops.cycle)
            self.assertEqual(json.loads(ops.cycle_file.read_text(encoding="utf-8"))["n"], 2)

    def test_status_body_carries_the_cycle_and_the_pool(self):
        with tempfile.TemporaryDirectory() as d:
            ops = Ops(pathlib.Path(d))
            fin = [{"user_id": "1", "reward_usd": "14.00", "last_qualifying_close": "2026-12-03T10:00:00+00:00"}, {"user_id": "2", "reward_usd": "107.00", "last_qualifying_close": "2026-12-05T10:00:00+00:00"}]
            b = status_body(ops, 9, 34, 9, fin, None, "running", None)
            self.assertEqual(b["cycle"], {"n": 1, "start": "2026-11-29T00:00:00+03:00", "end": "2026-12-19T23:59:59+03:00", "rulesVersion": "cycle-1-rules-v1", "allowEarlyClose": False, "perClientFeeCap": False})
            self.assertEqual((b["status"]["day"], b["status"]["enrolled"], b["status"]["active"], b["status"]["completers"]), (9, 34, 9, 2))
            self.assertEqual((b["status"]["poolUsed"], b["status"]["poolCap"]), (121.0, 1500.0))
            self.assertEqual((b["status"]["nextPayout"], b["status"]["nextCycleStart"]), ("2026-12-20", "2026-12-20"))
            self.assertIsNone(status_body(ops, 9, 34, 9, fin, None, "closing", None)["status"]["nextCycleStart"])
            self.assertFalse(b["status"]["paused"])


class RulesText(unittest.TestCase):
    def test_cycle_1_text_is_the_published_text(self):
        t = rules_md(Cycle.default())
        self.assertIn("# Lot Rewards — rules (cycle 1)", t)
        self.assertIn("**Campaign period.** 29 November 2026, 00:00:00 to 19 December 2026, 23:59:59, server time (GMT+3).\n", t)
        self.assertNotIn(EARLY_CLOSE_CLAUSE, t)
        self.assertIn("in-app notices at day 10 (8 December) and day 17 (15 December)", t)
        self.assertIn("on 20 December (the day after the window ends)", t)
        self.assertIn("· config hash `d589602c8b69` · terms `terms-v1` · published 2026-11-29; live from 2026-11-29 00:00 server time by operator decision.", t)
        published = pathlib.Path(os.environ.get("LOT_REWARDS_PUBLISHED_RULES", "/nonexistent"))
        if published.exists():  # client-reports/cycles/cycle-1/cycle-1-rules-published.md (outside the repo): identical apart from the terms token
            self.assertEqual(t.replace(" · terms `terms-v1`", "").strip(), published.read_text(encoding="utf-8").replace("\r\n", "\n").strip())

    def test_terms_versions_are_labelled_and_the_cycle_2_wording_differs(self):
        self.assertEqual(terms_version(Cycle.default()), "terms-v1")
        self.assertEqual(terms_version(next_cycle(Cycle.default())), "terms-v3", "cycle 2: early-termination clause + per-client fee cap")
        self.assertEqual(terms_version(next_cycle(next_cycle(Cycle.default()))), "terms-v3", "cycle 3 has the same wording as cycle 2")
        self.assertEqual(terms_version(Cycle(**{**next_cycle(Cycle.default()).to_json(), "perClientFeeCap": False})), "terms-v2", "the clause alone is terms-v2")
        self.assertEqual(len({terms_hash(False), terms_hash(True), terms_hash(True, True)}), 3)
        self.assertEqual(sorted(config.TERMS_VERSIONS.values()), ["terms-v1", "terms-v2", "terms-v3"], "a wording change needs a new label in config.TERMS_VERSIONS")

    def test_cycle_2_text_has_the_clause_and_its_own_dates(self):
        t = rules_md(next_cycle(Cycle.default()), published=date(2026, 12, 20))
        self.assertIn("# Lot Rewards — rules (cycle 2)", t)
        self.assertIn(f"**Campaign period.** 20 December 2026, 00:00:00 to 9 January 2027, 23:59:59, server time (GMT+3). {EARLY_CLOSE_CLAUSE}\n", t)
        self.assertIn("in-app notices at day 10 (29 December) and day 17 (5 January)", t)
        self.assertIn("on 10 January (the day after the window ends)", t)
        self.assertIn("Rules version `cycle-1-rules-v1` · config hash `d589602c8b69` · terms `terms-v3` · cycle 2 terms published 2026-12-20.", t)
        # the qualifying rules themselves are the same text
        for s in ("**Minimum hold time.** 30 minutes", "| 4 | 100 | 15 | 3 | $717 |", "**Reward pool.** $1,500 in total."):
            self.assertIn(s, t)
            self.assertIn(s, rules_md(Cycle.default()))

    def test_closing_lines(self):
        c2 = frozen_end(next_cycle(Cycle.default()), "2026-12-28T14:05:00+03:00")
        self.assertIn("closed early on 2026-12-28T14:05:00+03:00 by notice", closed_line(c2, True))
        self.assertIn("ended on 9 January 2027", closed_line(next_cycle(Cycle.default()), False))
        self.assertIn("Lot Rewards is currently closed — the next cycle will be announced here.", closed_line(c2, True))


if __name__ == "__main__":
    unittest.main()
