#!/usr/bin/env python3
"""Who is in the campaign (OPTIN_MODE = auto), and the validation of an optins.csv. Read-only.

    set -a; . ~/ezymex/.env.local; set +a
    python3 enrol.py export   --data /tmp/lr/enrol
    python3 enrol.py enrol    --data /tmp/lr/enrol --as-of 2026-12-08T00:00:00+03:00 --out /home/ezymex/lot-rewards/optins.csv
    python3 enrol.py validate --data /tmp/lr/enrol --optins /home/ezymex/lot-rewards/optins.csv --out optins_validated.csv

`enrol` applies config.ELIGIBILITY to every client as of the instant given and writes optins.csv (user_id,
opted_in_at) for the eligible ones, plus enrolment_decisions.csv for every client with the reason they are in or
out - nobody is dropped silently; support can answer "why am I not in" from that file. `validate` re-checks an
existing optins.csv row by row (tier from credited deposits at the opt-in instant, eligibility, window) and writes
optins_validated.csv; a row that is no longer eligible is kept with eligible = n and the reason.

Eligibility facts come from four databases through psql: gateway (users, staff e-mails), wallet (credited
deposits by date), trading (live accounts and their groups), IB (self-referral flag). No token, no engine call.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import pathlib
import subprocess
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import config  # noqa: E402
from qualify import tier_for, window_for  # noqa: E402

UTC = timezone.utc
REASONS = ("not_active", "kyc_not_verified", "staff", "ib_self_referral", "restricted_region", "no_live_account", "only_excluded_groups", "below_min_deposit")


def ts(s: str) -> datetime:
    s = s.strip().replace(" ", "T")
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    if "+" not in s[10:] and "-" not in s[10:]:
        s += "+00:00"
    return datetime.fromisoformat(s).astimezone(UTC)


# ------------------------------------------------------------------------------------------------ export
def psql(url_env: str, sql: str, out: pathlib.Path) -> None:
    url = os.environ.get(url_env)
    if not url:
        sys.exit(f"export: {url_env} is not set (set -a; . ~/ezymex/.env.local; set +a)")
    r = subprocess.run(["psql", url, "-X", "-v", "ON_ERROR_STOP=1", "-c", f"\\copy ({sql}) TO '{out}' WITH (FORMAT csv, HEADER)"], capture_output=True, text=True)
    if r.returncode != 0:
        sys.exit(f"export: {out.name} failed:\n{r.stderr.replace(url, '<db-url>')}")


SQL_USERS = "select id as user_id, lower(email) as email, status, kyc_status, lower(country) as country, created_at from users order by id"
SQL_STAFF = "select lower(email) as email from staff where status = 'active' order by 1"
SQL_DEPOSITS = """
select user_id, amount_usd, credited_at from (
  select user_id, amount as amount_usd, credited_at from deposits where status = 'credited'
  union all select user_id, credit_amount, decided_at from manual_deposits where status = 'approved'
  union all select user_id, credited, credited_at from oxapay_invoices where credited is not null
) x where credited_at is not null order by user_id, credited_at"""
SQL_ACCOUNTS = "select login, user_id, group_code, status from accounts where kind = 'live' order by user_id, login"
SQL_IB = "select user_id, self_referral, abuse_cleared from members order by user_id"


def cmd_export(a):
    data = pathlib.Path(a.data)
    data.mkdir(parents=True, exist_ok=True)
    psql("GATEWAY_DATABASE_URL", SQL_USERS, data / "users.csv")
    psql("GATEWAY_DATABASE_URL", SQL_STAFF, data / "staff.csv")
    psql("WALLET_DATABASE_URL", SQL_DEPOSITS, data / "deposits.csv")
    psql("TRADING_DATABASE_URL", SQL_ACCOUNTS, data / "accounts.csv")
    psql("IB_DATABASE_URL", SQL_IB, data / "ib_members.csv")
    for f in ("users.csv", "staff.csv", "deposits.csv", "accounts.csv", "ib_members.csv"):
        with open(data / f, encoding="utf-8") as fh:
            print(f"  {f:16} {sum(1 for _ in fh) - 1:6} rows")


# ------------------------------------------------------------------------------------------------ pure
def deposits_at(rows: list[tuple[datetime, D]], when: datetime) -> D:
    return sum((amt for t, amt in rows if t <= when), D("0"))


def decide(user: dict, dep_usd: D, groups: list[str], staff_emails: set[str], ib: dict | None, elig: dict = config.ELIGIBILITY) -> tuple[bool, str]:
    """(eligible, reason). Reasons in a fixed order so support reads the first thing that failed."""
    if user.get("status") not in elig["user_status"]:
        return False, "not_active"
    if user.get("kyc_status") not in elig["kyc_status"]:
        return False, "kyc_not_verified"
    if elig["exclude_staff_emails"] and user.get("email", "").lower() in staff_emails:
        return False, "staff"
    if elig["exclude_ib_self_referral"] and ib and ib.get("self_referral") and ib.get("abuse_cleared") not in ("t", "true", "True", True):
        return False, "ib_self_referral"
    if user.get("country", "").lower() in {c.lower() for c in elig["countries_excluded"]}:
        return False, "restricted_region"
    if not groups:
        return False, "no_live_account"
    if all(g in elig["groups_excluded"] for g in groups):
        return False, "only_excluded_groups"
    if dep_usd < D(str(elig["min_lifetime_deposits_usd"])):
        return False, "below_min_deposit"
    return True, "eligible"


# ------------------------------------------------------------------------------------------------ loading
def load(data: pathlib.Path):
    def read(name):
        with open(data / name, encoding="utf-8") as f:
            return list(csv.DictReader(f))
    users = {int(r["user_id"]): r for r in read("users.csv")}
    staff = {r["email"] for r in read("staff.csv")}
    deps = defaultdict(list)
    for r in read("deposits.csv"):
        deps[int(r["user_id"])].append((ts(r["credited_at"]), D(r["amount_usd"])))
    groups = defaultdict(list)
    for r in read("accounts.csv"):
        if r["status"] == "active":
            groups[int(r["user_id"])].append(r["group_code"])
    ib = {int(r["user_id"]): r for r in read("ib_members.csv")}
    return users, staff, deps, groups, ib


def assess(uid: int, when: datetime, users, staff, deps, groups, ib) -> dict:
    u = users.get(uid, {"status": "missing", "kyc_status": "", "email": "", "country": ""})
    dep = deposits_at(deps.get(uid, []), when)
    ok, reason = decide(u, dep, groups.get(uid, []), staff, ib.get(uid))
    tier = tier_for(dep)
    return {"user_id": uid, "eligible": "y" if ok else "n", "reason": reason, "tier": tier.label if tier else "below $100", "deposit_usd": f"{dep:.2f}", "kyc_status": u.get("kyc_status", ""), "country": u.get("country", ""), "groups": ";".join(sorted(set(groups.get(uid, []))))}


def write(path: pathlib.Path, rows: list[dict], fields: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def cmd_enrol(a):
    data = pathlib.Path(a.data)
    when = ts(a.as_of)
    users, staff, deps, groups, ib = load(data)
    rows = [assess(uid, when, users, staff, deps, groups, ib) for uid in sorted(users)]
    for r in rows:
        r["opted_in_at"] = when.isoformat() if r["eligible"] == "y" else ""
    enrolled = [r for r in rows if r["eligible"] == "y"]
    out = pathlib.Path(a.out)
    write(out, enrolled, ["user_id", "opted_in_at"])
    write(out.with_name("enrolment_decisions.csv"), rows, ["user_id", "eligible", "reason", "tier", "deposit_usd", "kyc_status", "country", "groups", "opted_in_at"])
    by_tier = defaultdict(int)
    for r in enrolled:
        by_tier[r["tier"]] += 1
    by_reason = defaultdict(int)
    for r in rows:
        if r["eligible"] == "n":
            by_reason[r["reason"]] += 1
    print(json.dumps({"as_of": when.isoformat(), "clients_assessed": len(rows), "enrolled": len(enrolled), "enrolled_by_tier": dict(by_tier), "excluded_by_reason": dict(sorted(by_reason.items(), key=lambda x: -x[1])), "optins": str(out), "decisions": str(out.with_name("enrolment_decisions.csv"))}, indent=2))


def cmd_validate(a):
    data = pathlib.Path(a.data)
    users, staff, deps, groups, ib = load(data)
    with open(a.optins, encoding="utf-8") as f:
        optins = [r for r in csv.DictReader(f) if (r.get("user_id") or "").strip()]
    end = ts(config.CAMPAIGN_END) if getattr(config, "CAMPAIGN_END", None) else None
    rows = []
    for o in optins:
        uid, opted = int(o["user_id"]), ts(o["opted_in_at"])
        r = assess(uid, opted, users, staff, deps, groups, ib)
        ws, we = window_for(opted, config.WINDOW_DAYS)
        if end:
            we = min(we, end)
        r.update({"opted_in_at": opted.isoformat(), "window_start": ws.isoformat(), "window_end": we.isoformat(), "rules_version": config.RULES_VERSION})
        rows.append(r)
    write(pathlib.Path(a.out), rows, ["user_id", "opted_in_at", "tier", "deposit_usd", "eligible", "reason", "window_start", "window_end", "groups", "rules_version"])
    by_tier = defaultdict(int)
    for r in rows:
        if r["eligible"] == "y":
            by_tier[r["tier"]] += 1
    print(json.dumps({"rows": len(rows), "eligible": sum(r["eligible"] == "y" for r in rows), "ineligible": [(r["user_id"], r["reason"]) for r in rows if r["eligible"] == "n"], "eligible_by_tier": dict(by_tier), "out": a.out}, indent=2))


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("export")
    e.add_argument("--data", required=True)
    e.set_defaults(fn=cmd_export)
    n = sub.add_parser("enrol")
    n.add_argument("--data", required=True)
    n.add_argument("--as-of", required=True, help="ISO instant; deposits credited up to it count for the tier")
    n.add_argument("--out", required=True, help="optins.csv to write (enrolment_decisions.csv beside it)")
    n.set_defaults(fn=cmd_enrol)
    v = sub.add_parser("validate")
    v.add_argument("--data", required=True)
    v.add_argument("--optins", required=True)
    v.add_argument("--out", required=True)
    v.set_defaults(fn=cmd_validate)
    a = p.parse_args(argv)
    a.fn(a)


if __name__ == "__main__":
    main()
