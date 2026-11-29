"""Cycle-1 freeze: config.py must still hash to the value recorded beside the tag (tests/test_freeze.py)."""

import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import config  # noqa: E402
from run_cycle import config_hash  # noqa: E402


class Freeze(unittest.TestCase):
    def test_rules_version_and_hash(self):
        self.assertEqual(config.RULES_VERSION, "cycle-1-rules-v1")
        self.assertEqual(config.RULES_CONFIG_HASH, config_hash(), "config.py changed since the cycle-1 freeze: changes need day-21 data from a completed cycle and a regenerated lever-impact table (README)")

    def test_frozen_values(self):
        self.assertEqual([(t, str(l), tr, sy, h) for t, l, tr, sy, h in config.LADDER], [(1, "2", 3, 1, False), (2, "15", 6, 2, False), (3, "40", 10, 3, True), (4, "100", 15, 3, True)])
        self.assertEqual(config.MIN_HOLD_SECONDS, 1800)
        self.assertEqual({k: str(v) for k, v in config.REWARDS["fee"].items()}, {1: "8.75", 2: "65", 3: "175", 4: "435"})
        self.assertEqual({k: str(v) for k, v in config.REWARDS["full_spread"].items()}, {1: "14", 2: "107", 3: "287", 4: "717"})
        self.assertEqual([(str(a), str(b), str(c)) for a, b, c, _ in config.SIZE_BANDS], [("5000", "1.00", "20.00"), ("2000", "1.00", "5.00"), ("500", "0.20", "3.00"), ("100", "0.10", "1.00")])


if __name__ == "__main__":
    unittest.main()
