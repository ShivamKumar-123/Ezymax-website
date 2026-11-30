#!/usr/bin/env python3
"""The daily run of the Trading Competition (cron 21:35 UTC = 00:35 server, after the Lot Rewards run).

    python3 comp_daily.py --ops /home/ezymex/competition                      # the cron line
    python3 comp_daily.py --ops ... --dry-run [--today 2026-12-05]             # decisions only: no writes, nothing sent
    python3 comp_daily.py --ops <sandbox> --simulate-date 2026-12-31 [--state running|closing|closed]

The owner's switch lives in the growth service (Back Office > Marketing > Trading Competition); this script obeys
it and reports back after every run. The live window is <ops>/window.json. By switch state:

  running      count (entrants, ranking, fee revenue, the gate projection), notices on days 7 / 15 / 22; on
               END+1 award (award.py: double-run match, the published gate, idempotent cash credits), close the
               window into the history and the archive, and roll: window n+1 starts END+1 00:00 server for 30
               days, same frozen rules, fresh entrants / keys / folder; the rules text and the public page follow.
  closing      the same window to its end and award; then the switch goes to `closed` (runner move).
  closed_now   the ranking froze at the owner's instant (window.json `end` frozen there); award the next day.
  closed       nothing runs. Switching back to running starts a fresh window today 00:00 server.
  unreachable  counting and notices continue; money, closing and rolling wait for the API (WARN + lastError).

A PAUSE file in <ops> stops everything; only the Back Office's audited "Clear PAUSE" removes it, on the next run.
One-off actions are recorded in the window's progress.json and caught up if a run was missed. Non-zero exit on any
error, with the reason in the status. No e-mail is ever sent.
"""

from __future__ import annotations

import argparse
import csv
import json
import pathlib
import shutil
import sys
import time
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(1, str(HERE.parent / "lot_rewards"))
import comp_config as config  # noqa: E402
import rank as ranking  # noqa: E402
from comp_ops import External, Ops, Window, competition_get, frozen_end, long_date, next_window, server_midnight, sh, today_server, ts  # noqa: E402
from comp_rules_text import closed_line, rules_md, terms_version  # noqa: E402

UTC = timezone.utc
STATES = ("running", "closing", "closed_now", "closed")
WEBSITE_CHECK_WAIT_S = 90


# ------------------------------------------------------------------------------------------------ pure
def actions_for(day: int, end_day: int, done: frozenset[str] = frozenset()) -> list[str]:
    """What a day index fires besides the always-on count. Missed one-offs inside the window are caught up; after
    the end, award + close fire every day until the window is closed (both idempotent)."""
    acts = []
    if "terms_post" not in done:
        acts.append("terms_post")
    for n in config.NOTICE_DAYS:
        if n <= day <= end_day and f"notice_day{n}" not in done:
            acts.append(f"notice_day{n}")
    if day > end_day:
        acts += ["award", "close"]
    return acts


def plan(state: str | None, day: int, end_day: int, window_closed: bool = False, done: frozenset[str] = frozenset()) -> list[str]:
    """The state matrix of one daily run (None = API unreachable)."""
    if state not in STATES and state is not None:
        raise ValueError(f"unknown state {state!r}")
    if state == "closed":
        return []
    if window_closed:
        return ["start"] if state == "running" else []
    acts = ["count"]
    fired = actions_for(day, end_day, done)
    if state in ("running", "closing", None) and day <= end_day:
        acts += [a for a in fired if a.startswith("notice_") or a == "terms_post"]
    if day > end_day:
        if state is None:
            acts.append("warn_api")
        else:
            acts += ["award", "close", "roll" if state == "running" else "set_closed"]
    elif state is None:
        acts.append("warn_api")
    return acts


def gate_projection(tiers: list[dict], api: dict | None, window=None) -> list[dict]:
    """The per-tier panel for the Back Office: entrants, qualified, measured fee revenue, prize cost, cover and
    the gate as it stands today (`gateFinal` false: the public page shows nothing until the window closes)."""
    out = []
    rules = ranking.Rules.of(window.api_window() if window is not None else None)
    for t in tiers:
        tier = int(t["depositUsd"])
        prize_rows = ranking.active_prizes([p for p in ((api or {}).get("prizes") or []) if int(p.get("depositTier", 0)) == tier])
        fee = D(str(t.get("feeRevenueUsd") or 0))
        cost, known = ranking.prize_cost(prize_rows)
        c = ranking.cover(fee, cost)
        gate, why = ranking.gate_for(int(t.get("qualified") or 0), fee, prize_rows, rules)
        cash = sum(ranking.cash_awards(fee, [p for p, _ in ranking.expand_positions(prize_rows)], rules).values()) if gate == "cash" else D("0")
        estimates = sum(1 for p in prize_rows if (p.get("costSource") or "estimate") == "estimate" and p.get("prizeCostUsd") is not None)
        out.append({
            "depositUsd": tier, "entrants": t.get("entrants", 0), "qualified": t.get("qualified", 0),
            "feeRevenueUsd": float(fee), "commissionUsd": float(D(str(t.get("commissionUsd") or 0))), "markupUsd": float(D(str(t.get("markupUsd") or 0))),
            "prizeCostUsd": float(cost) if cost is not None else None, "prizeCostKnown": known,
            "cover": float(c) if c is not None else None, "coverTone": ranking.cover_tone(c),
            "requiredRevenueUsd": float(cost * rules.cover_multiple) if cost is not None else None,
            "costEstimates": estimates,
            "gate": gate, "gateFinal": False, "why": why, "cashPoolUsd": float(cash), "minEntrants": rules.min_qualified,
        })
    return out


def terms_post_payload(window: Window, api: dict | None) -> dict:
    """The Client Area post that carries a window's terms: the published text itself, for verified clients, in-app
    only (no e-mail, no push). Its content is replaced on every window."""
    prizes = (api or {}).get("prizes") or []
    return {
        "kind": "post",  # a page of its own under Events & updates in the Client Area, never the dashboard carousel
        "layout": "card",
        "tone": "ember",
        "title": f"Trading Competition — terms (window {window.n})",
        "body": f"The published terms of the Trading Competition running {long_date(window.start_day())} to {long_date(window.end_day())}, server time.",
        "content": rules_md(window, prizes),
        "ctaLabel": "The terms",
        "ctaUrl": config.PUBLIC_RULES_URL,
        "imageUrl": None,
        "placement": "dashboard",  # a post carries no slot; the service normalises this
        "countries": [],
        "kyc": ["verified"],
        "accountTypes": [],
        "newUsersDays": None,
        "priority": 5,
        "dismissible": True,
        "active": True,
        "endsAt": None,
    }


def publish_terms(ops: Ops, ext: External, api: dict | None) -> str:
    """Once per window: the terms post in the Client Area. Created the first time, its content replaced after that;
    the post id travels with the window, so a re-run never creates a second post."""
    w = ops.window
    payload = terms_post_payload(w, api)
    if w.postId:
        st, _ = ext.banner_patch(w.postId, payload)
        return f"Client Area terms post {w.postId} updated ({st})"
    st, res = ext.post_banner(payload)
    new_id = (res or {}).get("id") or ((res or {}).get("banner") or {}).get("id")
    if 200 <= st < 300 and new_id:
        ops.write_window(Window(**{**w.to_json(), "postId": int(new_id)}))
        return f"Client Area terms post created ({new_id})"
    return f"WARN Client Area terms post not created ({st})"


def rules_payload(window: Window, api: dict | None) -> dict:
    prizes = (api or {}).get("prizes") or []
    return {"n": window.n, "rulesMd": rules_md(window, prizes), "rulesVersion": window.rulesVersion, "configHash": config.RULES_CONFIG_HASH, "termsVersion": terms_version()}


def website_expectations(new: Window, old: Window | None) -> tuple[list[str], list[str]]:
    e = new.end_day()
    must = [long_date(e)]
    must_not = []
    if old and old.end_day() != e:
        oe = old.end_day()
        must_not = [long_date(oe), oe.isoformat()]
    return must, must_not


def entrant_rows(ranked: list[dict]) -> list[dict]:
    """The Back Office's entrants table (internal ids, never public)."""
    out = []
    for r in ranked:
        out.append({
            "userId": int(r["user_id"]),
            "pseudonym": r.get("pseudonym") or "",
            "depositTier": int(r["deposit_tier"]),
            "enteredAt": r.get("credited_at") or None,
            "firstDepositUsd": float(D(str(r.get("first_deposit_usd") or 0))),
            "qualifyingLots": float(D(str(r.get("qualifying_lots") or 0))),
            "rawLots": float(D(str(r.get("raw_lots") or 0))),
            "qualifyingTrades": int(r.get("qualifying_trades") or 0),
            "rank": int(r["rank"]) if str(r.get("rank") or "").strip() else None,
            "state": r.get("state") or "active",
            "feeRevenueUsd": float(D(str(r.get("fee_revenue_usd") or 0))),
        })
    return out


def notice_text(row: dict, tier: int, day: int, days_left: int) -> tuple[str, str]:
    rank = row.get("rank")
    lots = D(str(row.get("qualifying_lots") or 0))
    title = f"Trading Competition: you are {('#' + str(rank)) if rank else 'not ranked yet'} in the ${tier:,} tier"
    body = f"{lots:.2f} qualifying lots · {days_left} day{'s' if days_left != 1 else ''} left in the window. Prizes go by position; the rules are in the Client Area."
    return title, body


# ------------------------------------------------------------------------------------------------ steps
def disqualified_file(ops: Ops, api: dict | None, n: int) -> pathlib.Path:
    """The owner's disqualifications for this window, saved beside the ops folder so a rerun from the CSVs
    reproduces the same ranking. The API is the source; when it is unreachable the last list is used."""
    f = ops.wdir / "disqualified.json"
    rows = [int(e["userId"]) for e in ((api or {}).get("entrants") or []) if int(e.get("n") or 0) == n and e.get("disqualified")]
    if api is not None:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(sorted(rows)) + "\n", encoding="utf-8")
    return f


def export_and_run(ops: Ops, d, now: datetime, api: dict | None = None) -> pathlib.Path:
    run = ops.run_dir(d)
    data = run / "data"
    sh(["run_window.py", "export", "--data", str(data)])
    if ops.snapshots.exists():
        (data / "equity_snapshots.csv").write_bytes(ops.snapshots.read_bytes())
    dq = disqualified_file(ops, api, ops.window.n)
    sh(["run_window.py", "run", "--data", str(data), "--out", str(run), "--now", now.isoformat(), "--entrants", str(ops.entrants), "--window", str(ops.window_file), *(["--disqualified", str(dq)] if dq.exists() else [])])
    return run


def record_entrants(ops: Ops, run: pathlib.Path, write: bool) -> int:
    """entrants.csv keeps the entry facts and the pseudonym of every entrant, so a pseudonym never changes."""
    with open(run / "entrants.csv", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    if not write:
        return len(rows)
    existing = {}
    if ops.entrants.exists():
        with open(ops.entrants, encoding="utf-8") as f:
            existing = {r["user_id"]: r for r in csv.DictReader(f) if (r.get("user_id") or "").strip()}
    added = 0
    for r in rows:
        if r["user_id"] not in existing:
            existing[r["user_id"]] = {"user_id": r["user_id"], "deposit_tier": r["deposit_tier"], "first_deposit_usd": r["first_deposit_usd"], "credited_at": r["credited_at"], "entered_at": datetime.now(UTC).isoformat(timespec="seconds"), "pseudonym": r["pseudonym"]}
            added += 1
    with open(ops.entrants, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["user_id", "deposit_tier", "first_deposit_usd", "credited_at", "entered_at", "pseudonym"], extrasaction="ignore")
        w.writeheader()
        w.writerows(existing.values())
    return added


def close(ops: Ops, run: pathlib.Path) -> tuple[dict, list[dict]]:
    """The window's archive (real ids) and its anonymised copy, plus the history row and the winners to report."""
    w = ops.window
    a = ops.archive / f"window-{w.n}"
    a.mkdir(parents=True, exist_ok=True)
    api = competition_get()
    (a / "rules-published.md").write_text(rules_md(w, (api or {}).get("prizes") or []), encoding="utf-8")
    for f in ("entrants.csv", "ranking.csv", "summary.json", "entry_decisions.csv"):
        if (run / f).exists():
            shutil.copy(run / f, a / f)
    for f in ("winners.csv", "gate.json"):
        if (ops.wdir / f).exists():
            shutil.copy(ops.wdir / f, a / f)
    anon = ops.archive / f"window-{w.n}-anon"
    anon.mkdir(parents=True, exist_ok=True)
    if (ops.wdir / "winners-anon.csv").exists():
        shutil.copy(ops.wdir / "winners-anon.csv", anon / "winners.csv")
    # the anonymised ranking: pseudonyms only
    if (run / "ranking.csv").exists():
        with open(run / "ranking.csv", encoding="utf-8") as f:
            rows = [{k: v for k, v in r.items() if k != "user_id"} for r in csv.DictReader(f)]
        with open(anon / "ranking.csv", "w", newline="", encoding="utf-8") as f:
            wr = csv.DictWriter(f, fieldnames=list(rows[0].keys()) if rows else ["deposit_tier"], extrasaction="ignore")
            wr.writeheader()
            wr.writerows(rows)
    summary = json.loads((run / "summary.json").read_text(encoding="utf-8"))
    winners = []
    if ops.winners.exists():
        with open(ops.winners, encoding="utf-8") as f:
            for r in csv.DictReader(f):
                winners.append({"depositTier": int(r["deposit_tier"]), "position": int(r["position"]), "userId": int(r["user_id"]), "pseudonym": r["pseudonym"] or f"Trader #{r['position']}", "lots": float(D(str(r["qualifying_lots"] or 0))), "prizeName": r["prize_name"], "awardKind": r["award_kind"], "cashUsd": float(D(str(r["cash_usd"] or 0)))})
    gate = json.loads((ops.wdir / "gate.json").read_text(encoding="utf-8")) if (ops.wdir / "gate.json").exists() else {"tiers": []}
    fee = sum(D(str(t.get("feeRevenueUsd") or 0)) for t in summary.get("tiers", []))
    cost = sum(D(str(t.get("prizeCostUsd") or 0)) for t in gate["tiers"] if t.get("gate") == "open")
    cash = sum(D(str(x["cashUsd"])) for x in winners if x["awardKind"] == "cash")
    row = {"n": w.n, "startsAt": w.start, "endsAt": w.end, "rulesVersion": w.rulesVersion, "entrants": sum(int(t.get("entrants") or 0) for t in summary.get("tiers", [])), "qualified": sum(int(t.get("qualified") or 0) for t in summary.get("tiers", [])), "paidCashUsd": float(cash), "revenueFeeUsd": float(fee), "prizeCostUsd": float(cost), "note": "closed early by the owner" if w.closedNowAt else None}
    return row, winners


class Mode:
    def __init__(self, name: str):
        self.name = name

    @property
    def local(self) -> bool:
        return self.name != "dry"

    @property
    def money(self) -> bool:
        return self.name == "live"


def run_day(ops: Ops, ext: External, d, now: datetime, api: dict | None, mode: Mode) -> str | None:
    state = api["state"] if api else None
    w = ops.window
    if state == "closed_now" and api.get("closedNowAt") and not w.closedNowAt:
        w = frozen_end(w, api["closedNowAt"])
        if mode.local:
            ops.write_window(w)
        ops.log(f"{d} closed_now: the ranking is frozen at {w.closedNowAt}; award {w.award_day()}")
    day = (d - w.start_day()).days + 1
    end_day = (w.end_day() - w.start_day()).days + 1
    done = frozenset(ops.progress())
    acts = plan(state, day, end_day, window_closed=bool(w.closedAt), done=done)
    tag = f"{d} state {state or 'UNREACHABLE'} window {w.n} day {day}/{end_day}"
    if not acts:
        ops.log(f"{tag} | nothing to do (switch closed)")
        if api:
            ext.put_status({"window": w.api_window(), "status": {**(api.get("status") or {}), "day": day, "paused": ops.paused(), "pausedReason": ops.pause_reason() or None, "lastSuccessfulRun": now.isoformat(timespec="seconds"), "lastError": None, "lastErrorAt": None}})
        return None
    if acts == ["start"]:
        nw = next_window(w, start_day=d, settings=((api or {}).get("settings") or {}).get("next"))
        ops.log(f"{tag} | owner switched back to running: window {nw.n} starts {nw.start} → {nw.end}")
        if not mode.local:
            return None
        ops.write_window(nw)
        ops.mark("website_check_pending", {"newEnd": nw.end, "oldEnd": w.end})
        ext.put_rules(rules_payload(nw, api))
        return "started"

    done_lines, warnings = [], []
    run = export_and_run(ops, d, now, api)
    added = record_entrants(ops, run, write=mode.local)
    summary = json.loads((run / "summary.json").read_text(encoding="utf-8"))
    tiers = gate_projection(summary["tiers"], api, w)
    entrants = sum(int(t["entrants"]) for t in tiers)
    qualified = sum(int(t["qualified"]) for t in tiers)
    with open(run / "ranking.csv", encoding="utf-8") as f:
        ranked = list(csv.DictReader(f))

    if api and not mode.name == "dry":
        ext.put_entrants({"n": w.n, "entrants": entrant_rows(ranked)})
    if "terms_post" in acts:
        line = publish_terms(ops, ext, api)
        done_lines.append(line)
        if mode.local and not line.startswith("WARN"):
            ops.mark("terms_post")
    for n in config.NOTICE_DAYS:
        if f"notice_day{n}" in acts:
            left = max(0, end_day - day)
            sent = 0
            for r in ranked:
                if not (r.get("rank") or "").strip():
                    continue
                title, body = notice_text({**r, "rank": int(r["rank"])}, int(r["deposit_tier"]), n, left)
                st, _ = ext.notify(int(r["user_id"]), title, body, config.PUBLIC_RULES_URL, f"competition:notice:w{w.n}:day{n}:{r['user_id']}")
                sent += 1 if 200 <= st < 300 else 0
            done_lines.append(f"notice_day{n}: {sent}/{len(ranked)}" + (f" (caught up on day {day})" if day > n else ""))
            if mode.local:
                ops.mark(f"notice_day{n}")

    rolled = None
    if "warn_api" in acts:
        wmsg = "growth API unreachable: " + ("award / close / roll postponed" if day > end_day else "status not reported")
        warnings.append(wmsg)
        done_lines.append("WARN " + wmsg)
    if "award" in acts:
        out = sh(["award.py", "--ops", str(ops.root), "--now", now.isoformat(), *(["--execute"] if mode.money and config.PAYOUT_MODE == "auto" else [])])
        last = out.strip().splitlines()[-1][:200] if out.strip() else ""
        done_lines.append(f"award ({'EXECUTED' if mode.money else 'dry run'}): {last}")
        if mode.local:
            ops.mark("award")
    if "close" in acts and mode.local:
        row, winners = close(ops, run)
        st, _ = ext.post_window(row)
        done_lines.append(f"closed -> archive/window-{w.n} (history {st})")
        if winners:
            stw, _ = ext.post_winners({"n": w.n, "winners": winners})
            done_lines.append(f"winners reported: {len(winners)} ({stw}) — physical prizes pending dispatch in the Back Office")
        ops.mark("close")
        closed = Window(**{**w.to_json(), "closedAt": now.isoformat()})
        if "set_closed" in acts:
            stx, _ = ext.put_status({"state": "closed", "window": closed.api_window(), "status": {"day": day, "endDay": end_day, "entrants": entrants, "qualified": qualified, "tiers": tiers, "paused": False, "lastSuccessfulRun": now.isoformat(timespec="seconds"), "lastError": None}})
            done_lines.append(f"switch -> closed ({stx})")
            ops.write_window(closed)
            ops.log(closed_line(closed, bool(w.closedNowAt)))
        elif "roll" in acts:
            ops.write_window(closed)
            nw = next_window(w, settings=((api or {}).get("settings") or {}).get("next"))
            ops.write_window(nw)
            ops.mark("website_check_pending", {"newEnd": nw.end, "oldEnd": w.end})
            ext.put_rules(rules_payload(nw, api))
            done_lines.append(f"rolled -> window {nw.n} {nw.start} → {nw.end} (folder {ops.wdir})")
            rolled = "rolled"
    elif "close" in acts:
        done_lines.append("close + " + ("roll" if "roll" in acts else "switch -> closed") + " (dry run: skipped)")

    extra = {"warnings": warnings}
    pending = ops.progress().get("website_check_pending")
    if pending and not rolled:
        new, old = Window(**{**w.to_json(), "end": pending["newEnd"]}), Window(**{**w.to_json(), "end": pending["oldEnd"]})
        must, must_not = website_expectations(new, old)
        if ext.live and "website_check_tried" not in done:
            time.sleep(WEBSITE_CHECK_WAIT_S)
        ok, detail = ext.check_site(must, must_not)
        extra["websiteCheck"] = {"ok": ok, "checkedAt": now.isoformat(timespec="seconds"), "detail": detail[:300]}
        done_lines.append(f"website check {'ok' if ok else 'FAILED'}: {detail[:160]}")
        if mode.local:
            ops.mark("website_check_tried")
            if ok:
                p = ops.progress()
                p.pop("website_check_pending", None)
                ops.progress_file.write_text(json.dumps(p, indent=2) + "\n", encoding="utf-8")
        if not ok:
            warnings.append(f"ezymex.com does not show the live window yet: {detail[:200]}; re-checked next run")

    if api and not rolled:
        if "warn_api" not in acts:
            ext.put_rules(rules_payload(w, api))
        body = {
            "window": w.api_window(),
            "status": {
                "day": day, "endDay": end_day, "entrants": entrants, "qualified": qualified, "tiers": tiers,
                "leaderboard": summary.get("leaderboard") or {},
                "paused": ops.paused(), "pausedReason": ops.pause_reason() or None,
                "lastSuccessfulRun": now.isoformat(timespec="seconds"), "lastError": None, "lastErrorAt": None,
                "configHash": config.RULES_CONFIG_HASH, "termsVersion": terms_version(),
                "nextRunAt": (server_midnight(d + timedelta(days=1)) + timedelta(minutes=35)).isoformat(timespec="seconds"),
                **extra,
            },
        }
        st, _ = ext.put_status(body)
        done_lines.append(f"status {st}")
    worst = min((t["cover"] for t in tiers if t["cover"] is not None), default=None)
    ops.log(f"{tag} | entrants {entrants} (+{added}) | qualified {qualified} | gates {[t['gate'] for t in tiers]} | cover {worst if worst is not None else 'n/a'} | actions {acts} | {'; '.join(done_lines) or '-'}{' | ' + mode.name.upper() if mode.name != 'live' else ''}")
    return rolled


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--ops", required=True)
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--today")
    p.add_argument("--now")
    p.add_argument("--simulate-date")
    p.add_argument("--state", choices=STATES)
    a = p.parse_args(argv)
    ops = Ops(pathlib.Path(a.ops))
    mode = Mode("simulate" if a.simulate_date else "dry" if a.dry_run else "live")
    if a.simulate_date:
        d = datetime.fromisoformat(a.simulate_date).date()
        now = server_midnight(d) + timedelta(minutes=35)
    else:
        now = datetime.fromisoformat(a.now) if a.now else datetime.now(UTC)
        d = datetime.fromisoformat(a.today).date() if a.today else today_server(now)
    ext = External(ops, mode.name)
    if not ops.window_file.exists() and mode.local:
        ops.write_window(ops.window)
    api = competition_get()
    if a.state:
        api = {**(api or {}), "state": a.state}
        ops.log(f"{d} SIMULATION: switch pinned to {a.state}")
    cleared = ops.clear_pause_if_marked(api) if mode.local else None
    if cleared:
        ops.log(cleared)
    if ops.paused():
        ops.log(f"{d} paused (PAUSE present: {ops.pause_reason()[:120]}); nothing done")
        if api:
            ext.put_status({"window": ops.window.api_window(), "status": {**(api.get("status") or {}), "paused": True, "pausedReason": ops.pause_reason(), "lastError": None}})
        return
    try:
        r = run_day(ops, ext, d, now, api, mode)
        if r in ("rolled", "started"):
            api2 = competition_get() if not a.state else api
            run_day(ops, ext, d, now, api2, mode)
    except Exception as e:  # noqa: BLE001
        msg = str(e)[:500]
        ops.log(f"{d} ERROR: {msg}")
        if api:
            try:
                ext.put_status({"window": ops.window.api_window(), "status": {**(api.get("status") or {}), "paused": ops.paused(), "pausedReason": ops.pause_reason() or None, "lastError": msg[:300], "lastErrorAt": datetime.now(UTC).isoformat(timespec="seconds")}})
            except Exception:  # noqa: BLE001
                pass
        sys.exit(1)


if __name__ == "__main__":
    main()
