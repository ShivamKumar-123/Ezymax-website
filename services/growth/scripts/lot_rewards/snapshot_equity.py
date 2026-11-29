#!/usr/bin/env python3
"""Daily equity snapshot for the Lot Rewards equity floor (Phase A.5).

The published rule says "account equity at daily rollover"; the ledger only gives balance. This script asks the
trading engine, at 00:00 server time, for each enrolled client's live accounts and records equity = balance +
credit + floating P&L (the engine's own `equity` figure), summed per client, one row per (date, user_id) in
`equity_snapshots.csv`. run_cycle.py prefers these rows and falls back to the ledger balance only for days without
one.

    set -a; . ~/ezymex/.env.local; set +a
    python3 snapshot_equity.py --optins optins.csv --out equity_snapshots.csv

Read-only: one GET per login against the engine's account view (`GET /v1/accounts/{login}`), nothing written to
the engine or the wallet. The internal token is read from the environment and never printed. Without optins.csv,
every live login that closed a deal in the last 21 days is snapshotted, so history accrues before opt-in opens.

Idempotent: a (date, user_id) already in the file is left as it is - running twice in a night changes nothing.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import pathlib
import subprocess
import sys
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal as D

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from qualify import server_day  # noqa: E402

FIELDS = ["date", "user_id", "equity_usd", "source"]
SOURCE = "engine"


# ------------------------------------------------------------------------------------------------ pure helpers
def equity_of(account: dict) -> D:
    """The engine's equity for one account view; rebuilt from its parts when the field is missing."""
    if account.get("equity") not in (None, ""):
        return D(str(account["equity"]))
    return sum((D(str(account.get(k) or 0)) for k in ("balance", "credit", "profit", "swap")), D("0"))


def aggregate(views: list[tuple[int, dict]]) -> dict[int, D]:
    """Sum equity per user across their live accounts. views: (user_id, account view)."""
    out: dict[int, D] = {}
    for uid, acc in views:
        out[uid] = out.get(uid, D("0")) + equity_of(acc)
    return out


def read_snapshots(path: pathlib.Path) -> dict[date, dict[int, tuple[D, str]]]:
    """date -> user_id -> (equity, source). Missing file = no snapshots."""
    out: dict[date, dict[int, tuple[D, str]]] = {}
    if not path.exists():
        return out
    with open(path, encoding="utf-8") as f:
        for r in csv.DictReader(f):
            out.setdefault(date.fromisoformat(r["date"]), {})[int(r["user_id"])] = (D(r["equity_usd"]), r.get("source") or SOURCE)
    return out


def merge(existing: dict[date, dict[int, tuple[D, str]]], day: date, equities: dict[int, D]) -> list[dict]:
    """Rows to append: only (day, user) pairs not already on file. Never rewrites what is there."""
    have = existing.get(day, {})
    return [{"date": day.isoformat(), "user_id": uid, "equity_usd": f"{eq:.2f}", "source": SOURCE} for uid, eq in sorted(equities.items()) if uid not in have]


def append_rows(path: pathlib.Path, rows: list[dict]) -> None:
    new = not path.exists() or path.stat().st_size == 0
    with open(path, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        if new:
            w.writeheader()
        w.writerows(rows)


# ------------------------------------------------------------------------------------------------ I/O
def psql_rows(url_env: str, sql: str) -> list[dict]:
    url = os.environ.get(url_env)
    if not url:
        sys.exit(f"{url_env} is not set (set -a; . ~/ezymex/.env.local; set +a)")
    r = subprocess.run(["psql", url, "-X", "-v", "ON_ERROR_STOP=1", "-A", "-F", "\t", "-c", sql], capture_output=True, text=True)
    if r.returncode != 0:
        sys.exit("psql failed: " + r.stderr.replace(url, "<db-url>"))
    lines = [l for l in r.stdout.splitlines() if l and not l.startswith("(")]
    head = lines[0].split("\t")
    return [dict(zip(head, l.split("\t"))) for l in lines[1:]]


def enrolled_logins(optins: pathlib.Path | None) -> list[tuple[int, int]]:
    """(login, user_id) of the live accounts to snapshot."""
    users = []
    if optins and optins.exists():
        with open(optins, encoding="utf-8") as f:
            users = sorted({int(r["user_id"]) for r in csv.DictReader(f) if (r.get("user_id") or "").strip()})
    if users:
        sql = f"select login, user_id from accounts where kind = 'live' and status = 'active' and user_id in ({','.join(map(str, users))}) order by login"
    else:
        # no opt-ins yet (file absent or header only): every live login with a deal in the last 21 days, so the
        # equity history is already there when opt-in opens
        sql = "select a.login, a.user_id from accounts a where a.kind = 'live' and a.status = 'active' and exists (select 1 from deals d where d.login = a.login and d.entry in ('out','out_by') and d.time > now() - interval '21 days') order by a.login"
    return [(int(r["login"]), int(r["user_id"])) for r in psql_rows("TRADING_DATABASE_URL", sql)]


def engine_account(login: int, user_id: int) -> dict:
    # the same defaults the growth and IB services use (config.rs): the engine is local unless TRADING_URL says otherwise
    base, token = os.environ.get("TRADING_URL") or "http://127.0.0.1:8090", os.environ.get("TRADING_INTERNAL_TOKEN")
    if not token:
        sys.exit("TRADING_INTERNAL_TOKEN is not set (set -a; . ~/ezymex/.env.local; set +a)")
    req = urllib.request.Request(f"{base.rstrip('/')}/v1/accounts/{login}?user_id={user_id}", headers={"x-ezymex-internal": token, "x-ezymex-tenant": os.environ.get("TENANT_SLUG", "ezymex"), "x-ezymex-user-id": str(user_id), "accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            v = json.load(r)
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"engine returned {e.code} for login {login}") from None
    acc = v.get("account") if isinstance(v, dict) else None
    if not isinstance(acc, dict):
        raise RuntimeError(f"no account view for login {login}")
    return acc


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--optins", default="optins.csv", help="enrolled clients (user_id column); absent = every live login with a deal in the last 21 days")
    p.add_argument("--ops", help="the ops folder: read the live cycle's optins.csv from it (cycle.json) instead of --optins")
    p.add_argument("--out", default="equity_snapshots.csv")
    p.add_argument("--date", help="server-time date to record (default: today in server time, GMT+3)")
    a = p.parse_args(argv)
    day = date.fromisoformat(a.date) if a.date else server_day(datetime.now(timezone.utc))
    out = pathlib.Path(a.out)
    existing = read_snapshots(out)
    if a.ops:
        from ops_common import Ops

        a.optins = str(Ops(pathlib.Path(a.ops)).optins)
    pairs = enrolled_logins(pathlib.Path(a.optins) if a.optins else None)
    views, failed = [], []
    for login, uid in pairs:
        try:
            views.append((uid, engine_account(login, uid)))
        except RuntimeError as e:
            failed.append(str(e))
    equities = aggregate(views)
    # a client with a failed login is not written at all: a partial sum would read as a floor breach
    bad_users = {uid for login, uid in pairs if any(f" login {login}" in f for f in failed)}
    rows = merge(existing, day, {u: e for u, e in equities.items() if u not in bad_users})
    append_rows(out, rows)
    print(json.dumps({"date": day.isoformat(), "logins": len(pairs), "users_written": len(rows), "users_already_on_file": len(existing.get(day, {})), "failed": failed}, indent=2))
    if failed:
        sys.exit(2)


if __name__ == "__main__":
    main()
