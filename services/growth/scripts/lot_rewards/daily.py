#!/usr/bin/env python3
"""The daily run (cron 21:30 UTC = 00:30 server, after the 21:00 equity snapshot).

    python3 daily.py --ops /home/ezymex/lot-rewards            # the cron line
    python3 daily.py --ops ... --dry-run [--today 2026-12-05]   # same decisions, nothing sent, nothing paid

Every run: fresh export, run_cycle.py run into <ops>/runs/<date>/, enrol clients who became eligible (first $100
credited since CAMPAIGN_START) from that day 00:00 server, one log line. On top, by day index (day 1 =
CAMPAIGN_START's date, server time):
  day 7            active share (clients with >= 1 qualifying trade on either basis); < 1/3 -> FLAG cycle-2 (nothing changes)
  day 10 / day 17  per-client prompts (in-app, publish_banners.py)
  END + 1          payout.py --execute (PAYOUT_MODE = auto)
  END + 2          close: lever_impact.py on the final run, results folder, cycle-1-results.md, DONE marker
A PAUSE file in <ops> stops everything (logs "paused", exit 0). A DONE file means the cycle is closed. Non-zero
exit on any error.
"""

from __future__ import annotations

import argparse
import csv
import json
import pathlib
import shutil
import sys
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import config  # noqa: E402
from ops_common import Ops, day_index, end_date, server_midnight, sh, start_date, today_server  # noqa: E402

UTC = timezone.utc


# ------------------------------------------------------------------------------------------------ pure
def actions_for(day: int, end_day: int) -> list[str]:
    """What a day index fires, besides the always-on export/run/enrol. end_day = day index of CAMPAIGN_END."""
    acts = []
    if day == 7:
        acts.append("day7_active_share")
    if day in (10, 17):
        acts.append(f"prompts_day{day}")
    if day == end_day + 1:
        acts.append("payout")
    if day == end_day + 2:
        acts.append("close")
    if day > end_day + 2:
        acts.append("after_close")
    return acts


def active_share(clients: list[dict]) -> tuple[int, int]:
    enrolled = [c for c in clients if c["tier"] != "below $100"]
    active = [c for c in enrolled if int(c["qualifying_trades"]) > 0 or int(c.get("qualifying_trades_t12") or 0) > 0]
    return len(active), len(enrolled)


def new_optins(existing: set[str], decisions: list[dict], day0: datetime) -> list[dict]:
    """Clients eligible today who are not on optins.csv yet: enrolled from today 00:00 server."""
    return [{"user_id": r["user_id"], "opted_in_at": day0.isoformat()} for r in decisions if r["eligible"] == "y" and r["user_id"] not in existing]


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


def close(ops: Ops, run: pathlib.Path, d) -> pathlib.Path:
    """Final numbers, the lever-impact table and a one-page results note into <ops>/results/."""
    res = ops.root / "results"
    res.mkdir(exist_ok=True)
    for f in ("clients.csv", "deals.csv", "finance.csv", "summary.json", "prompts_day10.csv", "prompts_day17.csv"):
        if (run / f).exists():
            shutil.copy(run / f, res / f)
    sh(["lever_impact.py", "--run", str(run), "--out", str(res / "lever_impact.csv")])
    for f in ops.root.glob("payouts_*.csv"):
        shutil.copy(f, res / f.name)
    if (ops.root / "waiting_list.csv").exists():
        shutil.copy(ops.root / "waiting_list.csv", res / "waiting_list.csv")
    (res / "cycle-1-results.md").write_text(results_md(ops, res), encoding="utf-8")
    ops.done.write_text(f"{datetime.now(UTC).isoformat()} cycle closed\n", encoding="utf-8")
    return res


def results_md(ops: Ops, res: pathlib.Path) -> str:
    with open(res / "clients.csv", encoding="utf-8") as f:
        clients = list(csv.DictReader(f))
    with open(res / "finance.csv", encoding="utf-8") as f:
        fin = list(csv.DictReader(f))
    with open(res / "lever_impact.csv", encoding="utf-8") as f:
        impact = list(csv.DictReader(f))
    paid = []
    for f in sorted(res.glob("payouts_*.csv")):
        if ".dry-run" in f.name or "test" in f.name:
            continue
        with open(f, encoding="utf-8") as fh:
            paid += [r for r in csv.DictReader(fh) if r["status"] in ("booked", "already_booked")]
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
    hedged_row = next((r for r in impact if r["rule"] == "hedged" and r["tier"] == "all"), None)
    # one recommendation, from the day-21 numbers
    if tot and act / tot < 1 / 3 and hold_row:
        rec = f"**change** — one lever: minimum hold 1800 s → 900 s for cycle 2. Day-7 active share was under a third and the hold rule alone removed {hold_row['qualifying_lots_removed']} qualifying lots across {hold_row['clients_affected']} clients (impact row `hold / all`)."
    elif not fin:
        rec = "**stop** — no client reached a tier in 21 days; the ladder did not change behaviour on this base."
    else:
        rec = f"**keep** — run cycle 2 unchanged: {len(fin)} completer(s), ${payable:.2f} payable, active share {act}/{tot}; no single impact row justifies moving a lever."
    rows = "\n".join(f"| {r['rule']} | {r['clients_affected']} | {r['qualifying_lots_removed']} | {r['completions_changed']} |" for r in impact if r["tier"] == "all")
    return f"""# Lot Rewards — cycle 1 results

Window {start_date().isoformat()} → {end_date().isoformat()} (server time) · rules `{config.RULES_VERSION}` · basis `{config.REWARD_BASIS}` · generated {datetime.now(UTC).date().isoformat()} by daily.py (close). Real IDs; anonymise before sharing.

| | |
|---|---|
| Enrolled | {len(enrolled)} — {", ".join(f"{k}: {v}" for k, v in sorted(by_tier.items()))} |
| Day-7 active share | {day7 or "n/a"} |
| Active share at close (≥ 1 qualifying trade, either basis) | {act} / {tot} |
| Completions per tier | {", ".join(f"tier {k}: {v}" for k, v in sorted(comp.items())) or "none"} |
| Payable (allocated by completion time, cap ${D(str(config.POOL_CAP_USD)):.0f}) | ${payable:.2f} |
| Paid (booked wallet credits) | {len(paid)} credits, ${paid_total:.2f}; pool used {paid_total / D(str(config.POOL_CAP_USD)) * 100:.0f}% |
| Fee revenue on completers' qualifying lots / full-spread | ${fee:.2f} / ${full:.2f} |
| Cover (fee / full-spread ÷ paid) | {(fee / paid_total):.1f}× / {(full / paid_total):.1f}× |
| Ledger-fallback equity days (clients with any) | {fallback} |
| The 11 active scalpers of dormant-summary: crossed the hold rule | {len(crossed)} of {len(scalpers)} |
| Support / dispute count | [fill from support — not in data] |

## Lever impact on the real cycle (rule × all tiers)

| Rule | Clients affected | Qualifying lots removed | Completions changed |
|---|---|---|---|
{rows}

## Recommendation

{rec}

OWNER_DECISION:
"""


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--ops", required=True)
    p.add_argument("--dry-run", action="store_true", help="export + run + decisions, but no prompts, no payout, no close marker")
    p.add_argument("--today", help="server-time date to run as (default: today)")
    p.add_argument("--now", help="ISO instant (default: now)")
    a = p.parse_args(argv)
    ops = Ops(pathlib.Path(a.ops))
    now = datetime.fromisoformat(a.now) if a.now else datetime.now(UTC)
    d = datetime.fromisoformat(a.today).date() if a.today else today_server(now)
    if ops.paused():
        ops.log(f"{d} paused (PAUSE present); nothing done")
        return
    if ops.done.exists():
        ops.log(f"{d} cycle closed (DONE present); nothing done")
        return
    day = day_index(d)
    end_day = day_index(end_date())
    acts = actions_for(day, end_day)
    if "after_close" in acts:
        ops.log(f"{d} day {day}: after close, nothing to do")
        return
    try:
        run = export_and_run(ops, d, now)
        added = enrol_new(ops, run, d)
        with open(run / "clients.csv", encoding="utf-8") as f:
            clients = list(csv.DictReader(f))
        act, tot = active_share(clients)
        with open(run / "finance.csv", encoding="utf-8") as f:
            fin = list(csv.DictReader(f))
        flags = []
        done = []
        if "day7_active_share" in acts:
            ops.log(f"{d} day7 active share {act}/{tot} = {(act / tot * 100) if tot else 0:.0f}%")
            if tot and act / tot < 1 / 3:
                ops.log("FLAG cycle-2: hold 30→15 first lever (day-7 active share under a third; nothing changed, R5)")
                flags.append("FLAG cycle-2: hold 30→15")
            done.append("day7")
        for n in (10, 17):
            if f"prompts_day{n}" in acts:
                out = sh(["publish_banners.py", "--prompts", str(run / f"prompts_day{n}.csv"), "--day", str(n), "--today", d.isoformat(), *(["--dry-run"] if a.dry_run else [])])
                last = [l for l in out.splitlines() if l.startswith("{")]
                done.append(f"prompts_day{n}: {last[-1] if last else out[-200:]}")
        if "payout" in acts:
            if config.PAYOUT_MODE == "auto" and not a.dry_run:
                out = sh(["payout.py", "--ops", str(ops.root), "--execute", "--now", now.isoformat()])
            else:
                out = sh(["payout.py", "--ops", str(ops.root), "--now", now.isoformat()])
            done.append("payout: " + out.strip().splitlines()[-1][:200])
        if "close" in acts and not a.dry_run:
            res = close(ops, run, d)
            done.append(f"closed -> {res}")
        ops.log(f"{d} day {day}/{end_day} | enrolled {tot} (+{added}) | active {act}/{tot} | completers {len(fin)} | actions {acts or '-'} | {'; '.join(done) or '-'} | flags {flags or '-'}{' | DRY RUN' if a.dry_run else ''}")
    except Exception as e:  # one line in the log, non-zero exit, nothing half-done is retried blindly
        ops.log(f"{d} day {day} ERROR: {str(e)[:500]}")
        sys.exit(1)


if __name__ == "__main__":
    main()
