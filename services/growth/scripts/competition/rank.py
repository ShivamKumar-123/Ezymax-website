"""Entry, ranking, the cover gate and the cash alternative. Pure: no I/O, no clock, no database.

Everything the Trading Competition decides is here, so every decision can be tested against the published rules:

    entry_tier(first_deposit_usd, credited_at, window)   -> 100 | 300 | 1000 | None
    rank_tier(entrants)                                   -> [{rank, user_id, lots, ...}] (ties: earlier final close)
    cover(fee_revenue_usd, prize_cost_usd)                -> Decimal | None
    gate_for(tier_rows, prize_rows)                       -> ("open" | "cash" | "rolled", why)
    cash_awards(fee_revenue_usd, positions)               -> {position: USD}

The ranking metric itself is Lot Rewards' `qualify.qualifying_lots` - this module never recomputes lots, it only
orders the totals the exporter produced with that function.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_DOWN, Decimal as D

import comp_config as config

ZERO = D("0")


@dataclass(frozen=True)
class Rules:
    """The published numbers of ONE window. The defaults are config.py's; a window may carry the owner's values
    (set for the next window in the Back Office and written into window.json when the window rolls), so an open
    window is always judged by the terms it published."""

    deposit_tiers: tuple = tuple(config.DEPOSIT_TIERS)
    min_qualified: int = config.MIN_QUALIFIED_ENTRANTS
    cover_multiple: D = config.COVER_MULTIPLE
    cash_share: D = config.CASH_SHARE
    position_shares: tuple = tuple(sorted(config.POSITION_SHARES.items()))
    positions_split: tuple = config.POSITIONS_SPLIT
    split_share: D = config.SPLIT_SHARE
    qualified_min_trades: int = config.QUALIFIED_MIN_TRADES

    @property
    def shares(self) -> dict:
        return {int(k): D(str(v)) for k, v in self.position_shares}

    @classmethod
    def of(cls, window) -> "Rules":
        """The rules of a window object (ops_common.Window) or of a window dict from the API."""
        if window is None:
            return DEFAULT
        get = window.get if isinstance(window, dict) else lambda k, d=None: getattr(window, k, d)
        shares = get("positionShares") or None
        return cls(
            deposit_tiers=tuple(D(str(x)) for x in (get("depositTiers") or config.DEPOSIT_TIERS)),
            min_qualified=int(get("minQualifiedEntrants") or config.MIN_QUALIFIED_ENTRANTS),
            cover_multiple=D(str(get("coverMultiple") or config.COVER_MULTIPLE)),
            cash_share=D(str(get("cashShare") or config.CASH_SHARE)),
            position_shares=tuple(sorted(((int(k), D(str(v))) for k, v in shares.items()))) if shares else tuple(sorted(config.POSITION_SHARES.items())),
            positions_split=tuple(get("positionsSplit") or config.POSITIONS_SPLIT),
            split_share=D(str(get("splitShare") or config.SPLIT_SHARE)),
        )


DEFAULT = Rules()


# ------------------------------------------------------------------------------------------------ entry
def entry_tier(first_deposit_usd: D | None, credited_at, window_start, window_end, rules: Rules = DEFAULT) -> D | None:
    """The tier a client's FIRST-EVER deposit enters them in, or None. The deposit must be credited inside the
    window (an existing client who tops up does not enter) and reach the lowest tier; the tier is the highest one
    the first deposit reaches and never moves afterwards."""
    if first_deposit_usd is None or credited_at is None:
        return None
    if not (window_start <= credited_at <= window_end):
        return None
    reached = [t for t in rules.deposit_tiers if first_deposit_usd >= t]
    return max(reached) if reached else None


def is_qualified(row: dict, rules: Rules = DEFAULT) -> bool:
    """A qualified entrant: at least the minimum number of qualifying trades (the minimum-entrants rule counts
    these, not everyone who deposited). A disqualified entrant never qualifies and never ranks."""
    if row.get("disqualified") in (True, "y", "true", "True"):
        return False
    return int(row.get("qualifying_trades") or 0) >= rules.qualified_min_trades and D(str(row.get("qualifying_lots") or 0)) > ZERO


# ------------------------------------------------------------------------------------------------ ranking
def rank_tier(entrants: list[dict], rules: Rules = DEFAULT) -> list[dict]:
    """Entrants of one tier in competition order: most qualifying lots first; a tie is broken by the earlier
    server-time close of the trade that reached the final count, then by the lower user id (deterministic).
    Entrants with no qualifying lots are ranked last and never receive a position."""
    ordered = sorted(
        entrants,
        key=lambda r: (not is_qualified(r, rules), -D(str(r.get("qualifying_lots") or 0)), str(r.get("last_qualifying_close") or "9999"), int(r["user_id"])),
    )
    out, rank = [], 0
    for r in ordered:
        ok = is_qualified(r, rules)
        if ok:
            rank += 1
        out.append({**r, "rank": rank if ok else None, "qualified": ok})
    return out


def leaderboard(ranked: list[dict], pseudonyms: dict[int, str], top: int = 10) -> list[dict]:
    """The public leaderboard of a tier: rank, pseudonym, lots. Never an id, never a name."""
    rows = []
    for r in ranked:
        if r.get("rank") is None or r["rank"] > top:
            continue
        rows.append({"rank": r["rank"], "name": pseudonyms.get(int(r["user_id"]), f"Trader #{r['rank']}"), "lots": float(D(str(r['qualifying_lots'])).quantize(D('0.01')))})
    return rows


# ------------------------------------------------------------------------------------------------ the cover gate
def prize_cost(prize_rows: list[dict]) -> tuple[D | None, bool]:
    """(total cost of a tier's prizes, every cost known). One prize without a cost makes the total unknown: the
    gate then treats the tier as cash-alternative only - nothing physical is promised without a cost on file."""
    total, known = ZERO, True
    for p in prize_rows:
        c = p.get("prizeCostUsd", p.get("prize_cost_usd"))
        if c is None or str(c).strip() == "":
            known = False
            continue
        n = int(p.get("positionTo", p.get("position_to", 1))) - int(p.get("positionFrom", p.get("position_from", 1))) + 1
        total += D(str(c)) * n
    return (total if known else None), known


def cover(fee_revenue_usd: D | None, cost_usd: D | None) -> D | None:
    """Fee revenue ÷ prize cost. None when the cost is unknown or zero (nothing to cover)."""
    if fee_revenue_usd is None or cost_usd is None or cost_usd <= ZERO:
        return None
    return (D(fee_revenue_usd) / cost_usd).quantize(D("0.01"))


def gate_for(qualified_entrants: int, fee_revenue_usd: D | None, prize_rows: list[dict], rules: Rules = DEFAULT) -> tuple[str, str]:
    """The published gate of one tier, as a (status, why) pair:

      rolled  fewer than MIN_QUALIFIED_ENTRANTS qualified entrants: the tier's prizes roll to the next window
      open    fee revenue >= COVER_MULTIPLE x the tier's total prize cost: the prizes are awarded in full
      cash    otherwise (including: a prize without a cost on file): the published cash alternative applies
    """
    if qualified_entrants < rules.min_qualified:
        return "rolled", f"{qualified_entrants} qualified entrants, fewer than the published minimum of {rules.min_qualified}: the prizes roll to the next window"
    cost, known = prize_cost(prize_rows)
    if not known or cost is None:
        return "cash", "a prize in this tier has no cost on file: the published cash alternative applies"
    if cost <= ZERO:
        return "cash", "no prize cost in this tier: the published cash alternative applies"
    fee = D(fee_revenue_usd or 0)
    c = cover(fee, cost)
    if fee >= cost * rules.cover_multiple:
        return "open", f"fee revenue ${fee:.2f} covers the ${cost:.2f} prize cost {c}x (minimum {rules.cover_multiple}x): the prizes are awarded"
    return "cash", f"fee revenue ${fee:.2f} covers the ${cost:.2f} prize cost {c or 0}x, below the published {rules.cover_multiple}x: the cash alternative applies"


def active_prizes(prize_rows: list[dict]) -> list[dict]:
    """Only the prizes the owner left active; an inactive row is not awarded and costs nothing."""
    return [p for p in prize_rows if p.get("active", True)]


def cover_tone(c: D | float | None) -> str:
    if c is None:
        return "n/a"
    c = D(str(c))
    if c >= config.COVER_AMBER:
        return "ok"
    if c >= config.COVER_RED:
        return "amber"
    return "red"


# ------------------------------------------------------------------------------------------------ the cash alternative
def cash_awards(fee_revenue_usd: D | None, positions: list[int], rules: Rules = DEFAULT) -> dict[int, D]:
    """The published cash alternative: each winning position receives

        position share x CASH_SHARE x the tier's fee revenue

    with shares 1st 60%, 2nd 20%, 3rd 10% and positions 4-10 splitting 10% equally. `positions` is the tier's own
    prize positions (a tier that lists only three positions pays only those three; the 4-10 share is then split
    among the listed positions in that band, or not paid at all when none is listed). Rounded down to the cent, so
    the total can never exceed the share.
    """
    fee = D(fee_revenue_usd or 0)
    pool = (fee * rules.cash_share)
    out: dict[int, D] = {}
    lo, hi = rules.positions_split
    shares = rules.shares
    split_positions = [p for p in positions if lo <= p <= hi and p not in shares]
    for p in sorted(positions):
        if p in shares:
            share = shares[p]
        elif p in split_positions:
            share = rules.split_share / D(len(split_positions))
        else:
            continue
        out[p] = max(ZERO, (pool * share).quantize(D("0.01"), rounding=ROUND_DOWN))
    return out


def expand_positions(prize_rows: list[dict]) -> list[tuple[int, dict]]:
    """A tier's prize table as one (position, prize row) pair per position: "2nd-10th" is nine positions with the
    same prize name."""
    out = []
    for p in sorted(prize_rows, key=lambda x: int(x.get("positionFrom", x.get("position_from", 1)))):
        a = int(p.get("positionFrom", p.get("position_from", 1)))
        b = int(p.get("positionTo", p.get("position_to", a)))
        for pos in range(a, b + 1):
            out.append((pos, p))
    return out


def awards_for_tier(ranked: list[dict], prize_rows: list[dict], fee_revenue_usd: D | None, rules: Rules = DEFAULT) -> tuple[str, str, list[dict]]:
    """(gate, why, award rows) of one tier. One row per awarded position, in position order:

        {position, user_id, lots, prize_name, award_kind: prize|cash|rolled, cash_usd}

    `rolled` returns no rows (nothing is awarded; the prizes move to the next window). A position without an
    entrant is simply not awarded.
    """
    qualified = [r for r in ranked if r.get("qualified")]
    gate, why = gate_for(len(qualified), fee_revenue_usd, prize_rows, rules)
    if gate == "rolled":
        return gate, why, []
    positions = expand_positions(prize_rows)
    cash = cash_awards(fee_revenue_usd, [p for p, _ in positions], rules) if gate == "cash" else {}
    rows = []
    for pos, prize in positions:
        winner = next((r for r in qualified if r["rank"] == pos), None)
        if winner is None:
            continue
        rows.append({
            "position": pos,
            "user_id": int(winner["user_id"]),
            "lots": D(str(winner["qualifying_lots"])),
            "prize_name": prize.get("name", ""),
            "award_kind": "prize" if gate == "open" else "cash",
            "cash_usd": cash.get(pos, ZERO) if gate == "cash" else ZERO,
        })
    return gate, why, rows
