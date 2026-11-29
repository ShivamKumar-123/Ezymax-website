"""The golden fixture (8-29 Nov 2026, programme rules) is internally consistent with the rules, row by row."""

import csv
import json
import pathlib
import sys
import unittest
from decimal import Decimal as D

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from config import LADDER, MIN_HOLD_SECONDS, REASONS, REWARDS  # noqa: E402
from qualify import Totals, tier_reached  # noqa: E402

# The fixtures are client trading data and the repository is public, so they are not committed: LOT_REWARDS_FIXTURES
# points at the folder (the owner's client-reports/lot-rewards-fixtures), else ./fixtures if someone has a local copy.
import os  # noqa: E402

F = pathlib.Path(os.environ.get("LOT_REWARDS_FIXTURES", pathlib.Path(__file__).resolve().parents[1] / "fixtures"))
HAVE = (F / "calibration_2026-11-08.deals.csv").exists()
if HAVE:
    DEALS = list(csv.DictReader(open(F / "calibration_2026-11-08.deals.csv", encoding="utf-8")))
    CLIENTS = list(csv.DictReader(open(F / "calibration_2026-11-08.clients.csv", encoding="utf-8")))
    SUMMARY = json.load(open(F / "calibration_2026-11-08.summary.json", encoding="utf-8"))


@unittest.skipUnless(HAVE, "golden fixtures not present (set LOT_REWARDS_FIXTURES)")
class Fixture(unittest.TestCase):
    def test_every_zero_has_one_of_the_six_reasons(self):  # R2
        for r in DEALS:
            if D(r["qualifying_lots"]) == 0:
                self.assertIn(r["exclusion_reason"], REASONS, r["deal_id"])
            else:
                self.assertEqual(r["exclusion_reason"], "", r["deal_id"])

    def test_qualifying_lots_are_raw_times_weight(self):
        for r in DEALS:
            if r["exclusion_reason"] == "":
                self.assertEqual(D(r["qualifying_lots"]), (D(r["raw_lots"]) * D(r["weight"])).quantize(D("0.0001")), r["deal_id"])

    def test_hold_reason_matches_the_clock(self):
        for r in DEALS:
            if r["exclusion_reason"] == "hold":
                self.assertLess(int(r["hold_seconds"]), MIN_HOLD_SECONDS)
            if r["exclusion_reason"] == "":
                self.assertGreaterEqual(int(r["hold_seconds"]), MIN_HOLD_SECONDS)

    def test_client_totals_are_the_sum_of_their_deals(self):
        by = {}
        for r in DEALS:
            by.setdefault(r["user_id"], [D("0"), 0, D("0"), 0])
            by[r["user_id"]][0] += D(r["qualifying_lots"])
            by[r["user_id"]][1] += 1 if D(r["qualifying_lots"]) > 0 else 0
            by[r["user_id"]][2] += D(r["qualifying_lots_t12"])
            by[r["user_id"]][3] += 1 if D(r["qualifying_lots_t12"]) > 0 else 0
        for c in CLIENTS:
            lots, trades, lots12, trades12 = by.get(c["user_id"], [D("0"), 0, D("0"), 0])
            self.assertEqual(D(c["qualifying_lots"]), lots.quantize(D("0.0001")), c["user_id"])
            self.assertEqual(int(c["qualifying_trades"]), trades, c["user_id"])
            self.assertEqual(D(c["qualifying_lots_t12"]), lots12.quantize(D("0.0001")), c["user_id"])
            self.assertEqual(int(c["qualifying_trades_t12"]), trades12, c["user_id"])

    def test_hedged_deals_count_for_tiers_1_and_2_only(self):
        for r in DEALS:
            fails = set(filter(None, r["fails"].split(";")))
            self.assertEqual(D(r["qualifying_lots_t12"]) > 0, not (fails - {"hedged"}), r["deal_id"])
            self.assertEqual(D(r["qualifying_lots"]) > 0, not fails, r["deal_id"])

    def test_tier_and_reward_follow_the_ladder(self):
        for c in CLIENTS:
            t = tier_reached(Totals(D(c["qualifying_lots"]), int(c["qualifying_trades"]), int(c["distinct_symbols"])), Totals(D(c["qualifying_lots_t12"]), int(c["qualifying_trades_t12"]), int(c["distinct_symbols_t12"])))
            self.assertEqual(str(t or ""), c["tier_reached"], c["user_id"])
            self.assertEqual(D(c["reward_usd"]), REWARDS[c["reward_basis"]][t] if t else D("0"), c["user_id"])

    def test_summary_totals(self):
        tiered = [c for c in CLIENTS if c["tier"] != "below $100"]
        self.assertEqual(len(tiered), SUMMARY["tiered_clients"])
        self.assertEqual(f"{sum(D(c['qualifying_lots']) for c in tiered):.1f}", SUMMARY["qualifying_lots_total"])
        self.assertEqual(SUMMARY["qualifying_lots_total"], "251.6")
        self.assertEqual(SUMMARY["fee_per_qualifying_lot"], "13.10")
        self.assertEqual([t[0] for t in LADDER], [1, 2, 3, 4])


if __name__ == "__main__":
    unittest.main()
