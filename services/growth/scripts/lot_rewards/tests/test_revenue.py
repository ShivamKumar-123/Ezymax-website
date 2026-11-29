import pathlib
import sys
import unittest
from decimal import Decimal as D

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from revenue import Instrument, deal_revenue, markup_points  # noqa: E402

EURUSD = Instrument("EURUSD", "forex", 5, D("0.00008"), D("100000"), "USD")
XAUUSD = Instrument("XAUUSD", "metals", 2, D("0.18"), D("100"), "USD")
USDJPY = Instrument("USDJPY", "forex", 3, D("0.012"), D("100000"), "JPY")


class Markups(unittest.TestCase):
    def test_group_default_and_symbol_override(self):
        self.assertEqual(markup_points("standard", "EURUSD"), 10)
        self.assertEqual(markup_points("standard", "XAUUSD"), 29)
        self.assertEqual(markup_points("pro", "GBPJPY"), 3)
        self.assertEqual(markup_points("vip", "EURUSD"), 0)  # vip -> ecn
        self.assertEqual(markup_points("copy", "EURUSD"), 10)  # copy group prices as standard

    def test_live_table_overrides_snapshot(self):
        live = {"standard": {"*": 12}, "pro": {"*": 3, "XAUUSD": 14}, "ecn": {"*": 0}}
        self.assertEqual(markup_points("standard", "EURUSD", live), 12)


class DealRevenue(unittest.TestCase):
    def test_eurusd_standard_one_lot(self):
        r = deal_revenue(EURUSD, "standard", D("1"), D("0"))
        self.assertEqual(r.markup_usd, D("10.0000"))  # 10 points = 1 pip = $10
        self.assertEqual(r.full_spread_usd, D("18.0000"))  # 0.8 raw + 1.0 markup pips
        self.assertEqual(r.fee, D("10"))

    def test_pro_commission_dominates(self):
        r = deal_revenue(EURUSD, "pro", D("1"), D("6"))
        self.assertEqual(r.markup_usd, D("3.0000"))
        self.assertEqual(r.fee, D("9"))
        self.assertEqual(r.full, D("17.0000"))

    def test_gold_markup_per_symbol(self):
        r = deal_revenue(XAUUSD, "standard", D("1"), D("0"))
        self.assertEqual(r.markup_usd, D("29.0000"))
        self.assertEqual(r.full_spread_usd, D("47.0000"))

    def test_quote_currency_conversion(self):
        r = deal_revenue(USDJPY, "standard", D("1"), D("0"), fx={"JPY": D("1") / D("158")})
        # 10 points = 0.010 JPY x 100,000 = 1,000 JPY ~ $6.33
        self.assertEqual(r.markup_usd, D("6.3291"))

    def test_cent_volume_already_scaled(self):
        r = deal_revenue(EURUSD, "cent", D("0.01"), D("0"))  # 1 cent lot = 0.01 standard lots
        self.assertEqual(r.markup_usd, D("0.1000"))


if __name__ == "__main__":
    unittest.main()
