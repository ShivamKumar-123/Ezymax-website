#!/usr/bin/env python3
"""Why the funded clients with no qualifying volume are dormant. Read-only; one segment per client.

    set -a; . ~/ezymex/.env.local; set +a
    python3 dormant.py export  --data /tmp/lr/dormant
    python3 dormant.py segment --data /tmp/lr/dormant --clients <run>/clients.csv --deals <run>/deals.csv --now 2026-11-29T23:59:59Z --out /tmp/lr/dormant/dormant.csv

`export` pulls, through psql, what the segments need from the gateway (KYC, country, referral), the wallet (credited
deposits by date, wallet balance) and the trading engine (every closed deal ever, live-account balances, groups).
`segment` takes a run's clients.csv (which clients had 0 qualifying lots on either basis) and deals.csv (why their
window deals did not qualify) and writes dormant.csv plus the segment counts. Segments, in the order they are
tested:

    never_traded        no closed deal ever
    parked              balance (wallet + live accounts) under $10, or only copy / PAMM / MAM / prop accounts
    stopped_after_loss  last trade over 30 days ago and cumulative closed P&L <= -50% of lifetime deposits
    stopped_other       last trade over 30 days ago, P&L better than that
    recently_active     a deal in the last 30 days but none qualifying; the dominant exclusion reason is named

`parked` is tested before the two `stopped_*` segments so that a client with nothing left to trade is not mistaken
for one who chose to stop; the brief lists it last, but a parked client cannot be anything else.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import pathlib
import subprocess
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from config import EXCLUDED_GROUPS  # noqa: E402

UTC = timezone.utc
FIELDS = ["user_id", "tier", "lifetime_deposits_usd", "first_deposit_at", "last_deposit_at", "first_trade_at", "last_trade_at", "raw_lots_lifetime", "raw_lots_last_90d", "cumulative_closed_pnl_usd", "pnl_pct_of_deposits", "balance_now_usd", "kyc_status", "country", "referral_code_present", "account_groups", "days_since_last_trade", "segment", "dominant_reason"]
SEGMENTS = ("never_traded", "parked", "stopped_after_loss", "stopped_other", "recently_active")


# ------------------------------------------------------------------------------------------------ export
def psql(url_env: str, sql: str, out: pathlib.Path) -> None:
    url = os.environ.get(url_env)
    if not url:
        sys.exit(f"export: {url_env} is not set (set -a; . ~/ezymex/.env.local; set +a)")
    r = subprocess.run(["psql", url, "-X", "-v", "ON_ERROR_STOP=1", "-c", f"\\copy ({sql}) TO '{out}' WITH (FORMAT csv, HEADER)"], capture_output=True, text=True)
    if r.returncode != 0:
        sys.exit(f"export: {out.name} failed:\n{r.stderr.replace(url, '<db-url>')}")


SQL_USERS = "select id as user_id, kyc_status, country, (referred_by is not null or coalesce(referred_code_raw, '') <> '') as referral_code_present, created_at from users order by id"
SQL_DEPOSITS = """
select user_id, sum(amount_usd) as lifetime_deposits_usd, min(credited_at) as first_deposit_at, max(credited_at) as last_deposit_at from (
  select user_id, amount as amount_usd, credited_at from deposits where status = 'credited'
  union all select user_id, credit_amount, decided_at from manual_deposits where status = 'approved'
  union all select user_id, credited, credited_at from oxapay_invoices where credited is not null
) x group by user_id order by user_id"""
SQL_WALLET = "select user_id, sum(available + locked) as wallet_usd from wallet_balances group by user_id order by user_id"
SQL_TRADING = """
with d as (
  select a.user_id, a.login, a.group_code, a.cent, d.volume * case when a.cent then 0.01 else 1 end as lots, d.time, d.profit + d.swap - d.commission as net
  from deals d join accounts a on a.login = d.login
  where d.entry in ('out','out_by') and not d.reversed and not d.price_correction and a.kind = 'live'
)
select u.user_id,
       (select min(time) from d where d.user_id = u.user_id) as first_trade_at,
       (select max(time) from d where d.user_id = u.user_id) as last_trade_at,
       coalesce((select sum(lots) from d where d.user_id = u.user_id), 0) as raw_lots_lifetime,
       coalesce((select sum(lots) from d where d.user_id = u.user_id and d.time > now() - interval '90 days'), 0) as raw_lots_last_90d,
       coalesce((select sum(net) from d where d.user_id = u.user_id), 0) as cumulative_closed_pnl_usd,
       coalesce((select sum(balance + credit) from accounts a where a.user_id = u.user_id and a.kind = 'live' and a.status = 'active'), 0) as accounts_usd,
       (select string_agg(distinct a.group_code, ';' order by a.group_code) from accounts a where a.user_id = u.user_id and a.kind = 'live') as account_groups
from (select distinct user_id from accounts where kind = 'live') u order by u.user_id"""


def cmd_export(a):
    data = pathlib.Path(a.data)
    data.mkdir(parents=True, exist_ok=True)
    psql("GATEWAY_DATABASE_URL", SQL_USERS, data / "users.csv")
    psql("WALLET_DATABASE_URL", SQL_DEPOSITS, data / "deposits_by_user.csv")
    psql("WALLET_DATABASE_URL", SQL_WALLET, data / "wallet.csv")
    psql("TRADING_DATABASE_URL", SQL_TRADING, data / "trading_by_user.csv")
    for f in ("users.csv", "deposits_by_user.csv", "wallet.csv", "trading_by_user.csv"):
        with open(data / f, encoding="utf-8") as fh:
            print(f"  {f:22} {sum(1 for _ in fh) - 1:6} rows")


# ------------------------------------------------------------------------------------------------ pure
def ts(s: str) -> datetime | None:
    if not s:
        return None
    s = s.strip().replace(" ", "T")
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    if "+" not in s[10:] and "-" not in s[10:]:
        s += "+00:00"
    return datetime.fromisoformat(s).astimezone(UTC)


def dominant_reason(window_deals: list[dict]) -> str:
    """The exclusion reason that explains most of a recently-active client's window deals, by raw lots; "crypto-only"
    when every deal was on an excluded instrument."""
    if not window_deals:
        return "no_window_deals"
    if all("instrument" in d["fails"].split(";") and d["fails"].split(";")[0] in ("instrument",) for d in window_deals):
        return "crypto-only"
    by = Counter()
    for d in window_deals:
        first = d["fails"].split(";")[0] if d["fails"] else ""
        if first:
            by[first] += D(d["raw_lots"])
    if not by:
        return "none"
    reason, _ = by.most_common(1)[0]
    return {"hold": "short_holds", "size": "sub_band_sizes", "instrument": "excluded_instruments", "hedged": "hedged", "window": "outside_window", "equity_floor": "equity_floor"}.get(reason, reason)


def segment_of(r: dict, now: datetime) -> str:
    """One segment per client, in the documented order."""
    if not r["last_trade_at"]:
        return "never_traded"
    groups = [g for g in (r["account_groups"] or "").split(";") if g]
    if D(r["balance_now_usd"] or 0) < 10 or (groups and all(g in EXCLUDED_GROUPS for g in groups)):
        return "parked"
    days = (now - ts(r["last_trade_at"])).days
    if days > 30:
        dep = D(r["lifetime_deposits_usd"] or 0)
        pnl = D(r["cumulative_closed_pnl_usd"] or 0)
        return "stopped_after_loss" if dep > 0 and pnl <= -(dep / 2) else "stopped_other"
    return "recently_active"


# ------------------------------------------------------------------------------------------------ segment
def read(path: pathlib.Path) -> list[dict]:
    with open(path, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def cmd_segment(a):
    data = pathlib.Path(a.data)
    now = ts(a.now) if a.now else datetime.now(UTC)
    users = {r["user_id"]: r for r in read(data / "users.csv")}
    deposits = {r["user_id"]: r for r in read(data / "deposits_by_user.csv")}
    wallet = {r["user_id"]: D(r["wallet_usd"]) for r in read(data / "wallet.csv")}
    trading = {r["user_id"]: r for r in read(data / "trading_by_user.csv")}
    clients = [c for c in read(pathlib.Path(a.clients)) if c["tier"] != "below $100" and D(c["qualifying_lots"]) == 0 and D(c.get("qualifying_lots_t12", "0")) == 0]
    deals = read(pathlib.Path(a.deals)) if a.deals else []
    rows = []
    for c in clients:
        uid = c["user_id"]
        u, dep, tr = users.get(uid, {}), deposits.get(uid, {}), trading.get(uid, {})
        life = D(dep.get("lifetime_deposits_usd") or 0)
        pnl = D(tr.get("cumulative_closed_pnl_usd") or 0)
        bal = wallet.get(uid, D("0")) + D(tr.get("accounts_usd") or 0)
        last = ts(tr.get("last_trade_at") or "")
        r = {
            "user_id": uid, "tier": c["tier"], "lifetime_deposits_usd": f"{life:.2f}", "first_deposit_at": (dep.get("first_deposit_at") or "")[:10], "last_deposit_at": (dep.get("last_deposit_at") or "")[:10],
            "first_trade_at": (tr.get("first_trade_at") or "")[:10], "last_trade_at": (tr.get("last_trade_at") or "")[:10],
            "raw_lots_lifetime": f"{D(tr.get('raw_lots_lifetime') or 0):.2f}", "raw_lots_last_90d": f"{D(tr.get('raw_lots_last_90d') or 0):.2f}",
            "cumulative_closed_pnl_usd": f"{pnl:.2f}", "pnl_pct_of_deposits": f"{(pnl / life * 100):.1f}" if life else "", "balance_now_usd": f"{bal:.2f}",
            "kyc_status": u.get("kyc_status", ""), "country": u.get("country", ""), "referral_code_present": u.get("referral_code_present", ""), "account_groups": tr.get("account_groups") or "",
            "days_since_last_trade": (now - last).days if last else "",
        }
        r["segment"] = segment_of(r, now)
        r["dominant_reason"] = dominant_reason([d for d in deals if d["user_id"] == uid]) if r["segment"] == "recently_active" else ""
        rows.append(r)
    rows.sort(key=lambda r: (SEGMENTS.index(r["segment"]), r["user_id"]))
    out = pathlib.Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)
    counts = {s: sum(1 for r in rows if r["segment"] == s) for s in SEGMENTS}
    reasons = {s: dict(Counter(r["dominant_reason"] for r in rows if r["segment"] == s and r["dominant_reason"])) for s in SEGMENTS}
    print(json.dumps({"now": now.isoformat(), "dormant_clients": len(rows), "segments": counts, "dominant_reasons": reasons, "written": str(out)}, indent=2))


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("export")
    e.add_argument("--data", required=True)
    e.set_defaults(fn=cmd_export)
    s = sub.add_parser("segment")
    s.add_argument("--data", required=True)
    s.add_argument("--clients", required=True, help="a run's clients.csv (the cycle window)")
    s.add_argument("--deals", help="the same run's deals.csv (dominant exclusion reason)")
    s.add_argument("--now", help="ISO instant 'as of' (default: now)")
    s.add_argument("--out", required=True)
    s.set_defaults(fn=cmd_segment)
    a = p.parse_args(argv)
    a.fn(a)


if __name__ == "__main__":
    main()
