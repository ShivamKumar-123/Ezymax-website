"""Owner profit assurance: the Owner P&L panel matches the finance / clients totals, the cover tones, the per-client
fee cap (cycle 2+: math, flags, cycle 1 unaffected), the mid-cycle projection, and the exposure watch (thresholds;
a flagged client's reward row is identical to an unflagged one)."""

import pathlib
import sys
import unittest
from decimal import Decimal as D

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import config  # noqa: E402
from ops_common import Cycle, next_cycle  # noqa: E402
from owner import cover_tone, exposure_csv_rows, exposure_rows, owner_pnl, projected_rewards, tier_for_lots  # noqa: E402
from payout import allocate, apply_fee_cap  # noqa: E402
from rules_text import FEE_CAP_TERM, rules_md, terms_version  # noqa: E402


def client(uid, tier="$500", lots="0", reward="0.00", reached="", fee_q="0.00", fee_all=None, comm_all="0.00", markup_all="0.00", raw="0", pnl="0.00", days="0"):
    return {"user_id": str(uid), "tier": tier, "qualifying_lots": lots, "reward_usd": reward, "tier_reached": reached, "revenue_fee_usd": fee_q, "revenue_fee_all_usd": fee_all if fee_all is not None else fee_q, "commission_all_usd": comm_all, "markup_all_usd": markup_all, "raw_lots": raw, "net_pnl_usd": pnl, "active_days": days}


CLIENTS = [
    client(1, "$100", "2.5000", "14.00", "1", fee_q="30.00", fee_all="45.00", comm_all="20.00", markup_all="25.00", raw="3", pnl="-40.00", days="4"),
    client(2, "$2,000", "20.0000", "107.00", "2", fee_q="260.00", fee_all="400.00", comm_all="150.00", markup_all="250.00", raw="25", pnl="650.00", days="9"),
    client(3, "$500", "0.4000", fee_q="5.00", fee_all="12.00", comm_all="2.00", markup_all="10.00", raw="30", pnl="900.00", days="2"),
    client(4, "below $100", "9.0000", "0.00", "", fee_q="100.00", fee_all="100.00", raw="50", pnl="5000.00", days="10"),
]
FIN = [{"user_id": "1", "tier": "$100", "tier_reached": "1", "reward_usd": "14.00", "revenue_fee_usd": "30.00", "last_qualifying_close": "2026-12-03T10:00:00+00:00"},
       {"user_id": "2", "tier": "$2,000", "tier_reached": "2", "reward_usd": "107.00", "revenue_fee_usd": "260.00", "last_qualifying_close": "2026-12-05T10:00:00+00:00"}]


class OwnerPnl(unittest.TestCase):
    def test_panel_numbers_match_the_run_totals(self):
        p = owner_pnl(CLIENTS, FIN, day=9, end_day=21, cap=D("1500"), fee_cap=False)
        self.assertEqual(p["feeRevenueUsd"], 457.0, "enrolled clients' executed deals; the below-$100 client is not enrolled")
        self.assertEqual((p["commissionUsd"], p["markupUsd"]), (172.0, 285.0))
        self.assertEqual(p["feeRevenueCompletersUsd"], 290.0)
        self.assertEqual(p["rewardsEarnedUsd"], 121.0)
        self.assertEqual(p["netUsd"], 336.0)
        self.assertAlmostEqual(p["cover"], 457 / 121, places=6)
        self.assertEqual(p["coverTone"], "ok")
        self.assertEqual(p["poolCapUsd"], 1500.0)
        self.assertIn("Trading P&L of the book is not part of programme economics.", p["labels"]["excludes"])
        self.assertIn("measured", p["labels"]["commissionUsd"])
        self.assertIn("calculated", p["labels"]["markupUsd"])
        self.assertIn("modelled", p["labels"]["projectedRewardsUsd"])

    def test_cover_thresholds(self):
        self.assertEqual(cover_tone(None), "n/a")
        self.assertEqual(cover_tone(D("2.0")), "ok")
        self.assertEqual(cover_tone(D("1.99")), "amber")
        self.assertEqual(cover_tone(D("1.67")), "amber")
        self.assertEqual(cover_tone(D("1.66")), "red")
        self.assertEqual(cover_tone(0.5), "red")

    def test_projection_carries_the_pace_to_day_21_and_never_below_earned(self):
        self.assertEqual(tier_for_lots(D("1.9")), None)
        self.assertEqual(tier_for_lots(D("2")), 1)
        self.assertEqual(tier_for_lots(D("39.9")), 2)
        self.assertEqual(tier_for_lots(D("150")), 4)
        # day 9 of 21: client 2 at 20 lots -> 46.7 lots -> tier 3 ($287); client 1 at 2.5 -> 5.8 -> tier 1 ($14); client 3 at 0.4 -> 0.93 -> nothing
        self.assertEqual(projected_rewards(CLIENTS, 9, 21, basis="full_spread", cap=D("1500")), D("301"))
        self.assertEqual(projected_rewards(CLIENTS, 21, 21, basis="full_spread", cap=D("1500")), D("121"), "on the last day the projection is what is earned")
        self.assertEqual(projected_rewards(CLIENTS, 1, 21, basis="full_spread", cap=D("500")), D("500"), "never above the pool")
        p = owner_pnl(CLIENTS, FIN, day=9, end_day=21, cap=D("1500"), fee_cap=False)
        self.assertEqual(p["projectedRewardsUsd"], 301.0 if config.REWARD_BASIS == "full_spread" else p["projectedRewardsUsd"])
        self.assertAlmostEqual(p["projectedCover"], 457 / 301, places=6)
        self.assertEqual(p["projectedCoverTone"], "red")  # 1.52x < 1.67x


class FeeCap(unittest.TestCase):
    def test_cap_math_and_flags(self):
        rows = apply_fee_cap([{"user_id": "7", "reward_usd": "107.00", "revenue_fee_usd": "100.00", "last_qualifying_close": "t"}, {"user_id": "8", "reward_usd": "14.00", "revenue_fee_usd": "30.00", "last_qualifying_close": "t"}, {"user_id": "9", "reward_usd": "287.00", "revenue_fee_usd": "", "last_qualifying_close": "t"}], D("0.5"), True)
        self.assertEqual([(r["reward_usd"], r["capped"], r["capped_from"], r["fee_revenue_usd"]) for r in rows], [("50.00", "y", "107.00", "100.00"), ("14.00", "n", "", "30.00"), ("0.00", "y", "287.00", "0.00")])
        paid, _ = allocate(rows, D("1500"))
        self.assertEqual([r["user_id"] for r in paid], ["7", "8"], "a reward capped to zero is not paid")

    def test_cycle_1_is_unaffected(self):
        rows = [{"user_id": "7", "reward_usd": "107.00", "revenue_fee_usd": "100.00", "last_qualifying_close": "t"}]
        out = apply_fee_cap(rows, D("0.5"), False)
        self.assertEqual((out[0]["reward_usd"], out[0]["capped"], out[0]["capped_from"]), ("107.00", "n", ""))
        self.assertFalse(Cycle.default().perClientFeeCap)
        self.assertNotIn(FEE_CAP_TERM, rules_md(Cycle.default()))
        self.assertEqual(terms_version(Cycle.default()), "terms-v1")

    def test_published_from_cycle_2_as_terms_v3(self):
        c2 = next_cycle(Cycle.default())
        self.assertTrue(c2.perClientFeeCap)
        t = rules_md(c2)
        self.assertIn(FEE_CAP_TERM, t)
        self.assertIn("capped at 50% of the trading fees (commission and spread) your qualifying trades generated in the window", t)
        self.assertEqual(terms_version(c2), "terms-v3")
        self.assertEqual(sorted(config.TERMS_VERSIONS.values()), ["terms-v1", "terms-v2", "terms-v3"])
        self.assertEqual(D(str(config.PER_CLIENT_FEE_CAP_SHARE)), D("0.5"))


class ExposureWatch(unittest.TestCase):
    def test_flag_thresholds(self):
        flagged = exposure_rows(CLIENTS, pnl_usd=D("500"), min_lots=D("20"))
        self.assertEqual([r["userId"] for r in flagged], [3, 2], "net P&L > 500 and raw lots >= 20; the below-$100 client is not enrolled; sorted by P&L")
        self.assertEqual(flagged[1], {"userId": 2, "tier": "$2,000", "qualifyingLots": 20.0, "rawLots": 25.0, "netPnlUsd": 650.0, "feeRevenueUsd": 400.0, "daysActive": 9})
        self.assertEqual(exposure_rows(CLIENTS, pnl_usd=D("1000"), min_lots=D("20")), [])
        self.assertEqual(exposure_rows(CLIENTS, pnl_usd=D("500"), min_lots=D("26")), [r for r in flagged if r["userId"] == 3])
        rows = exposure_csv_rows(CLIENTS)
        self.assertEqual([(r["user_id"], r["flagged"]) for r in rows], [("1", "n"), ("2", "y"), ("3", "y")])
        self.assertEqual((D(str(config.EXPOSURE_PNL_USD)), D(str(config.EXPOSURE_MIN_RAW_LOTS))), (D("500"), D("20")))

    def test_a_flagged_client_is_paid_exactly_like_an_unflagged_one(self):
        flagged = {"user_id": "2", "reward_usd": "107.00", "revenue_fee_usd": "260.00", "last_qualifying_close": "t"}
        quiet = {"user_id": "5", "reward_usd": "107.00", "revenue_fee_usd": "260.00", "last_qualifying_close": "t"}
        a, b = apply_fee_cap([flagged, quiet], D("0.5"), True)
        self.assertEqual({k: v for k, v in a.items() if k != "user_id"}, {k: v for k, v in b.items() if k != "user_id"})
        paid, _ = allocate([a, b], D("1500"))
        self.assertEqual([r["reward_usd"] for r in paid], ["107.00", "107.00"])
        self.assertNotIn("net_pnl_usd", a, "the payout never sees the book's P&L")


if __name__ == "__main__":
    unittest.main()
