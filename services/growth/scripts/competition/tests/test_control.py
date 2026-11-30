"""Owner control: the published numbers of a window (the owner's next-window settings are applied at the roll and
never to an open window), disqualifications (excluded from the ranking, reversible), the entrants feed, the gate
panel with real prize costs, and inactive prizes."""

import pathlib
import sys
import tempfile
import unittest
from decimal import Decimal as D

HERE = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(1, str(HERE.parent / "lot_rewards"))
import comp_config as config  # noqa: E402
import rank as ranking  # noqa: E402
from comp_daily import entrant_rows, gate_projection  # noqa: E402
from comp_ops import Ops, Window, next_window  # noqa: E402
from comp_rules_text import rules_md, terms_version  # noqa: E402

PRIZES = [
    {"depositTier": 100, "positionFrom": 1, "positionTo": 1, "name": "Royal Enfield Continental GT 650", "prizeCostUsd": 4500, "costSource": "estimate", "active": True},
    {"depositTier": 100, "positionFrom": 2, "positionTo": 10, "name": "Luxury cruise trip", "prizeCostUsd": 1500, "costSource": "estimate", "active": True},
    {"depositTier": 300, "positionFrom": 1, "positionTo": 1, "name": "Mahindra Thar", "prizeCostUsd": 20000, "costSource": "owner", "active": True},
    {"depositTier": 1000, "positionFrom": 1, "positionTo": 1, "name": "Mercedes", "prizeCostUsd": 75000, "costSource": "estimate", "active": False},
]


def entrant(uid, lots, tier=100, trades=3, dq=False, close="2026-12-10T10:00:00+00:00"):
    return {"user_id": uid, "deposit_tier": tier, "qualifying_lots": str(lots), "qualifying_trades": trades,
            "last_qualifying_close": close, "disqualified": dq, "pseudonym": f"Trader #{uid}", "raw_lots": "20",
            "first_deposit_usd": "100.00", "credited_at": "2026-12-02T09:00:00+00:00", "fee_revenue_usd": "40.00",
            "state": "disqualified" if dq else "active", "rank": None}


class WindowRules(unittest.TestCase):
    def test_a_window_carries_its_own_published_numbers(self):
        w = Window.default()
        a = w.api_window()
        self.assertEqual(a["depositTiers"], [100, 300, 1000])
        self.assertEqual((a["windowDays"], a["minQualifiedEntrants"], a["coverMultiple"], a["cashShare"]), (30, 10, 2.0, 0.25))
        self.assertEqual(a["positionShares"], {"1": 0.6, "2": 0.2, "3": 0.1})
        r = ranking.Rules.of(a)
        self.assertEqual(r.cover_multiple, D("2.0"))
        self.assertEqual(r.min_qualified, 10)

    def test_the_owners_settings_apply_at_the_roll_and_never_to_the_open_window(self):
        w1 = Window.default()
        settings = {"windowDays": 45, "minQualifiedEntrants": 25, "coverMultiple": 3.0, "cashShare": 0.2,
                    "depositTiers": [200, 500, 2000], "positionShares": {"1": 0.5, "2": 0.3, "3": 0.2}, "splitShare": 0.05}
        w2 = next_window(w1, settings=settings)
        # the open window is untouched
        self.assertEqual(w1.api_window()["windowDays"], 30)
        self.assertEqual(w1.api_window()["coverMultiple"], 2.0)
        # the next one carries the owner's numbers, and its length follows them
        a = w2.api_window()
        self.assertEqual(a["windowDays"], 45)
        self.assertEqual((w2.end_day() - w2.start_day()).days + 1, 45)
        self.assertEqual(a["minQualifiedEntrants"], 25)
        self.assertEqual(a["coverMultiple"], 3.0)
        self.assertEqual(a["depositTiers"], [200, 500, 2000])
        r = ranking.Rules.of(a)
        self.assertEqual(r.shares, {1: D("0.5"), 2: D("0.3"), 3: D("0.2")})
        self.assertEqual(r.split_share, D("0.05"))
        # and window 3 inherits them when the owner changes nothing
        w3 = next_window(w2, settings={})
        self.assertEqual(w3.api_window()["windowDays"], 45)
        self.assertEqual(w3.api_window()["coverMultiple"], 3.0)

    def test_the_published_text_of_a_window_states_its_own_numbers(self):
        w2 = next_window(Window.default(), settings={"minQualifiedEntrants": 25, "coverMultiple": 3.0, "cashShare": 0.2})
        t = rules_md(w2, PRIZES)
        self.assertIn("at least 25 qualified entrants", t)
        self.assertIn("at least 3.0× the total cost", t)
        self.assertIn("its share of 20% of that tier's fee revenue", t)
        # changed wording = a new, unlabelled terms version until the owner's change is labelled on purpose
        self.assertEqual(terms_version(), "comp-terms-v1", "the canonical wording is unchanged")

    def test_an_inactive_prize_is_not_published_and_not_awarded(self):
        t = rules_md(Window.default(), PRIZES)
        self.assertIn("Mahindra Thar", t)
        self.assertNotIn("Mercedes", t, "an inactive prize is not in the published table")
        self.assertEqual([p["name"] for p in ranking.active_prizes(PRIZES)], ["Royal Enfield Continental GT 650", "Luxury cruise trip", "Mahindra Thar"])


class Disqualification(unittest.TestCase):
    def test_a_disqualified_entrant_never_ranks_and_the_others_move_up(self):
        rows = [entrant(1, "30"), entrant(2, "20", dq=True), entrant(3, "10")]
        ranked = ranking.rank_tier(rows)
        by_id = {r["user_id"]: r for r in ranked}
        self.assertEqual(by_id[1]["rank"], 1)
        self.assertIsNone(by_id[2]["rank"], "a disqualified entrant has no position")
        self.assertFalse(by_id[2]["qualified"])
        self.assertEqual(by_id[3]["rank"], 2, "the entrant below moves up")

    def test_reinstating_restores_the_position(self):
        rows = [entrant(1, "30"), entrant(2, "20", dq=True), entrant(3, "10")]
        back = [{**r, "disqualified": False} for r in rows]
        ranked = {r["user_id"]: r["rank"] for r in ranking.rank_tier(back)}
        self.assertEqual(ranked, {1: 1, 2: 2, 3: 3})

    def test_a_disqualified_entrant_is_not_counted_towards_the_minimum(self):
        rows = [entrant(i, "5") for i in range(1, 11)]
        rows[0]["disqualified"] = True
        ranked = ranking.rank_tier(rows)
        qualified = [r for r in ranked if r["qualified"]]
        self.assertEqual(len(qualified), 9)
        gate, why = ranking.gate_for(len(qualified), D("1000000"), PRIZES[:2])
        self.assertEqual(gate, "rolled", why)

    def test_a_disqualified_entrant_is_never_awarded(self):
        rows = [entrant(i, str(40 - i)) for i in range(1, 13)]
        rows[0]["disqualified"] = True
        ranked = ranking.rank_tier(rows)
        cost = D("4500") + D("1500") * 9
        gate, _, awards = ranking.awards_for_tier(ranked, PRIZES[:2], cost * 2)
        self.assertEqual(gate, "open")
        self.assertNotIn(1, [a["user_id"] for a in awards])
        self.assertEqual(awards[0]["user_id"], 2, "the next entrant takes first place")


class EntrantsFeed(unittest.TestCase):
    def test_the_rows_the_back_office_gets(self):
        ranked = ranking.rank_tier([entrant(7, "12.5"), entrant(8, "2", dq=True)])
        rows = entrant_rows(ranked)
        self.assertEqual(rows[0]["userId"], 7)
        self.assertEqual(rows[0]["pseudonym"], "Trader #7")
        self.assertEqual(rows[0]["rank"], 1)
        self.assertEqual(rows[0]["state"], "active")
        self.assertEqual(rows[0]["qualifyingLots"], 12.5)
        self.assertEqual(rows[0]["rawLots"], 20.0)
        self.assertEqual(rows[1]["rank"], None)
        self.assertEqual(rows[1]["state"], "disqualified")
        self.assertEqual(sorted(rows[0]), ["depositTier", "enteredAt", "feeRevenueUsd", "firstDepositUsd", "pseudonym", "qualifyingLots", "qualifyingTrades", "rank", "rawLots", "state", "userId"])


class GatePanelWithCosts(unittest.TestCase):
    def setUp(self):
        self.tiers = [
            {"depositUsd": 100, "entrants": 12, "qualified": 12, "feeRevenueUsd": 40000, "commissionUsd": 30000, "markupUsd": 10000},
            {"depositUsd": 300, "entrants": 11, "qualified": 11, "feeRevenueUsd": 1000},
            {"depositUsd": 1000, "entrants": 12, "qualified": 12, "feeRevenueUsd": 500000},
        ]
        self.rows = gate_projection(self.tiers, {"prizes": PRIZES}, Window.default())

    def test_the_seeded_costs_decide_the_gate(self):
        t100 = self.rows[0]
        self.assertEqual(t100["prizeCostUsd"], 4500 + 1500 * 9)  # 18,000
        self.assertEqual(t100["requiredRevenueUsd"], 36000.0)
        self.assertEqual(t100["gate"], "open", t100["why"])
        self.assertEqual(t100["costEstimates"], 2, "both prizes still carry a seeded estimate")
        t300 = self.rows[1]
        self.assertEqual(t300["prizeCostUsd"], 20000.0)
        self.assertEqual(t300["gate"], "cash", t300["why"])
        self.assertGreater(t300["cashPoolUsd"], 0)
        self.assertEqual(t300["costEstimates"], 0, "the owner priced this one")

    def test_an_inactive_prize_costs_nothing_and_is_not_required(self):
        t1000 = self.rows[2]
        self.assertEqual(t1000["prizeCostUsd"], 0.0)
        self.assertTrue(t1000["prizeCostKnown"])
        self.assertEqual(t1000["gate"], "cash", "no active prize: the cash alternative")

    def test_the_panel_never_carries_the_books_pnl(self):
        for r in self.rows:
            self.assertNotIn("pnl", str(r).lower())
            self.assertFalse(r["gateFinal"], "the public page sees a gate only once the window closed")


class OpsWindowFile(unittest.TestCase):
    def test_the_window_file_round_trips_the_numbers(self):
        with tempfile.TemporaryDirectory() as d:
            ops = Ops(pathlib.Path(d))
            w2 = next_window(Window.default(), settings={"coverMultiple": 3.0, "windowDays": 45})
            ops.write_window(w2)
            again = Ops(pathlib.Path(d))
            self.assertEqual(again.window.coverMultiple, 3.0)
            self.assertEqual(again.window.windowDays, 45)
            self.assertEqual(ranking.Rules.of(again.window.api_window()).cover_multiple, D("3.0"))


if __name__ == "__main__":
    unittest.main()
