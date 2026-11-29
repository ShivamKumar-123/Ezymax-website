"""payout.py post_credits against a stubbed wallet: one credit per row, never two, replay and lookup both read as
already booked, the code-level ceiling holds, a failure pauses."""

import pathlib
import sys
import tempfile
import unittest
from decimal import Decimal as D

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import payout  # noqa: E402
from ops_common import Ops  # noqa: E402


class StubWallet:
    def __init__(self):
        self.booked = {}  # key -> amount
        self.posts = []

    def lookup(self, key):
        if key in self.booked:
            return 200, {"txn_id": 1, "created_at": "t0", "amount": self.booked[key]}
        return 404, {"error": {"code": "not_found"}}

    def credit(self, user_id, amount, key, note):
        self.posts.append((user_id, amount, key))
        if key in self.booked:
            return 200, {"txn_id": 1, "replayed": True, "created_at": "t0"}
        if user_id == 999:
            return 500, {"error": "boom"}
        self.booked[key] = amount
        return 200, {"txn_id": len(self.booked), "balance": {"available": amount}}


class PostCredits(unittest.TestCase):
    def setUp(self):
        self.w = StubWallet()
        payout.wallet_lookup = self.w.lookup
        payout.wallet_credit = self.w.credit
        self.tmp = tempfile.TemporaryDirectory()
        self.ops = Ops(pathlib.Path(self.tmp.name))

    def tearDown(self):
        self.tmp.cleanup()

    def rows(self):
        return [{"user_id": "6", "reward_usd": "717.00", "last_qualifying_close": "a", "cumulative_usd": "717.00"}, {"user_id": "2", "reward_usd": "287.00", "last_qualifying_close": "b", "cumulative_usd": "1004.00"}]

    def test_one_credit_per_row_and_a_rerun_books_nothing(self):
        r1 = payout.post_credits(self.ops, self.rows(), D("1500"), True, "n")
        self.assertEqual([r["status"] for r in r1], ["booked", "booked"])
        self.assertEqual([k for _, _, k in self.w.posts], ["growth:lotreward:6:2026-11-29", "growth:lotreward:2:2026-11-29"])
        r2 = payout.post_credits(self.ops, self.rows(), D("1500"), True, "n")
        self.assertEqual([r["status"] for r in r2], ["already_booked", "already_booked"])
        self.assertEqual(len(self.w.posts), 2)  # the lookup stopped the second POSTs before they left
        self.assertFalse(self.ops.paused())

    def test_replay_answer_reads_as_already_booked(self):
        payout.wallet_lookup = lambda key: (404, {})  # lookup blind: the POST's `replayed` must still protect
        self.w.booked["growth:lotreward:6:2026-11-29"] = "717.00"
        r = payout.post_credits(self.ops, self.rows()[:1], D("1500"), True, "n")
        self.assertEqual(r[0]["status"], "already_booked")

    def test_dry_run_posts_nothing(self):
        r = payout.post_credits(self.ops, self.rows(), D("1500"), False, "n")
        self.assertEqual([x["status"] for x in r], ["dry_run", "dry_run"])
        self.assertEqual(self.w.posts, [])

    def test_code_level_ceiling(self):
        r = payout.post_credits(self.ops, self.rows(), D("800"), True, "n")
        self.assertEqual([x["status"] for x in r], ["booked", "over_cap_not_posted"])
        self.assertEqual(len(self.w.posts), 1)

    def test_failure_pauses_and_stops(self):
        rows = [{"user_id": "999", "reward_usd": "14.00", "last_qualifying_close": "a", "cumulative_usd": "14.00"}, *self.rows()]
        r = payout.post_credits(self.ops, rows, D("1500"), True, "n")
        self.assertEqual([x["status"] for x in r], ["failed"])  # nothing after the failure is attempted
        self.assertTrue(self.ops.paused())

    def test_live_test_key_never_collides_with_a_reward(self):
        r = payout.post_credits(self.ops, [{"user_id": "749", "reward_usd": "1.00", "last_qualifying_close": "a", "cumulative_usd": "1.00"}], D("1500"), True, "test", key_fn=lambda u: payout.key_for(u) + ":test")
        self.assertEqual(self.w.posts[0][2], "growth:lotreward:749:2026-11-29:test")
        self.assertEqual(len(self.w.posts), 1)


if __name__ == "__main__":
    unittest.main()
