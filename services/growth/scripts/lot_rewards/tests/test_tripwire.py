"""payout.py's profit tripwire: refuse on rewards > 60% of the completers' measured fee revenue, on a cap breach,
on zero or missing revenue; pass within cover and record the realised cover."""

import pathlib
import sys
import unittest
from decimal import Decimal as D

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import config  # noqa: E402
from payout import fee_revenue, tripwire  # noqa: E402

CAP = D("1500")
SHARE = D("0.6")


class Tripwire(unittest.TestCase):
    def test_config_share_is_sixty_percent(self):
        self.assertEqual(D(str(config.TRIPWIRE_MAX_REWARD_SHARE)), SHARE)

    def test_tripwire_refuses_when_rewards_exceed_60pct_of_fee_revenue(self):
        ok, why, n = tripwire(D("700"), D("1000"), CAP, SHARE)
        self.assertFalse(ok)
        self.assertIn("exceed 60% of the completers' fee revenue $1000.00", why)
        self.assertEqual(n["realised_cover"], "1.43")
        ok, _, _ = tripwire(D("600"), D("1000"), CAP, SHARE)  # exactly 60% passes
        self.assertTrue(ok)
        ok, _, _ = tripwire(D("600.01"), D("1000"), CAP, SHARE)
        self.assertFalse(ok)

    def test_tripwire_refuses_on_zero_or_null_revenue(self):
        ok, why, n = tripwire(D("14"), None, CAP, SHARE)
        self.assertFalse(ok)
        self.assertIn("missing (NULL)", why)
        self.assertIsNone(n["fee_revenue_usd"])
        ok, why, _ = tripwire(D("14"), D("0"), CAP, SHARE)
        self.assertFalse(ok)
        self.assertIn("zero revenue", why)
        ok, why, _ = tripwire(D("0"), D("0"), CAP, SHARE)  # nothing to pay never trips
        self.assertTrue(ok)
        self.assertEqual(why, "nothing to pay")

    def test_tripwire_refuses_on_cap_breach(self):
        ok, why, _ = tripwire(D("1500.01"), D("100000"), CAP, SHARE)
        self.assertFalse(ok)
        self.assertIn("exceed the pool cap $1500.00", why)
        ok, _, _ = tripwire(D("1500"), D("100000"), CAP, SHARE)
        self.assertTrue(ok)

    def test_tripwire_passes_within_cover_and_records_realised_cover(self):
        ok, why, n = tripwire(D("727.50"), D("3273.75"), CAP, SHARE)  # the cycle-1 calibration numbers
        self.assertTrue(ok, why)
        self.assertEqual(n["realised_cover"], "4.50")
        self.assertEqual((n["rewards_usd"], n["fee_revenue_usd"], n["pool_cap_usd"]), ("727.50", "3273.75", "1500.00"))

    def test_fee_revenue_is_none_when_a_completer_has_no_figure(self):
        self.assertEqual(fee_revenue([{"revenue_fee_usd": "10.50"}, {"revenue_fee_usd": "2.25"}]), D("12.75"))
        self.assertIsNone(fee_revenue([{"revenue_fee_usd": "10.50"}, {"revenue_fee_usd": ""}]))
        self.assertEqual(fee_revenue([]), D("0"))


if __name__ == "__main__":
    unittest.main()
