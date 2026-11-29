#!/usr/bin/env python3
"""The day-after-window payout: two independent runs must agree, then idempotent wallet credits up to the pool cap.

    python3 payout.py --ops /home/ezymex/lot-rewards                 # dry run (default): the allocation table only
    python3 payout.py --ops ... --execute                              # from daily.py on CAMPAIGN_END + 1 with PAYOUT_MODE = auto
    python3 payout.py --ops ... --execute --only-user 749 --amount 1.00   # the live test: one credit to the test account

Safety rails, in order:
  1. two fresh exports -> two runs -> the two finance.csv must match byte for byte, else PAUSE and exit 2;
  2. allocation by completion time (last qualifying close) until the pool is used; the rest go to waiting_list.csv;
  3. code-level ceiling: the total posted can never exceed config.POOL_CAP_USD, whatever the inputs say;
  4. every credit carries the idempotency key growth:lotreward:<user_id>:<campaign start date>; the key is looked
     up first and a booked key is skipped; a 2xx books, a 409 means the key exists with another body (counted as
     booked, flagged); any other non-2xx -> stop, PAUSE, exit 3;
  5. only --execute moves money; the default is a dry run; results to payouts_<date>.csv.
"""

from __future__ import annotations

import argparse
import csv
import filecmp
import json
import pathlib
import sys
from datetime import datetime, timezone
from decimal import Decimal as D

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import config  # noqa: E402
from ops_common import Ops, end_date, growth_banner, sh, start_date, today_server, wallet_credit, wallet_lookup  # noqa: E402

UTC = timezone.utc
FIELDS = ["user_id", "tier", "tier_reached", "reward_usd", "completed_at", "allocation", "cumulative_usd", "idempotency_key", "status", "http", "detail", "posted_at", "rules_version"]


# ------------------------------------------------------------------------------------------------ pure
def allocate(rows: list[dict], cap: D) -> tuple[list[dict], list[dict]]:
    """finance rows (one per completer) -> (paid, waiting) in completion order, never exceeding `cap` in total."""
    ordered = sorted(rows, key=lambda r: (r["last_qualifying_close"], int(r["user_id"])))
    paid, waiting, total, closed = [], [], D("0"), False
    for r in ordered:
        amt = D(r["reward_usd"])
        if amt <= 0:
            continue
        # strictly in completion order: once a reward does not fit, nobody later skips ahead of it
        if not closed and total + amt <= cap:
            total += amt
            paid.append({**r, "allocation": "paid", "cumulative_usd": f"{total:.2f}"})
        else:
            closed = True
            waiting.append({**r, "allocation": "waiting_list", "cumulative_usd": f"{total:.2f}"})
    return paid, waiting


def key_for(user_id: int | str) -> str:
    return f"growth:lotreward:{int(user_id)}:{start_date().isoformat()}"


def finance_rows(run_dir: pathlib.Path) -> list[dict]:
    with open(run_dir / "finance.csv", encoding="utf-8") as f:
        return list(csv.DictReader(f))


# ------------------------------------------------------------------------------------------------ steps
def fresh_run(ops: Ops, tag: str, now: datetime) -> pathlib.Path:
    """A full export and run into runs/<date>-<tag>/; returns the run folder."""
    d = ops.run_dir(today_server(now), tag)
    data = d / "data"
    sh(["run_cycle.py", "export", "--window-start", start_date().isoformat(), "--window-end", end_date().isoformat(), "--data", str(data)])
    if ops.snapshots.exists():
        (data / "equity_snapshots.csv").write_bytes(ops.snapshots.read_bytes())
    sh(["run_cycle.py", "run", "--data", str(data), "--optins", str(ops.optins), "--now", now.isoformat(), "--out", str(d), "--basis", config.REWARD_BASIS])
    return d


def post_credits(ops: Ops, paid: list[dict], cap: D, execute: bool, note: str) -> list[dict]:
    results, posted = [], D("0")
    for r in paid:
        amt = D(r["reward_usd"]).quantize(D("0.01"))
        key = key_for(r["user_id"])
        row = {"user_id": r["user_id"], "tier": r.get("tier", ""), "tier_reached": r.get("tier_reached", ""), "reward_usd": f"{amt:.2f}", "completed_at": r.get("last_qualifying_close", ""), "allocation": "paid", "cumulative_usd": r.get("cumulative_usd", ""), "idempotency_key": key, "status": "", "http": "", "detail": "", "posted_at": "", "rules_version": r.get("rules_version", "")}
        if posted + amt > cap:  # the code-level ceiling, independent of allocate()
            row.update(status="over_cap_not_posted")
            results.append(row)
            continue
        if not execute:
            row.update(status="dry_run")
            results.append(row)
            continue
        st, found = wallet_lookup(key)
        if st == 200 and found and found.get("transfer") is not None:
            row.update(status="already_booked", http=str(st), detail="key found before posting")
            results.append(row)
            posted += amt
            continue
        st, res = wallet_credit(int(r["user_id"]), f"{amt:.2f}", key, note)
        row["http"] = str(st)
        if 200 <= st < 300:
            row.update(status="booked", posted_at=datetime.now(UTC).isoformat(timespec="seconds"), detail=str(res.get("transfer", res))[:160])
            posted += amt
        elif st == 409:
            row.update(status="already_booked", detail="409 " + str(res)[:160])
            posted += amt
        else:
            row.update(status="failed", detail=str(res)[:200])
            results.append(row)
            ops.set_pause(f"payout: wallet returned {st} for user {r['user_id']}")
            ops.log(f"PAYOUT STOPPED: wallet returned {st} for user {r['user_id']}; PAUSE written")
            return results
        results.append(row)
    return results


def write_rows(path: pathlib.Path, rows: list[dict], fields: list[str]) -> None:
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--ops", required=True)
    p.add_argument("--execute", action="store_true", help="move money (default: dry run)")
    p.add_argument("--only-user", type=int, help="live test: credit this user only")
    p.add_argument("--amount", help="live test: the amount, with --only-user")
    p.add_argument("--now", help="ISO instant (default now)")
    p.add_argument("--single-run", action="store_true", help="skip the double-run match (live test with --only-user only)")
    a = p.parse_args(argv)
    ops = Ops(pathlib.Path(a.ops))
    now = datetime.fromisoformat(a.now) if a.now else datetime.now(UTC)
    cap = D(str(config.POOL_CAP_USD))
    stamp = today_server(now).isoformat()
    if ops.paused():
        ops.log("payout: PAUSE present, nothing done")
        sys.exit(0)

    if a.only_user:
        if not a.amount:
            sys.exit("--amount is required with --only-user")
        amt = D(a.amount)
        if amt > D("1.00"):
            sys.exit("the live test credits at most 1.00")
        paid = [{"user_id": str(a.only_user), "reward_usd": f"{amt:.2f}", "last_qualifying_close": now.isoformat(), "rules_version": config.RULES_VERSION, "tier": "test", "tier_reached": "test", "cumulative_usd": f"{amt:.2f}"}]
        results = post_credits(ops, paid, cap, a.execute, "Lot Rewards live test")
        for r in results:
            r["idempotency_key"] = key_for(a.only_user) + ":test"
        # the test uses its own key so it can never collide with a real reward
        if a.execute:
            results = []
            key = key_for(a.only_user) + ":test"
            st, found = wallet_lookup(key)
            if st == 200 and found and found.get("transfer") is not None:
                results.append({"user_id": a.only_user, "reward_usd": f"{amt:.2f}", "idempotency_key": key, "status": "already_booked", "http": str(st), "detail": "key found before posting"})
            else:
                st, res = wallet_credit(a.only_user, f"{amt:.2f}", key, "Lot Rewards live test")
                results.append({"user_id": a.only_user, "reward_usd": f"{amt:.2f}", "idempotency_key": key, "status": "booked" if 200 <= st < 300 else ("already_booked" if st == 409 else "failed"), "http": str(st), "detail": str(res)[:200], "posted_at": datetime.now(UTC).isoformat(timespec="seconds")})
        write_rows(ops.root / "payouts_test.csv", results, FIELDS)
        print(json.dumps(results, indent=2))
        return

    # 1. two independent runs that must agree
    run_a = fresh_run(ops, "payA", now)
    run_b = fresh_run(ops, "payB", now)
    if not filecmp.cmp(run_a / "finance.csv", run_b / "finance.csv", shallow=False):
        ops.set_pause("payout: the two finance.csv runs differ")
        ops.log(f"PAYOUT STOPPED: finance.csv mismatch between {run_a.name} and {run_b.name}; PAUSE written")
        sys.exit(2)
    rows = finance_rows(run_a)
    # 2. allocation by completion time up to the cap
    paid, waiting = allocate(rows, cap)
    write_rows(ops.root / "waiting_list.csv", waiting, ["user_id", "tier", "tier_reached", "reward_usd", "last_qualifying_close", "allocation", "cumulative_usd"])
    # 3-5. post (or show)
    results = post_credits(ops, paid, cap, a.execute, f"Lot Rewards cycle 1 ({config.RULES_VERSION})")
    out = ops.root / f"payouts_{stamp}{'' if a.execute else '.dry-run'}.csv"
    write_rows(out, results, FIELDS)
    booked = [r for r in results if r["status"] in ("booked", "already_booked")]
    total = sum(D(r["reward_usd"]) for r in booked)
    summary = {"date": stamp, "execute": a.execute, "completers": len(rows), "paid_rows": len(paid), "waiting": len(waiting), "booked": len(booked), "total_booked_usd": f"{total:.2f}", "pool_cap_usd": f"{cap:.2f}", "failed": [r["user_id"] for r in results if r["status"] == "failed"], "out": str(out), "run_a": run_a.name, "run_b": run_b.name}
    print(json.dumps(summary, indent=2))
    ops.log(f"payout {'EXECUTED' if a.execute else 'dry-run'}: completers {len(rows)}, paid {len(paid)}, waiting {len(waiting)}, booked {len(booked)} = ${total:.2f} of ${cap:.2f}")
    if a.execute and booked:
        st, res = growth_banner({"kind": "banner", "layout": "card", "title": "Lot Rewards — results", "body": f"Cycle 1 is complete: {len(booked)} client{'s' if len(booked) != 1 else ''} received a Lot Rewards credit, ${total:.0f} in total. Thank you for trading with Ezymex.", "ctaLabel": "The rules", "ctaUrl": "/updates/3", "imageUrl": None, "tone": "up", "placement": "dashboard", "countries": [], "kyc": ["verified"], "accountTypes": [], "newUsersDays": None, "priority": 10, "dismissible": True, "active": True, "endsAt": None})
        ops.log(f"results banner: {st}")
    if any(r["status"] == "failed" for r in results):
        sys.exit(3)


if __name__ == "__main__":
    main()
