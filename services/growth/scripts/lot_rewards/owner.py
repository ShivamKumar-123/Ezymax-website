"""The owner's economics of a cycle, computed by daily.py from the run it already makes and pushed in the status:
the Owner P&L panel (A), the mid-cycle cover projection (D) and the dealing-desk exposure watch (C). Pure: rows in,
numbers out. Every figure is labelled measured / calculated / modelled. The trading book's directional P&L is
never part of revenue, rewards, net or cover; it appears only in the exposure watch, which never touches rewards."""

from __future__ import annotations

import pathlib
import sys
from decimal import Decimal as D

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import config  # noqa: E402
from payout import allocate, apply_fee_cap  # noqa: E402

LABELS = {
    "feeRevenueUsd": "measured commission + calculated spread markup, enrolled clients' executed deals in the window",
    "commissionUsd": "measured (ledger)",
    "markupUsd": "calculated (spread_markups x executed volume)",
    "feeRevenueCompletersUsd": "same, completers' qualifying trades only",
    "rewardsEarnedUsd": "calculated: tiers reached so far, per-client cap (cycle 2+), pool allocation; unpaid until END+1",
    "projectedRewardsUsd": "modelled: each client's current pace carried to day 21, lots only",
    "netUsd": "fee revenue - rewards earned so far",
    "cover": "fee revenue / rewards earned so far",
    "projectedCover": "fee revenue to date / projected rewards",
    "excludes": "Trading P&L of the book is not part of programme economics.",
}


def _d(v) -> D:
    try:
        return D(str(v)) if v not in (None, "") else D("0")
    except Exception:  # noqa: BLE001
        return D("0")


def enrolled_of(clients: list[dict]) -> list[dict]:
    return [c for c in clients if c.get("tier") != "below $100"]


def tier_for_lots(lots: D) -> int | None:
    """The highest ladder tier whose lot threshold `lots` reaches (trades / symbols assumed: modelled)."""
    t = None
    for tier, need, _trades, _symbols, _hedge in config.LADDER:
        if lots >= need:
            t = tier
    return t


def projected_rewards(clients: list[dict], day: int, end_day: int, basis: str | None = None, cap: D | None = None) -> D:
    """Modelled: every enrolled client's qualifying lots at the current pace carried to the end of the cycle, the
    tier that reaches, its reward; never below what is already earned; capped at the pool."""
    basis = basis or config.REWARD_BASIS
    rewards = config.REWARDS[basis]
    day = max(1, day)
    total = D("0")
    for c in enrolled_of(clients):
        lots = _d(c.get("qualifying_lots"))
        pace = lots if day >= end_day else (lots / day) * end_day
        t = tier_for_lots(pace)
        earned = _d(c.get("reward_usd"))
        total += max(rewards[t] if t else D("0"), earned)
    cap = cap if cap is not None else D(str(config.POOL_CAP_USD))
    return min(total, cap)


def owner_pnl(clients: list[dict], fin: list[dict], day: int, end_day: int, cap: D | None = None, fee_cap: bool | None = None) -> dict:
    """The Owner P&L panel for the status payload (floats) - see LABELS."""
    cap = cap if cap is not None else D(str(config.POOL_CAP_USD))
    fee_cap = config.PER_CLIENT_FEE_CAP if fee_cap is None else fee_cap
    enrolled = enrolled_of(clients)
    fee_all = sum((_d(c.get("revenue_fee_all_usd")) if c.get("revenue_fee_all_usd") not in (None, "") else _d(c.get("revenue_fee_usd"))) for c in enrolled)
    commission = sum(_d(c.get("commission_all_usd")) for c in enrolled)
    markup = sum(_d(c.get("markup_all_usd")) for c in enrolled)
    fee_completers = sum(_d(f.get("revenue_fee_usd")) for f in fin)
    capped_rows = apply_fee_cap([dict(f) for f in fin], D(str(config.PER_CLIENT_FEE_CAP_SHARE)), fee_cap)
    paid, _waiting = allocate(capped_rows, cap)
    earned = sum(_d(r["reward_usd"]) for r in paid)
    projected = projected_rewards(clients, day, end_day, cap=cap)
    net = fee_all - earned
    cover = (fee_all / earned) if earned > 0 else None
    pcover = (fee_all / projected) if projected > 0 else None
    return {
        "day": day,
        "endDay": end_day,
        "feeRevenueUsd": float(fee_all),
        "commissionUsd": float(commission),
        "markupUsd": float(markup),
        "feeRevenueCompletersUsd": float(fee_completers),
        "rewardsEarnedUsd": float(earned),
        "rewardsCappedRows": sum(1 for r in capped_rows if r.get("capped") == "y"),
        "poolCapUsd": float(cap),
        "projectedRewardsUsd": float(projected),
        "netUsd": float(net),
        "cover": float(cover) if cover is not None else None,
        "coverTone": cover_tone(cover),
        "projectedCover": float(pcover) if pcover is not None else None,
        "projectedCoverTone": cover_tone(pcover),
        "perClientFeeCap": bool(fee_cap),
        "labels": LABELS,
    }


def cover_tone(cover: D | float | None) -> str:
    if cover is None:
        return "n/a"
    c = D(str(cover))
    if c < D(str(config.COVER_RED)):
        return "red"
    if c < D(str(config.COVER_AMBER)):
        return "amber"
    return "ok"


def exposure_rows(clients: list[dict], pnl_usd: D | None = None, min_lots: D | None = None) -> list[dict]:
    """Dealing-desk watch (not a campaign rule): enrolled clients whose net closed P&L in the window exceeds
    EXPOSURE_PNL_USD with at least EXPOSURE_MIN_RAW_LOTS raw lots. Flags never change a reward."""
    pnl_usd = pnl_usd if pnl_usd is not None else D(str(config.EXPOSURE_PNL_USD))
    min_lots = min_lots if min_lots is not None else D(str(config.EXPOSURE_MIN_RAW_LOTS))
    out = []
    for c in enrolled_of(clients):
        pnl, raw = _d(c.get("net_pnl_usd")), _d(c.get("raw_lots"))
        if pnl > pnl_usd and raw >= min_lots:
            out.append({"userId": int(c["user_id"]), "tier": c.get("tier"), "qualifyingLots": float(_d(c.get("qualifying_lots"))), "rawLots": float(raw), "netPnlUsd": float(pnl), "feeRevenueUsd": float(_d(c.get("revenue_fee_all_usd")) if c.get("revenue_fee_all_usd") not in (None, "") else _d(c.get("revenue_fee_usd"))), "daysActive": int(_d(c.get("active_days")))})
    return sorted(out, key=lambda r: -r["netPnlUsd"])


def exposure_csv_rows(clients: list[dict]) -> list[dict]:
    """exposure_watch.csv: every enrolled client with the watch columns and the flag (y/n)."""
    flagged = {r["userId"] for r in exposure_rows(clients)}
    rows = []
    for c in enrolled_of(clients):
        rows.append({"user_id": c["user_id"], "tier": c.get("tier"), "qualifying_lots": c.get("qualifying_lots"), "raw_lots": c.get("raw_lots", ""), "net_pnl_usd": c.get("net_pnl_usd", ""), "fee_revenue_usd": c.get("revenue_fee_all_usd") or c.get("revenue_fee_usd"), "days_active": c.get("active_days", ""), "flagged": "y" if int(c["user_id"]) in flagged else "n"})
    return rows
