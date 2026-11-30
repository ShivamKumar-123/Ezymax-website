#!/usr/bin/env python3
"""The day-after-window payout: two independent runs must agree, then idempotent wallet credits up to the pool cap.

    python3 payout.py --ops /home/ezymex/lot-rewards                 # dry run (default): the allocation table only
    python3 payout.py --ops ... --execute                              # from daily.py on CAMPAIGN_END + 1 with PAYOUT_MODE = auto
    python3 payout.py --ops ... --execute --only-user 749 --amount 1.00   # the live test: one credit to the test account

Safety rails, in order:
  1. two fresh exports -> two runs -> the two finance.csv must match byte for byte, else PAUSE and exit 2;
  2. allocation by completion time (last qualifying close) until the pool is used; the rest go to waiting_list.csv;
  3. code-level ceiling: the total posted can never exceed config.POOL_CAP_USD, whatever the inputs say; and the
     profit tripwire: nothing is posted when the rewards exceed TRIPWIRE_MAX_REWARD_SHARE of the completers'
     measured fee revenue, the cap, or when that revenue is zero / missing (PAUSE, both numbers logged);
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
FIELDS = ["user_id", "tier", "tier_reached", "reward_usd", "capped", "capped_from", "fee_revenue_usd", "completed_at", "allocation", "cumulative_usd", "idempotency_key", "status", "http", "detail", "posted_at", "rules_version"]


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


def apply_fee_cap(rows: list[dict], share: D, enabled: bool) -> list[dict]:
    """The per-client fee cap (published term from cycle 2): reward = min(tier reward, share x the client's own
    qualifying-trade fee revenue). Every row gets fee_revenue_usd, capped (y/n) and capped_from (the tier reward);
    with `enabled` False (cycle 1) nothing moves. Runs before the pool allocation; the aggregate tripwire and the
    pool cap stay the outer guards."""
    out = []
    for r in rows:
        fee = D((r.get("revenue_fee_usd") or "0").strip() or "0")
        reward = D(r["reward_usd"])
        row = {**r, "fee_revenue_usd": f"{fee:.2f}", "capped": "n", "capped_from": ""}
        if enabled and reward > 0:
            cap = (fee * share).quantize(D("0.01"))
            if reward > cap:
                row.update(reward_usd=f"{cap:.2f}", capped="y", capped_from=f"{reward:.2f}")
        out.append(row)
    return out


def fee_revenue(rows: list[dict]) -> D | None:
    """The completers' measured fee revenue (booked commission + markup on their executed deals, revenue.py `fee`
    basis, from finance.csv). None when any completer has no figure: the tripwire then refuses."""
    total = D("0")
    for r in rows:
        v = (r.get("revenue_fee_usd") or "").strip()
        if not v:
            return None
        total += D(v)
    return total


def tripwire(rewards: D, fee: D | None, cap: D, max_share: D) -> tuple[bool, str, dict]:
    """The profit tripwire, checked before any credit is posted: refuse when the rewards to pay exceed
    `max_share` of the completers' measured fee revenue, when they exceed the pool cap, or when the revenue is zero
    or missing. Nothing to pay always passes. Returns (ok, reason, numbers)."""
    numbers = {"rewards_usd": f"{rewards:.2f}", "fee_revenue_usd": f"{fee:.2f}" if fee is not None else None, "pool_cap_usd": f"{cap:.2f}", "max_share": f"{max_share}", "realised_cover": f"{(fee / rewards):.2f}" if fee is not None and rewards > 0 else None}
    if rewards <= 0:
        return True, "nothing to pay", numbers
    if rewards > cap:
        return False, f"rewards ${rewards:.2f} exceed the pool cap ${cap:.2f}", numbers
    if fee is None:
        return False, "fee revenue missing (NULL) for at least one completer", numbers
    if fee <= 0:
        return False, f"fee revenue is ${fee:.2f}: zero revenue cannot fund rewards", numbers
    if rewards > fee * max_share:
        return False, f"rewards ${rewards:.2f} exceed {max_share * 100:.0f}% of the completers' fee revenue ${fee:.2f} (cover {(fee / rewards):.2f}x, minimum {(1 / max_share):.2f}x)", numbers
    return True, f"rewards ${rewards:.2f} = {(rewards / fee * 100):.0f}% of fee revenue ${fee:.2f} (cover {(fee / rewards):.2f}x)", numbers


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


def post_credits(ops: Ops, paid: list[dict], cap: D, execute: bool, note: str, key_fn=key_for) -> list[dict]:
    """One credit per row through the idempotent wallet path. `key_fn` builds the idempotency key (the live test
    uses its own suffix so it can never collide with a real reward)."""
    results, posted = [], D("0")
    for r in paid:
        amt = D(r["reward_usd"]).quantize(D("0.01"))
        key = key_fn(r["user_id"])
        row = {"user_id": r["user_id"], "tier": r.get("tier", ""), "tier_reached": r.get("tier_reached", ""), "reward_usd": f"{amt:.2f}", "capped": r.get("capped", "n"), "capped_from": r.get("capped_from", ""), "fee_revenue_usd": r.get("fee_revenue_usd", ""), "completed_at": r.get("last_qualifying_close", ""), "allocation": "paid", "cumulative_usd": r.get("cumulative_usd", ""), "idempotency_key": key, "status": "", "http": "", "detail": "", "posted_at": "", "rules_version": r.get("rules_version", "")}
        credit_note = note + (f" - capped at {D(str(config.PER_CLIENT_FEE_CAP_SHARE)) * 100:.0f}% of your qualifying-trade fees (tier reward ${r.get('capped_from')})" if r.get("capped") == "y" else "")
        if posted + amt > cap:  # the code-level ceiling, independent of allocate()
            row.update(status="over_cap_not_posted")
            results.append(row)
            continue
        if not execute:
            row.update(status="dry_run")
            results.append(row)
            continue
        # the wallet answers a known key with the stored transfer (200, `txn_id`); a POST with a known key and the
        # same body replays it (200, `replayed: true`) - both mean "already booked", never a second credit
        st, found = wallet_lookup(key)
        if st == 200 and found and found.get("txn_id") is not None:
            row.update(status="already_booked", http=str(st), detail=f"key found before posting: txn {found.get('txn_id')} at {found.get('created_at')}")
            results.append(row)
            posted += amt
            continue
        st, res = wallet_credit(int(r["user_id"]), f"{amt:.2f}", key, credit_note)
        row["http"] = str(st)
        if 200 <= st < 300 and res.get("replayed"):
            row.update(status="already_booked", detail=f"replayed txn {res.get('txn_id')} at {res.get('created_at')}")
            posted += amt
        elif 200 <= st < 300:
            row.update(status="booked", posted_at=datetime.now(UTC).isoformat(timespec="seconds"), detail=f"txn {res.get('txn_id')} balance {res.get('balance')}")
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
        # the live test: exactly one row, its own key suffix (never a real reward's key), one credit at most
        paid = [{"user_id": str(a.only_user), "reward_usd": f"{amt:.2f}", "last_qualifying_close": now.isoformat(), "rules_version": config.RULES_VERSION, "tier": "test", "tier_reached": "test", "cumulative_usd": f"{amt:.2f}"}]
        results = post_credits(ops, paid, cap, a.execute, "Lot Rewards live test", key_fn=lambda u: key_for(u) + ":test")
        write_rows(ops.cdir / "payouts_test.csv", results, FIELDS)
        print(json.dumps(results, indent=2))
        return

    # 1. two independent runs that must agree
    run_a = fresh_run(ops, "payA", now)
    run_b = fresh_run(ops, "payB", now)
    if not filecmp.cmp(run_a / "finance.csv", run_b / "finance.csv", shallow=False):
        ops.set_pause("payout: the two finance.csv runs differ")
        ops.log(f"PAYOUT STOPPED: finance.csv mismatch between {run_a.name} and {run_b.name}; PAUSE written")
        sys.exit(2)
    rows = apply_fee_cap(finance_rows(run_a), D(str(config.PER_CLIENT_FEE_CAP_SHARE)), config.PER_CLIENT_FEE_CAP)
    capped_n = sum(1 for r in rows if r["capped"] == "y")
    if config.PER_CLIENT_FEE_CAP:
        ops.log(f"per-client fee cap ({D(str(config.PER_CLIENT_FEE_CAP_SHARE)) * 100:.0f}% of own qualifying-trade fees): {capped_n} of {len(rows)} reward(s) capped")
    # 2. allocation by completion time up to the cap
    paid, waiting = allocate(rows, cap)
    write_rows(ops.cdir / "waiting_list.csv", waiting, ["user_id", "tier", "tier_reached", "reward_usd", "last_qualifying_close", "allocation", "cumulative_usd"])
    # 3. the profit tripwire: rewards vs the completers' measured fee revenue, the cap, zero / missing revenue
    planned = sum(D(r["reward_usd"]) for r in paid)
    fee = fee_revenue(rows)
    ok, why, numbers = tripwire(planned, fee, cap, D(str(config.TRIPWIRE_MAX_REWARD_SHARE)))
    numbers.update({"date": stamp, "result": "pass" if ok else "refused", "reason": why, "completers": len(rows), "paid_rows": len(paid), "waiting": len(waiting), "fee_capped_rows": capped_n, "per_client_fee_cap": config.PER_CLIENT_FEE_CAP})
    (ops.cdir / "tripwire.json").write_text(json.dumps(numbers, indent=2) + "\n", encoding="utf-8")
    # finance.csv of the cycle, with the realised cover recorded on every row
    fin_fields = list(rows[0].keys()) if rows else ["user_id"]
    for extra in ("tripwire_rewards_usd", "tripwire_fee_revenue_usd", "realised_cover", "tripwire"):
        if extra not in fin_fields:
            fin_fields.append(extra)
    write_rows(ops.cdir / "finance.csv", [{**r, "tripwire_rewards_usd": numbers["rewards_usd"], "tripwire_fee_revenue_usd": numbers["fee_revenue_usd"] or "", "realised_cover": numbers["realised_cover"] or "", "tripwire": numbers["result"]} for r in rows], fin_fields)
    ops.log(f"payout tripwire {numbers['result']}: {why}")
    if not ok:
        ops.set_pause(f"payout tripwire: {why}")
        ops.log(f"PAYOUT STOPPED: tripwire refused - rewards ${planned:.2f}, fee revenue {numbers['fee_revenue_usd'] or 'NULL'}, cap ${cap:.2f}; PAUSE written, nothing posted")
        print(json.dumps(numbers, indent=2))
        sys.exit(4)
    # 4-5. post (or show)
    results = post_credits(ops, paid, cap, a.execute, f"Lot Rewards cycle {config.CYCLE_N} ({config.RULES_VERSION})")
    out = ops.cdir / f"payouts_{stamp}{'' if a.execute else '.dry-run'}.csv"
    write_rows(out, results, FIELDS)
    booked = [r for r in results if r["status"] in ("booked", "already_booked")]
    total = sum(D(r["reward_usd"]) for r in booked)
    summary = {"date": stamp, "execute": a.execute, "completers": len(rows), "paid_rows": len(paid), "waiting": len(waiting), "booked": len(booked), "total_booked_usd": f"{total:.2f}", "pool_cap_usd": f"{cap:.2f}", "fee_revenue_usd": numbers["fee_revenue_usd"], "realised_cover": numbers["realised_cover"], "tripwire": numbers["result"], "fee_capped_rows": capped_n, "failed": [r["user_id"] for r in results if r["status"] == "failed"], "out": str(out), "run_a": run_a.name, "run_b": run_b.name}
    print(json.dumps(summary, indent=2))
    ops.log(f"payout {'EXECUTED' if a.execute else 'dry-run'}: completers {len(rows)}, paid {len(paid)}, waiting {len(waiting)}, booked {len(booked)} = ${total:.2f} of ${cap:.2f}; fee revenue {numbers['fee_revenue_usd']}, realised cover {numbers['realised_cover'] or 'n/a'}")
    if a.execute and booked:
        capped_booked = sum(1 for r in booked if r.get("capped") == "y")
        st, res = growth_banner({"kind": "banner", "layout": "card", "title": "Lot Rewards — results", "body": f"Cycle {config.CYCLE_N} is complete: {len(booked)} client{'s' if len(booked) != 1 else ''} received a Lot Rewards credit, ${total:.0f} in total{f' ({capped_booked} capped at {D(str(config.PER_CLIENT_FEE_CAP_SHARE)) * 100:.0f}% of own trading fees, as published)' if capped_booked else ''}. Thank you for trading with Ezymex.", "ctaLabel": "The rules", "ctaUrl": f"/updates/{config.CLIENT_AREA_POST_ID}" if config.CLIENT_AREA_POST_ID else config.PUBLIC_RULES_URL, "imageUrl": None, "tone": "up", "placement": "dashboard", "countries": [], "kyc": ["verified"], "accountTypes": [], "newUsersDays": None, "priority": 10, "dismissible": True, "active": True, "endsAt": None})
        ops.log(f"results banner: {st}")
    if any(r["status"] == "failed" for r in results):
        sys.exit(3)


if __name__ == "__main__":
    main()
