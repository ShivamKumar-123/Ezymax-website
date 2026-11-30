#!/usr/bin/env python3
"""The window's facts: who entered, how many qualifying lots each entrant closed, the ranking and the fee revenue
per tier. Read-only (psql exports + the Lot Rewards qualification), no money, no external writes.

    set -a; . ~/ezymex/.env.local; set +a
    python3 run_window.py export --data /tmp/cp/data
    python3 run_window.py run    --data /tmp/cp/data --now 2026-12-15T00:30:00Z --out /tmp/cp/out

`export` reads the trading, wallet, gateway and IB databases read-only through psql (no Python driver on the
server) and writes CSVs; `run` works from those CSVs only, so Finance can reproduce a ranking with the same inputs.

Entry (config.DEPOSIT_TIERS): a client's FIRST-EVER credited deposit, inside the window, decides the tier; an
earlier deposit of any size means the client cannot enter. Eligibility (config.ELIGIBILITY) is checked at entry
and again here, so an account that became ineligible is marked and never ranked.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import pathlib
import subprocess
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(1, str(HERE.parent / "lot_rewards"))
import comp_config as config  # noqa: E402
import rank as ranking  # noqa: E402
from qualify import Context, Deal, Totals, failing_rules, is_hedged, paused_days_from_equity, server_day, tier_for, weight_of  # noqa: E402
from revenue import deal_revenue  # noqa: E402
from run_cycle import load_instruments, ts  # noqa: E402  (the Lot Rewards exporter's instrument table)

UTC = timezone.utc


def config_hash() -> str:
    """sha256[:12] of the RULES part of comp_config.py (everything above the OPERATIONS marker, without the RULES_*
    lines): a rule change moves it, a date or a colour threshold does not."""
    lines = (HERE / "comp_config.py").read_text(encoding="utf-8").splitlines()
    rules = []
    for l in lines:
        if l.startswith("# ===== OPERATIONS"):
            break
        if not l.startswith("RULES_"):
            rules.append(l)
    while rules and not rules[-1].strip():
        rules.pop()
    return hashlib.sha256("\n".join(rules).encode("utf-8")).hexdigest()[:12]


CONFIG_HASH = config_hash()


# ------------------------------------------------------------------------------------------------------ export
def psql(url_env: str, sql: str, out: pathlib.Path) -> None:
    url = os.environ.get(url_env)
    if not url:
        sys.exit(f"export: {url_env} is not set (set -a; . ~/ezymex/.env.local; set +a)")
    r = subprocess.run(["psql", url, "-X", "-v", "ON_ERROR_STOP=1", "-c", f"\\copy ({sql}) TO '{out}' WITH (FORMAT csv, HEADER)"], capture_output=True, text=True)
    if r.returncode != 0:
        sys.exit(f"export: query for {out.name} failed:\n{r.stderr.replace(url, '<db-url>')}")


SQL_DEALS = """
select d.id as deal_id, d.login, a.user_id, a.group_code, a.cent, d.symbol, d.position_side as side,
       d.volume, d.open_time, d.time as close_time, d.commission, d.position_ticket,
       case when d.option is null then 'cfd' else 'option' end as instrument
from deals d join accounts a on a.login = d.login
where a.kind = 'live' and d.entry in ('out','out_by') and not d.reversed and not d.price_correction
  and d.time >= '{start}' and d.time < '{end_plus}'
  and d.open_time >= '{start}'::timestamptz - interval '{lookback} days'
order by d.login, d.time"""
SQL_ACCOUNTS = "select login, user_id, group_code, cent, kind, status from accounts where kind = 'live' order by login"
SQL_DEPOSITS = """
select user_id, amount_usd, credited_at from (
  select user_id, amount as amount_usd, credited_at from deposits where status = 'credited'
  union all select user_id, credit_amount, decided_at from manual_deposits where status = 'approved'
  union all select user_id, credited, credited_at from oxapay_invoices where credited is not null
) x where credited_at is not null and user_id is not null order by user_id, credited_at"""
SQL_BALANCES = """
with days as (select generate_series(date '{start}', date '{end}', interval '1 day')::date as day),
     live as (select login from accounts where kind = 'live')
select live.login, days.day,
       coalesce(sum(case when t.created_at < ((days.day::timestamp - interval '3 hours') at time zone 'UTC') then p.amount else 0 end), 0) as balance_at_rollover
from live cross join days
left join ledger_postings p on p.account_code = 'acct:' || live.login || ':balance'
left join ledger_txns t on t.id = p.txn_id
group by live.login, days.day order by live.login, days.day"""
SQL_MARKUPS = "select group_code, symbol, markup_points, min_spread_points from spread_markups order by group_code, symbol"
SQL_USERS = "select id as user_id, lower(email) as email, status, kyc_status, lower(country) as country from users order by id"
SQL_STAFF = "select lower(email) as email from staff where status = 'active' order by 1"
SQL_IB = "select user_id, parent_id, self_referral, abuse_cleared from members order by user_id"


def cmd_export(a: argparse.Namespace) -> None:
    data = pathlib.Path(a.data)
    data.mkdir(parents=True, exist_ok=True)
    start, end = a.window_start, a.window_end
    end_plus = (datetime.fromisoformat(end) + timedelta(days=1)).date().isoformat()
    psql("TRADING_DATABASE_URL", SQL_DEALS.format(start=start, end_plus=end_plus, lookback=a.lookback_days), data / "deals.raw.csv")
    psql("TRADING_DATABASE_URL", SQL_ACCOUNTS, data / "accounts.csv")
    psql("WALLET_DATABASE_URL", SQL_DEPOSITS, data / "deposits.csv")
    psql("TRADING_DATABASE_URL", SQL_BALANCES.format(start=start, end=end), data / "balances.csv")
    psql("DATABASE_URL", SQL_MARKUPS, data / "markups.csv")
    psql("GATEWAY_DATABASE_URL", SQL_USERS, data / "users.csv")
    psql("GATEWAY_DATABASE_URL", SQL_STAFF, data / "staff.csv")
    psql("IB_DATABASE_URL", SQL_IB, data / "ib_members.csv")
    (data / "export.json").write_text(json.dumps({"window_start": start, "window_end": end, "exported_at": datetime.now(UTC).isoformat(), "config_hash": CONFIG_HASH}, indent=2))
    for f in ("deals.raw.csv", "accounts.csv", "deposits.csv", "balances.csv", "markups.csv", "users.csv", "staff.csv", "ib_members.csv"):
        print(f"  {f:16} {sum(1 for _ in open(data / f, encoding='utf-8')) - 1:6} rows")


# ------------------------------------------------------------------------------------------------------ loading
def read(data: pathlib.Path, name: str) -> list[dict]:
    p = data / name
    if not p.exists():
        return []
    with open(p, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def eligibility(data: pathlib.Path) -> tuple[dict, set, dict, dict]:
    users = {int(r["user_id"]): r for r in read(data, "users.csv")}
    staff = {r["email"] for r in read(data, "staff.csv")}
    ib = {int(r["user_id"]): r for r in read(data, "ib_members.csv")}
    groups = defaultdict(list)
    for r in read(data, "accounts.csv"):
        if r.get("status") == "active":
            groups[int(r["user_id"])].append(r["group_code"])
    return users, staff, ib, groups


def eligible(uid: int, users: dict, staff: set, ib: dict, groups: dict) -> tuple[bool, str]:
    """The published eligibility, in a fixed order so support reads the first thing that failed."""
    e = config.ELIGIBILITY
    u = users.get(uid)
    if not u:
        return False, "unknown_client"
    if u.get("status") not in e["user_status"]:
        return False, "not_active"
    if u.get("kyc_status") not in e["kyc_status"]:
        return False, "kyc_not_verified"
    if e["exclude_staff_emails"] and (u.get("email") or "").lower() in staff:
        return False, "staff"
    m = ib.get(uid) or {}
    if e["exclude_ib_referred"] and (m.get("parent_id") or "").strip():
        return False, "ib_referred"
    if e["exclude_ib_self_referral"] and m.get("self_referral") and m.get("abuse_cleared") not in ("t", "true", "True", True):
        return False, "ib_self_referral"
    if (u.get("country") or "").lower() in {c.lower() for c in e["countries_excluded"]}:
        return False, "restricted_region"
    g = groups.get(uid) or []
    if not g:
        return False, "no_live_account"
    if all(x in e["groups_excluded"] for x in g):
        return False, "only_excluded_groups"
    return True, "eligible"


def first_deposits(data: pathlib.Path) -> dict[int, tuple[datetime, D]]:
    """user_id -> (credited_at, amount) of the earliest credited deposit ever."""
    out: dict[int, tuple[datetime, D]] = {}
    for r in read(data, "deposits.csv"):
        uid = int(r["user_id"])
        at = ts(r["credited_at"])
        amt = D(r["amount_usd"] or 0)
        if uid not in out or at < out[uid][0]:
            out[uid] = (at, amt)
    return out


def load_deals(data: pathlib.Path):
    inst = load_instruments()
    deals, comm, group = [], {}, {}
    for r in read(data, "deals.raw.csv"):
        if r["group_code"] in config.EXCLUDED_GROUPS:
            continue
        vol = D(r["volume"]) * (D("0.01") if r["cent"] in ("t", "true", "True", "1") else D("1"))
        i = inst.get(r["symbol"])
        asset_class = i.asset_class if i else "crypto"
        d = Deal(int(r["deal_id"]), int(r["login"]), int(r["user_id"]), r["symbol"], asset_class, r["side"], vol, ts(r["open_time"]), ts(r["close_time"]), r.get("instrument") or "cfd", int(r["position_ticket"]) if r.get("position_ticket") else None)
        deals.append(d)
        comm[d.deal_id] = D(r.get("commission") or 0)
        group[d.deal_id] = r["group_code"]
    return inst, deals, comm, group


def balances_by_user(data: pathlib.Path) -> dict:
    login_user = {int(r["login"]): int(r["user_id"]) for r in read(data, "accounts.csv")}
    out = defaultdict(dict)
    for r in read(data, "balances.csv"):
        u = login_user.get(int(r["login"]))
        if u is None:
            continue
        from datetime import date as _date

        out[u][_date.fromisoformat(r["day"])] = out[u].get(_date.fromisoformat(r["day"]), D("0")) + D(r["balance_at_rollover"])
    return out


def markups_of(data: pathlib.Path):
    rows = read(data, "markups.csv")
    if not rows:
        return None
    m = defaultdict(dict)
    for r in rows:
        m[r["group_code"]][r["symbol"]] = int(r["markup_points"])
    return m


# ------------------------------------------------------------------------------------------------------ the window
def evaluate(data: pathlib.Path, window_start: datetime, window_end: datetime, now: datetime, snapshots: dict | None = None, pseudonyms: dict[int, str] | None = None, rules: ranking.Rules | None = None, disqualified: set[int] | None = None) -> dict:
    """Every entrant of the window with their qualifying lots, fee revenue and rank, plus the per-tier totals."""
    inst, deals, comm, group = load_deals(data)
    users, staff, ib, groups = eligibility(data)
    firsts = first_deposits(data)
    balances = balances_by_user(data)
    markups = markups_of(data)
    pseudonyms = pseudonyms or {}
    rules = rules or ranking.DEFAULT
    disqualified = disqualified or set()
    by_user = defaultdict(list)
    for d in deals:
        by_user[d.user_id].append(d)

    rows, decisions = [], []
    for uid, (at, amt) in sorted(firsts.items()):
        tier = ranking.entry_tier(amt, at, window_start, window_end, rules)
        if tier is None:
            continue
        ok, reason = eligible(uid, users, staff, ib, groups)
        decisions.append({"user_id": uid, "deposit_tier": int(tier), "first_deposit_usd": f"{amt:.2f}", "credited_at": at.isoformat(), "eligible": "y" if ok else "n", "reason": reason})
        if not ok:
            continue
        band = tier_for(amt)
        eq = balances.get(uid, {})
        snap = (snapshots or {}).get(uid, {})
        merged = {**eq, **{d: v[0] for d, v in snap.items()}}
        paused = frozenset(x for x in paused_days_from_equity(merged, band) if x <= server_day(now))
        mine = by_user.get(uid, [])
        lots, trades, syms, fee, commission, markup, last_close = D("0"), 0, set(), D("0"), D("0"), D("0"), ""
        fee_all, raw_all = D("0"), D("0")
        for d in sorted(mine, key=lambda x: (x.close_time, x.deal_id)):
            ctx = Context(window_start, window_end, hedged=is_hedged(d, mine), paused_days=paused)
            fails = failing_rules(d, band, ctx)
            i = inst.get(d.symbol)
            rev = deal_revenue(i, group[d.deal_id], d.volume, comm[d.deal_id], markups) if i else None
            if "window" not in fails:
                raw_all += d.volume  # every executed deal of the entrant inside the window ...
                if rev:
                    fee_all += rev.fee  # ... and the fee revenue it generated: the tier's cover
            if fails:
                continue
            w = weight_of(d.symbol, d.asset_class, d.instrument)
            lots += (d.volume * w).quantize(D("0.0001"))
            trades += 1
            syms.add(d.symbol)
            last_close = d.close_time.isoformat()
            if rev:
                fee += rev.fee
                commission += rev.commission_usd
                markup += rev.markup_usd
        rows.append({
            "user_id": uid, "deposit_tier": int(tier), "first_deposit_usd": f"{amt:.2f}", "credited_at": at.isoformat(),
            "qualifying_lots": f"{lots:.4f}", "qualifying_trades": trades, "distinct_symbols": len(syms), "last_qualifying_close": last_close,
            "fee_revenue_usd": f"{fee_all:.2f}", "fee_revenue_qualifying_usd": f"{fee:.2f}", "commission_usd": f"{commission:.2f}", "markup_usd": f"{markup:.2f}",
            "raw_lots": f"{raw_all:.4f}", "paused_days": len(paused),
            "disqualified": "y" if uid in disqualified else "n",
            "state": "disqualified" if uid in disqualified else ("equity_paused" if paused else "active"),
            "pseudonym": pseudonyms.get(uid, ""), "config_hash": CONFIG_HASH, "rules_version": config.RULES_VERSION,
        })

    tiers = []
    ranked_all: dict[int, list[dict]] = {}
    for t in rules.deposit_tiers:
        mine = [r for r in rows if r["deposit_tier"] == int(t)]
        ranked = ranking.rank_tier(mine, rules)
        ranked_all[int(t)] = ranked
        fee = sum(D(r["fee_revenue_usd"]) for r in mine)
        commission = sum(D(r["commission_usd"]) for r in mine)
        markup = sum(D(r["markup_usd"]) for r in mine)
        qualified = [r for r in ranked if r["qualified"]]
        tiers.append({
            "depositUsd": int(t), "entrants": len(mine), "qualified": len(qualified),
            "feeRevenueUsd": float(fee), "commissionUsd": float(commission), "markupUsd": float(markup),
            "lotsTotal": float(sum(D(r["qualifying_lots"]) for r in mine)),
        })
    return {"rows": rows, "ranked": ranked_all, "tiers": tiers, "decisions": decisions, "configHash": CONFIG_HASH}


def write_csv(path: pathlib.Path, rows: list[dict], fields: list[str] | None = None) -> None:
    fields = fields or (list(rows[0].keys()) if rows else ["user_id"])
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def read_pseudonyms(path: pathlib.Path) -> dict[int, str]:
    """entrants.csv keeps each entrant's pseudonym ("Trader #n", assigned in entry order) so the public
    leaderboard shows the same name every day."""
    if not path.exists():
        return {}
    out = {}
    with open(path, encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if (r.get("user_id") or "").strip() and (r.get("pseudonym") or "").strip():
                out[int(r["user_id"])] = r["pseudonym"]
    return out


def assign_pseudonyms(rows: list[dict], existing: dict[int, str]) -> dict[int, str]:
    """A stable "Trader #n" per entrant, in entry order; existing ones never change."""
    out = dict(existing)
    used = {int(v.split("#")[-1]) for v in out.values() if v.split("#")[-1].isdigit()}
    nxt = (max(used) + 1) if used else 1
    for r in sorted(rows, key=lambda x: (x["credited_at"], int(x["user_id"]))):
        uid = int(r["user_id"])
        if uid not in out:
            out[uid] = f"Trader #{nxt}"
            nxt += 1
    return out


def read_disqualified(path: pathlib.Path | None) -> set[int]:
    """The owner's disqualifications (the runner writes the API's list beside the run, so a rerun from the CSVs
    reproduces the same ranking)."""
    if not path or not path.exists():
        return set()
    return {int(x) for x in json.loads(path.read_text(encoding="utf-8")) if str(x).strip().isdigit()}


def cmd_run(a: argparse.Namespace) -> None:
    data, out = pathlib.Path(a.data), pathlib.Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    now = ts(a.now) if a.now else datetime.now(UTC)
    ws, we = ts(a.window_start or config.WINDOW_START), ts(a.window_end or config.WINDOW_END)
    snaps = {}
    snap_path = pathlib.Path(a.snapshots) if a.snapshots else (data / "equity_snapshots.csv")
    if snap_path.exists():
        from snapshot_equity import read_snapshots

        for day, users in read_snapshots(snap_path).items():
            for u, v in users.items():
                snaps.setdefault(u, {})[day] = v
    existing = read_pseudonyms(pathlib.Path(a.entrants)) if a.entrants else {}
    rules = ranking.Rules.of(json.loads(pathlib.Path(a.window).read_text(encoding="utf-8"))) if a.window else ranking.DEFAULT
    dq = read_disqualified(pathlib.Path(a.disqualified) if a.disqualified else None)
    first_pass = evaluate(data, ws, we, now, snaps, existing, rules, dq)
    names = assign_pseudonyms(first_pass["rows"], existing)
    res = evaluate(data, ws, we, now, snaps, names, rules, dq)
    rows = res["rows"]
    write_csv(out / "entrants.csv", rows, ["user_id", "deposit_tier", "first_deposit_usd", "credited_at", "qualifying_lots", "qualifying_trades", "distinct_symbols", "raw_lots", "last_qualifying_close", "fee_revenue_usd", "fee_revenue_qualifying_usd", "commission_usd", "markup_usd", "state", "disqualified", "pseudonym", "config_hash", "rules_version"])
    write_csv(out / "entry_decisions.csv", res["decisions"], ["user_id", "deposit_tier", "first_deposit_usd", "credited_at", "eligible", "reason"])
    ranked_rows = []
    for t, ranked in res["ranked"].items():
        for r in ranked:
            ranked_rows.append({"deposit_tier": t, "rank": r["rank"] or "", "user_id": r["user_id"], "pseudonym": r.get("pseudonym", ""), "qualifying_lots": r["qualifying_lots"], "qualifying_trades": r["qualifying_trades"], "raw_lots": r.get("raw_lots", ""), "qualified": "y" if r["qualified"] else "n", "state": r.get("state", "active"), "first_deposit_usd": r.get("first_deposit_usd", ""), "credited_at": r.get("credited_at", ""), "fee_revenue_usd": r.get("fee_revenue_usd", ""), "last_qualifying_close": r.get("last_qualifying_close", "")})
    write_csv(out / "ranking.csv", ranked_rows, ["deposit_tier", "rank", "user_id", "pseudonym", "qualifying_lots", "qualifying_trades", "raw_lots", "qualified", "state", "first_deposit_usd", "credited_at", "fee_revenue_usd", "last_qualifying_close"])
    leaderboard = {str(int(t)): ranking.leaderboard(res["ranked"][int(t)], names) for t in rules.deposit_tiers}
    summary = {"now": now.isoformat(), "window": {"start": ws.isoformat(), "end": we.isoformat(), "n": config.WINDOW_N}, "entrants": len(rows), "tiers": res["tiers"], "leaderboard": leaderboard, "configHash": CONFIG_HASH, "rulesVersion": config.RULES_VERSION}
    (out / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in summary.items() if k != "leaderboard"}, indent=2))


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("export")
    e.add_argument("--data", required=True)
    e.add_argument("--window-start", default=None)
    e.add_argument("--window-end", default=None)
    e.add_argument("--lookback-days", type=int, default=30)
    e.set_defaults(fn=lambda a: cmd_export(_dates(a)))
    r = sub.add_parser("run")
    r.add_argument("--data", required=True)
    r.add_argument("--out", required=True)
    r.add_argument("--now")
    r.add_argument("--window-start")
    r.add_argument("--window-end")
    r.add_argument("--entrants", help="the window's entrants.csv (keeps pseudonyms stable)")
    r.add_argument("--window", help="window.json: the published numbers of the window being run")
    r.add_argument("--disqualified", help="JSON list of disqualified user ids (the owner's, from the Back Office)")
    r.add_argument("--snapshots")
    r.set_defaults(fn=cmd_run)
    a = p.parse_args(argv)
    a.fn(a)


def _dates(a: argparse.Namespace) -> argparse.Namespace:
    a.window_start = a.window_start or ts(config.WINDOW_START).date().isoformat()
    a.window_end = a.window_end or ts(config.WINDOW_END).date().isoformat()
    return a


if __name__ == "__main__":
    main()
