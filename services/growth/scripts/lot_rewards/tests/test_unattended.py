"""Cycle 2+ unattended: the roll (no key collision, no gap day, fresh pool, cycle-1 folders untouched), the Client
Area and status payloads carry the new cycle's dates and none of the old, missed days are caught up, the PAUSE is
cleared only from the Back Office mark, the website expectations, and the simulate mode touches nothing outside."""

import hashlib
import importlib
import json
import os
import pathlib
import sys
import tempfile
import unittest
from datetime import date, datetime, timezone

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import config  # noqa: E402
from daily import actions_for, banner_payload, plan, post_payload, rules_payload, website_expectations  # noqa: E402
from ops_common import CYCLE_FILE_ENV, Cycle, External, Ops, frozen_end, next_cycle  # noqa: E402
from payout import key_for  # noqa: E402
from rules_text import EARLY_CLOSE_CLAUSE  # noqa: E402

CYCLE1_STRINGS = ("29 November", "19 December", "19 Dec", "2026-11-29", "2026-12-19", "cycle 1", "Cycle 1")
END = 21


def tree_hashes(root: pathlib.Path, skip: tuple[str, ...] = ()) -> dict:
    out = {}
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root).as_posix()
        if p.is_file() and not any(rel.startswith(s) for s in skip):
            out[rel] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


class Rebind(unittest.TestCase):
    def tearDown(self):
        os.environ.pop(CYCLE_FILE_ENV, None)
        importlib.reload(config)


class TheRoll(Rebind):
    def test_no_payout_key_collision_between_cycles(self):
        with tempfile.TemporaryDirectory() as d:
            ops = Ops(pathlib.Path(d))
            k1 = key_for(42)
            ops.write_cycle(next_cycle(ops.cycle))
            k2 = key_for(42)
            self.assertEqual(k1, "growth:lotreward:42:2026-11-29")
            self.assertEqual(k2, "growth:lotreward:42:2026-12-20")
            self.assertNotEqual(k1, k2)

    def test_no_gap_day_and_fresh_enrolment_pool_and_folder(self):
        c1 = Cycle.default()
        c2 = next_cycle(c1)
        self.assertEqual(c2.start_day(), c1.end_day().replace(day=20))
        self.assertEqual((c2.start_day() - c1.end_day()).days, 1, "cycle 2 starts the day after cycle 1 ends")
        self.assertEqual(c2.start, "2026-12-20T00:00:00+03:00")
        self.assertEqual(c2.end, "2027-01-09T23:59:59+03:00")
        with tempfile.TemporaryDirectory() as d:
            ops = Ops(pathlib.Path(d))
            ops.optins.write_text("user_id,opted_in_at\n8,2026-11-28T21:00:00+00:00\n", encoding="utf-8")
            (ops.cdir / "payouts_2026-12-20.csv").write_text("user_id,reward_usd,status\n8,14.00,booked\n", encoding="utf-8")
            ops.write_cycle(c2)
            self.assertEqual(ops.optins.read_text(encoding="utf-8"), "user_id,opted_in_at\n", "enrolment starts empty: recomputed at START")
            self.assertEqual(list(ops.cdir.glob("payouts_*.csv")), [], "the pool starts fresh: no payouts in the new folder")
            self.assertEqual(ops.progress(), {}, "no one-off action of the old cycle carries over")
            self.assertEqual(ops.cdir, pathlib.Path(d) / "cycles" / "2")

    def test_cycle_1_folders_are_untouched_by_the_roll(self):
        with tempfile.TemporaryDirectory() as d:
            root = pathlib.Path(d)
            ops = Ops(root)
            ops.optins.write_text("user_id,opted_in_at\n8,2026-11-28T21:00:00+00:00\n", encoding="utf-8")
            (root / "runs" / "2026-12-19").mkdir(parents=True)
            (root / "runs" / "2026-12-19" / "finance.csv").write_text("user_id\n8\n", encoding="utf-8")
            (root / "payouts_2026-12-20.csv").write_text("user_id,reward_usd,status\n8,14.00,booked\n", encoding="utf-8")
            (root / "results").mkdir()
            (root / "results" / "cycle-1-results.md").write_text("# results\n", encoding="utf-8")
            ops.mark("payout")
            before = tree_hashes(root, skip=("cycle.json",))
            ops.write_cycle(Cycle(**{**ops.cycle.to_json(), "closedAt": "2026-12-20T00:30:00+03:00"}))
            ops.write_cycle(next_cycle(ops.cycle))
            ops.mark("website_check_pending", {"newEnd": ops.cycle.end, "oldEnd": "2026-12-19T23:59:59+03:00"})
            after = tree_hashes(root, skip=("cycle.json", "cycles/"))
            self.assertEqual(before, after, "every cycle-1 file is byte-identical after the roll")
            self.assertTrue((root / "cycles" / "2" / "progress.json").exists())

    def test_closed_now_keeps_the_key_and_moves_the_payout(self):
        c2 = frozen_end(next_cycle(Cycle.default()), "2026-12-28T14:05:00+03:00")
        self.assertEqual(c2.start, "2026-12-20T00:00:00+03:00")
        self.assertEqual(c2.payout_day(), date(2026, 12, 29))


class Payloads(unittest.TestCase):
    def setUp(self):
        self.c2 = next_cycle(Cycle.default())

    def assert_no_cycle_1_date(self, text: str, where: str):
        for s in CYCLE1_STRINGS:
            self.assertNotIn(s, text, f"{where} carries the cycle-1 string {s!r}")

    def test_post_payload_has_the_new_dates_the_clause_and_no_cycle_1_date(self):
        p = post_payload(self.c2)
        self.assertEqual(p["title"], "Lot Rewards — rules (cycle 2)")
        self.assertIn("20 December 2026 to 9 January 2027", p["body"])
        self.assertIn("credited to your wallet on 10 January 2027", p["body"])
        self.assertIn("ended early by notice", p["body"])
        self.assertIn(EARLY_CLOSE_CLAUSE, p["content"])
        self.assertIn("# Lot Rewards — rules (cycle 2)", p["content"])
        self.assertTrue(p["ctaUrl"].startswith("https://"))
        self.assert_no_cycle_1_date(json.dumps(p, ensure_ascii=False), "post payload")

    def test_banner_payload_follows_the_cycle(self):
        b = banner_payload(self.c2)
        self.assertEqual((b["startsAt"], b["endsAt"], b["active"]), ("2026-12-20T00:00:00+03:00", "2027-01-09T23:59:59+03:00", True))
        self.assertIn("until 9 January 2027", b["body"])
        self.assertEqual(b["ctaUrl"], "/updates/3")
        self.assertEqual(b["title"], "Lot Rewards — cycle 2 is live")
        self.assert_no_cycle_1_date(json.dumps(b, ensure_ascii=False), "banner payload")

    def test_rules_payload_and_cycle_1_text_unchanged(self):
        r1, r2 = rules_payload(Cycle.default()), rules_payload(self.c2)
        self.assertEqual((r1["n"], r1["rulesVersion"], r1["configHash"], r1["termsVersion"]), (1, "cycle-1-rules-v1", "d589602c8b69", "terms-v1"))
        self.assertEqual((r2["n"], r2["rulesVersion"], r2["configHash"], r2["termsVersion"]), (2, "cycle-1-rules-v1", "d589602c8b69", "terms-v3"))
        self.assertNotIn(EARLY_CLOSE_CLAUSE, r1["rulesMd"])
        self.assertIn(EARLY_CLOSE_CLAUSE, r2["rulesMd"])
        self.assertIn("published 2026-11-29; live from 2026-11-29 00:00 server time by operator decision.", r1["rulesMd"])
        self.assertIn("cycle 2 terms published 2026-12-20.", r2["rulesMd"], "the publication date is the cycle start: the push is idempotent")
        self.assert_no_cycle_1_date(r2["rulesMd"], "cycle-2 rules text")

    def test_status_cycle_block_for_cycle_2(self):
        self.assert_no_cycle_1_date(json.dumps(self.c2.api_cycle()), "status cycle block")
        self.assertTrue(self.c2.api_cycle()["allowEarlyClose"])
        self.assertTrue(self.c2.api_cycle()["perClientFeeCap"])
        self.assertFalse(Cycle.default().api_cycle()["perClientFeeCap"])

    def test_website_expectations_after_the_roll(self):
        must, must_not = website_expectations(self.c2, Cycle.default())
        self.assertEqual(must, ["9 January 2027", "Live until 9 Jan"])
        self.assertEqual(must_not, ["19 December 2026", "Live until 19 Dec", "2026-12-19"])


class CatchUp(unittest.TestCase):
    def test_missed_day_prompts_and_day7_are_caught_up_once(self):
        d7 = frozenset({"day7_active_share"})
        self.assertEqual(actions_for(11, END, d7), ["prompts_day10"], "the day-10 run failed: day 11 sends the prompt")
        self.assertEqual(actions_for(11, END, d7 | {"prompts_day10"}), [])
        self.assertEqual(actions_for(11, END), ["day7_active_share", "prompts_day10"], "two missed runs: both caught up")
        self.assertEqual(actions_for(9, END), ["day7_active_share"])
        self.assertEqual(actions_for(9, END, frozenset({"day7_active_share"})), [])
        self.assertEqual(actions_for(18, END), ["day7_active_share", "prompts_day10", "prompts_day17"])
        self.assertEqual(actions_for(18, END, frozenset({"day7_active_share", "prompts_day10"})), ["prompts_day17"])
        self.assertEqual(actions_for(22, END, frozenset({"prompts_day17"})), ["payout", "close"], "after the end only payout + close; nothing in-window is sent late")

    def test_missed_payout_day_is_caught_up(self):
        self.assertEqual(plan("running", 23, END), ["count", "payout", "close", "roll"])
        self.assertEqual(plan("closing", 25, END), ["count", "payout", "close", "set_closed"])
        self.assertEqual(plan("running", 23, END, cycle_closed=True), ["start"])

    def test_plan_respects_done(self):
        self.assertEqual(plan("running", 10, END, done=frozenset({"day7_active_share", "prompts_day10"})), ["count", "enrol"])
        self.assertEqual(plan("running", 12, END, done=frozenset({"day7_active_share"})), ["count", "enrol", "prompts_day10"])
        self.assertEqual(plan("closed_now", 12, 11), ["count", "payout", "close", "set_closed"])


class PauseClearing(unittest.TestCase):
    def test_pause_is_removed_only_when_the_back_office_mark_is_newer(self):
        with tempfile.TemporaryDirectory() as d:
            ops = Ops(pathlib.Path(d))
            ops.pause.write_text("2026-12-20T00:40:00+00:00 payout: the two finance.csv runs differ\n", encoding="utf-8")
            self.assertIsNone(ops.clear_pause_if_marked(None))
            self.assertIsNone(ops.clear_pause_if_marked({"pauseClearedAt": None}))
            self.assertIsNone(ops.clear_pause_if_marked({"pauseClearedAt": "2026-12-19T10:00:00Z", "pauseClearedBy": "staff:7"}), "an older mark (a previous clear) does not count")
            self.assertTrue(ops.paused())
            line = ops.clear_pause_if_marked({"pauseClearedAt": "2026-12-20T08:00:00Z", "pauseClearedBy": "Mira Shah (staff:7)"})
            self.assertIn("cleared from the Back Office by Mira Shah (staff:7)", line)
            self.assertFalse(ops.paused())
            os.environ.pop(CYCLE_FILE_ENV, None)
            importlib.reload(config)


class SimulateMode(unittest.TestCase):
    def test_external_calls_are_logged_and_not_made(self):
        with tempfile.TemporaryDirectory() as d:
            ops = Ops(pathlib.Path(d))
            ext = External(ops, "simulate")
            self.assertFalse(ext.live)
            st, res = ext.put_status({"cycle": {"n": 2}})
            self.assertEqual((st, res), (200, {"simulated": True}))
            ext.put_rules(rules_payload(next_cycle(Cycle.default())))
            ext.banner_patch(4, banner_payload(next_cycle(Cycle.default())))
            ext.post_cycle({"n": 1})
            self.assertEqual(ext.check_site(["x"], ["y"]), (True, "simulated"))
            self.assertEqual([c["what"] for c in ext.calls], ["PUT lot-rewards/status", "PUT lot-rewards/rules", "PATCH banners/4", "POST lot-rewards/cycles", "CHECK ezymex.com"])
            log = ops.log_path.read_text(encoding="utf-8")
            self.assertEqual(log.count("WOULD "), 5)
            self.assertNotIn("x-ezymex-internal", log)
            os.environ.pop(CYCLE_FILE_ENV, None)
            importlib.reload(config)


if __name__ == "__main__":
    unittest.main()
