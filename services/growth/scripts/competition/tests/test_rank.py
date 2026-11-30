"""Entry, ranking and ties, the cover gate (both branches and the roll), the cash alternative's math and the
anonymised leaderboard - every published rule of the Trading Competition, against the rules text."""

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

UTC = timezone.utc
WS = datetime(2026, 11, 30, 21, 0, tzinfo=UTC)  # 1 December 00:00 server (GMT+3)
WE = datetime(2026, 12, 30, 20, 59, 59, tzinfo=UTC)
PRIZES_100 = [
    {"depositTier": 100, "positionFrom": 1, "positionTo": 1, "name": "Royal Enfield Continental GT 650", "prizeCostUsd": 3800},
    {"depositTier": 100, "positionFrom": 2, "positionTo": 10, "name": "Luxury cruise trip", "prizeCostUsd": 900},
]


def entrant(uid, lots, trades=3, close="2026-12-10T10:00:00+00:00", tier=100):
    return {"user_id": uid, "deposit_tier": tier, "qualifying_lots": str(lots), "qualifying_trades": trades, "last_qualifying_close": close}


class Entry(unittest.TestCase):
    def test_only_a_first_ever_deposit_inside_the_window_enters_and_fixes_the_tier(self):
        inside = datetime(2026, 12, 5, 9, 0, tzinfo=UTC)
        self.assertEqual(ranking.entry_tier(D("100"), inside, WS, WE), D("100"))
        self.assertEqual(ranking.entry_tier(D("299.99"), inside, WS, WE), D("100"))
        self.assertEqual(ranking.entry_tier(D("300"), inside, WS, WE), D("300"))
        self.assertEqual(ranking.entry_tier(D("5000"), inside, WS, WE), D("1000"), "the highest tier the first deposit reaches")
        self.assertIsNone(ranking.entry_tier(D("99.99"), inside, WS, WE), "below the lowest tier")
        self.assertIsNone(ranking.entry_tier(D("1000"), datetime(2026, 11, 20, tzinfo=UTC), WS, WE), "an existing client cannot enter by topping up")
        self.assertIsNone(ranking.entry_tier(D("1000"), datetime(2027, 1, 2, tzinfo=UTC), WS, WE), "after the window")
        self.assertIsNone(ranking.entry_tier(None, inside, WS, WE))

    def test_the_published_tiers_are_the_three_in_the_offer(self):
        self.assertEqual([int(t) for t in config.DEPOSIT_TIERS], [100, 300, 1000])
        self.assertEqual(config.WINDOW_DAYS, 30)


class Ranking(unittest.TestCase):
    def test_most_lots_first_and_a_tie_goes_to_the_earlier_final_close(self):
        rows = [
            entrant(1, "12.0", close="2026-12-20T10:00:00+00:00"),
            entrant(2, "12.0", close="2026-12-18T10:00:00+00:00"),
            entrant(3, "30.5"),
            entrant(4, "0", trades=0, close=""),
        ]
        r = ranking.rank_tier(rows)
        self.assertEqual([x["user_id"] for x in r], [3, 2, 1, 4])
        self.assertEqual([x["rank"] for x in r], [1, 2, 3, None], "an entrant with no qualifying lots is never ranked")
        self.assertEqual([x["qualified"] for x in r], [True, True, True, False])

    def test_a_tie_on_lots_and_time_is_broken_deterministically_by_the_lower_id(self):
        r = ranking.rank_tier([entrant(9, "5"), entrant(4, "5")])
        self.assertEqual([x["user_id"] for x in r], [4, 9])

    def test_the_leaderboard_carries_pseudonyms_lots_and_nothing_else(self):
        r = ranking.rank_tier([entrant(7, "12.345"), entrant(8, "2")])
        lb = ranking.leaderboard(r, {7: "Trader #1", 8: "Trader #2"})
        self.assertEqual(lb, [{"rank": 1, "name": "Trader #1", "lots": 12.34}, {"rank": 2, "name": "Trader #2", "lots": 2.0}])
        self.assertNotIn("user_id", str(lb))
        self.assertEqual(ranking.leaderboard(ranking.rank_tier([entrant(i, "1") for i in range(1, 15)]), {}, top=10), ranking.leaderboard(ranking.rank_tier([entrant(i, "1") for i in range(1, 15)]), {}, top=10)[:10])


class Gate(unittest.TestCase):
    def test_enough_cover_awards_the_prizes(self):
        cost = D("3800") + D("900") * 9  # 1st + nine cruise positions
        gate, why = ranking.gate_for(12, cost * 2, PRIZES_100)
        self.assertEqual(gate, "open", why)
        self.assertIn("covers", why)

    def test_too_little_cover_pays_the_published_cash_alternative(self):
        gate, why = ranking.gate_for(12, D("1000"), PRIZES_100)
        self.assertEqual(gate, "cash")
        self.assertIn("below the published", why)

    def test_a_prize_without_a_cost_on_file_can_only_be_cash(self):
        prizes = [{"depositTier": 100, "positionFrom": 1, "positionTo": 1, "name": "x", "prizeCostUsd": None}]
        self.assertEqual(ranking.prize_cost(prizes), (None, False))
        gate, why = ranking.gate_for(50, D("1000000"), prizes)
        self.assertEqual(gate, "cash", why)
        self.assertIn("no cost on file", why)

    def test_too_few_qualified_entrants_rolls_the_tier(self):
        gate, why = ranking.gate_for(config.MIN_QUALIFIED_ENTRANTS - 1, D("100000"), PRIZES_100)
        self.assertEqual(gate, "rolled")
        self.assertIn("roll to the next window", why)
        self.assertEqual(config.MIN_QUALIFIED_ENTRANTS, 10)

    def test_cover_and_its_tone(self):
        self.assertEqual(ranking.cover(D("4000"), D("2000")), D("2.00"))
        self.assertIsNone(ranking.cover(D("4000"), None))
        self.assertIsNone(ranking.cover(None, D("1")))
        self.assertEqual(ranking.cover_tone(None), "n/a")
        self.assertEqual(ranking.cover_tone(D("2.5")), "ok")
        self.assertEqual(ranking.cover_tone(D("2.49")), "amber")
        self.assertEqual(ranking.cover_tone(D("1.99")), "red")
        self.assertEqual((config.COVER_MULTIPLE, config.COVER_AMBER, config.COVER_RED), (D("2.0"), D("2.5"), D("2.0")))


class CashAlternative(unittest.TestCase):
    def test_the_published_shares_of_a_quarter_of_the_fee_revenue(self):
        awards = ranking.cash_awards(D("10000"), [1, 2, 3, 4, 5, 6, 7, 8, 9, 10])
        pool = D("2500")  # 25% of the fee revenue
        self.assertEqual(awards[1], (pool * D("0.60")).quantize(D("0.01")))
        self.assertEqual(awards[2], (pool * D("0.20")).quantize(D("0.01")))
        self.assertEqual(awards[3], (pool * D("0.10")).quantize(D("0.01")))
        split = [awards[p] for p in range(4, 11)]
        self.assertEqual(len(set(split)), 1, "positions 4-10 split their share equally")
        self.assertAlmostEqual(float(sum(split)), float(pool * D("0.10")), places=1)
        self.assertLessEqual(sum(awards.values()), pool, "the total never exceeds the published share")

    def test_a_tier_that_lists_fewer_positions_pays_only_those(self):
        awards = ranking.cash_awards(D("1000"), [1, 2, 3])
        self.assertEqual(sorted(awards), [1, 2, 3])
        self.assertLessEqual(sum(awards.values()), D("250"))

    def test_zero_or_missing_revenue_pays_nothing(self):
        self.assertEqual(set(ranking.cash_awards(D("0"), [1, 2]).values()), {D("0.00")})
        self.assertEqual(set(ranking.cash_awards(None, [1]).values()), {D("0.00")})


class Awards(unittest.TestCase):
    def setUp(self):
        self.ranked = ranking.rank_tier([entrant(i, str(30 - i)) for i in range(1, 13)])

    def test_open_gate_awards_each_listed_position_to_its_entrant(self):
        cost = D("3800") + D("900") * 9
        gate, why, rows = ranking.awards_for_tier(self.ranked, PRIZES_100, cost * D("2"))
        self.assertEqual(gate, "open", why)
        self.assertEqual([r["position"] for r in rows], list(range(1, 11)))
        self.assertEqual(rows[0]["user_id"], 1)
        self.assertEqual(rows[0]["prize_name"], "Royal Enfield Continental GT 650")
        self.assertEqual(rows[1]["prize_name"], "Luxury cruise trip")
        self.assertTrue(all(r["award_kind"] == "prize" and r["cash_usd"] == D("0") for r in rows))

    def test_cash_gate_pays_the_shares_and_names_the_prize_it_replaces(self):
        gate, why, rows = ranking.awards_for_tier(self.ranked, PRIZES_100, D("4000"))
        self.assertEqual(gate, "cash", why)
        self.assertTrue(all(r["award_kind"] == "cash" for r in rows))
        self.assertEqual(rows[0]["cash_usd"], (D("4000") * D("0.25") * D("0.60")).quantize(D("0.01")))
        self.assertLessEqual(sum(r["cash_usd"] for r in rows), D("4000") * config.CASH_SHARE)

    def test_a_rolled_tier_awards_nothing(self):
        few = ranking.rank_tier([entrant(i, "5") for i in range(1, 5)])
        gate, why, rows = ranking.awards_for_tier(few, PRIZES_100, D("1000000"))
        self.assertEqual((gate, rows), ("rolled", []))

    def test_a_position_without_an_entrant_is_not_awarded(self):
        only_two = ranking.rank_tier([entrant(1, "9"), entrant(2, "8")] + [entrant(i, "0", trades=0, close="") for i in range(3, 15)])
        prizes = [{"depositTier": 100, "positionFrom": 1, "positionTo": 5, "name": "x", "prizeCostUsd": 10}]
        gate, _, rows = ranking.awards_for_tier(only_two, prizes, D("10000"))
        self.assertEqual(gate, "rolled", "two qualified entrants: below the published minimum")
        self.assertEqual(rows, [])
        many = ranking.rank_tier([entrant(i, str(20 - i)) for i in range(1, 13)])
        gate, _, rows = ranking.awards_for_tier(many, [{"depositTier": 100, "positionFrom": 1, "positionTo": 20, "name": "x", "prizeCostUsd": 1}], D("10000"))
        self.assertEqual(gate, "open")
        self.assertEqual(len(rows), 12, "only positions with an entrant")

    def test_expand_positions(self):
        self.assertEqual([p for p, _ in ranking.expand_positions(PRIZES_100)], list(range(1, 11)))


if __name__ == "__main__":
    unittest.main()
