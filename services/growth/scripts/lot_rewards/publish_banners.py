#!/usr/bin/env python3
"""Day-10 / day-17 prompts, one per client, in-app only.

    python3 publish_banners.py --prompts runs/2026-12-08/prompts_day10.csv --day 10 --dry-run
    python3 publish_banners.py --prompts ... --day 10                 # sends
    python3 publish_banners.py --test-user 749 --dry-run              # one sample prompt to one user

The growth banners API targets segments (country, KYC, account type, sign-up age), not one client, so a per-client
prompt goes through the support service's notification endpoint as an in-app message (`email: false` - R9) with a
dedupe key per (day, client, date), so a re-run never sends twice. Text: "X lots to tier N · D days left · Y
lots/day". The link opens the rules post.
"""

from __future__ import annotations

import argparse
import csv
import json
import pathlib
import sys
from datetime import datetime, timezone
from decimal import Decimal as D

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import config  # noqa: E402
from ops_common import notify_in_app  # noqa: E402

def rules_link() -> str:
    """The cycle's rules post in the Client Area, or the public page when the cycle has none yet."""
    return f"/updates/{config.CLIENT_AREA_POST_ID}" if config.CLIENT_AREA_POST_ID else config.PUBLIC_RULES_URL


def prompt_text(row: dict) -> tuple[str, str]:
    """(title, body) for one prompts_dayN.csv row."""
    need, left = D(row["lots_to_next_tier"]), int(row["days_left"])
    per_day = row.get("lots_per_day_needed") or (f"{(need / left):.2f}" if left else "")
    title = f"Lot Rewards: {need:.2f} lots to tier {row['next_tier']}"
    body = f"{left} day{'s' if left != 1 else ''} left · {per_day} lots/day needed · {row['qualifying_trades']} qualifying trades so far"
    return title, body


def payload(row: dict, day: int, today: str) -> dict:
    title, body = prompt_text(row)
    return {"userId": int(row["user_id"]), "title": title, "body": body, "link": rules_link(), "dedupeKey": f"lotreward:prompt:day{day}:{row['user_id']}:{today}", "email": False}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--prompts", help="prompts_dayN.csv from a run")
    p.add_argument("--day", type=int, default=0)
    p.add_argument("--test-user", type=int, help="send one sample prompt to this user instead of reading a file")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--today", default=datetime.now(timezone.utc).date().isoformat())
    a = p.parse_args(argv)
    if a.test_user:
        rows = [{"user_id": str(a.test_user), "tier_reached": "", "next_tier": "1", "lots_to_next_tier": "2.00", "days_left": "20", "lots_per_day_needed": "0.10", "qualifying_trades": "0"}]
    else:
        if not a.prompts:
            sys.exit("--prompts or --test-user is required")
        with open(a.prompts, encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
    sent, dup, failed = 0, 0, []
    for r in rows:
        pl = payload(r, a.day, a.today)
        if a.dry_run:
            print(json.dumps(pl))
            continue
        st, res = notify_in_app(pl["userId"], pl["title"], pl["body"], pl["link"], pl["dedupeKey"])
        if 200 <= st < 300:
            results = res.get("results", [{}])
            if results and results[0].get("duplicate"):
                dup += 1
            else:
                sent += 1
        else:
            failed.append((pl["userId"], st, str(res)[:120]))
    out = {"day": a.day, "rows": len(rows), "sent": sent, "duplicates": dup, "failed": failed, "dry_run": a.dry_run}
    print(json.dumps(out))
    if failed:
        sys.exit(2)


if __name__ == "__main__":
    main()
