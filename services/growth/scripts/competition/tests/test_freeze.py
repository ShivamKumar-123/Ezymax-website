"""The Trading Competition's published rules are frozen: comp_config.py above the OPERATIONS marker hashes to
RULES_CONFIG_HASH and the generated wording to its terms label. Either changing is a rule change: it must be a
deliberate edit here, with the new window's text published before it applies."""

import pathlib
import sys
import unittest

HERE = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(1, str(HERE.parent / "lot_rewards"))
import comp_config as config  # noqa: E402
from comp_rules_text import terms_hash, terms_version  # noqa: E402
from run_window import config_hash  # noqa: E402


class Freeze(unittest.TestCase):
    def test_the_rules_part_of_config_hashes_to_the_frozen_value(self):
        self.assertEqual(config_hash(), config.RULES_CONFIG_HASH, "a published rule changed: review it, then set RULES_CONFIG_HASH")

    def test_the_wording_has_its_label(self):
        self.assertEqual(terms_version(), "comp-terms-v1", "the wording changed: add the new hash to config.TERMS_VERSIONS")
        self.assertIn(terms_hash(), config.TERMS_VERSIONS)

    def test_the_published_numbers_are_the_ones_in_the_offer(self):
        self.assertEqual([int(t) for t in config.DEPOSIT_TIERS], [100, 300, 1000])
        self.assertEqual(config.WINDOW_DAYS, 30)
        self.assertEqual(str(config.COVER_MULTIPLE), "2.0")
        self.assertEqual(str(config.CASH_SHARE), "0.25")
        self.assertEqual({k: str(v) for k, v in config.POSITION_SHARES.items()}, {1: "0.60", 2: "0.20", 3: "0.10"})
        self.assertEqual(config.POSITIONS_SPLIT, (4, 10))
        self.assertEqual(str(config.SPLIT_SHARE), "0.10")
        self.assertEqual(config.MIN_QUALIFIED_ENTRANTS, 10)
        self.assertEqual(config.RULES_VERSION, "competition-rules-v1")

    def test_the_lot_rewards_rules_are_a_separate_frozen_file(self):
        lr = (HERE.parent / "lot_rewards" / "config.py").read_text(encoding="utf-8")
        self.assertIn('RULES_CONFIG_HASH = "d589602c8b69"', lr, "the Lot Rewards freeze is untouched by this package")
        self.assertNotIn("DEPOSIT_TIERS", lr)

if __name__ == "__main__":
    unittest.main()
