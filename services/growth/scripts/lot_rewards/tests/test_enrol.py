"""enrol.py: eligibility decisions in order, deposits as of an instant."""

import pathlib
import sys
import unittest
from datetime import datetime, timezone
from decimal import Decimal as D

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import config  # noqa: E402
from enrol import decide, deposits_at  # noqa: E402

U = dict(status="active", kyc_status="verified", email="c@example.com", country="in")
STAFF = {"ops@ezymex.com"}


class Decide(unittest.TestCase):
    def test_eligible(self):
        self.assertEqual(decide(U, D("100"), ["standard"], STAFF, None), (True, "eligible"))

    def test_order_of_reasons(self):
        self.assertEqual(decide({**U, "status": "blocked"}, D("1000"), ["pro"], STAFF, None)[1], "not_active")
        self.assertEqual(decide({**U, "kyc_status": "pending"}, D("1000"), ["pro"], STAFF, None)[1], "kyc_not_verified")
        self.assertEqual(decide({**U, "email": "ops@ezymex.com"}, D("1000"), ["pro"], STAFF, None)[1], "staff")
        self.assertEqual(decide(U, D("1000"), ["pro"], STAFF, {"self_referral": "ip", "abuse_cleared": "f"})[1], "ib_self_referral")
        self.assertEqual(decide(U, D("1000"), ["pro"], STAFF, {"self_referral": "ip", "abuse_cleared": "t"})[1], "eligible")
        self.assertEqual(decide(U, D("1000"), [], STAFF, None)[1], "no_live_account")
        self.assertEqual(decide(U, D("1000"), ["copy", "pamm"], STAFF, None)[1], "only_excluded_groups")
        self.assertEqual(decide(U, D("1000"), ["copy", "standard"], STAFF, None)[1], "eligible")
        self.assertEqual(decide(U, D("99.99"), ["standard"], STAFF, None)[1], "below_min_deposit")

    def test_restricted_region_when_a_list_exists(self):
        elig = {**config.ELIGIBILITY, "countries_excluded": ["US"]}
        self.assertEqual(decide({**U, "country": "us"}, D("1000"), ["pro"], STAFF, None, elig)[1], "restricted_region")
        self.assertEqual(config.ELIGIBILITY["countries_excluded"], [])  # the platform has no block list today


class Deposits(unittest.TestCase):
    def test_as_of(self):
        t0 = datetime(2026, 12, 8, tzinfo=timezone.utc)
        rows = [(datetime(2026, 12, 1, tzinfo=timezone.utc), D("60")), (datetime(2026, 12, 8, tzinfo=timezone.utc), D("50")), (datetime(2026, 12, 9, tzinfo=timezone.utc), D("500"))]
        self.assertEqual(deposits_at(rows, t0), D("110"))  # credited at the instant counts; after it does not


class Ops(unittest.TestCase):
    def test_cycle_1_operations_values(self):
        self.assertEqual(config.REWARD_BASIS, "full_spread")
        self.assertEqual(config.POOL_CAP_USD, 1500)
        self.assertEqual(config.LEADERBOARD, "skip")
        self.assertEqual((config.OPTIN_MODE, config.NOTIFICATIONS), ("auto", "in-app"))
        self.assertTrue(config.CAMPAIGN_START < config.CAMPAIGN_END)


if __name__ == "__main__":
    unittest.main()
