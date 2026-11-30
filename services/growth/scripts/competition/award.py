#!/usr/bin/env python3
"""The day-after-window award run: two independent runs must agree, then the published gate decides per tier, and
only the cash alternative moves money (idempotent wallet credits). Physical prizes are never fulfilled by
software: they are reported as `pending` and the owner marks them dispatched in the Back Office.

    python3 award.py --ops /home/ezymex/competition                 # dry run (default): the decision table only
    python3 award.py --ops ... --execute                             # from daily.py on WINDOW END + 1

Safety rails, in order:
  1. two fresh exports -> two runs -> the two ranking.csv must match byte for byte, else PAUSE and exit 2;
  2. the published gate per tier (rank.gate_for): fewer than the minimum qualified entrants -> rolled (nothing
     awarded); fee revenue >= 2.0x the tier's prize cost -> the prizes; otherwise the published cash alternative;
     a prize without a cost on file can only be the cash alternative;
  3. code-level ceiling: the cash of a tier can never exceed CASH_SHARE of that tier's measured fee revenue;
  4. every cash credit carries the idempotency key growth:competition:<user_id>:<window start date>; a booked key
     is skipped; any non-2xx -> stop, PAUSE, exit 3;
  5. only --execute moves money; winners.csv (real ids) and winners-anon.csv (pseudonyms) are written either way.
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

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(1, str(HERE.parent / "lot_rewards"))
import comp_config as config  # noqa: E402
import rank as ranking  # noqa: E402
from comp_ops import External, Ops, competition_get, sh, ts, wallet_credit, wallet_lookup  # noqa: E402
from comp_ops import Window  # noqa: E402

UTC = timezone.utc
FIELDS = ["window", "deposit_tier", "position", "user_id", "pseudonym", "qualifying_lots", "prize_name", "award_kind", "cash_usd", "gate", "idempotency_key", "status", "http", "detail", "wallet_txn", "replayed", "posted_at", "rules_version"]
ANON_FIELDS = ["window", "deposit_tier", "position", "pseudonym", "qualifying_lots", "prize_name", "award_kind", "cash_usd", "gate"]


def key_for(user_id: int | str, start_date: str) -> str:
    return f"growth:competition:{int(user_id)}:{start_date}"


def fresh_run(ops: Ops, tag: str, now: datetime) -> pathlib.Path:
    d = ops.run_dir(now.date(), tag)
    data = d / "data"
    sh(["run_window.py", "export", "--data", str(data)])
    if ops.snapshots.exists():
        (data / "equity_snapshots.csv").write_bytes(ops.snapshots.read_bytes())
    dq = ops.wdir / "disqualified.json"
    sh(["run_window.py", "run", "--data", str(data), "--out", str(d), "--now", now.isoformat(), "--entrants", str(ops.entrants), "--window", str(ops.window_file), *(["--disqualified", str(dq)] if dq.exists() else [])])
    return d


def prizes_of(api: dict | None, tier: int) -> list[dict]:
    """The live window's prize set for one tier, active rows only (an inactive row is not awarded)."""
    return ranking.active_prizes([p for p in ((api or {}).get("prizes") or []) if int(p.get("depositTier", 0)) == int(tier)])


def decide(summary: dict, ranked_rows: list[dict], api: dict | None, rules: ranking.Rules | None = None) -> tuple[list[dict], list[dict]]:
    """(award rows, per-tier decisions) from one run's ranking and the owner's prize table."""
    awards, decisions = [], []
    rules = rules or ranking.DEFAULT
    by_tier: dict[int, list[dict]] = {}
    for r in ranked_rows:
        by_tier.setdefault(int(r["deposit_tier"]), []).append({**r, "rank": int(r["rank"]) if str(r.get("rank") or "").strip() else None, "qualified": r.get("qualified") == "y", "user_id": int(r["user_id"])})
    for t in (int(x) for x in rules.deposit_tiers):
        tier_row = next((x for x in summary["tiers"] if int(x["depositUsd"]) == t), {"feeRevenueUsd": 0, "entrants": 0, "qualified": 0})
        fee = D(str(tier_row.get("feeRevenueUsd") or 0))
        prize_rows = prizes_of(api, t)
        ranked = by_tier.get(t, [])
        gate, why, rows = ranking.awards_for_tier(ranked, prize_rows, fee, rules)
        cost, known = ranking.prize_cost(prize_rows)
        cash_total = sum(r["cash_usd"] for r in rows)
        ceiling = (fee * rules.cash_share).quantize(D("0.01"))
        if cash_total > ceiling:  # the code-level ceiling, independent of the share table
            raise RuntimeError(f"tier {t}: cash {cash_total} exceeds the published share {ceiling} of fee revenue {fee}")
        decisions.append({"depositUsd": t, "entrants": tier_row.get("entrants", 0), "qualified": tier_row.get("qualified", 0), "feeRevenueUsd": float(fee), "prizeCostUsd": float(cost) if cost is not None else None, "prizeCostKnown": known, "cover": float(ranking.cover(fee, cost)) if ranking.cover(fee, cost) is not None else None, "gate": gate, "gateFinal": True, "why": why, "cashUsd": float(cash_total), "minEntrants": rules.min_qualified})
        for r in rows:
            awards.append({**r, "deposit_tier": t, "gate": gate})
    return awards, decisions


def post_cash(ops: Ops, rows: list[dict], start_date: str, execute: bool, note: str) -> list[dict]:
    """One idempotent wallet credit per cash award."""
    results = []
    for r in rows:
        amt = D(str(r["cash_usd"])).quantize(D("0.01"))
        row = {**r, "idempotency_key": "", "status": "", "http": "", "detail": "", "wallet_txn": "", "replayed": "n", "posted_at": ""}
        if r["award_kind"] != "cash" or amt <= 0:
            row["status"] = "no_cash"
            results.append(row)
            continue
        key = key_for(r["user_id"], start_date)
        row["idempotency_key"] = key
        if not execute:
            row["status"] = "dry_run"
            results.append(row)
            continue
        st, found = wallet_lookup(key)
        if st == 200 and found and found.get("txn_id") is not None:
            row.update(status="already_booked", http=str(st), detail=f"key found before posting: txn {found.get('txn_id')}", wallet_txn=str(found.get("txn_id") or ""), replayed="y")
            results.append(row)
            continue
        st, res = wallet_credit(int(r["user_id"]), f"{amt:.2f}", key, note)
        row["http"] = str(st)
        if 200 <= st < 300 and res.get("replayed"):
            row.update(status="already_booked", detail=f"replayed txn {res.get('txn_id')}", wallet_txn=str(res.get("txn_id") or ""), replayed="y")
        elif 200 <= st < 300:
            row.update(status="booked", posted_at=datetime.now(UTC).isoformat(timespec="seconds"), detail=f"txn {res.get('txn_id')}", wallet_txn=str(res.get("txn_id") or ""))
        elif st == 409:
            row.update(status="already_booked", detail="409 " + str(res)[:160])
        else:
            row.update(status="failed", detail=str(res)[:200])
            results.append(row)
            ops.set_pause(f"award: wallet returned {st} for user {r['user_id']}")
            ops.log(f"AWARD STOPPED: wallet returned {st} for user {r['user_id']}; PAUSE written")
            return results
        results.append(row)
    return results


def write_rows(path: pathlib.Path, rows: list[dict], fields: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--ops", required=True)
    p.add_argument("--execute", action="store_true")
    p.add_argument("--now")
    p.add_argument("--single-run", action="store_true", help="rehearsal only: skip the double-run match")
    a = p.parse_args(argv)
    ops = Ops(pathlib.Path(a.ops))
    now = ts(a.now) if a.now else datetime.now(UTC)
    if ops.paused():
        ops.log("award: PAUSE present, nothing done")
        sys.exit(0)
    w = ops.window
    start_date = w.start_day().isoformat()

    run_a = fresh_run(ops, "awardA", now)
    if not a.single_run:
        run_b = fresh_run(ops, "awardB", now)
        if not filecmp.cmp(run_a / "ranking.csv", run_b / "ranking.csv", shallow=False):
            ops.set_pause("award: the two ranking.csv runs differ")
            ops.log(f"AWARD STOPPED: ranking.csv mismatch between {run_a.name} and {run_b.name}; PAUSE written")
            sys.exit(2)
    summary = json.loads((run_a / "summary.json").read_text(encoding="utf-8"))
    with open(run_a / "ranking.csv", encoding="utf-8") as f:
        ranked_rows = list(csv.DictReader(f))
    api = competition_get()
    rules = ranking.Rules.of(w.api_window())
    try:
        awards, decisions = decide(summary, ranked_rows, api, rules)
    except RuntimeError as e:
        ops.set_pause(f"award: {e}")
        ops.log(f"AWARD STOPPED: {e}; PAUSE written")
        sys.exit(4)
    names = {int(r["user_id"]): r.get("pseudonym") or "" for r in ranked_rows}
    rows = [{**r, "window": w.n, "pseudonym": names.get(int(r["user_id"]), ""), "qualifying_lots": f"{D(str(r['lots'])):.4f}", "cash_usd": f"{D(str(r['cash_usd'])):.2f}", "rules_version": config.RULES_VERSION} for r in awards]
    results = post_cash(ops, rows, start_date, a.execute and config.PAYOUT_MODE == "auto", f"Trading Competition window {w.n} — cash alternative ({config.RULES_VERSION})")
    stamp = now.date().isoformat()
    write_rows(ops.wdir / f"awards_{stamp}{'' if a.execute else '.dry-run'}.csv", results, FIELDS)
    write_rows(ops.winners, results, FIELDS)
    write_rows(ops.wdir / "winners-anon.csv", results, ANON_FIELDS)
    (ops.wdir / "gate.json").write_text(json.dumps({"window": w.n, "date": stamp, "tiers": decisions}, indent=2) + "\n", encoding="utf-8")
    booked = [r for r in results if r["status"] in ("booked", "already_booked")]
    cash_total = sum(D(r["cash_usd"]) for r in booked)
    out = {"window": w.n, "execute": a.execute, "awards": len(results), "prizes_pending": sum(1 for r in results if r["award_kind"] == "prize"), "cash_rows": sum(1 for r in results if r["award_kind"] == "cash"), "booked": len(booked), "cash_booked_usd": f"{cash_total:.2f}", "gates": {str(d["depositUsd"]): d["gate"] for d in decisions}, "failed": [r["user_id"] for r in results if r["status"] == "failed"]}
    print(json.dumps(out, indent=2))
    ops.log(f"award {'EXECUTED' if a.execute else 'dry-run'}: " + ", ".join(f"tier ${d['depositUsd']} {d['gate']} ({d['why']})" for d in decisions) + f" | cash booked ${cash_total:.2f} | physical pending {out['prizes_pending']}")
    if any(r["status"] == "failed" for r in results):
        sys.exit(3)


if __name__ == "__main__":
    main()
