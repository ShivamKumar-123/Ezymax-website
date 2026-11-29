#!/usr/bin/env python3
"""What each rule alone costs: rule x tier -> clients affected, qualifying lots removed, completions changed.

    python3 lever_impact.py --run /tmp/lr/out            # reads deals.csv + clients.csv, writes lever_impact.csv

For every deal the runner records every rule it fails (`fails`, in the published order). A deal "would qualify with
rule R off" when R is the only rule it fails; that is the volume R alone removes. Completions are re-evaluated per
client with that one rule disabled and every other rule held, so the table answers "what does this lever cost us in
winners", not "what does the stack cost". The two ladder rules (min_trades, min_symbols) act on the client's totals
and are switched off in `tier_reached` instead.

Regenerate and review this table after any rule change and before each cycle's rules are published (README).
"""

from __future__ import annotations

import argparse
import csv
import pathlib
import sys
from collections import defaultdict
from decimal import Decimal as D

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from config import LADDER_RULES, REASONS  # noqa: E402
from qualify import Totals, tier_reached  # noqa: E402

RULES = tuple(REASONS) + tuple(LADDER_RULES)
TIER_ORDER = ["$100", "$500", "$2,000", "$5,000+", "below $100"]


def client_state(deals: list[dict], off: set[str] | str | None) -> Totals:
    """Totals of one client counting every deal whose failed rules are all in `off` (None = only clean deals)."""
    off = {off} if isinstance(off, str) else (off or set())
    lots, trades, syms = D("0"), 0, set()
    for d in deals:
        fails = set(filter(None, d["fails"].split(";")))
        if fails - off:
            continue
        q = D(d["qualifying_lots"]) if not fails else D(d["raw_lots"]) * (D(d["weight"]) if "instrument" not in fails else D("1"))
        lots += q
        trades += 1
        syms.add(d["symbol"])
    return Totals(lots, trades, len(syms))


def reached(deals: list[dict], off: str | None = None, **flags) -> int | None:
    """The tier with rule `off` disabled: tiers 3-4 judged on deals failing nothing but `off`, tiers 1-2 on deals
    failing nothing but `off` and the hedge exclusion (which does not apply there)."""
    extra = {off} if off else set()
    return tier_reached(client_state(deals, extra), client_state(deals, extra | {"hedged"}), **flags)


def impact(deals: list[dict], clients: list[dict]) -> list[dict]:
    by_user = defaultdict(list)
    for d in deals:
        by_user[d["user_id"]].append(d)
    rows = []
    tiers = sorted({c["tier"] for c in clients}, key=lambda t: TIER_ORDER.index(t) if t in TIER_ORDER else 99)
    for rule in RULES:
        for tier in tiers + ["all"]:
            cs = [c for c in clients if tier == "all" or c["tier"] == tier]
            affected, removed, changed, detail = 0, D("0"), 0, []
            for c in cs:
                ds = by_user.get(c["user_id"], [])
                base = reached(ds)
                if rule in LADDER_RULES:
                    alt = reached(ds, require_trades=(rule != "min_trades"), require_symbols=(rule != "min_symbols"))
                    hit = alt != base
                    lost = D("0")
                elif rule == "hedged":
                    # the guard applies at tiers 3-4 only; "off" switches it off there too
                    only = [d for d in ds if set(filter(None, d["fails"].split(";"))) == {"hedged"}]
                    hit = any("hedged" in d["fails"].split(";") for d in ds)
                    lost = sum((D(d["raw_lots"]) * D(d["weight"]) for d in only), D("0"))
                    alt = reached(ds, require_hedge=False)
                else:
                    only = [d for d in ds if set(filter(None, d["fails"].split(";"))) == {rule}]
                    hit = any(rule in d["fails"].split(";") for d in ds)
                    lost = sum((D(d["raw_lots"]) * (D(d["weight"]) if rule != "instrument" else D("1")) for d in only), D("0"))
                    alt = reached(ds, rule)
                if hit:
                    affected += 1
                removed += lost
                if alt != base:
                    changed += 1
                    detail.append(f"{c['user_id']}:{base or 0}->{alt or 0}")
            rows.append({"rule": rule, "tier": tier, "clients": len(cs), "clients_affected": affected, "qualifying_lots_removed": f"{removed:.2f}", "completions_changed": changed, "detail": " ".join(detail)})
    return rows


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--run", required=True, help="a run_cycle.py output folder (deals.csv + clients.csv), or a calibration stem via --stem")
    p.add_argument("--stem", default="", help="fixture stem, e.g. calibration_2026-11-08 (reads <stem>.deals.csv / <stem>.clients.csv)")
    p.add_argument("--out", help="CSV path (default: <run>/lever_impact.csv)")
    a = p.parse_args(argv)
    run = pathlib.Path(a.run)
    pre = f"{a.stem}." if a.stem else ""
    with open(run / f"{pre}deals.csv", encoding="utf-8") as f:
        deals = list(csv.DictReader(f))
    with open(run / f"{pre}clients.csv", encoding="utf-8") as f:
        clients = list(csv.DictReader(f))
    if deals and "fails" not in deals[0]:
        sys.exit("deals.csv has no `fails` column: re-run run_cycle.py (>= commit 3943ef80+1) before measuring impact")
    rows = impact(deals, clients)
    out = pathlib.Path(a.out) if a.out else run / f"{pre}lever_impact.csv"
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    print(f"{'rule':13} {'tier':10} {'clients':>7} {'affected':>8} {'lots removed':>12} {'completions changed':>19}  detail")
    for r in rows:
        if r["tier"] == "all" or int(r["clients_affected"]) or int(r["completions_changed"]):
            print(f"{r['rule']:13} {r['tier']:10} {r['clients']:>7} {r['clients_affected']:>8} {r['qualifying_lots_removed']:>12} {r['completions_changed']:>19}  {r['detail']}")
    print(f"\nwritten {out}")


if __name__ == "__main__":
    main()
