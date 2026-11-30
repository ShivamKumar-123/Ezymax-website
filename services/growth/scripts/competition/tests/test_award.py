"""The award run: the gate decision per tier from a run's ranking, the cash ceiling that no table can breach, the
idempotency key, the winners file and its anonymised copy (never an id), and the entry / eligibility decisions of
run_window (first-ever deposit only, IB-referred and managed accounts excluded)."""

import csv
import io
import json
import pathlib
import sys
import unittest
from datetime import datetime, timezone
from decimal import Decimal as D

HERE = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(1, str(HERE.parent / "lot_rewards"))
import comp_config as config  # noqa: E402
import rank as ranking  # noqa: E402
from award import ANON_FIELDS, FIELDS, decide, key_for  # noqa: E402
from run_window import assign_pseudonyms, eligible, first_deposits  # noqa: E402

UTC = timezone.utc
PRIZES = [
    {"depositTier": 100, "positionFrom": 1, "positionTo": 1, "name": "Royal Enfield Continental GT 650", "prizeCostUsd": 3800},
    {"depositTier": 100, "positionFrom": 2, "positionTo": 10, "name": "Luxury cruise trip", "prizeCostUsd": 900},
    {"depositTier": 300, "positionFrom": 1, "positionTo": 1, "name": "Mahindra Thar", "prizeCostUsd": None},
]


def ranked_rows(n: int, tier: int = 100, lots_from: int = 30) -> list[dict]:
    return [{"deposit_tier": str(tier), "rank": str(i), "user_id": str(100 + i), "pseudonym": f"Trader #{i}", "qualifying_lots": str(lots_from - i), "qualifying_trades": "5", "qualified": "y", "last_qualifying_close": f"2026-12-{10 + i:02d}T10:00:00+00:00"} for i in range(1, n + 1)]


def summary_for(tier: int, fee: float, entrants: int, qualified: int) -> dict:
    tiers = [{"depositUsd": int(t), "entrants": 0, "qualified": 0, "feeRevenueUsd": 0.0} for t in config.DEPOSIT_TIERS]
    for t in tiers:
        if t["depositUsd"] == tier:
            t.update(entrants=entrants, qualified=qualified, feeRevenueUsd=fee)
    return {"tiers": tiers}


class Decide(unittest.TestCase):
    def test_enough_cover_awards_the_physical_prizes_and_no_money_moves(self):
        cost = 3800 + 900 * 9
        awards, decisions = decide(summary_for(100, cost * 2.0, 12, 12), ranked_rows(12), {"prizes": PRIZES})
        d100 = next(d for d in decisions if d["depositUsd"] == 100)
        self.assertEqual(d100["gate"], "open", d100["why"])
        self.assertTrue(d100["gateFinal"])
        self.assertEqual(d100["prizeCostUsd"], float(cost))
        self.assertEqual(len(awards), 10)
        self.assertTrue(all(a["award_kind"] == "prize" and a["cash_usd"] == D("0") for a in awards))
        self.assertEqual(d100["cashUsd"], 0.0)

    def test_too_little_cover_pays_the_published_cash_and_never_more_than_the_share(self):
        awards, decisions = decide(summary_for(100, 4000, 12, 12), ranked_rows(12), {"prizes": PRIZES})
        d100 = next(d for d in decisions if d["depositUsd"] == 100)
        self.assertEqual(d100["gate"], "cash")
        self.assertTrue(all(a["award_kind"] == "cash" for a in awards))
        total = sum(a["cash_usd"] for a in awards)
        self.assertLessEqual(total, D("4000") * config.CASH_SHARE)
        self.assertEqual(awards[0]["cash_usd"], (D("4000") * D("0.25") * D("0.60")).quantize(D("0.01")))

    def test_a_tier_below_the_minimum_entrants_awards_nothing(self):
        awards, decisions = decide(summary_for(100, 1_000_000, 4, 4), ranked_rows(4), {"prizes": PRIZES})
        d100 = next(d for d in decisions if d["depositUsd"] == 100)
        self.assertEqual(d100["gate"], "rolled")
        self.assertEqual(awards, [])

    def test_a_tier_whose_prize_has_no_cost_on_file_can_only_be_cash(self):
        rows = ranked_rows(12, tier=300)
        awards, decisions = decide(summary_for(300, 1_000_000, 12, 12), rows, {"prizes": PRIZES})
        d300 = next(d for d in decisions if d["depositUsd"] == 300)
        self.assertEqual(d300["gate"], "cash", d300["why"])
        self.assertFalse(d300["prizeCostKnown"])
        self.assertTrue(all(a["award_kind"] == "cash" for a in awards))

    def test_a_table_that_would_pay_more_than_the_share_is_refused(self):
        """The ceiling is independent of the share table: a doctored POSITION_SHARES cannot overpay."""
        original = dict(config.POSITION_SHARES)
        try:
            config.POSITION_SHARES[1] = D("9")
            with self.assertRaises(RuntimeError):
                decide(summary_for(100, 4000, 12, 12), ranked_rows(12), {"prizes": PRIZES})
        finally:
            config.POSITION_SHARES.clear()
            config.POSITION_SHARES.update(original)

    def test_no_prize_table_for_a_tier_awards_nothing_in_it(self):
        awards, decisions = decide(summary_for(1000, 100000, 12, 12), ranked_rows(12, tier=1000), {"prizes": PRIZES})
        self.assertEqual([a for a in awards if a["deposit_tier"] == 1000], [])


class Keys(unittest.TestCase):
    def test_the_idempotency_key_is_per_client_and_per_window_start(self):
        self.assertEqual(key_for(42, "2026-12-01"), "growth:competition:42:2026-12-01")
        self.assertNotEqual(key_for(42, "2026-12-01"), key_for(42, "2026-12-31"))
        self.assertNotEqual(key_for(42, "2026-12-01"), key_for(43, "2026-12-01"))
        self.assertNotIn("lotreward", key_for(42, "2026-12-01"), "never the Lot Rewards key space")


class Files(unittest.TestCase):
    def test_the_anonymised_winners_file_has_no_id_column(self):
        self.assertIn("user_id", FIELDS)
        self.assertNotIn("user_id", ANON_FIELDS)
        self.assertIn("pseudonym", ANON_FIELDS)
        rows = [{"window": 1, "deposit_tier": 100, "position": 1, "user_id": 123, "pseudonym": "Trader #1", "qualifying_lots": "12.0000", "prize_name": "x", "award_kind": "cash", "cash_usd": "61.50", "gate": "cash"}]
        buf = io.StringIO()
        w = csv.DictWriter(buf, fieldnames=ANON_FIELDS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
        self.assertNotIn("123", buf.getvalue())
        self.assertIn("Trader #1", buf.getvalue())

    def test_pseudonyms_are_stable_in_entry_order(self):
        rows = [
            {"user_id": "9", "credited_at": "2026-12-03T00:00:00+00:00"},
            {"user_id": "4", "credited_at": "2026-12-01T00:00:00+00:00"},
        ]
        names = assign_pseudonyms(rows, {})
        self.assertEqual(names, {4: "Trader #1", 9: "Trader #2"})
        later = assign_pseudonyms(rows + [{"user_id": "11", "credited_at": "2026-12-09T00:00:00+00:00"}], names)
        self.assertEqual(later[4], "Trader #1", "an existing pseudonym never changes")
        self.assertEqual(later[11], "Trader #3")


class Entry(unittest.TestCase):
    def setUp(self):
        self.users = {1: {"user_id": "1", "email": "a@b.com", "status": "active", "kyc_status": "verified", "country": "in"}}
        self.staff = set()
        self.ib = {}
        self.groups = {1: ["standard"]}

    def test_the_published_exclusions(self):
        self.assertEqual(eligible(1, self.users, self.staff, self.ib, self.groups), (True, "eligible"))
        self.assertEqual(eligible(2, self.users, self.staff, self.ib, self.groups)[1], "unknown_client")
        self.assertEqual(eligible(1, {1: {**self.users[1], "status": "suspended"}}, self.staff, self.ib, self.groups)[1], "not_active")
        self.assertEqual(eligible(1, {1: {**self.users[1], "kyc_status": "pending"}}, self.staff, self.ib, self.groups)[1], "kyc_not_verified")
        self.assertEqual(eligible(1, self.users, {"a@b.com"}, self.ib, self.groups)[1], "staff")
        self.assertEqual(eligible(1, self.users, self.staff, {1: {"parent_id": "7"}}, self.groups)[1], "ib_referred")
        self.assertEqual(eligible(1, self.users, self.staff, {1: {"parent_id": "", "self_referral": "ip", "abuse_cleared": "f"}}, self.groups)[1], "ib_self_referral")
        self.assertEqual(eligible(1, self.users, self.staff, {1: {"parent_id": "", "self_referral": "ip", "abuse_cleared": "t"}}, self.groups), (True, "eligible"))
        self.assertEqual(eligible(1, self.users, self.staff, self.ib, {})[1], "no_live_account")
        self.assertEqual(eligible(1, self.users, self.staff, self.ib, {1: ["pamm", "copy"]})[1], "only_excluded_groups")
        self.assertEqual(eligible(1, self.users, self.staff, self.ib, {1: ["pamm", "standard"]}), (True, "eligible"), "one eligible account is enough")

    def test_first_deposit_is_the_earliest_ever(self, ):
        import tempfile

        with tempfile.TemporaryDirectory() as d:
            p = pathlib.Path(d)
            (p / "deposits.csv").write_text(
                "user_id,amount_usd,credited_at\n"
                "5,1000,2026-12-05T10:00:00+00:00\n"
                "5,100,2026-11-01T10:00:00+00:00\n"
                "6,300,2026-12-06T10:00:00+00:00\n",
                encoding="utf-8",
            )
            f = first_deposits(p)
            self.assertEqual(f[5][1], D("100"), "the earliest deposit decides, not the biggest")
            self.assertEqual(f[5][0], datetime(2026, 11, 1, 10, tzinfo=UTC))
            self.assertEqual(f[6][1], D("300"))


if __name__ == "__main__":
    unittest.main()
