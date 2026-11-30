#!/usr/bin/env python3
"""The daily run (cron 21:30 UTC = 00:30 server, after the 21:00 equity snapshot).

    python3 daily.py --ops /home/ezymex/lot-rewards                       # the cron line
    python3 daily.py --ops ... --dry-run [--today 2026-12-05]              # decisions only: no local or external writes
    python3 daily.py --ops <sandbox> --simulate-date 2026-12-20 [--state running|closing|closed]
                                                                          # rehearsal: the clock pinned to that day
                                                                          # 00:30 server, real data, writes inside the
                                                                          # sandbox only; every external call logged
                                                                          # as "WOULD ..." and not made

The owner's switch lives in the growth service (Back Office > Marketing > Lot Rewards); this script obeys it and
reports back after every run (PUT .../lot-rewards/status). The live cycle is <ops>/cycle.json (cycle 1 needs no
file: config.py's defaults). By switch state:

  running      count, enrol, prompt; on END+1 pay (payout.py --execute: double-run match, tripwire, cap), close the
               cycle into the history and the archive, and roll: cycle n+1 starts END+1 00:00 server time for 21
               days, same frozen rules, fresh enrolment / pool / payout keys, its own folder <ops>/cycles/<n+1>;
               the rules post and the dashboard banner get the new cycle's text and dates; the public site is
               checked afterwards (new END shown, old END gone) and re-checked every run until it passes.
  closing      the same cycle to its end and payout; then the cycle is closed, the switch goes to `closed`
               (runner move), the post says so and the banner expires; nothing new starts.
  closed_now   counting froze at the owner's instant (cycle.json `end` is frozen there); no enrolment, no prompts;
               payout the next day for tiers reached before the freeze; then `closed`.
  closed       nothing runs. When the owner switches back to running, a fresh cycle starts today 00:00 server time.
  unreachable  (growth API down) the current cycle keeps counting, enrolling and prompting; money, closing and
               rolling wait for the API (WARN in the log, `lastError` in the status). Nothing new is ever started
               without the API.

Within a cycle, by day index (day 1 = the cycle's start date, server time): day 7 active share (< 1/3 -> FLAG,
nothing changes), day 10 / 17 per-client in-app prompts, END+1 payout + close. One-off actions are recorded in the
cycle's progress.json and caught up on a later day if a run was missed (prompts and the day-7 check inside the
window; payout and close on any day after the end; the website check until it passes). A PAUSE file in <ops> stops
everything (R11; the status still reports `paused` and its reason); only the Back Office's "Clear PAUSE" (audited)
removes it, on the next run. Non-zero exit on any error, with the reason in the status (`lastError`).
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

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import config  # noqa: E402
from ops_common import Cycle, External, Ops, end_date, frozen_end, long_date, lot_rewards_get, next_cycle, server_midnight, sh, start_date, today_server  # noqa: E402
from owner import exposure_csv_rows, exposure_rows, owner_pnl  # noqa: E402
from payout import allocate  # noqa: E402
from anon import anonymise_dir  # noqa: E402
from rules_text import closed_line, rules_md, terms_version  # noqa: E402

UTC = timezone.utc
STATES = ("running", "closing", "closed_now", "closed")
ONE_OFFS = ("day7_active_share", "prompts_day10", "prompts_day17")
WEBSITE_CHECK_WAIT_S = 90  # the public pages revalidate their status within a minute


# ------------------------------------------------------------------------------------------------ pure
def actions_for(day: int, end_day: int, done: frozenset[str] = frozenset()) -> list[str]:
    """What a day index fires inside a cycle, besides the always-on export/run. One-off actions whose day has passed
    but which are not in `done` (a missed run) fire too, inside the window; after the end, payout + close fire
    every day until the cycle is closed (both idempotent)."""
    acts = []
    if 7 <= day <= end_day and "day7_active_share" not in done:
        acts.append("day7_active_share")
    for n in (10, 17):
        if n <= day <= end_day and f"prompts_day{n}" not in done:
            acts.append(f"prompts_day{n}")
    if day > end_day:
        acts += ["payout", "close"]
    return acts


def plan(state: str | None, day: int, end_day: int, cycle_closed: bool = False, done: frozenset[str] = frozenset()) -> list[str]:
    """The state matrix: what the daily run does for switch `state` (None = API unreachable) on day index `day` of a
    cycle ending on day index `end_day`. `cycle_closed` = cycle.json already carries closedAt (the runner closed it);
    `done` = the one-off actions already recorded in progress.json.

      count    export + run_cycle (the live numbers)
      enrol    enrol clients who became eligible (first $100) from today 00:00
      day7_active_share / prompts_day10 / prompts_day17   (caught up if a run was missed)
      payout   payout.py (--execute under PAYOUT_MODE = auto; double-run match, tripwire, cap)
      close    results folder, lever impact, archive, cycle -> history
      roll     start cycle n+1 (running) | set_closed  switch -> closed (closing, closed_now)
      start    a fresh cycle from `closed` after the owner switched back to running
      warn_api the API was unreachable: money / closing / rolling postponed
    """
    if state not in STATES and state is not None:
        raise ValueError(f"unknown state {state!r}")
    if state == "closed":
        return []
    if cycle_closed:
        return ["start"] if state == "running" else []
    acts = ["count"]
    in_window = day <= end_day
    fired = actions_for(day, end_day, done)
    if state in ("running", "closing", None) and in_window:
        acts.append("enrol")
        acts += [a for a in fired if a in ONE_OFFS]
    if day > end_day:
        if state is None:
            acts.append("warn_api")
        else:
            acts += ["payout", "close", "roll" if state == "running" else "set_closed"]
    elif state is None:
        acts.append("warn_api")
    return acts


def active_share(clients: list[dict]) -> tuple[int, int]:
    enrolled = [c for c in clients if c["tier"] != "below $100"]
    active = [c for c in enrolled if int(c["qualifying_trades"]) > 0 or int(c.get("qualifying_trades_t12") or 0) > 0]
    return len(active), len(enrolled)


def new_optins(existing: set[str], decisions: list[dict], day0: datetime) -> list[dict]:
    """Clients eligible today who are not on optins.csv yet: enrolled from today 00:00 server."""
    return [{"user_id": r["user_id"], "opted_in_at": day0.isoformat()} for r in decisions if r["eligible"] == "y" and r["user_id"] not in existing]


def post_payload(cycle: Cycle) -> dict:
    """The Client Area rules post, replaced on every roll: title, teaser and the full generated text."""
    s, e = cycle.start_day(), cycle.end_day()
    clause = " The campaign period may be ended early by notice here; tiers reached before then are paid in full." if cycle.allowEarlyClose else ""
    return {"title": f"Lot Rewards — rules (cycle {cycle.n})", "body": f"Cycle {cycle.n} runs {long_date(s)} to {long_date(e)}, server time. Same tiers, same rules: reach a lot tier inside the window and the reward is credited to your wallet on {long_date(cycle.payout_day())}.{clause}", "content": rules_md(cycle), "ctaLabel": "Full rules and tier table", "ctaUrl": config.PUBLIC_RULES_URL, "active": True}


def banner_payload(cycle: Cycle) -> dict:
    """The dashboard banner: text and schedule follow the cycle."""
    e = cycle.end_day()
    return {"title": f"Lot Rewards — cycle {cycle.n} is live", "body": f"Close qualifying trades until {long_date(e)} and reach a tier: $14 / $107 / $287 / $717 wallet credit. All eligible clients are in automatically.", "ctaLabel": "The rules", "ctaUrl": f"/updates/{cycle.postId}" if cycle.postId else config.PUBLIC_RULES_URL, "startsAt": cycle.start, "endsAt": cycle.end, "active": True}


def rules_payload(cycle: Cycle) -> dict:
    return {"n": cycle.n, "rulesMd": rules_md(cycle), "rulesVersion": cycle.rulesVersion, "configHash": config.RULES_CONFIG_HASH, "termsVersion": terms_version(cycle)}


def website_expectations(new: Cycle, old: Cycle | None) -> tuple[list[str], list[str]]:
    """What the public site must show after a roll (the new END, as the kicker and the nav note write it) and must
    not show any more (the old END)."""
    e = new.end_day()
    # the reskinned page (/trade-to-win) shows the window as the hero kicker and the payout day; the homepage band
    # carries no date any more, so only the page's strings are checked
    must = [long_date(e)]
    must_not = []
    if old and old.end_day() != e:
        oe = old.end_day()
        must_not = [long_date(oe), oe.isoformat()]
    return must, must_not


def status_body(ops: Ops, day: int, tot: int, act: int, fin: list[dict], paid_usd: D | None, state: str | None, last_cover: float | None, extra: dict | None = None, clients: list[dict] | None = None, end_day: int = 21) -> dict:
    """What the Back Office card shows: the cycle and the live numbers."""
    cap = D(str(config.POOL_CAP_USD))
    used = paid_usd if paid_usd is not None else sum(D(r["reward_usd"]) for r in allocate([dict(r) for r in fin], cap)[0]) if fin else D("0")
    c = ops.cycle
    trip = tripwire_numbers(ops)
    return {
        "cycle": c.api_cycle(),
        "status": {
            "day": day,
            "enrolled": tot,
            "active": act,
            "completers": len(fin),
            "poolUsed": float(used),
            "poolCap": float(cap),
            "nextPayout": c.payout_day().isoformat(),
            "nextCycleStart": c.payout_day().isoformat() if state == "running" else None,
            "paused": ops.paused(),
            "pausedReason": ops.pause_reason() or None,
            "realisedCoverLastCycle": last_cover,
            "realisedCover": float(trip["realised_cover"]) if trip and trip.get("realised_cover") else None,
            "tripwire": {"rewardsUsd": float(trip["rewards_usd"]), "feeRevenueUsd": float(trip["fee_revenue_usd"]) if trip.get("fee_revenue_usd") else None, "maxShare": float(trip["max_share"]), "result": trip["result"]} if trip else None,
            "lastSuccessfulRun": datetime.now(UTC).isoformat(timespec="seconds"),
            "lastError": None,
            "lastErrorAt": None,
            "configHash": config.RULES_CONFIG_HASH,
            "termsVersion": terms_version(c),
            "ownerPnl": owner_pnl(clients or [], fin, day, end_day),
            "exposureWatch": exposure_rows(clients or []),
            **(extra or {}),
        },
    }


def tripwire_numbers(ops: Ops) -> dict | None:
    f = ops.cdir / "tripwire.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else None


# ------------------------------------------------------------------------------------------------ steps
def export_and_run(ops: Ops, d, now: datetime) -> pathlib.Path:
    run = ops.run_dir(d)
    data = run / "data"
    sh(["run_cycle.py", "export", "--window-start", start_date().isoformat(), "--window-end", end_date().isoformat(), "--data", str(data)])
    if ops.snapshots.exists():
        (data / "equity_snapshots.csv").write_bytes(ops.snapshots.read_bytes())
    sh(["run_cycle.py", "run", "--data", str(data), "--optins", str(ops.optins), "--now", now.isoformat(), "--out", str(run), "--basis", config.REWARD_BASIS])
    return run


def enrol_new(ops: Ops, run: pathlib.Path, d, write: bool) -> int:
    """Enrol every eligible client not yet on optins.csv, from today 00:00 server - or, for a cycle whose optins.csv
    is still empty, from the cycle's start (enrolment is recomputed at START)."""
    data = run / "enrol"
    sh(["enrol.py", "export", "--data", str(data)])
    with open(ops.optins, encoding="utf-8") as f:
        existing = {r["user_id"] for r in csv.DictReader(f) if (r.get("user_id") or "").strip()}
    day0 = server_midnight(ops.cycle.start_day()) if not existing else server_midnight(d)
    sh(["enrol.py", "enrol", "--data", str(data), "--as-of", day0.isoformat(), "--out", str(data / "optins.today.csv")])
    with open(data / "enrolment_decisions.csv", encoding="utf-8") as f:
        decisions = list(csv.DictReader(f))
    add = new_optins(existing, decisions, day0)
    if add and write:
        with open(ops.optins, "a", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=["user_id", "opted_in_at"])
            w.writerows(add)
    shutil.copy(data / "enrolment_decisions.csv", run / "enrolment_decisions.csv")
    return len(add)


def booked_rows(cdir: pathlib.Path) -> list[dict]:
    paid = []
    for f in sorted(cdir.glob("payouts_*.csv")):
        if ".dry-run" in f.name or "test" in f.name:
            continue
        with open(f, encoding="utf-8") as fh:
            paid += [r for r in csv.DictReader(fh) if r["status"] in ("booked", "already_booked")]
    return paid


def close(ops: Ops, run: pathlib.Path, d) -> tuple[pathlib.Path, dict]:
    """Final numbers, the lever-impact table, a one-page results note into the cycle's results/, the archive folder
    <ops>/archive/cycle-<n>/ (real IDs: anonymise before sharing), and the row for the cycle history."""
    res = ops.results
    res.mkdir(parents=True, exist_ok=True)
    for f in ("clients.csv", "deals.csv", "finance.csv", "summary.json", "prompts_day10.csv", "prompts_day17.csv"):
        if (run / f).exists():
            shutil.copy(run / f, res / f)
    sh(["lever_impact.py", "--run", str(run), "--out", str(res / "lever_impact.csv")])
    for f in ops.cdir.glob("payouts_*.csv"):
        shutil.copy(f, res / f.name)
    for f in ("waiting_list.csv", "tripwire.json"):
        if (ops.cdir / f).exists():
            shutil.copy(ops.cdir / f, res / f)
    if (ops.cdir / "finance.csv").exists():  # payout.py's copy, with the realised cover on every row
        shutil.copy(ops.cdir / "finance.csv", res / "finance.csv")
    (res / f"cycle-{ops.cycle.n}-results.md").write_text(results_md(ops, res), encoding="utf-8")
    with open(res / "clients.csv", encoding="utf-8") as f:
        clients = list(csv.DictReader(f))
    with open(res / "finance.csv", encoding="utf-8") as f:
        fin = list(csv.DictReader(f))
    paid = sum(D(r["reward_usd"]) for r in booked_rows(ops.cdir))
    fee = sum(D(c["revenue_fee_usd"] or 0) for c in fin)
    c = ops.cycle
    archive(ops, res)
    row = {"n": c.n, "startsAt": c.start, "endsAt": c.end, "rulesVersion": c.rulesVersion, "enrolled": len([x for x in clients if x["tier"] != "below $100"]), "completers": len(fin), "paidUsd": float(paid), "revenueFeeUsd": float(fee), "realisedCover": float(fee / paid) if paid else None, "note": "closed early by the owner" if c.closedNowAt else None}
    return res, row


def archive(ops: Ops, res: pathlib.Path) -> pathlib.Path:
    """<ops>/archive/cycle-<n>/: rules-published.md, inputs.md, results.md, finance.csv, lever_impact.csv."""
    c = ops.cycle
    a = ops.archive / f"cycle-{c.n}"
    a.mkdir(parents=True, exist_ok=True)
    (a / "rules-published.md").write_text(rules_md(c), encoding="utf-8")
    inputs = {"cycle": c.to_json(), "rewardBasis": config.REWARD_BASIS, "poolCapUsd": config.POOL_CAP_USD, "payoutMode": config.PAYOUT_MODE, "notifications": config.NOTIFICATIONS, "optinMode": config.OPTIN_MODE, "leaderboard": config.LEADERBOARD, "tripwireMaxRewardShare": str(config.TRIPWIRE_MAX_REWARD_SHARE), "rulesVersion": config.RULES_VERSION, "configHash": config.RULES_CONFIG_HASH, "eligibility": config.ELIGIBILITY}
    (a / "inputs.md").write_text(f"# Lot Rewards — cycle {c.n} inputs\n\nWritten by daily.py at close. Operations values of the cycle (config.py below the rules marker + cycle.json); the rules themselves are the frozen tag.\n\n```json\n{json.dumps(inputs, indent=2, default=str)}\n```\n", encoding="utf-8")
    for src, dst in ((res / f"cycle-{c.n}-results.md", "results.md"), (res / "finance.csv", "finance.csv"), (res / "lever_impact.csv", "lever_impact.csv"), (res / "clients.csv", "clients.csv"), (res / "deals.csv", "deals.csv")):
        if src.exists():
            shutil.copy(src, a / dst)
    # the anonymised copy for sharing: stable pseudonyms from <ops>/id-mapping.json (the fixtures' mapping)
    mapping = ops.root / "id-mapping.json"
    if not mapping.exists():
        ops.log(f"WARN {mapping} missing: the anonymised archive uses fresh pseudonyms (not aligned with the fixtures)")
    written = anonymise_dir(a, ops.archive / f"cycle-{c.n}-anon", mapping if mapping.exists() else None)
    ops.log(f"archive/cycle-{c.n}-anon: {', '.join(written)}")
    return a


def results_md(ops: Ops, res: pathlib.Path) -> str:
    with open(res / "clients.csv", encoding="utf-8") as f:
        clients = list(csv.DictReader(f))
    with open(res / "finance.csv", encoding="utf-8") as f:
        fin = list(csv.DictReader(f))
    with open(res / "lever_impact.csv", encoding="utf-8") as f:
        impact = list(csv.DictReader(f))
    paid = booked_rows(res)
    trip = tripwire_numbers(ops)
    enrolled = [c for c in clients if c["tier"] != "below $100"]
    by_tier = {}
    for c in enrolled:
        by_tier[c["tier"]] = by_tier.get(c["tier"], 0) + 1
    comp = {}
    for c in fin:
        comp[c["tier_reached"]] = comp.get(c["tier_reached"], 0) + 1
    payable = sum(D(c["reward_usd"]) for c in fin)
    paid_total = sum(D(r["reward_usd"]) for r in paid)
    fee = sum(D(c["revenue_fee_usd"] or 0) for c in fin)
    full = sum(D(c["revenue_full_usd"]) for c in enrolled if c["tier_reached"])
    act, tot = active_share(clients)
    fallback = sum(1 for c in clients if "ledger" in (c.get("equity_source") or ""))
    base = ops.root / "dormant_baseline.csv"
    scalpers = []
    if base.exists():
        with open(base, encoding="utf-8") as f:
            scalpers = [r["user_id"] for r in csv.DictReader(f) if r["segment"] == "recently_active"]
    crossed = [u for u in scalpers if any(c["user_id"] == u and (int(c["qualifying_trades"]) > 0 or int(c.get("qualifying_trades_t12") or 0) > 0) for c in clients)]
    day7 = ""
    if ops.log_path.exists():
        for line in ops.log_path.read_text(encoding="utf-8").splitlines():
            if "day7 active share" in line:
                day7 = line.split("|", 1)[-1].strip()
    hold_row = next((r for r in impact if r["rule"] == "hold" and r["tier"] == "all"), None)
    # one recommendation, from the day-21 numbers
    if tot and act / tot < 1 / 3 and hold_row:
        rec = f"**change** — one lever: minimum hold 1800 s → 900 s for the next cycle. Day-7 active share was under a third and the hold rule alone removed {hold_row['qualifying_lots_removed']} qualifying lots across {hold_row['clients_affected']} clients (impact row `hold / all`)."
    elif not fin:
        rec = "**stop** — no client reached a tier in 21 days; the ladder did not change behaviour on this base."
    else:
        rec = f"**keep** — run the next cycle unchanged: {len(fin)} completer(s), ${payable:.2f} payable, active share {act}/{tot}; no single impact row justifies moving a lever."
    rows = "\n".join(f"| {r['rule']} | {r['clients_affected']} | {r['qualifying_lots_removed']} | {r['completions_changed']} |" for r in impact if r["tier"] == "all")
    cover = f"{(fee / paid_total):.1f}× / {(full / paid_total):.1f}×" if paid_total else "n/a (nothing paid)"
    early = f" · closed early at {ops.cycle.closedNowAt}" if ops.cycle.closedNowAt else ""
    tripline = f"| Profit tripwire (rewards ≤ {D(str(config.TRIPWIRE_MAX_REWARD_SHARE)) * 100:.0f}% of completers' fee revenue, cap, non-zero revenue) | {trip['result']} — rewards ${trip['rewards_usd']}, fee revenue ${trip['fee_revenue_usd'] or 'NULL'}, realised cover {trip['realised_cover'] or 'n/a'}× |" if trip else "| Profit tripwire | not run |"
    return f"""# Lot Rewards — cycle {ops.cycle.n} results

Window {start_date().isoformat()} → {end_date().isoformat()} (server time){early} · rules `{config.RULES_VERSION}` · basis `{config.REWARD_BASIS}` · generated {datetime.now(UTC).date().isoformat()} by daily.py (close). Real IDs; anonymise before sharing.

| | |
|---|---|
| Enrolled | {len(enrolled)} — {", ".join(f"{k}: {v}" for k, v in sorted(by_tier.items()))} |
| Day-7 active share | {day7 or "n/a"} |
| Active share at close (≥ 1 qualifying trade, either basis) | {act} / {tot} |
| Completions per tier | {", ".join(f"tier {k}: {v}" for k, v in sorted(comp.items())) or "none"} |
| Payable (allocated by completion time, cap ${D(str(config.POOL_CAP_USD)):.0f}) | ${payable:.2f} |
| Paid (booked wallet credits) | {len(paid)} credits, ${paid_total:.2f}; pool used {paid_total / D(str(config.POOL_CAP_USD)) * 100:.0f}% |
| Fee revenue on completers' qualifying lots / full-spread | ${fee:.2f} / ${full:.2f} |
| Cover (fee / full-spread ÷ paid) | {cover} |
{tripline}
| Ledger-fallback equity days (clients with any) | {fallback} |
| The active scalpers of dormant-summary: crossed the hold rule | {len(crossed)} of {len(scalpers)} |
| Support / dispute count | [fill from support — not in data] |

## Lever impact on the real cycle (rule × all tiers)

| Rule | Clients affected | Qualifying lots removed | Completions changed |
|---|---|---|---|
{rows}

## Recommendation

{rec}

OWNER_DECISION:
"""


# ------------------------------------------------------------------------------------------------ Client Area
def publish_cycle(ops: Ops, ext: External, cycle: Cycle) -> None:
    """A new cycle in the Client Area: the rules post's content replaced, the banner's text and dates moved, the
    rules text pushed to growth (the public site reads it from there). Failures are logged, not fatal: the status
    push and the next run's re-check cover them."""
    try:
        st, _ = ext.put_rules(rules_payload(cycle))
        ops.log(f"cycle {cycle.n} rules text -> growth: {st}")
        if cycle.postId:
            st, _ = ext.banner_patch(cycle.postId, post_payload(cycle))
            ops.log(f"cycle {cycle.n} rules post {cycle.postId}: {st}")
        if cycle.bannerId:
            st, _ = ext.banner_patch(cycle.bannerId, banner_payload(cycle))
            ops.log(f"cycle {cycle.n} dashboard banner {cycle.bannerId}: {st}")
    except Exception as e:  # noqa: BLE001
        ops.log(f"WARN cycle {cycle.n} Client Area not updated: {str(e)[:200]}")


def mark_closed_in_client_area(ops: Ops, ext: External, cycle: Cycle, closed_now: bool) -> None:
    """Expire the cycle's dashboard banner and append the closing line to its rules post (idempotent)."""
    try:
        if cycle.bannerId:
            st, _ = ext.banner_patch(cycle.bannerId, {"active": False})
            ops.log(f"banner {cycle.bannerId} expired: {st}")
        if cycle.postId:
            post = ext.banner_get(cycle.postId) if ext.live else {"content": rules_md(cycle)}
            line = closed_line(cycle, closed_now)
            if post and line not in (post.get("content") or ""):
                st, _ = ext.banner_patch(cycle.postId, {"content": (post.get("content") or "").rstrip() + "\n\n" + line})
                ops.log(f"post {cycle.postId} closing line: {st}")
    except Exception as e:  # noqa: BLE001
        ops.log(f"WARN Client Area not updated for the close: {str(e)[:200]}")


# ------------------------------------------------------------------------------------------------ one cycle-day
class Mode:
    def __init__(self, name: str):
        self.name = name  # live | simulate | dry

    @property
    def local(self) -> bool:  # may write inside the ops folder (live, simulate)
        return self.name != "dry"

    @property
    def money(self) -> bool:  # may execute the payout (live only)
        return self.name == "live"


def run_day(ops: Ops, ext: External, d, now: datetime, api: dict | None, mode: Mode) -> str | None:
    """One cycle-day. Returns "rolled" / "started" when a new cycle began (the caller runs its day 1), else None."""
    state = api["state"] if api else None
    c = ops.cycle
    # closed_now: freeze the end at the owner's instant, once
    if state == "closed_now" and api.get("closedNowAt") and not c.closedNowAt:
        c = frozen_end(c, api["closedNowAt"])
        if mode.local:
            ops.write_cycle(c)
        mark_closed_in_client_area(ops, ext, c, closed_now=True)
        ops.log(f"{d} closed_now: counting frozen at {c.closedNowAt}; payout {c.payout_day()}")
    day = (d - c.start_day()).days + 1
    end_day = (c.end_day() - c.start_day()).days + 1
    done = frozenset(ops.progress())
    acts = plan(state, day, end_day, cycle_closed=bool(c.closedAt), done=done)
    history = (api or {}).get("history") or []
    last_cover = history[0].get("realisedCover") if history else None  # newest first
    tag = f"{d} state {state or 'UNREACHABLE'} cycle {c.n} day {day}/{end_day}"
    if not acts:
        ops.log(f"{tag} | nothing to do (switch closed)")
        if api:
            ext.put_status({"cycle": c.api_cycle(), "status": {**(api.get("status") or {}), "day": day, "paused": ops.paused(), "pausedReason": ops.pause_reason() or None, "lastSuccessfulRun": now.isoformat(timespec="seconds"), "lastError": None, "lastErrorAt": None}})
        return None
    if acts == ["start"]:
        nc = next_cycle(c, start_day=d)
        ops.log(f"{tag} | owner switched back to running: cycle {nc.n} starts {nc.start} → {nc.end}")
        if not mode.local:
            return None
        ops.write_cycle(nc)
        ops.mark("website_check_pending", {"newEnd": nc.end, "oldEnd": c.end})
        publish_cycle(ops, ext, nc)
        return "started"

    done_lines, flags, warnings = [], [], []
    run = export_and_run(ops, d, now)
    added = enrol_new(ops, run, d, write=mode.local) if "enrol" in acts else 0
    with open(run / "clients.csv", encoding="utf-8") as f:
        clients = list(csv.DictReader(f))
    act, tot = active_share(clients)
    with open(run / "finance.csv", encoding="utf-8") as f:
        fin = list(csv.DictReader(f))
    # the dealing-desk watch (not a campaign rule): written beside the run, shown on the admin card, never read by payout.py
    with open(run / "exposure_watch.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["user_id", "tier", "qualifying_lots", "raw_lots", "net_pnl_usd", "fee_revenue_usd", "days_active", "flagged"])
        w.writeheader()
        w.writerows(exposure_csv_rows(clients))
    pnl = owner_pnl(clients, fin, day, end_day)
    if pnl["projectedCoverTone"] in ("amber", "red"):
        ops.log(f"{d} projected cover {pnl['projectedCover']:.2f}x ({pnl['projectedCoverTone']}): fee revenue ${pnl['feeRevenueUsd']:.2f} vs projected rewards ${pnl['projectedRewardsUsd']:.2f}; nothing can be overpaid (tripwire, per-client cap, pool cap at payout)")
    if "day7_active_share" in acts:
        ops.log(f"{d} day7 active share {act}/{tot} = {(act / tot * 100) if tot else 0:.0f}%" + (f" (caught up on day {day})" if day > 7 else ""))
        if tot and act / tot < 1 / 3:
            ops.log("FLAG next cycle: hold 30→15 first lever (day-7 active share under a third; nothing changed, R5)")
            flags.append("FLAG next cycle: hold 30→15")
        if mode.local:
            ops.mark("day7_active_share")
        done_lines.append("day7")
    for n in (10, 17):
        if f"prompts_day{n}" in acts:
            out = sh(["publish_banners.py", "--prompts", str(run / f"prompts_day{n}.csv"), "--day", str(n), "--today", d.isoformat(), *([] if mode.money else ["--dry-run"])])
            last = [l for l in out.splitlines() if l.startswith("{")]
            done_lines.append(f"prompts_day{n}: {last[-1][:200] if last else out[-200:]}" + (f" (caught up on day {day})" if day > n else ""))
            if mode.local:
                ops.mark(f"prompts_day{n}")
    paid_usd = None
    rolled = None
    if "warn_api" in acts:
        w = "growth API unreachable: " + ("payout / close / roll postponed" if day > end_day else "status not reported")
        warnings.append(w)
        done_lines.append("WARN " + w)
    if "payout" in acts:
        if config.PAYOUT_MODE == "auto" and mode.money:
            out = sh(["payout.py", "--ops", str(ops.root), "--execute", "--now", now.isoformat()])
        else:
            out = sh(["payout.py", "--ops", str(ops.root), "--now", now.isoformat()])
        last = out.strip().splitlines()[-1][:200] if out.strip() else ""
        trip = tripwire_numbers(ops)
        done_lines.append(f"payout ({'EXECUTED' if mode.money else 'dry run'}): {last}" + (f" | tripwire {trip['result']}: rewards ${trip['rewards_usd']} vs fee revenue ${trip['fee_revenue_usd'] or 'NULL'} (cover {trip['realised_cover'] or 'n/a'}x, max {D(trip['max_share']) * 100:.0f}%)" if trip else ""))
        paid_usd = sum(D(r["reward_usd"]) for r in booked_rows(ops.cdir))
        if mode.local:
            ops.mark("payout")
    if "close" in acts and mode.local:
        res, row = close(ops, run, d)
        st, _ = ext.post_cycle(row)
        done_lines.append(f"closed -> {res} + archive/cycle-{c.n} (history {st})")
        ops.mark("close")
        closed_cycle = Cycle(**{**c.to_json(), "closedAt": now.isoformat()})
        if "set_closed" in acts:
            st, _ = ext.put_status({"state": "closed", "cycle": closed_cycle.api_cycle(), "status": {"day": day, "enrolled": tot, "active": act, "completers": len(fin), "poolUsed": float(paid_usd or 0), "poolCap": float(config.POOL_CAP_USD), "paused": False, "realisedCoverLastCycle": row["realisedCover"], "lastSuccessfulRun": now.isoformat(timespec="seconds"), "lastError": None}})
            done_lines.append(f"switch -> closed ({st})")
            mark_closed_in_client_area(ops, ext, closed_cycle, closed_now=bool(c.closedNowAt))
            ops.write_cycle(closed_cycle)
        elif "roll" in acts:
            ops.write_cycle(closed_cycle)
            nc = next_cycle(c)
            ops.write_cycle(nc)
            ops.mark("website_check_pending", {"newEnd": nc.end, "oldEnd": c.end})
            publish_cycle(ops, ext, nc)
            done_lines.append(f"rolled -> cycle {nc.n} {nc.start} → {nc.end} (folder {ops.cdir})")
            rolled = "rolled"
    elif "close" in acts:
        done_lines.append("close + " + ("roll" if "roll" in acts else "switch -> closed") + " (dry run: skipped)")
    # the website guard: after a roll, until it passes
    extra = {"warnings": warnings}
    pending = ops.progress().get("website_check_pending")
    if pending and not rolled:
        new, old = Cycle(**{**c.to_json(), "end": pending["newEnd"]}), Cycle(**{**c.to_json(), "end": pending["oldEnd"]})
        must, must_not = website_expectations(new, old)
        if ext.live and done.isdisjoint({"website_check_tried"}):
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
            warnings.append(f"ezymex.com does not show the live cycle yet: {detail[:200]}; re-checked next run")
    if api and not rolled:
        if "warn_api" not in acts:
            ext.put_rules(rules_payload(c))  # idempotent: the public site reads the rules text from growth
        st, _ = ext.put_status(status_body(ops, day, tot, act, fin, paid_usd, state, last_cover, extra, clients=clients, end_day=end_day))
        done_lines.append(f"status {st}")
    ops.log(f"{tag} | enrolled {tot} (+{added}) | active {act}/{tot} | completers {len(fin)} | owner: fee ${pnl['feeRevenueUsd']:.2f} rewards ${pnl['rewardsEarnedUsd']:.2f} net ${pnl['netUsd']:.2f} cover {pnl['cover'] or 'n/a'} proj ${pnl['projectedRewardsUsd']:.2f} | exposure flags {len(exposure_rows(clients))} | actions {acts} | {'; '.join(done_lines) or '-'} | flags {flags or '-'}{' | ' + mode.name.upper() if mode.name != 'live' else ''}")
    return rolled


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--ops", required=True)
    p.add_argument("--dry-run", action="store_true", help="decisions only: nothing written inside the ops folder beyond runs/, nothing sent")
    p.add_argument("--today", help="server-time date to run as (default: today)")
    p.add_argument("--now", help="ISO instant (default: now)")
    p.add_argument("--simulate-date", help="rehearsal in a sandbox ops folder: run as this server-time date, 00:30; local writes only, external calls logged")
    p.add_argument("--state", choices=STATES, help="with --simulate-date: pin the switch state instead of reading it")
    a = p.parse_args(argv)
    ops = Ops(pathlib.Path(a.ops))
    mode = Mode("simulate" if a.simulate_date else "dry" if a.dry_run else "live")
    if a.simulate_date:
        d = datetime.fromisoformat(a.simulate_date).date()
        now = server_midnight(d) + timedelta(minutes=30)
    else:
        now = datetime.fromisoformat(a.now) if a.now else datetime.now(UTC)
        d = datetime.fromisoformat(a.today).date() if a.today else today_server(now)
    ext = External(ops, mode.name)
    if not ops.cycle_file.exists() and mode.local:
        ops.write_cycle(ops.cycle)  # cycle 1 from config.py, persisted once
    api = lot_rewards_get()
    if a.state:
        api = {**(api or {}), "state": a.state, "history": (api or {}).get("history") or []}
        ops.log(f"{d} SIMULATION: switch pinned to {a.state}")
    cleared = ops.clear_pause_if_marked(api) if mode.local else None
    if cleared:
        ops.log(cleared)
    if ops.paused():
        ops.log(f"{d} paused (PAUSE present: {ops.pause_reason()[:120]}); nothing done")
        if api:
            ext.put_status({"cycle": ops.cycle.api_cycle(), "status": {**(api.get("status") or {}), "paused": True, "pausedReason": ops.pause_reason(), "lastError": None}})
        return
    try:
        r = run_day(ops, ext, d, now, api, mode)
        if r in ("rolled", "started"):
            api2 = lot_rewards_get() if not a.state else api
            run_day(ops, ext, d, now, api2, mode)  # day 1 of the new cycle: enrol from its start, first numbers
    except Exception as e:  # one line in the log, the reason in the status, non-zero exit; the next run catches up
        msg = str(e)[:500]
        ops.log(f"{d} ERROR: {msg}")
        if api:
            try:
                ext.put_status({"cycle": ops.cycle.api_cycle(), "status": {**(api.get("status") or {}), "paused": ops.paused(), "pausedReason": ops.pause_reason() or None, "lastError": msg[:300], "lastErrorAt": datetime.now(UTC).isoformat(timespec="seconds")}})
            except Exception:  # noqa: BLE001
                pass
        sys.exit(1)


if __name__ == "__main__":
    main()
