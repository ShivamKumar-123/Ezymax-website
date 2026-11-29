"""snapshot_equity.py: parsing, idempotency, and the runner's preference order (snapshot over ledger)."""

import pathlib
import sys
import tempfile
import unittest
from datetime import date
from decimal import Decimal as D

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from qualify import SizeBand, paused_days_from_equity  # noqa: E402
from run_cycle import equity_by_day  # noqa: E402
from snapshot_equity import aggregate, append_rows, equity_of, merge, read_snapshots  # noqa: E402

D1, D2, D3 = date(2026, 12, 1), date(2026, 12, 2), date(2026, 12, 3)


class Parsing(unittest.TestCase):
    def test_equity_field_wins_else_rebuilt_from_parts(self):
        self.assertEqual(equity_of({"equity": "1234.56", "balance": "1"}), D("1234.56"))
        self.assertEqual(equity_of({"balance": "1000", "credit": "50", "profit": "-120.5", "swap": "-2"}), D("927.5"))
        self.assertEqual(equity_of({"balance": 10}), D("10"))

    def test_aggregate_sums_a_users_accounts(self):
        views = [(7, {"equity": "300"}), (7, {"equity": "-50"}), (8, {"equity": "20"})]
        self.assertEqual(aggregate(views), {7: D("250"), 8: D("20")})

    def test_read_snapshots_roundtrip_and_missing_file(self):
        with tempfile.TemporaryDirectory() as d:
            p = pathlib.Path(d) / "equity_snapshots.csv"
            self.assertEqual(read_snapshots(p), {})
            append_rows(p, merge({}, D1, {7: D("250"), 8: D("20")}))
            got = read_snapshots(p)
            self.assertEqual(got, {D1: {7: (D("250.00"), "engine"), 8: (D("20.00"), "engine")}})


class Idempotency(unittest.TestCase):
    def test_second_run_same_day_writes_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            p = pathlib.Path(d) / "equity_snapshots.csv"
            append_rows(p, merge(read_snapshots(p), D1, {7: D("250")}))
            again = merge(read_snapshots(p), D1, {7: D("999")})  # a later value for the same (date, user) is ignored
            self.assertEqual(again, [])
            append_rows(p, again)
            self.assertEqual(read_snapshots(p)[D1][7][0], D("250.00"))
            with open(p, encoding="utf-8") as f:
                self.assertEqual(sum(1 for _ in f), 2)  # header + one row

    def test_new_user_or_new_day_is_appended(self):
        existing = {D1: {7: (D("250"), "engine")}}
        self.assertEqual([r["user_id"] for r in merge(existing, D1, {7: D("1"), 8: D("2")})], [8])
        self.assertEqual([r["date"] for r in merge(existing, D2, {7: D("1")})], ["2026-12-02"])


class RunnerPreference(unittest.TestCase):
    def test_snapshot_beats_ledger_and_ledger_fills_the_gaps(self):
        ledger = {D1: D("300"), D2: D("300"), D3: D("300")}
        snaps = {D2: (D("200"), "engine")}
        eq, src = equity_by_day(ledger, snaps)
        self.assertEqual(eq, {D1: D("300"), D2: D("200"), D3: D("300")})
        self.assertEqual(src, {D1: "ledger", D2: "engine", D3: "ledger"})

    def test_floor_pauses_on_the_snapshot_day_only(self):
        tier = SizeBand(D("500"), D("0.20"), D("3"), "$500")  # floor $250
        eq, _ = equity_by_day({D1: D("300"), D2: D("300")}, {D2: (D("200"), "engine")})
        self.assertEqual(paused_days_from_equity(eq, tier), frozenset({D2}))

    def test_snapshot_only_day_is_used_when_ledger_has_none(self):
        eq, src = equity_by_day({}, {D1: (D("50"), "engine")})
        self.assertEqual((eq, src), ({D1: D("50")}, {D1: "engine"}))


if __name__ == "__main__":
    unittest.main()
