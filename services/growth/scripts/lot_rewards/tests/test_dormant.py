"""dormant.py: segment order and the dominant exclusion reason."""

import pathlib
import sys
import unittest
from datetime import datetime, timezone

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from dormant import dominant_reason, segment_of  # noqa: E402

NOW = datetime(2026, 11, 29, 23, 59, tzinfo=timezone.utc)


def row(**kw):
    base = dict(last_trade_at="", account_groups="standard", balance_now_usd="100.00", lifetime_deposits_usd="500.00", cumulative_closed_pnl_usd="0.00")
    base.update(kw)
    return base


class Segments(unittest.TestCase):
    def test_never_traded_first(self):
        self.assertEqual(segment_of(row(last_trade_at="", balance_now_usd="0.00"), NOW), "never_traded")

    def test_parked_before_stopped(self):
        self.assertEqual(segment_of(row(last_trade_at="2026-09-01 10:00:00+00", balance_now_usd="9.99", cumulative_closed_pnl_usd="-490"), NOW), "parked")
        self.assertEqual(segment_of(row(last_trade_at="2026-09-01 10:00:00+00", account_groups="copy"), NOW), "parked")
        self.assertEqual(segment_of(row(last_trade_at="2026-09-01 10:00:00+00", account_groups="copy;standard"), NOW), "stopped_other")  # a live account beside the copy one

    def test_stopped_after_loss_is_half_the_deposits_or_worse(self):
        old = "2026-10-15 10:00:00+00"  # 45 days before NOW
        self.assertEqual(segment_of(row(last_trade_at=old, cumulative_closed_pnl_usd="-250.00"), NOW), "stopped_after_loss")
        self.assertEqual(segment_of(row(last_trade_at=old, cumulative_closed_pnl_usd="-249.99"), NOW), "stopped_other")
        self.assertEqual(segment_of(row(last_trade_at=old, cumulative_closed_pnl_usd="-250.00", lifetime_deposits_usd="0"), NOW), "stopped_other")

    def test_thirty_day_boundary(self):
        self.assertEqual(segment_of(row(last_trade_at="2026-10-30 23:59:00+00"), NOW), "recently_active")  # 30 days: not "over 30"
        self.assertEqual(segment_of(row(last_trade_at="2026-10-29 23:59:00+00"), NOW), "stopped_other")  # 31 days


class Reasons(unittest.TestCase):
    def test_dominant_by_lots_of_the_first_failed_rule(self):
        deals = [{"fails": "hold", "raw_lots": "0.10"}, {"fails": "hold", "raw_lots": "0.10"}, {"fails": "size;instrument", "raw_lots": "5.00"}]
        self.assertEqual(dominant_reason(deals), "sub_band_sizes")

    def test_crypto_only(self):
        self.assertEqual(dominant_reason([{"fails": "instrument", "raw_lots": "3"}, {"fails": "instrument", "raw_lots": "1"}]), "crypto-only")
        self.assertEqual(dominant_reason([{"fails": "hold;instrument", "raw_lots": "3"}]), "short_holds")

    def test_empty(self):
        self.assertEqual(dominant_reason([]), "no_window_deals")


if __name__ == "__main__":
    unittest.main()
