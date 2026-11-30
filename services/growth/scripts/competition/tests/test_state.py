"""The Trading Competition's unattended operation: the state matrix, the catch-up of missed days, the roll (no key
collision, fresh entrants and folder, no gap day), the PAUSE that only the Back Office clears, the website
expectations, the rules text (every published condition present, the terms label) and the simulate mode that
writes nothing outside the sandbox."""

import hashlib
import importlib
import json
import os
import pathlib
import sys
import tempfile
import unittest
from datetime import date, datetime, timezone

HERE = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(1, str(HERE.parent / "lot_rewards"))
import comp_config as config  # noqa: E402
from award import key_for  # noqa: E402
from comp_daily import actions_for, gate_projection, plan, rules_payload, website_expectations  # noqa: E402
from comp_ops import WINDOW_FILE_ENV, External, Ops, Window, frozen_end, next_window  # noqa: E402
from comp_rules_text import EARLY_CLOSE_CLAUSE, prize_table, rules_md, terms_hash, terms_version  # noqa: E402

UTC = timezone.utc
END = 30
ALL_NOTICES = frozenset({"terms_post", "notice_day7", "notice_day15", "notice_day22"})
PRIZES = [
    {"depositTier": 100, "positionFrom": 1, "positionTo": 1, "name": "Royal Enfield Continental GT 650", "prizeCostUsd": 3800},
    {"depositTier": 100, "positionFrom": 2, "positionTo": 10, "name": "Luxury cruise trip", "prizeCostUsd": 900},
    {"depositTier": 300, "positionFrom": 1, "positionTo": 1, "name": "Mahindra Thar", "prizeCostUsd": None},
    {"depositTier": 1000, "positionFrom": 1, "positionTo": 1, "name": "Mercedes", "prizeCostUsd": None},
]
WINDOW1_STRINGS = ("** 1 December 2026", "to 30 December 2026", "2026-12-01", "2026-12-30", "window 1)")


def tree_hashes(root: pathlib.Path, skip: tuple[str, ...] = ()) -> dict:
    out = {}
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root).as_posix()
        if p.is_file() and not any(rel.startswith(s) for s in skip):
            out[rel] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


class Rebind(unittest.TestCase):
    def tearDown(self):
        os.environ.pop(WINDOW_FILE_ENV, None)
        importlib.reload(config)


class StateMatrix(unittest.TestCase):
    def test_running_counts_notices_and_on_the_day_after_the_end_awards_closes_and_rolls(self):
        self.assertEqual(plan("running", 1, END), ["count", "terms_post"], "day 1 publishes the window's terms in the Client Area")
        self.assertEqual(plan("running", 1, END, done=ALL_NOTICES), ["count"], "and never again in the same window")
        self.assertEqual(plan("running", 7, END, done=frozenset({"terms_post"})), ["count", "notice_day7"])
        d7 = frozenset({"terms_post", "notice_day7"})
        self.assertEqual(plan("running", 15, END, done=d7), ["count", "notice_day15"])
        self.assertEqual(plan("running", 22, END, done=d7 | {"notice_day15"}), ["count", "notice_day22"])
        self.assertEqual(plan("running", END, END, done=ALL_NOTICES), ["count"])
        self.assertEqual(plan("running", END + 1, END, done=ALL_NOTICES), ["count", "award", "close", "roll"])
        # a missed notice day fires on the next run (the catch-up), once
        self.assertEqual(plan("running", 9, END, done=frozenset({"terms_post"})), ["count", "notice_day7"])

    def test_closing_finishes_the_window_then_the_switch_closes(self):
        self.assertEqual(plan("closing", 10, END, done=ALL_NOTICES), ["count"])
        self.assertEqual(plan("closing", END + 1, END, done=ALL_NOTICES), ["count", "award", "close", "set_closed"])

    def test_closed_now_awards_the_next_day_and_closed_does_nothing(self):
        self.assertEqual(plan("closed_now", 5, 5, done=ALL_NOTICES), ["count"])
        self.assertEqual(plan("closed_now", 6, 5, done=ALL_NOTICES), ["count", "award", "close", "set_closed"])
        self.assertEqual(plan("closed", 3, END), [])
        self.assertEqual(plan("closed", END + 1, END), [])

    def test_an_unreachable_api_keeps_counting_but_moves_no_money(self):
        self.assertEqual(plan(None, 9, END, done=ALL_NOTICES), ["count", "warn_api"])
        self.assertEqual(plan(None, 7, END, done=frozenset({"terms_post"})), ["count", "notice_day7", "warn_api"])
        self.assertEqual(plan(None, END + 1, END, done=ALL_NOTICES), ["count", "warn_api"])

    def test_a_closed_window_starts_a_fresh_one_only_when_the_owner_switched_back(self):
        self.assertEqual(plan("running", 40, END, window_closed=True), ["start"])
        self.assertEqual(plan("closing", 40, END, window_closed=True), [])
        self.assertEqual(plan("closed", 40, END, window_closed=True), [])

    def test_an_unknown_state_is_refused(self):
        with self.assertRaises(ValueError):
            plan("paused", 1, END)


class CatchUp(unittest.TestCase):
    def test_a_missed_notice_day_fires_on_the_next_run_once(self):
        done = {"terms_post"}
        fired = []
        for day in range(1, END + 2):
            acts = actions_for(day, END, frozenset(done))
            fired.append((day, acts))
            for a in acts:
                if a.startswith("notice_"):
                    done.add(a)
        self.assertEqual([d for d, a in fired if any(x.startswith("notice_") for x in a)], [7, 15, 22])
        # a run missed on day 7: it is caught up on day 8
        acts = actions_for(8, END, frozenset({"terms_post"}))
        self.assertIn("notice_day7", acts)
        self.assertNotIn("notice_day7", actions_for(8, END, frozenset({"terms_post", "notice_day7"})))

    def test_award_and_close_repeat_after_the_end_until_the_window_is_closed(self):
        for day in (END + 1, END + 3):
            self.assertEqual(actions_for(day, END, ALL_NOTICES), ["award", "close"])


class TheRoll(Rebind):
    def test_no_award_key_collision_between_windows(self):
        w1 = Window.default()
        w2 = next_window(w1)
        self.assertNotEqual(key_for(42, w1.start_day().isoformat()), key_for(42, w2.start_day().isoformat()))
        self.assertEqual(key_for(42, w1.start_day().isoformat()), "growth:competition:42:2026-12-01")

    def test_no_gap_day_fresh_entrants_and_its_own_folder(self):
        w1 = Window.default()
        w2 = next_window(w1)
        self.assertEqual((w2.start_day() - w1.end_day()).days, 1, "the next window starts the day after this one ends")
        self.assertEqual((w2.end_day() - w2.start_day()).days + 1, config.WINDOW_DAYS)
        with tempfile.TemporaryDirectory() as d:
            ops = Ops(pathlib.Path(d))
            ops.write_window(w1)
            ops.entrants.write_text("user_id,deposit_tier,first_deposit_usd,credited_at,entered_at,pseudonym\n8,100,100.00,x,y,Trader #1\n", encoding="utf-8")
            (ops.wdir / "winners.csv").write_text("x\n", encoding="utf-8")
            ops.mark("award")
            ops.write_window(w2)
            self.assertEqual(ops.entrants.read_text(encoding="utf-8"), "user_id,deposit_tier,first_deposit_usd,credited_at,entered_at,pseudonym\n", "entrants start empty in a new window")
            self.assertEqual(ops.progress(), {}, "no one-off of the old window carries over")
            self.assertFalse((ops.wdir / "winners.csv").exists())
            self.assertEqual(ops.wdir, pathlib.Path(d) / "windows" / "2")

    def test_window_1_files_are_untouched_by_the_roll(self):
        with tempfile.TemporaryDirectory() as d:
            root = pathlib.Path(d)
            ops = Ops(root)
            ops.write_window(Window.default())
            ops.entrants.write_text("user_id,deposit_tier,first_deposit_usd,credited_at,entered_at,pseudonym\n8,100,100.00,x,y,Trader #1\n", encoding="utf-8")
            (ops.wdir / "winners.csv").write_text("x\n", encoding="utf-8")
            before = tree_hashes(root, skip=("window.json",))
            ops.write_window(next_window(ops.window))
            after = tree_hashes(root, skip=("window.json", "windows/2"))
            self.assertEqual(before, after)

    def test_an_early_close_freezes_the_end_at_the_owners_instant(self):
        w = frozen_end(Window.default(), "2026-12-10T12:00:00+00:00")
        self.assertEqual(w.closedNowAt, "2026-12-10T12:00:00+00:00")
        self.assertEqual(w.end_day(), date(2026, 12, 10))
        self.assertEqual(w.award_day(), date(2026, 12, 11))


class Pause(Rebind):
    def test_only_a_newer_back_office_mark_clears_the_pause(self):
        with tempfile.TemporaryDirectory() as d:
            ops = Ops(pathlib.Path(d))
            ops.set_pause("award: the two ranking.csv runs differ")
            self.assertTrue(ops.paused())
            self.assertIsNone(ops.clear_pause_if_marked(None))
            self.assertIsNone(ops.clear_pause_if_marked({}), "no mark: the PAUSE stays")
            old = {"pauseClearedAt": "2020-01-01T00:00:00+00:00", "pauseClearedBy": "staff:4"}
            self.assertIsNone(ops.clear_pause_if_marked(old), "a mark older than the file does not clear it")
            self.assertTrue(ops.paused())
            new = {"pauseClearedAt": datetime.now(UTC).isoformat(), "pauseClearedBy": "staff:4 Owner"}
            line = ops.clear_pause_if_marked(new)
            self.assertIn("PAUSE cleared from the Back Office", line)
            self.assertFalse(ops.paused())


class Website(Rebind):
    def test_expectations_after_a_roll(self):
        w1 = Window.default()
        w2 = next_window(w1)
        must, must_not = website_expectations(w2, w1)
        self.assertEqual(must, ["29 January 2027"])
        self.assertEqual(must_not, ["30 December 2026", "2026-12-30"])

    def test_the_new_dates_are_checked_where_they_are_published(self):
        # the homepage shows prizes only: the new window's dates are checked on the terms page, the old window's
        # dates must be gone from every public page, and the homepage must keep the section and no date at all
        self.assertEqual(config.PUBLIC_MUST_PATHS, ("/trading-competition/terms",))
        self.assertEqual(config.DATE_FREE_PAGES, ("/",))
        self.assertIn("/", config.PUBLIC_PAGE_PATHS)
        self.assertIn("/trading-competition/terms", config.PUBLIC_PAGE_PATHS)
        self.assertIn("trading-competition", config.SECTION_MARKER)

    def test_the_homepage_keeps_the_section_and_no_date_at_all(self):
        import comp_ops

        home = f'<section {config.SECTION_MARKER}>Trading Competition — Deposit $100</section>'
        pages = {"/trading-competition/terms": "Competition period. 31 December 2026 to 29 January 2027", "/": home}
        real = comp_ops.fetch_public
        comp_ops.fetch_public = lambda url, timeout=30: pages[url.replace(comp_ops.PUBLIC_SITE.rstrip("/"), "").split("?")[0]]
        try:
            ok, detail = comp_ops.website_check(["29 January 2027"], ["30 December 2026"])
            self.assertTrue(ok, detail)
            # the section gone from the homepage fails it
            pages["/"] = "Trading Competition"
            ok, detail = comp_ops.website_check(["29 January 2027"], ["30 December 2026"])
            self.assertFalse(ok)
            self.assertIn("the competition section is missing", detail)
            # a window's date printed on the homepage fails it too
            pages["/"] = home + " 29 January 2027"
            ok, detail = comp_ops.website_check(["29 January 2027"], ["30 December 2026"])
            self.assertFalse(ok)
            self.assertIn("shows the window's date", detail)
            # and the old window's dates anywhere
            pages["/"] = home + " 30 December 2026"
            ok, detail = comp_ops.website_check(["29 January 2027"], ["30 December 2026"])
            self.assertFalse(ok)
            self.assertIn("/: still shows '30 December 2026'", detail)
        finally:
            comp_ops.fetch_public = real


class Rules(Rebind):
    def setUp(self):
        self.text = rules_md(Window.default(), PRIZES)

    def test_every_published_condition_is_in_the_text(self):
        for phrase in [
            "**Competition period.**", "1 December 2026, 00:00:00 to 30 December 2026, 23:59:59, server time (GMT+3)",
            "**How you enter.**", "first-ever deposit", "cannot enter by depositing again", "never moves an entrant to a higher tier",
            "**Who takes part.**", "Self-directed retail accounts only", "IB-referred", "prop accounts",
            "**Ranking.**", "qualifying lots", "**Minimum hold time.**", "30 minutes",
            "**Hedged positions.**", "**Trade size band.**", "**Equity floor and withdrawals.**", "Withdrawals are permitted throughout",
            "**Ties.**", "earlier server-time close", "**The prizes.**", "**Minimum entrants.**", "at least 10 qualified entrants",
            "**Cover gate and the cash alternative.**", "2.0×", "25% of that tier's fee revenue", "1st 60%, 2nd 20%, 3rd 10%",
            "**Fair play.**", "latency arbitrage", "**How you are told.**", "No e-mail is sent", "**Verification.**", "second independent run must match",
            "**Disputes.**", "**Risk warning:", EARLY_CLOSE_CLAUSE,
        ]:
            self.assertIn(phrase, self.text, phrase)

    def test_the_prize_table_shows_names_and_positions_and_never_a_cost(self):
        t = prize_table(PRIZES)
        self.assertIn("| $100 | 1st | Royal Enfield Continental GT 650 |", t)
        self.assertIn("| $100 | 2nd–10th | Luxury cruise trip |", t)
        self.assertIn("| $1,000 | 1st | Mercedes |", t)
        for cost in ("3800", "900", "$3,800"):
            self.assertNotIn(cost, t)
            self.assertNotIn(cost, self.text)

    def test_the_wording_has_its_own_label_and_a_change_would_need_a_new_one(self):
        self.assertEqual(terms_version(), config.TERMS_VERSIONS.get(terms_hash(), f"comp-terms-{terms_hash()}"))
        self.assertTrue(terms_version().startswith("comp-terms-"))
        self.assertEqual(len(terms_hash()), 12)

    def test_the_payload_the_runner_pushes_carries_the_version_and_hash(self):
        p = rules_payload(Window.default(), {"prizes": PRIZES})
        self.assertEqual((p["n"], p["rulesVersion"], p["configHash"], p["termsVersion"]), (1, config.RULES_VERSION, config.RULES_CONFIG_HASH, terms_version()))
        self.assertIn("Royal Enfield", p["rulesMd"])

    def test_window_2_text_carries_no_window_1_date(self):
        t = rules_md(next_window(Window.default()), PRIZES)
        for s in WINDOW1_STRINGS:
            self.assertNotIn(s, t, s)
        self.assertIn("31 December 2026", t)


class GatePanel(Rebind):
    def test_the_admin_panel_rows_are_per_tier_and_never_carry_the_book_pnl(self):
        tiers = [
            {"depositUsd": 100, "entrants": 12, "qualified": 12, "feeRevenueUsd": 30000, "commissionUsd": 20000, "markupUsd": 10000},
            {"depositUsd": 300, "entrants": 11, "qualified": 11, "feeRevenueUsd": 500},
            {"depositUsd": 1000, "entrants": 2, "qualified": 2, "feeRevenueUsd": 9000},
        ]
        rows = gate_projection(tiers, {"prizes": PRIZES})
        self.assertEqual([r["depositUsd"] for r in rows], [100, 300, 1000])
        self.assertEqual(rows[0]["gate"], "open", "cover 30000 / 11900 = 2.5x")
        self.assertEqual(rows[0]["prizeCostUsd"], 3800 + 900 * 9)
        self.assertTrue(rows[0]["prizeCostKnown"])
        self.assertEqual(rows[1]["gate"], "cash", "the $300 tier's prize has no cost on file")
        self.assertFalse(rows[1]["prizeCostKnown"])
        self.assertGreater(rows[1]["cashPoolUsd"], 0)
        self.assertEqual(rows[2]["gate"], "rolled", "two qualified entrants, below the published minimum")
        self.assertTrue(all(r["gateFinal"] is False for r in rows), "the public page shows a gate only once the window closed")
        for r in rows:
            self.assertNotIn("pnl", json.dumps(r).lower())


class Simulate(Rebind):
    def test_simulate_writes_nothing_outside_the_sandbox_and_sends_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            ops = Ops(pathlib.Path(d))
            ops.write_window(Window.default())
            ext = External(ops, "simulate")
            self.assertFalse(ext.live)
            ext.put_status({"window": {"n": 1}})
            ext.put_rules({"n": 1, "rulesMd": "x" * 300})
            ext.post_window({"n": 1})
            ext.post_winners({"n": 1, "winners": []})
            ext.notify(7, "t", "b", "/x", "k")
            ok, detail = ext.check_site(["a"], ["b"])
            self.assertTrue(ok)
            self.assertEqual([c["what"] for c in ext.calls], ["PUT competition/status", "PUT competition/rules", "POST competition/windows", "POST competition/winners", "NOTIFY user 7", "CHECK ezymex.com"])
            log = ops.log_path.read_text(encoding="utf-8")
            self.assertEqual(log.count("WOULD "), 6)


if __name__ == "__main__":
    unittest.main()
