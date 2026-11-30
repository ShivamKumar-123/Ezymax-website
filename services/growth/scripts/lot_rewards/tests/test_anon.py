"""anon.py: the anonymised archive copy carries no real id, drops identifying columns, keeps pseudonyms stable across
files and runs through the mapping file, and leaves counts and amounts in the text alone."""

import csv
import json
import pathlib
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from anon import Mapping, anonymise_dir  # noqa: E402

REAL_USERS = ["100482", "100777", "2"]
REAL_LOGINS = ["7004821", "7007771", "7000002"]
REAL_DEALS = ["99001", "99002", "99003"]


class Anon(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = pathlib.Path(self.tmp.name)
        self.src, self.dst, self.map = root / "cycle-1", root / "cycle-1-anon", root / "id-mapping.json"
        self.src.mkdir()
        with open(self.src / "clients.csv", "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=["user_id", "email", "name", "tier", "qualifying_lots"])
            w.writeheader()
            for u in REAL_USERS:
                w.writerow({"user_id": u, "email": f"c{u}@example.com", "name": f"Client {u}", "tier": "$100", "qualifying_lots": "2.5000"})
        with open(self.src / "deals.csv", "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=["deal_id", "user_id", "login", "symbol", "qualifying_lots"])
            w.writeheader()
            for d, u, l in zip(REAL_DEALS, REAL_USERS, REAL_LOGINS):
                w.writerow({"deal_id": d, "user_id": u, "login": l, "symbol": "EURUSD", "qualifying_lots": "1.0000"})
        with open(self.src / "finance.csv", "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=["user_id", "reward_usd", "payout_key"])
            w.writeheader()
            w.writerow({"user_id": REAL_USERS[0], "reward_usd": "14.00", "payout_key": "growth:lotreward:100482:2026-11-29"})
        (self.src / "results.md").write_text("# results\n\nReal IDs; anonymise before sharing.\n\n| Enrolled | 34 — $100: 17 |\nuser 100482 reached tier 2; login 7004821 excluded.\n", encoding="utf-8")
        (self.src / "lever_impact.csv").write_text("rule,tier,clients_affected\nhold,all,2\n", encoding="utf-8")
        # the fixtures' mapping: user 2 is already pseudonym 1
        self.map.write_text(json.dumps({"user_id": {"2": "1"}, "login": {}, "deal_id": {}}), encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def all_text(self):
        return "\n".join(p.read_text(encoding="utf-8") for p in self.dst.iterdir())

    def test_no_real_id_survives_and_identifying_columns_are_dropped(self):
        done = anonymise_dir(self.src, self.dst, self.map)
        self.assertEqual(done, ["results.md", "finance.csv", "lever_impact.csv", "clients.csv", "deals.csv"])
        text = self.all_text()
        for real in REAL_USERS[:2] + REAL_LOGINS + REAL_DEALS:
            self.assertNotIn(real, text, real)
        self.assertNotIn("@example.com", text)
        self.assertNotIn("Client 100482", text)
        with open(self.dst / "clients.csv", encoding="utf-8") as f:
            r = csv.DictReader(f)
            self.assertEqual(r.fieldnames, ["user_id", "tier", "qualifying_lots"])
            rows = list(r)
        self.assertEqual([x["qualifying_lots"] for x in rows], ["2.5000"] * 3, "non-identifying values untouched")
        self.assertNotIn("Real IDs", text)
        self.assertIn("Anonymised copy", text)

    def test_pseudonyms_are_stable_across_files_and_runs_and_the_mapping_grows(self):
        anonymise_dir(self.src, self.dst, self.map)
        with open(self.dst / "clients.csv", encoding="utf-8") as f:
            clients = {r["qualifying_lots"] and r["user_id"] for r in csv.DictReader(f)}
        with open(self.dst / "deals.csv", encoding="utf-8") as f:
            deals = list(csv.DictReader(f))
        self.assertEqual({d["user_id"] for d in deals}, clients, "the same client has the same pseudonym in every file")
        m = json.loads(self.map.read_text(encoding="utf-8"))
        self.assertEqual(m["user_id"]["2"], "1", "the fixtures' pseudonym is kept")
        self.assertEqual(sorted(m["user_id"]), sorted(REAL_USERS))
        self.assertEqual(len(m["login"]), 3)
        self.assertEqual(len(m["deal_id"]), 3)
        # a second run (a later cycle) maps the known ids identically
        again = Mapping(self.map)
        self.assertEqual(again.pseudo("user_id", "100482"), m["user_id"]["100482"])
        self.assertEqual(again.added, 0)
        self.assertIn("user " + m["user_id"]["100482"] + " reached tier 2", (self.dst / "results.md").read_text(encoding="utf-8"))
        self.assertIn("| Enrolled | 34 — $100: 17 |", (self.dst / "results.md").read_text(encoding="utf-8"), "counts in the text are not ids")

    def test_without_a_mapping_file_the_copy_is_still_anonymised(self):
        anonymise_dir(self.src, self.dst, None)
        text = self.all_text()
        for real in REAL_USERS[:2] + REAL_LOGINS:
            self.assertNotIn(real, text)


if __name__ == "__main__":
    unittest.main()
