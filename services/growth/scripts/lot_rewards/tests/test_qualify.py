"""Rule-by-rule tests of qualify.py. Run: python -m unittest discover -s tests  (pytest works too)."""

import pathlib
import sys
import unittest
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal as D

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from qualify import Context, Deal, SizeBand, Totals, failing_rules, hedge_applies, is_hedged, next_tier, paused_days_from_equity, qualifying_lots, server_day, tier_for, tier_reached, weight_of  # noqa: E402


def T(lots, trades, symbols):
    return Totals(D(str(lots)), trades, symbols)

UTC = timezone.utc
T0 = datetime(2026, 11, 10, 9, 0, tzinfo=UTC)
WS, WE = datetime(2026, 11, 8, tzinfo=UTC), datetime(2026, 11, 29, tzinfo=UTC)
T500 = SizeBand(D("500"), D("0.20"), D("3.00"), "$500")
T5K = SizeBand(D("5000"), D("1.00"), D("20.00"), "$5,000+")


def deal(**kw):
    base = dict(deal_id=1, login=10000001, user_id=1, symbol="EURUSD", asset_class="forex", side="buy", volume=D("1.00"), open_time=T0, close_time=T0 + timedelta(hours=2), instrument="cfd", position_ticket=None)
    base.update(kw)
    return Deal(**base)


def ctx(**kw):
    base = dict(window_start=WS, window_end=WE)
    base.update(kw)
    return Context(**base)


class Weighting(unittest.TestCase):
    def test_table(self):
        self.assertEqual(weight_of("EURUSD", "forex"), D("1.00"))
        self.assertEqual(weight_of("NZDUSD", "forex"), D("1.00"))
        self.assertEqual(weight_of("GBPJPY", "forex"), D("0.80"))
        self.assertEqual(weight_of("USDINR", "forex"), D("0.80"))
        self.assertEqual(weight_of("XAUUSD", "metals"), D("0.30"))
        self.assertEqual(weight_of("US30", "indices"), D("0.30"))
        self.assertEqual(weight_of("USOIL", "energies"), D("0.30"))
        self.assertEqual(weight_of("BTCUSD", "crypto"), D("0"))
        self.assertEqual(weight_of("AAPL", "stocks"), D("0"))

    def test_option_deal_weighs_nothing(self):
        self.assertEqual(weight_of("EURUSD", "forex", "option"), D("0"))
        self.assertEqual(qualifying_lots(deal(instrument="option"), T5K, ctx()), (D("0"), "instrument"))

    def test_weighted_lots(self):
        self.assertEqual(qualifying_lots(deal(symbol="GBPJPY", volume=D("2.00")), T5K, ctx()), (D("1.6000"), None))
        self.assertEqual(qualifying_lots(deal(symbol="XAUUSD", asset_class="metals", volume=D("1.00")), T5K, ctx()), (D("0.3000"), None))


class Hold(unittest.TestCase):
    def test_boundary(self):
        self.assertEqual(qualifying_lots(deal(close_time=T0 + timedelta(seconds=1799)), T5K, ctx())[1], "hold")
        self.assertIsNone(qualifying_lots(deal(close_time=T0 + timedelta(seconds=1800)), T5K, ctx())[1])

    def test_weekend_time_counts(self):
        # Friday 23:30 -> Monday 00:15 is 34 minutes of wall clock across a closed market: it qualifies
        fri = datetime(2026, 11, 13, 23, 30, tzinfo=UTC)
        self.assertIsNone(qualifying_lots(deal(open_time=fri, close_time=fri + timedelta(minutes=34)), T5K, ctx())[1])


class SizeBandRule(unittest.TestCase):
    def test_tiers(self):
        self.assertIsNone(tier_for(D("99.99")))
        self.assertEqual(tier_for(D("100")).label, "$100")
        self.assertEqual(tier_for(D("499")).label, "$100")
        self.assertEqual(tier_for(D("500")).label, "$500")
        self.assertEqual(tier_for(D("2000")).label, "$2,000")
        self.assertEqual(tier_for(D("10000")).label, "$5,000+")

    def test_outside_band_is_excluded_not_capped(self):
        self.assertEqual(qualifying_lots(deal(volume=D("50")), T5K, ctx()), (D("0"), "size"))
        self.assertEqual(qualifying_lots(deal(volume=D("20")), T5K, ctx()), (D("20.0000"), None))
        self.assertEqual(qualifying_lots(deal(volume=D("0.19")), T500, ctx()), (D("0"), "size"))
        self.assertEqual(qualifying_lots(deal(volume=D("0.20")), T500, ctx()), (D("0.2000"), None))
        self.assertEqual(qualifying_lots(deal(volume=D("3.01")), T500, ctx()), (D("0"), "size"))

    def test_below_lowest_tier(self):
        self.assertEqual(qualifying_lots(deal(), None, ctx()), (D("0"), "size"))


class Hedging(unittest.TestCase):
    def test_overlapping_opposite_side_is_hedged(self):
        a = deal(deal_id=1, side="buy", open_time=T0, close_time=T0 + timedelta(hours=3))
        b = deal(deal_id=2, side="sell", open_time=T0 + timedelta(hours=1), close_time=T0 + timedelta(hours=2))
        self.assertTrue(is_hedged(a, [a, b]))
        self.assertTrue(is_hedged(b, [a, b]))

    def test_sequential_opposite_sides_are_not(self):
        a = deal(deal_id=1, side="buy", open_time=T0, close_time=T0 + timedelta(hours=1))
        b = deal(deal_id=2, side="sell", open_time=T0 + timedelta(hours=1), close_time=T0 + timedelta(hours=2))
        self.assertFalse(is_hedged(a, [a, b]))

    def test_other_symbol_or_login_does_not_hedge(self):
        a = deal(deal_id=1, side="buy")
        self.assertFalse(is_hedged(a, [a, deal(deal_id=2, side="sell", symbol="GBPUSD")]))
        self.assertFalse(is_hedged(a, [a, deal(deal_id=2, side="sell", login=10000002)]))

    def test_partial_closes_of_one_position_never_hedge_each_other(self):
        a = deal(deal_id=1, side="buy", position_ticket=7, close_time=T0 + timedelta(hours=1))
        b = deal(deal_id=2, side="buy", position_ticket=7, close_time=T0 + timedelta(hours=3))
        self.assertFalse(is_hedged(a, [a, b]))

    def test_hedged_is_the_first_reason(self):
        # a hedged scalp outside the band reads "hedged", not "hold" or "size"
        self.assertEqual(qualifying_lots(deal(volume=D("50"), close_time=T0 + timedelta(minutes=5)), T5K, ctx(hedged=True)), (D("0"), "hedged"))


class PartialClose(unittest.TestCase):
    def test_each_close_evaluated_on_its_own(self):
        early = deal(deal_id=1, position_ticket=9, volume=D("0.50"), close_time=T0 + timedelta(minutes=10))
        late = deal(deal_id=2, position_ticket=9, volume=D("0.50"), close_time=T0 + timedelta(minutes=45))
        self.assertEqual(qualifying_lots(early, T500, ctx()), (D("0"), "hold"))
        self.assertEqual(qualifying_lots(late, T500, ctx()), (D("0.5000"), None))


class ExclusionOrder(unittest.TestCase):
    def test_order_hedged_hold_size_instrument_window_floor(self):
        bad = dict(volume=D("50"), close_time=T0 + timedelta(minutes=5), symbol="BTCUSD", asset_class="crypto", open_time=T0)
        self.assertEqual(qualifying_lots(deal(**bad), T5K, ctx(hedged=True))[1], "hedged")
        self.assertEqual(qualifying_lots(deal(**bad), T5K, ctx())[1], "hold")
        self.assertEqual(qualifying_lots(deal(**{**bad, "close_time": T0 + timedelta(hours=1)}), T5K, ctx())[1], "size")
        self.assertEqual(qualifying_lots(deal(**{**bad, "close_time": T0 + timedelta(hours=1), "volume": D("1")}), T5K, ctx())[1], "instrument")
        outside = deal(open_time=WS - timedelta(hours=2), close_time=WS + timedelta(hours=1))
        self.assertEqual(qualifying_lots(outside, T5K, ctx())[1], "window")
        self.assertEqual(qualifying_lots(deal(), T5K, ctx(paused_days=frozenset({server_day(T0 + timedelta(hours=2))})))[1], "equity_floor")

    def test_window_boundary_both_ends(self):
        self.assertEqual(qualifying_lots(deal(open_time=WE - timedelta(hours=3), close_time=WE + timedelta(hours=1)), T5K, ctx())[1], "window")
        self.assertIsNone(qualifying_lots(deal(open_time=WS, close_time=WS + timedelta(hours=1)), T5K, ctx())[1])


class EquityFloor(unittest.TestCase):
    def test_paused_days(self):
        eq = {date(2026, 11, 10): D("240"), date(2026, 11, 11): D("250"), date(2026, 11, 12): D("1000")}
        self.assertEqual(paused_days_from_equity(eq, T500), frozenset({date(2026, 11, 10)}))  # floor $250
        self.assertEqual(paused_days_from_equity(eq, None), frozenset())

    def test_server_day(self):
        # 22:30 UTC is already the next day in server time (GMT+3)
        self.assertEqual(server_day(datetime(2026, 11, 10, 22, 30, tzinfo=UTC)), date(2026, 11, 11))
        self.assertEqual(server_day(datetime(2026, 11, 10, 20, 59, tzinfo=UTC)), date(2026, 11, 10))


class FailingRules(unittest.TestCase):
    def test_lists_every_failed_rule_in_order(self):
        bad = deal(volume=D("50"), close_time=T0 + timedelta(minutes=5), symbol="BTCUSD", asset_class="crypto")
        self.assertEqual(failing_rules(bad, T5K, ctx(hedged=True)), ["hedged", "hold", "size", "instrument"])
        self.assertEqual(failing_rules(deal(), T5K, ctx()), [])
        self.assertEqual(qualifying_lots(bad, T5K, ctx(hedged=True)), (D("0"), "hedged"))


class Ladder(unittest.TestCase):
    def test_step_down_never_all_or_nothing(self):
        self.assertEqual(tier_reached(T("39.9", 12, 3)), 2)
        self.assertEqual(tier_reached(T("40", 12, 3)), 3)
        self.assertEqual(tier_reached(T("183", 27, 4)), 4)
        self.assertEqual(tier_reached(T("1.99", 5, 3)), None)

    def test_min_trades_per_tier(self):
        self.assertEqual(tier_reached(T("100", 14, 3)), 3)  # 100 lots in 14 trades: tier 4 needs 15, tier 3 is paid
        self.assertEqual(tier_reached(T("15", 5, 3)), 1)  # 15 lots in 5 trades: tier 2 needs 6
        self.assertEqual(tier_reached(T("2", 2, 3)), None)  # 2 lots in 2 trades: tier 1 needs 3

    def test_distinct_symbols_scale_by_tier(self):
        # tier 1 needs 1 symbol, tier 2 needs 2, tiers 3 and 4 need 3
        self.assertEqual(tier_reached(T("3", 9, 1)), 1)  # one pair, 3 lots: tier 1 (the old flat rule said None)
        self.assertEqual(tier_reached(T("20", 10, 1)), 1)  # 20 lots on one pair: tier 2 needs 2 symbols, tier 1 is paid
        self.assertEqual(tier_reached(T("20", 10, 2)), 2)
        self.assertEqual(tier_reached(T("50", 12, 2)), 2)  # tier 3 needs 3 symbols
        self.assertEqual(tier_reached(T("183", 27, 2)), 2)
        self.assertEqual(tier_reached(T("183", 27, 3)), 4)
        self.assertEqual(tier_reached(T("183", 27, 2), require_symbols=False), 4)  # lever_impact switch
        self.assertEqual(tier_reached(T("183", 2, 4), require_trades=False), 4)

    def test_the_three_two_symbol_clients_of_the_calibration(self):
        # 691 (11.1 lots, 31 trades, 2 symbols), 527 (3.0, 9, 2), 149 (2.2, 7, 2): tier 1 under the scaled rule
        for lots, trades in (("11.1", 31), ("3.02", 9), ("2.18", 7)):
            self.assertEqual(tier_reached(T(lots, trades, 2)), 1)

    def test_hedge_guard_applies_at_tiers_3_and_4_only(self):
        self.assertEqual([hedge_applies(t) for t in (1, 2, 3, 4)], [False, False, True, True])
        no_hedge, with_hedge = T("1.0", 2, 2), T("16.0", 8, 2)  # 15 lots of the client's volume was hedged
        self.assertEqual(tier_reached(no_hedge, with_hedge), 2)  # tiers 1-2 judged with hedged deals counted
        self.assertEqual(tier_reached(T("30", 9, 3), T("45", 12, 3)), 2)  # tier 3 needs 40 un-hedged: not reached
        self.assertEqual(tier_reached(T("40", 10, 3), T("45", 12, 3)), 3)
        self.assertEqual(tier_reached(T("30", 9, 3), T("45", 12, 3), require_hedge=False), 3)  # lever switch
        self.assertEqual(tier_reached(no_hedge), None)  # a caller without the second total is judged strictly

    def test_the_five_clients_the_old_hedge_rule_blocked(self):
        # 691: 11.1 clean lots, 17.78 more hedged -> tier 2 (15 lots, 6 trades, 2 symbols) once hedged deals count
        self.assertEqual(tier_reached(T("11.1", 31, 2), T("28.9", 40, 2)), 2)
        # 103 / 289 / 570 / 643: under 2 clean lots, over 2 with hedged deals -> tier 1 (3 trades, any symbol)
        self.assertEqual(tier_reached(T("1.59", 5, 2), T("4.0", 9, 2)), 1)
        self.assertEqual(tier_reached(T("0.80", 1, 1), T("2.5", 3, 1)), 1)
        self.assertEqual(tier_reached(T("0.80", 1, 1), T("2.5", 2, 1)), None)  # still needs 3 qualifying trades

    def test_next_tier(self):
        self.assertEqual(next_tier(T("11.1", 31, 2)), (2, D("3.9")))
        self.assertEqual(next_tier(T("0", 0, 0)), (1, D("2")))
        self.assertIsNone(next_tier(T("120", 20, 4)))
        # the next step is judged on the totals that tier uses: tier 2 on hedged-included, tier 3 on clean
        self.assertEqual(next_tier(T("11.1", 31, 2), T("28.9", 40, 2)), (3, D("28.9")))


if __name__ == "__main__":
    unittest.main()
