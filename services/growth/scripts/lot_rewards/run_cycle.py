#!/usr/bin/env python3
"""Lot Rewards, cycle 1, by hand: export the facts, qualify every deal, write what Finance and the mailer need.

    # on the VPS, as ezymex, with the service env loaded (DB URLs are read from the environment, never printed)
    set -a; . ~/ezymex/.env.local; set +a
    cd ~/ezymex/services/growth/scripts/lot_rewards
    python3 run_cycle.py export   --window-start 2026-11-08 --window-end 2026-11-29 --data /tmp/lr/data
    python3 run_cycle.py run      --data /tmp/lr/data --optins optins.csv --now 2026-11-29T00:00:00Z --out /tmp/lr/out
    python3 run_cycle.py calibrate --data /tmp/lr/data --out /tmp/lr/cal        # the acceptance test (README)

`export` reads three databases read-only through `psql` (no Python DB driver is installed on the server) and writes
CSVs; `run` and `calibrate` work from those CSVs only, so they can be re-run anywhere, by Finance, with the same
inputs. Nothing writes to the engine or the wallet (R6).

Data model limits of Phase A, stated plainly:
- Equity at rollover comes from `equity_snapshots.csv` (snapshot_equity.py: the engine's equity - balance + credit
  + floating - recorded at 00:00 server time) for every day that has a row; a day without one falls back to the
  ledger balance of the client's live accounts at that instant, which ignores the floating P&L of open positions
  and so treats a client with an open loss more kindly than the rule says, never more harshly. clients.csv says
  which source decided each paused day (`equity_source`).
- Hedging is inferred from closed deals (opposite side, same symbol, same login, overlapping in time); the engine's
  position ticket is used only to keep the two closes of one partially closed position from hedging each other.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import pathlib
import statistics
import subprocess
import sys
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal as D

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import config  # noqa: E402
from qualify import Context, Deal, SizeBand, Totals, failing_rules, hold_seconds, is_hedged, next_tier, paused_days_from_equity, server_day, tier_for, tier_reached, weight_of, window_for  # noqa: E402
from revenue import Instrument, deal_revenue  # noqa: E402

HERE = pathlib.Path(__file__).resolve().parent
# config/instruments.json and config/trading-specs.json: the repo root (services/growth/scripts/lot_rewards -> 4 up),
# or a `config/` folder beside the script when it runs from a copy, or LOT_REWARDS_REPO
REPO = next((p for p in (pathlib.Path(os.environ.get("LOT_REWARDS_REPO", "/nonexistent")), HERE, HERE.parents[3] if len(HERE.parents) > 3 else HERE) if (p / "config" / "instruments.json").exists()), HERE.parents[3] if len(HERE.parents) > 3 else HERE)
def config_hash() -> str:
    """sha256[:12] of the RULES part of config.py: everything above the `# ===== OPERATIONS` marker, without the two
    RULES_* lines (so recording the hash in the file, and the per-cycle operations values below the marker, do not
    change it). A rule change changes it; a date, cap or basis choice does not."""
    lines = (HERE / "config.py").read_text(encoding="utf-8").splitlines()
    rules = []
    for l in lines:
        if l.startswith("# ===== OPERATIONS"):
            break
        if not l.startswith("RULES_"):
            rules.append(l)
    while rules and not rules[-1].strip():  # the blank line(s) before the marker are not part of the rules
        rules.pop()
    return hashlib.sha256("\n".join(rules).encode("utf-8")).hexdigest()[:12]


CONFIG_HASH = config_hash()
RULES = f"{config.RULES_VERSION}@{CONFIG_HASH}"
UTC = timezone.utc


# ------------------------------------------------------------------------------------------------------ export
def psql(url_env: str, sql: str, out: pathlib.Path) -> None:
    """Run one query through psql and save it as CSV. The URL is taken from the environment and never echoed."""
    url = os.environ.get(url_env)
    if not url:
        sys.exit(f"export: {url_env} is not set (load the service env first: set -a; . ~/ezymex/.env.local; set +a)")
    cmd = ["psql", url, "-X", "-v", "ON_ERROR_STOP=1", "-c", f"\\copy ({sql}) TO '{out}' WITH (FORMAT csv, HEADER)"]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        sys.exit(f"export: query for {out.name} failed:\n{r.stderr.replace(url, '<db-url>')}")


SQL_DEALS = """
select d.id as deal_id, d.login, a.user_id, a.group_code, a.cent, d.symbol, d.position_side as side,
       d.volume, d.open_time, d.time as close_time, d.commission, d.profit, d.swap, d.position_ticket,
       case when d.option is null then 'cfd' else 'option' end as instrument
from deals d join accounts a on a.login = d.login
where a.kind = 'live' and d.entry in ('out','out_by') and not d.reversed and not d.price_correction
  and d.time >= '{start}' and d.time < '{end_plus}'
  and d.open_time >= '{start}'::timestamptz - interval '{lookback} days'
order by d.login, d.time"""
SQL_ACCOUNTS = "select login, user_id, group_code, cent, kind, status from accounts where kind = 'live' order by login"
SQL_DEPOSITS = """
select user_id, source, amount_usd, credited_at from (
  select user_id, 'crypto' as source, amount as amount_usd, credited_at from deposits where status = 'credited'
  union all select user_id, 'manual', credit_amount, decided_at from manual_deposits where status = 'approved'
  union all select user_id, 'oxapay', credited, credited_at from oxapay_invoices where credited is not null
) x order by user_id, credited_at"""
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
    (data / "export.json").write_text(json.dumps({"window_start": start, "window_end": end, "exported_at": datetime.now(UTC).isoformat(), "config_hash": CONFIG_HASH}, indent=2))
    for f in ("deals.raw.csv", "accounts.csv", "deposits.csv", "balances.csv", "markups.csv"):
        print(f"  {f:16} {sum(1 for _ in open(data / f, encoding='utf-8')) - 1:6} rows")


# ------------------------------------------------------------------------------------------------------ loading
def ts(s: str) -> datetime:
    s = s.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    if "+" not in s[10:] and "-" not in s[10:]:
        s += "+00:00"
    t = datetime.fromisoformat(s)
    return t.astimezone(UTC)


def load_instruments():
    rows = json.load(open(REPO / "config" / "instruments.json", encoding="utf-8"))
    specs = json.load(open(REPO / "config" / "trading-specs.json", encoding="utf-8"))
    cs_class = {k: D(str(v["contract_size"])) for k, v in specs["classes"].items()}
    sym_spec = specs.get("symbols", {})
    out = {}
    for r in rows:
        s = r["symbol"]
        sp = sym_spec.get(s, {})
        quote = sp.get("quote_ccy") or (s[3:] if r["asset_class"] == "forex" and len(s) == 6 else "USD")
        out[s] = Instrument(s, r["asset_class"], int(r["digits"]), D(str(r.get("base_spread", 0))), D(str(sp.get("contract_size", cs_class.get(r["asset_class"], 1)))), quote)
    return out


def equity_by_day(balances_user: dict, snapshots_user: dict) -> tuple[dict, dict]:
    """Per day: the equity figure the floor is checked against and where it came from. A snapshot (engine equity,
    recorded at 00:00 server time by snapshot_equity.py) wins; a day without one falls back to the ledger balance."""
    days = set(balances_user) | set(snapshots_user)
    eq = {d: (snapshots_user[d][0] if d in snapshots_user else balances_user[d]) for d in days}
    src = {d: ("engine" if d in snapshots_user else "ledger") for d in days}
    return eq, src


def load_data(data: pathlib.Path, snapshots: pathlib.Path | None = None):
    inst = load_instruments()
    deals, unknown = [], defaultdict(D)
    comm = {}
    group = {}
    profit = {}  # deal_id -> the book's closed P&L (exposure watch only)
    for r in csv.DictReader(open(data / "deals.raw.csv", encoding="utf-8")):
        if r["group_code"] in config.EXCLUDED_GROUPS:
            continue
        vol = D(r["volume"]) * (D("0.01") if r["cent"] in ("t", "true", "True", "1") else D("1"))
        i = inst.get(r["symbol"])
        if i is None:
            unknown[r["symbol"]] += vol
            asset_class = "crypto"  # every unmapped symbol seen so far is a crypto CFD; it is excluded either way
        else:
            asset_class = i.asset_class
        d = Deal(int(r["deal_id"]), int(r["login"]), int(r["user_id"]), r["symbol"], asset_class, r["side"], vol, ts(r["open_time"]), ts(r["close_time"]), r.get("instrument") or "cfd", int(r["position_ticket"]) if r.get("position_ticket") else None)
        deals.append(d)
        comm[d.deal_id] = D(r.get("commission") or 0)
        profit[d.deal_id] = D(r.get("profit") or 0)  # the book's closed P&L of the deal: exposure watch only, never revenue
        group[d.deal_id] = r["group_code"]
    deposits = defaultdict(list)
    for r in csv.DictReader(open(data / "deposits.csv", encoding="utf-8")):
        deposits[int(r["user_id"])].append((ts(r["credited_at"]) if r["credited_at"] else datetime.min.replace(tzinfo=UTC), D(r["amount_usd"])))
    balances = defaultdict(dict)  # user_id -> day -> sum of live-account balances at rollover
    login_user = {}
    for r in csv.DictReader(open(data / "accounts.csv", encoding="utf-8")):
        login_user[int(r["login"])] = int(r["user_id"])
    bal_path = data / "balances.csv"
    if bal_path.exists():
        for r in csv.DictReader(open(bal_path, encoding="utf-8")):
            u = login_user.get(int(r["login"]))
            if u is None:
                continue
            day = date.fromisoformat(r["day"])
            balances[u][day] = balances[u].get(day, D("0")) + D(r["balance_at_rollover"])
    snap_path = snapshots or (data / "equity_snapshots.csv")
    snaps = defaultdict(dict)  # user_id -> day -> (equity, source)
    if snap_path.exists():
        from snapshot_equity import read_snapshots
        for day, users in read_snapshots(snap_path).items():
            for u, v in users.items():
                snaps[u][day] = v
    markups = None
    mk_path = data / "markups.csv"
    if mk_path.exists():
        markups = defaultdict(dict)
        for r in csv.DictReader(open(mk_path, encoding="utf-8")):
            markups[r["group_code"]][r["symbol"]] = int(r["markup_points"])
    return inst, deals, comm, group, deposits, balances, markups, unknown, snaps, profit


def deposits_at(deposits, user_id: int, when: datetime) -> D:
    return sum((amt for t, amt in deposits.get(user_id, []) if t <= when), D("0"))


# ------------------------------------------------------------------------------------------------------ the cycle
def evaluate(deals, comm, group, inst, deposits, balances, markups, optins: dict[int, tuple[datetime, D | None]], now: datetime, basis: str, equity_floor: bool = True, open_anytime: bool = False, snapshots=None, profit: dict | None = None):
    profit = profit or {}
    """optins: user_id -> (opted_in_at, deposit override or None). Returns (client rows, deal rows, unknown-quote list)."""
    by_user = defaultdict(list)
    for d in deals:
        by_user[d.user_id].append(d)
    rewards = config.REWARDS[basis]
    clients, deal_rows, no_rate = [], [], set()
    for uid, (opted, dep_override) in sorted(optins.items()):
        ws, we = window_for(opted, config.WINDOW_DAYS)
        # a fixed campaign: every window ends at CAMPAIGN_END at the latest (late enrolments get a shorter window)
        if getattr(config, "CAMPAIGN_END", None):
            we = min(we, ts(config.CAMPAIGN_END))
        dep = dep_override if dep_override is not None else deposits_at(deposits, uid, opted)
        tier = tier_for(dep)
        eq, src = equity_by_day(balances.get(uid, {}), (snapshots or {}).get(uid, {}))
        # only days that have happened: the ledger export carries a row per window day up to the end date, and a
        # future day's "balance" is just today's, so it must not be judged yet (a snapshot will decide it when it comes)
        paused = frozenset(x for x in (paused_days_from_equity(eq, tier) if equity_floor else frozenset()) if x <= server_day(now))
        paused_in_window = sorted(x for x in paused if ws.date() <= x <= we.date())
        mine = by_user.get(uid, [])
        total, trades, syms, revenue_fee, revenue_full = D("0"), 0, set(), D("0"), D("0")
        total_h, trades_h, syms_h = D("0"), 0, set()  # tiers 1-2: hedged deals count
        counted_days = set()
        raw_all, pnl_all, fee_all, comm_all, markup_all, comm_q, markup_q, active_days = D("0"), D("0"), D("0"), D("0"), D("0"), D("0"), D("0"), set()
        for d in sorted(mine, key=lambda x: (x.close_time, x.deal_id)):
            ctx = Context(ws, we, hedged=is_hedged(d, mine), paused_days=paused, open_anytime=open_anytime)
            fails = failing_rules(d, tier, ctx)
            w = weight_of(d.symbol, d.asset_class, d.instrument)
            lots, reason = ((d.volume * w).quantize(D("0.0001")), None) if not fails else (D("0"), fails[0])
            lots_t12 = (d.volume * w).quantize(D("0.0001")) if not (set(fails) - {"hedged"}) else D("0")
            i = inst.get(d.symbol)
            rev = deal_revenue(i, group[d.deal_id], d.volume, comm[d.deal_id], markups) if i else None
            if i and i.quote_ccy not in config.FX_USD:
                no_rate.add(i.quote_ccy)
            deal_rows.append({"deal_id": d.deal_id, "user_id": uid, "login": d.login, "symbol": d.symbol, "side": d.side, "open_time": d.open_time.isoformat(), "close_time": d.close_time.isoformat(), "hold_seconds": hold_seconds(d), "raw_lots": f"{d.volume:.4f}", "weight": f"{w:.2f}", "qualifying_lots": f"{lots:.4f}", "qualifying_lots_t12": f"{lots_t12:.4f}", "exclusion_reason": reason or "", "fails": ";".join(fails), "rules_version": RULES, "revenue_fee_usd": f"{rev.fee:.4f}" if rev else "", "revenue_full_usd": f"{rev.full:.4f}" if rev else "", "commission_usd": f"{rev.commission_usd:.4f}" if rev else "", "markup_usd": f"{rev.markup_usd:.4f}" if rev else "", "profit_usd": f"{profit.get(d.deal_id, D('0')):.2f}"})
            if "window" not in fails:  # every executed deal inside the window, qualifying or not: the owner's revenue from this client, and the book's exposure to them
                raw_all += d.volume
                pnl_all += profit.get(d.deal_id, D("0"))
                active_days.add(server_day(d.close_time))
                if rev:
                    fee_all += rev.fee
                    comm_all += rev.commission_usd
                    markup_all += rev.markup_usd
            if lots > 0:
                total += lots
                trades += 1
                syms.add(d.symbol)
                counted_days.add(server_day(d.close_time))
                if rev:
                    revenue_fee += rev.fee
                    revenue_full += rev.full
                    comm_q += rev.commission_usd
                    markup_q += rev.markup_usd
            if lots_t12 > 0:
                total_h += lots_t12
                trades_h += 1
                syms_h.add(d.symbol)
        no_hedge, with_hedge = Totals(total, trades, len(syms)), Totals(total_h, trades_h, len(syms_h))
        reached = tier_reached(no_hedge, with_hedge)
        nxt = next_tier(no_hedge, with_hedge)
        days_elapsed = (min(now, we) - ws).days
        days_left = max(0, (we - now).days)
        clients.append({
            "user_id": uid, "opted_in_at": opted.isoformat(), "window_end": we.isoformat(), "deposit_usd_at_optin": f"{dep:.2f}", "tier": tier.label if tier else "below $100",
            "qualifying_lots": f"{total:.4f}", "qualifying_trades": trades, "distinct_symbols": len(syms), "qualifying_lots_t12": f"{total_h:.4f}", "qualifying_trades_t12": trades_h, "distinct_symbols_t12": len(syms_h), "counted_days": len(counted_days),
            "equity_floor_days_paused": len(paused_in_window) if equity_floor else "", "equity_floor_usd": f"{(tier.min_deposit * config.EQUITY_FLOOR_PCT):.2f}" if tier else "",
            "equity_source": ";".join(f"{x.isoformat()}:{src[x]}" for x in paused_in_window) if equity_floor else "",
            "tier_reached": reached or "", "reward_usd": f"{rewards[reached]:.2f}" if reached else "0.00", "reward_basis": basis,
            "next_tier": nxt[0] if nxt else "", "lots_to_next_tier": f"{nxt[1]:.4f}" if nxt else "0", "days_elapsed": days_elapsed, "days_left": days_left,
            "revenue_fee_usd": f"{revenue_fee:.2f}", "revenue_full_usd": f"{revenue_full:.2f}", "config_hash": CONFIG_HASH, "rules_version": RULES,
            "commission_usd": f"{comm_q:.2f}", "markup_usd": f"{markup_q:.2f}", "revenue_fee_all_usd": f"{fee_all:.2f}", "commission_all_usd": f"{comm_all:.2f}", "markup_all_usd": f"{markup_all:.2f}", "raw_lots": f"{raw_all:.4f}", "net_pnl_usd": f"{pnl_all:.2f}", "active_days": len(active_days),
        })
    return clients, deal_rows, sorted(no_rate)


def write_csv(path: pathlib.Path, rows: list[dict], fields: list[str] | None = None) -> None:
    fields = fields or (list(rows[0].keys()) if rows else [])
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow(r)


def prompts(clients, day: int, now: datetime):
    """Clients whose window is at `day` or later (and still open), with what they need per remaining day."""
    out = []
    for c in clients:
        if c["tier"] == "below $100" or int(c["days_elapsed"]) < day or int(c["days_left"]) <= 0 or not c["next_tier"]:
            continue
        need = D(c["lots_to_next_tier"])
        left = int(c["days_left"])
        out.append({"user_id": c["user_id"], "tier_reached": c["tier_reached"], "next_tier": c["next_tier"], "lots_to_next_tier": f"{need:.2f}", "days_left": left, "lots_per_day_needed": f"{(need / left):.2f}" if left else "", "qualifying_trades": c["qualifying_trades"], "distinct_symbols": c["distinct_symbols"], "rules_version": c["rules_version"]})
    return out


def finance_sheet(clients, deal_rows):
    rows = []
    for c in clients:
        if not c["tier_reached"]:
            continue
        key = "qualifying_lots_t12" if int(c["tier_reached"]) <= 2 else "qualifying_lots"
        mine = [d for d in deal_rows if d["user_id"] == c["user_id"] and D(d[key]) > 0]
        rows.append({"user_id": c["user_id"], "tier": c["tier"], "window": f"{c['opted_in_at']} -> {c['window_end']}", "qualifying_lots": c["qualifying_lots"], "qualifying_trades": c["qualifying_trades"], "distinct_symbols": c["distinct_symbols"], "qualifying_lots_t12": c["qualifying_lots_t12"], "tier_reached": c["tier_reached"], "reward_usd": c["reward_usd"], "reward_basis": c["reward_basis"], "payout_key": f"growth:lotreward:cycle1:{c['user_id']}", "first_qualifying_close": min(d["close_time"] for d in mine), "last_qualifying_close": max(d["close_time"] for d in mine), "revenue_fee_usd": c["revenue_fee_usd"], "config_hash": c["config_hash"], "rules_version": c["rules_version"], "paid_on": "", "paid_by": "", "wallet_txn": ""})
    rows.sort(key=lambda r: r["last_qualifying_close"])  # completion order, for the pool allocation rule
    return rows


def read_optins(path: pathlib.Path) -> dict[int, tuple[datetime, D | None]]:
    out = {}
    for r in csv.DictReader(open(path, encoding="utf-8")):
        out[int(r["user_id"])] = (ts(r["opted_in_at"]), D(r["deposit_usd"]) if r.get("deposit_usd") else None)
    return out


def cmd_run(a: argparse.Namespace) -> None:
    data, out = pathlib.Path(a.data), pathlib.Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    inst, deals, comm, group, deposits, balances, markups, unknown, snaps, profit = load_data(data, pathlib.Path(a.snapshots) if a.snapshots else None)
    now = ts(a.now) if a.now else datetime.now(UTC)
    optins = read_optins(pathlib.Path(a.optins))
    clients, deal_rows, no_rate = evaluate(deals, comm, group, inst, deposits, balances, markups, optins, now, a.basis, equity_floor=not a.no_equity_floor, snapshots=snaps, profit=profit)
    write_csv(out / "clients.csv", clients)
    write_csv(out / "deals.csv", deal_rows)
    pf = ["user_id", "tier_reached", "next_tier", "lots_to_next_tier", "days_left", "lots_per_day_needed", "qualifying_trades", "distinct_symbols", "rules_version"]
    write_csv(out / "prompts_day10.csv", prompts(clients, 10, now), pf)
    write_csv(out / "prompts_day17.csv", prompts(clients, 17, now), pf)
    fin = finance_sheet(clients, deal_rows)
    write_csv(out / "finance.csv", fin, ["user_id", "tier", "window", "qualifying_lots", "qualifying_trades", "distinct_symbols", "qualifying_lots_t12", "tier_reached", "reward_usd", "reward_basis", "payout_key", "first_qualifying_close", "last_qualifying_close", "revenue_fee_usd", "config_hash", "rules_version", "paid_on", "paid_by", "wallet_txn"])
    total_reward = sum(D(r["reward_usd"]) for r in fin)
    summary = {"now": now.isoformat(), "basis": a.basis, "config_hash": CONFIG_HASH, "rules_version": RULES, "clients": len(clients), "completers": len(fin), "reward_total_usd": f"{total_reward:.2f}", "pool_cap_usd": config.POOL_CAP_USD, "over_cap": (config.POOL_CAP_USD is not None and total_reward > D(str(config.POOL_CAP_USD))), "unmapped_symbols_lots": {k: f"{v:.2f}" for k, v in unknown.items()}, "quote_ccy_without_rate": no_rate}
    (out / "summary.json").write_text(json.dumps(summary, indent=2))
    print(json.dumps(summary, indent=2))


# ------------------------------------------------------------------------------------------------------ acceptance
def reason_lots(deal_rows) -> dict[str, D]:
    out = defaultdict(D)
    for d in deal_rows:
        if d["exclusion_reason"]:
            out[d["exclusion_reason"]] += D(d["raw_lots"]) * D(d["weight"])
    return out


def percentile(xs: list[D], p: float) -> D:
    if not xs:
        return D("0")
    xs = sorted(xs)
    k = (len(xs) - 1) * p
    f = int(k)
    c = min(f + 1, len(xs) - 1)
    return xs[f] + (xs[c] - xs[f]) * D(str(k - f))


def cmd_calibrate(a: argparse.Namespace) -> None:
    """All tiered clients opted in at the window start; compare with the design's calibration (section 2 / 4)."""
    data, out = pathlib.Path(a.data), pathlib.Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    meta = json.load(open(data / "export.json")) if (data / "export.json").exists() else {"window_start": a.window_start, "window_end": a.window_end}
    ws = ts(meta["window_start"] + "T00:00:00Z")
    now = ts(meta["window_end"] + "T23:59:59Z")
    inst, deals, comm, group, deposits, balances, markups, unknown, snaps, profit = load_data(data)
    traders = sorted({d.user_id for d in deals})
    # the calibration's tier was lifetime deposits as of the window END (the design says so); --tier-asof optin is the rule
    optins = {u: (ws, deposits_at(deposits, u, now) if a.tier_asof == "end" else None) for u in traders}
    legacy = a.legacy
    clients, deal_rows, no_rate = evaluate(deals, comm, group, inst, deposits, balances, markups, optins, now, a.basis, equity_floor=(not a.no_equity_floor and not legacy), open_anytime=legacy, snapshots=snaps, profit=profit)
    tiered = [c for c in clients if c["tier"] != "below $100"]
    q = [D(c["qualifying_lots"]) for c in tiered]
    total = sum(q, D("0"))
    fee = sum(D(d["revenue_fee_usd"] or 0) for d in deal_rows if D(d["qualifying_lots"]) > 0 or d["exclusion_reason"] in ("hold", "size", "hedged", "window", "equity_floor"))
    # revenue per qualifying lot on the calibration basis: fees of every deal in a qualifying class / weighted lots of those deals
    wl = sum(D(d["raw_lots"]) * D(d["weight"]) for d in deal_rows if D(d["weight"]) > 0)
    fee_q = sum(D(d["revenue_fee_usd"] or 0) for d in deal_rows if D(d["weight"]) > 0)
    full_q = sum(D(d["revenue_full_usd"] or 0) for d in deal_rows if D(d["weight"]) > 0)
    res = {
        "traders": len(clients), "tiered_clients": len(tiered), "qualifying_lots_total": f"{total:.1f}", "p99": f"{percentile(q, 0.99):.1f}", "p90": f"{percentile(q, 0.90):.1f}", "median": f"{percentile(q, 0.5):.1f}",
        "clients_at_2_lots": sum(1 for x in q if x >= 2), "qualifying_lots_t12_total": f"{sum(D(c['qualifying_lots_t12']) for c in tiered):.1f}", "clients_at_2_lots_t12": sum(1 for c in tiered if D(c["qualifying_lots_t12"]) >= 2), "fee_per_qualifying_lot": f"{(fee_q / wl):.2f}" if wl else "", "full_spread_per_qualifying_lot": f"{(full_q / wl):.2f}" if wl else "",
        "completers": [(c["user_id"], c["tier"], c["qualifying_lots"], c["qualifying_trades"], c["tier_reached"], c["reward_usd"]) for c in tiered if c["tier_reached"]],
        "mode": "legacy (document conditions: open-anytime, no equity floor)" if legacy else "strict (programme rules)", "equity_floor": not a.no_equity_floor and not legacy, "tier_asof": a.tier_asof, "basis": a.basis, "config_hash": CONFIG_HASH, "rules_version": RULES, "unmapped_symbols_lots": {k: f"{v:.2f}" for k, v in unknown.items()},
        "excluded_lots_by_reason": {k: f"{v:.2f}" for k, v in sorted(reason_lots(deal_rows).items())},
    }
    t = config.CALIBRATION_TARGETS
    checks = {
        "qualifying_lots_total": (abs(total - t["qualifying_lots_total"]) <= D("1"), f"{total:.1f} vs {t['qualifying_lots_total']}"),
        "p99": (abs(percentile(q, 0.99) - t["p99"]) <= D("1"), f"{percentile(q, 0.99):.1f} vs {t['p99']}"),
        "p90": (abs(percentile(q, 0.90) - t["p90"]) <= D("0.2"), f"{percentile(q, 0.90):.1f} vs {t['p90']}"),
        "median": (percentile(q, 0.5) == t["median"], f"{percentile(q, 0.5):.1f} vs {t['median']}"),
        "clients_at_2_lots": (res["clients_at_2_lots"] == t["clients_at_2_lots"], f"{res['clients_at_2_lots']} vs {t['clients_at_2_lots']}"),
        "fee_per_qualifying_lot": (wl > 0 and abs(fee_q / wl - t["fee_per_qualifying_lot"]) <= D("0.15"), f"{(fee_q / wl):.2f} vs {t['fee_per_qualifying_lot']}" if wl else "n/a"),
    }
    res["checks"] = {k: ("PASS" if ok else "FAIL") + f"  ({msg})" for k, (ok, msg) in checks.items()} if legacy else {"note": "strict mode is not compared with the document's figures (which were computed under --legacy conditions); it is the golden fixture"}
    stem = f"calibration_{meta['window_start']}" + ("_legacy" if legacy else "")
    write_csv(out / f"{stem}.clients.csv", clients)
    write_csv(out / f"{stem}.deals.csv", deal_rows)
    (out / f"{stem}.summary.json").write_text(json.dumps(res, indent=2, default=str))
    print(json.dumps(res, indent=2, default=str))
    if legacy and not all(ok for ok, _ in checks.values()):
        sys.exit("ACCEPTANCE TEST FAILED - the runner, not the document, is wrong until this passes")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("export", help="export deals, accounts, deposits, rollover balances and spread markups to CSV (read-only, via psql)")
    e.add_argument("--window-start", required=True, help="YYYY-MM-DD (earliest opt-in)")
    e.add_argument("--window-end", required=True, help="YYYY-MM-DD (latest window end)")
    e.add_argument("--data", required=True)
    e.add_argument("--lookback-days", type=int, default=30, help="deals must have opened no earlier than this before the start (hedge detection)")
    e.set_defaults(fn=cmd_export)
    r = sub.add_parser("run", help="qualify every deal for the opted-in clients and write the cycle outputs")
    r.add_argument("--data", required=True)
    r.add_argument("--optins", required=True, help="CSV: user_id, opted_in_at (ISO), deposit_usd (optional override)")
    r.add_argument("--now", help="ISO instant the run is 'as of' (default: now)")
    r.add_argument("--out", required=True)
    r.add_argument("--basis", choices=sorted(config.REWARDS), default=getattr(config, "REWARD_BASIS", config.REWARD_BASIS_DEFAULT))
    r.add_argument("--no-equity-floor", action="store_true", help="skip the equity-floor rule (comparison runs only)")
    r.add_argument("--snapshots", help="equity_snapshots.csv from snapshot_equity.py (default: <data>/equity_snapshots.csv if present)")
    r.set_defaults(fn=cmd_run)
    c = sub.add_parser("calibrate", help="acceptance test: every trader opted in at the window start, compared with the design's calibration")
    c.add_argument("--data", required=True)
    c.add_argument("--out", required=True)
    c.add_argument("--window-start")
    c.add_argument("--window-end")
    c.add_argument("--basis", choices=sorted(config.REWARDS), default=getattr(config, "REWARD_BASIS", config.REWARD_BASIS_DEFAULT))
    c.add_argument("--tier-asof", choices=("optin", "end"), default="end", help="deposits counted at opt-in (the rule) or at the window end (how the calibration was done)")
    c.add_argument("--no-equity-floor", action="store_true")
    c.add_argument("--legacy", action="store_true", help="reproduce the design document's calibration exactly (no open-time boundary, no equity floor) and check its targets")
    c.set_defaults(fn=cmd_calibrate)
    a = p.parse_args(argv)
    a.fn(a)


if __name__ == "__main__":
    main()
