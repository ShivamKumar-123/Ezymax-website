#!/usr/bin/env python3
"""The daily run (cron 21:30 UTC = 00:30 server, after the 21:00 equity snapshot).

    python3 daily.py --ops /home/ezymex/lot-rewards            # the cron line
    python3 daily.py --ops ... --dry-run [--today 2026-12-05]   # same decisions, nothing sent, paid, closed or rolled

The owner's switch lives in the growth service (Back Office > Marketing > Lot Rewards); this script obeys it and
reports back after every run (PUT .../lot-rewards/status). The live cycle is <ops>/cycle.json (cycle 1 needs no
file: config.py's defaults). By switch state:

  running      count, enrol, prompt; on END+1 pay (payout.py --execute, PAYOUT_MODE = auto), close the cycle into
               the history, and roll: cycle n+1 starts END+1 00:00 server time for 21 days, same frozen rules,
               fresh enrolment / pool / payout keys, its own folder <ops>/cycles/<n+1>, a new rules post + banner.
  closing      the same cycle to its end and payout; then the cycle is closed, the switch goes to `closed`
               (runner move), post and banner say so, nothing new starts.
  closed_now   counting froze at the owner's instant (cycle.json `end` is frozen there); no enrolment, no prompts;
               payout the next day for tiers reached before the freeze; then `closed`.
  closed       nothing runs. When the owner switches back to running, a fresh cycle starts today 00:00 server time.
  unreachable  (growth API down) the current cycle keeps counting, enrolling and prompting; money, closing and
               rolling wait for the API (WARN in the log). Nothing new is ever started without the API.

Within a cycle, by day index (day 1 = the cycle's start date, server time): day 7 active share (< 1/3 -> FLAG,
nothing changes), day 10 / 17 per-client in-app prompts, END+1 payout + close. A PAUSE file in <ops> stops
everything (R11; the status still reports `paused`). Non-zero exit on any error.
"""

from __future__ import annotations

import argparse
import csv
import json
import pathlib
import shutil
import sys
from datetime import datetime, timezone
from decimal import Decimal as D

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import config  # noqa: E402
from ops_common import Cycle, Ops, day_index, end_date, frozen_end, growth_banner, growth_banner_get, growth_banner_patch, lot_rewards_get, lot_rewards_post_cycle, lot_rewards_put_status, next_cycle, server_midnight, sh, start_date, today_server  # noqa: E402
from payout import allocate  # noqa: E402
from rules_text import closed_line, rules_md  # noqa: E402

UTC = timezone.utc
STATES = ("running", "closing", "closed_now", "closed")


# ------------------------------------------------------------------------------------------------ pure
def actions_for(day: int, end_day: int) -> list[str]:
    """What a day index fires inside a cycle, besides the always-on export/run. end_day = day index of the end."""
    acts = []
    if day == 7:
        acts.append("day7_active_share")
    if day in (10, 17):
        acts.append(f"prompts_day{day}")
    if day > end_day:
        acts += ["payout", "close"]
    return acts


def plan(state: str | None, day: int, end_day: int, cycle_closed: bool = False) -> list[str]:
    """The state matrix: what the daily run does for switch `state` (None = API unreachable) on day index `day` of a
    cycle ending on day index `end_day`. `cycle_closed` = cycle.json already carries closedAt (the runner closed it).

      count    export + run_cycle (the live numbers)
      enrol    enrol clients who became eligible (first $100) from today 00:00
      day7 / prompts_day10 / prompts_day17
      payout   payout.py (--execute under PAYOUT_MODE = auto)
      close    results folder, lever impact, cycle -> history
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
    fired = actions_for(day, end_day)
    if state in ("running", "closing", None) and in_window:
        acts.append("enrol")
        acts += [a for a in fired if a.startswith(("day7", "prompts"))]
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


def status_body(ops: Ops, day: int, tot: int, act: int, fin: list[dict], paid_usd: D | None, state: str | None, last_cover: float | None) -> dict:
    """What the Back Office card shows: the cycle and the live numbers."""
    cap = D(str(config.POOL_CAP_USD))
    used = paid_usd if paid_usd is not None else sum(D(r["reward_usd"]) for r in allocate([dict(r) for r in fin], cap)[0]) if fin else D("0")
    c = ops.cycle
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
        },
    }


# ------------------------------------------------------------------------------------------------ steps
def export_and_run(ops: Ops, d, now: datetime) -> pathlib.Path:
    run = ops.run_dir(d)
    data = run / "data"
    sh(["run_cycle.py", "export", "--window-start", start_date().isoformat(), "--window-end", end_date().isoformat(), "--data", str(data)])
    if ops.snapshots.exists():
        (data / "equity_snapshots.csv").write_bytes(ops.snapshots.read_bytes())
    sh(["run_cycle.py", "run", "--data", str(data), "--optins", str(ops.optins), "--now", now.isoformat(), "--out", str(run), "--basis", config.REWARD_BASIS])
    return run


def enrol_new(ops: Ops, run: pathlib.Path, d) -> int:
    data = run / "enrol"
    sh(["enrol.py", "export", "--data", str(data)])
    day0 = server_midnight(d)
    sh(["enrol.py", "enrol", "--data", str(data), "--as-of", day0.isoformat(), "--out", str(data / "optins.today.csv")])
    with open(ops.optins, encoding="utf-8") as f:
        existing = {r["user_id"] for r in csv.DictReader(f) if (r.get("user_id") or "").strip()}
    with open(data / "enrolment_decisions.csv", encoding="utf-8") as f:
        decisions = list(csv.DictReader(f))
    add = new_optins(existing, decisions, day0)
    if add:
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
    """Final numbers, the lever-impact table and a one-page results note into the cycle's results/; the row for the
    cycle history."""
    res = ops.results
    res.mkdir(parents=True, exist_ok=True)
    for f in ("clients.csv", "deals.csv", "finance.csv", "summary.json", "prompts_day10.csv", "prompts_day17.csv"):
        if (run / f).exists():
            shutil.copy(run / f, res / f)
    sh(["lever_impact.py", "--run", str(run), "--out", str(res / "lever_impact.csv")])
    for f in ops.cdir.glob("payouts_*.csv"):
        shutil.copy(f, res / f.name)
    if (ops.cdir / "waiting_list.csv").exists():
        shutil.copy(ops.cdir / "waiting_list.csv", res / "waiting_list.csv")
    (res / f"cycle-{ops.cycle.n}-results.md").write_text(results_md(ops, res), encoding="utf-8")
    with open(res / "clients.csv", encoding="utf-8") as f:
        clients = list(csv.DictReader(f))
    with open(res / "finance.csv", encoding="utf-8") as f:
        fin = list(csv.DictReader(f))
    paid = sum(D(r["reward_usd"]) for r in booked_rows(ops.cdir))
    fee = sum(D(c["revenue_fee_usd"]) for c in fin)
    c = ops.cycle
    row = {"n": c.n, "startsAt": c.start, "endsAt": c.end, "rulesVersion": c.rulesVersion, "enrolled": len([x for x in clients if x["tier"] != "below $100"]), "completers": len(fin), "paidUsd": float(paid), "revenueFeeUsd": float(fee), "realisedCover": float(fee / paid) if paid else None, "note": "closed early by the owner" if c.closedNowAt else None}
    return res, row


def results_md(ops: Ops, res: pathlib.Path) -> str:
    with open(res / "clients.csv", encoding="utf-8") as f:
        clients = list(csv.DictReader(f))
    with open(res / "finance.csv", encoding="utf-8") as f:
        fin = list(csv.DictReader(f))
    with open(res / "lever_impact.csv", encoding="utf-8") as f:
        impact = list(csv.DictReader(f))
    paid = booked_rows(res)
    enrolled = [c for c in clients if c["tier"] != "below $100"]
    by_tier = {}
    for c in enrolled:
        by_tier[c["tier"]] = by_tier.get(c["tier"], 0) + 1
    comp = {}
    for c in fin:
        comp[c["tier_reached"]] = comp.get(c["tier_reached"], 0) + 1
    payable = sum(D(c["reward_usd"]) for c in fin)
    paid_total = sum(D(r["reward_usd"]) for r in paid)
    fee = sum(D(c["revenue_fee_usd"]) for c in fin)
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
def publish_cycle_post_and_banner(ops: Ops, cycle: Cycle) -> Cycle:
    """A new rules post and dashboard banner for a fresh cycle; their ids go into cycle.json. Failure is logged, not
    fatal: prompts then link to the public page."""
    c = cycle
    try:
        st, res = growth_banner({"kind": "post", "layout": "card", "title": f"Lot Rewards — rules (cycle {c.n})", "body": f"Cycle {c.n} runs {c.start_day().isoformat()} to {c.end_day().isoformat()} server time. Same tiers, same rules; the campaign period may be ended early by notice here.", "content": rules_md(c), "ctaLabel": "Full rules and tier table", "ctaUrl": config.PUBLIC_RULES_URL, "tone": "ember", "placement": "updates", "countries": [], "kyc": [], "accountTypes": [], "newUsersDays": None, "priority": 10, "dismissible": True, "active": True, "startsAt": c.start, "endsAt": None})
        post_id = (res.get("banner") or res).get("id") if 200 <= st < 300 else None
        ops.log(f"cycle {c.n} rules post: {st} id {post_id}")
        st, res = growth_banner({"kind": "banner", "layout": "card", "title": f"Lot Rewards — cycle {c.n} is live", "body": f"Close qualifying trades until {c.end_day().strftime('%d %b')} and reach a tier: $14 / $107 / $287 / $717 wallet credit. All eligible clients are in automatically.", "ctaLabel": "The rules", "ctaUrl": f"/updates/{post_id}" if post_id else config.PUBLIC_RULES_URL, "imageUrl": None, "tone": "ember", "placement": "dashboard", "countries": [], "kyc": ["verified"], "accountTypes": [], "newUsersDays": None, "priority": 20, "dismissible": True, "active": True, "startsAt": c.start, "endsAt": c.end})
        banner_id = (res.get("banner") or res).get("id") if 200 <= st < 300 else None
        ops.log(f"cycle {c.n} dashboard banner: {st} id {banner_id}")
    except Exception as e:  # the Client Area pieces are not worth stopping the cycle for
        ops.log(f"WARN cycle {c.n} post/banner not published: {str(e)[:200]}")
        post_id, banner_id = None, None
    return Cycle(**{**c.to_json(), "postId": post_id, "bannerId": banner_id})


def mark_closed_in_client_area(ops: Ops, cycle: Cycle, closed_now: bool) -> None:
    """Expire the cycle's dashboard banner and append the closing line to its rules post (idempotent)."""
    try:
        if cycle.bannerId:
            st, _ = growth_banner_patch(cycle.bannerId, {"active": False})
            ops.log(f"banner {cycle.bannerId} expired: {st}")
        if cycle.postId:
            post = growth_banner_get(cycle.postId)
            line = closed_line(cycle, closed_now)
            if post and line not in (post.get("content") or ""):
                st, _ = growth_banner_patch(cycle.postId, {"content": (post.get("content") or "").rstrip() + "\n\n" + line})
                ops.log(f"post {cycle.postId} closing line: {st}")
    except Exception as e:
        ops.log(f"WARN Client Area not updated for the close: {str(e)[:200]}")


# ------------------------------------------------------------------------------------------------ one cycle-day
def run_day(ops: Ops, d, now: datetime, api: dict | None, dry_run: bool) -> str | None:
    """One cycle-day. Returns "rolled" / "started" when a new cycle began (the caller runs its day 1), else None."""
    state = api["state"] if api else None
    c = ops.cycle
    # closed_now: freeze the end at the owner's instant, once
    if state == "closed_now" and api.get("closedNowAt") and not c.closedNowAt:
        c = frozen_end(c, api["closedNowAt"])
        if not dry_run:
            ops.write_cycle(c)
            mark_closed_in_client_area(ops, c, closed_now=True)
        ops.log(f"{d} closed_now: counting frozen at {c.closedNowAt}; payout {c.payout_day()}")
    day = (d - c.start_day()).days + 1
    end_day = (c.end_day() - c.start_day()).days + 1
    acts = plan(state, day, end_day, cycle_closed=bool(c.closedAt))
    history = (api or {}).get("history") or []
    last_cover = history[-1].get("realisedCover") if history else None
    tag = f"{d} state {state or 'UNREACHABLE'} cycle {c.n} day {day}/{end_day}"
    if not acts:
        ops.log(f"{tag} | nothing to do (switch closed)")
        if api and not dry_run:
            lot_rewards_put_status({"cycle": c.api_cycle(), "status": {"day": day, "paused": ops.paused(), "pausedReason": ops.pause_reason() or None, "realisedCoverLastCycle": last_cover}})
        return None
    if acts == ["start"]:
        nc = next_cycle(c, start_day=d)
        ops.log(f"{tag} | owner switched back to running: cycle {nc.n} starts {nc.start} → {nc.end}")
        if dry_run:
            return None
        nc = publish_cycle_post_and_banner(ops, nc)
        ops.write_cycle(nc)
        return "started"

    done, flags = [], []
    run = export_and_run(ops, d, now)
    added = enrol_new(ops, run, d) if "enrol" in acts else 0
    with open(run / "clients.csv", encoding="utf-8") as f:
        clients = list(csv.DictReader(f))
    act, tot = active_share(clients)
    with open(run / "finance.csv", encoding="utf-8") as f:
        fin = list(csv.DictReader(f))
    if "day7_active_share" in acts:
        ops.log(f"{d} day7 active share {act}/{tot} = {(act / tot * 100) if tot else 0:.0f}%")
        if tot and act / tot < 1 / 3:
            ops.log("FLAG next cycle: hold 30→15 first lever (day-7 active share under a third; nothing changed, R5)")
            flags.append("FLAG next cycle: hold 30→15")
        done.append("day7")
    for n in (10, 17):
        if f"prompts_day{n}" in acts:
            out = sh(["publish_banners.py", "--prompts", str(run / f"prompts_day{n}.csv"), "--day", str(n), "--today", d.isoformat(), *(["--dry-run"] if dry_run else [])])
            last = [l for l in out.splitlines() if l.startswith("{")]
            done.append(f"prompts_day{n}: {last[-1] if last else out[-200:]}")
    paid_usd = None
    rolled = None
    if "warn_api" in acts:
        done.append("WARN growth API unreachable: " + ("payout/close postponed" if day > end_day else "status not reported"))
    if "payout" in acts:
        if config.PAYOUT_MODE == "auto" and not dry_run:
            out = sh(["payout.py", "--ops", str(ops.root), "--execute", "--now", now.isoformat()])
        else:
            out = sh(["payout.py", "--ops", str(ops.root), "--now", now.isoformat()])
        done.append("payout: " + out.strip().splitlines()[-1][:200])
        paid_usd = sum(D(r["reward_usd"]) for r in booked_rows(ops.cdir))
    if "close" in acts and not dry_run:
        res, row = close(ops, run, d)
        st, _ = lot_rewards_post_cycle(row)
        done.append(f"closed -> {res} (history {st})")
        closed_cycle = Cycle(**{**c.to_json(), "closedAt": now.isoformat()})
        if "set_closed" in acts:
            st, _ = lot_rewards_put_status({"state": "closed", "cycle": closed_cycle.api_cycle(), "status": {"day": day, "enrolled": tot, "active": act, "completers": len(fin), "poolUsed": float(paid_usd or 0), "poolCap": float(config.POOL_CAP_USD), "paused": False, "realisedCoverLastCycle": row["realisedCover"]}})
            done.append(f"switch -> closed ({st})")
            mark_closed_in_client_area(ops, closed_cycle, closed_now=bool(c.closedNowAt))
            ops.write_cycle(closed_cycle)
        elif "roll" in acts:
            ops.write_cycle(closed_cycle)
            nc = publish_cycle_post_and_banner(ops, next_cycle(c))
            ops.write_cycle(nc)
            done.append(f"rolled -> cycle {nc.n} {nc.start} → {nc.end}")
            rolled = "rolled"
    elif "close" in acts:
        done.append("close + " + ("roll" if "roll" in acts else "switch -> closed") + " (dry run: skipped)")
    if api and not dry_run and not rolled:
        st, _ = lot_rewards_put_status(status_body(ops, day, tot, act, fin, paid_usd, state, last_cover))
        done.append(f"status {st}")
    ops.log(f"{tag} | enrolled {tot} (+{added}) | active {act}/{tot} | completers {len(fin)} | actions {acts} | {'; '.join(done) or '-'} | flags {flags or '-'}{' | DRY RUN' if dry_run else ''}")
    return rolled


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--ops", required=True)
    p.add_argument("--dry-run", action="store_true", help="export + run + decisions, but no prompts, no payout, no close, no roll, no status report")
    p.add_argument("--today", help="server-time date to run as (default: today)")
    p.add_argument("--now", help="ISO instant (default: now)")
    a = p.parse_args(argv)
    ops = Ops(pathlib.Path(a.ops))
    now = datetime.fromisoformat(a.now) if a.now else datetime.now(UTC)
    d = datetime.fromisoformat(a.today).date() if a.today else today_server(now)
    if not ops.cycle_file.exists() and not a.dry_run:
        ops.write_cycle(ops.cycle)  # cycle 1 from config.py, persisted once
    api = lot_rewards_get()
    if ops.paused():
        ops.log(f"{d} paused (PAUSE present); nothing done")
        if api and not a.dry_run:
            lot_rewards_put_status({"cycle": ops.cycle.api_cycle(), "status": {"paused": True, "pausedReason": ops.pause_reason()}})
        return
    try:
        r = run_day(ops, d, now, api, a.dry_run)
        if r in ("rolled", "started"):
            run_day(ops, d, now, lot_rewards_get(), a.dry_run)  # day 1 of the new cycle: enrol from its start, first numbers
    except Exception as e:  # one line in the log, non-zero exit, nothing half-done is retried blindly
        ops.log(f"{d} ERROR: {str(e)[:500]}")
        sys.exit(1)


if __name__ == "__main__":
    main()
