"""lever_impact.py on a small hand-built run: each rule's cost is measured alone, all others held."""

import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from lever_impact import client_state, impact  # noqa: E402


def d(uid, sym, raw, w, fails, q=None):
    return {"user_id": uid, "symbol": sym, "raw_lots": raw, "weight": w, "qualifying_lots": q if q is not None else ("0.0000" if fails else f"{float(raw) * float(w):.4f}"), "fails": fails}


DEALS = [
    d("1", "EURUSD", "1.00", "1.00", ""), d("1", "GBPUSD", "1.00", "1.00", ""), d("1", "XAUUSD", "1.00", "0.30", ""),  # 2.3 lots, 3 trades, 3 symbols -> tier 1
    d("1", "EURUSD", "2.00", "1.00", "hold"),  # hold alone removes 2 lots
    d("1", "EURUSD", "2.00", "1.00", "hedged;hold"),  # fails two rules: no single rule alone frees it
    d("2", "EURUSD", "3.00", "1.00", ""), d("2", "EURUSD", "3.00", "1.00", ""),  # 6 lots, 2 trades, 1 symbol -> tier 1 needs 3 trades
    d("2", "EURUSD", "20.00", "1.00", "size"),
]
CLIENTS = [{"user_id": "1", "tier": "$500"}, {"user_id": "2", "tier": "$5,000+"}]


class LeverImpact(unittest.TestCase):
    def test_client_state_with_a_rule_off(self):
        self.assertEqual(client_state([x for x in DEALS if x["user_id"] == "1"], None)[0], __import__("decimal").Decimal("2.3000"))
        self.assertEqual(client_state([x for x in DEALS if x["user_id"] == "1"], "hold")[0], __import__("decimal").Decimal("4.3000"))

    def test_table(self):
        rows = {(r["rule"], r["tier"]): r for r in impact(DEALS, CLIENTS)}
        self.assertEqual(rows[("hold", "$500")]["qualifying_lots_removed"], "2.00")
        self.assertEqual(rows[("hold", "$500")]["clients_affected"], 1)
        self.assertEqual(rows[("hold", "$500")]["completions_changed"], 0)  # client 1 stays tier 1 either way
        self.assertEqual(rows[("hedged", "$500")]["qualifying_lots_removed"], "0.00")  # the hedged deal also fails hold
        self.assertEqual(rows[("size", "$5,000+")]["qualifying_lots_removed"], "20.00")
        self.assertEqual(rows[("size", "$5,000+")]["completions_changed"], 1)  # the freed deal is a third trade: 26 lots, 3 trades, 1 symbol -> tier 1
        self.assertEqual(rows[("size", "$5,000+")]["detail"], "2:0->1")
        self.assertEqual(rows[("min_trades", "$5,000+")]["completions_changed"], 1)  # 6 lots in 2 trades: only min_trades holds tier 1 back
        self.assertEqual(rows[("min_trades", "$5,000+")]["detail"], "2:0->1")
        self.assertEqual(rows[("min_symbols", "all")]["completions_changed"], 0)
        self.assertEqual(rows[("hold", "all")]["clients"], 2)


if __name__ == "__main__":
    unittest.main()
