"""Qualifying lots of one closed deal, and why a deal counts 0 when it does. Pure: no I/O, no clock.

    qualifying_lots(deal, tier, ctx) -> (lots, reason | None)

`deal` is a Deal; `tier` the client's SizeBand (None = below the $100 tier, so no band applies and the deal counts
0 with reason "size"); `ctx` says what the deal cannot know on its own: whether it was hedged, the window, and
the days on which the equity floor was breached.

The six reasons are tested in the published order - hedged, hold, size, instrument, window, equity_floor - and the
first one that applies is the one recorded (R2: never a silent zero). The order matters for the client's log: a
hedged scalp reads "hedged", not "closed after 11 minutes".

Cent accounts: `volume` must already be in standard lots (the exporter divides cent volume by 100, as the growth
service's calc::lots does).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal as D
from typing import Iterable, Optional

from config import EQUITY_FLOOR_PCT, FX_MAJORS, LADDER, MIN_HOLD_SECONDS, REASONS, SIZE_BANDS, WEIGHTS

ZERO = D("0")


@dataclass(frozen=True)
class Deal:
    deal_id: int
    login: int
    user_id: int
    symbol: str
    asset_class: str  # forex | metals | indices | energies | crypto | stocks (instruments.json)
    side: str  # buy | sell - the side of the POSITION the deal closed
    volume: D  # standard lots closed by this deal
    open_time: datetime
    close_time: datetime
    instrument: str = "cfd"  # cfd | option
    position_ticket: Optional[int] = None  # the engine's position id when the source has it; None from the growth table


@dataclass(frozen=True)
class SizeBand:
    min_deposit: D
    min_lot: D
    max_lot: D
    label: str


@dataclass
class Context:
    window_start: datetime
    window_end: datetime
    hedged: bool = False
    paused_days: frozenset[date] = field(default_factory=frozenset)  # server-time days on which the equity floor was breached
    # Calibration reproduction only (run_cycle.py calibrate --legacy): the design's 8-29 Nov figures were computed
    # without the "opened inside the window" half of the boundary rule. The programme rule is open AND close inside.
    open_anytime: bool = False


SERVER_UTC_OFFSET = timedelta(hours=3)  # the engine's server time (GMT+3): rollover and "the day a deal closed"


def server_day(t: datetime) -> date:
    """The server-time calendar day of a UTC instant."""
    return (t + SERVER_UTC_OFFSET).date()


def weight_class(symbol: str, asset_class: str) -> str:
    """The weighting class: forex splits into majors and minors; everything else is its asset class."""
    if asset_class == "forex":
        return "fx-major" if symbol in FX_MAJORS else "fx-minor"
    return asset_class


def weight_of(symbol: str, asset_class: str, instrument: str = "cfd") -> D:
    if instrument == "option":
        return ZERO
    return WEIGHTS.get(weight_class(symbol, asset_class), ZERO)


def tier_for(deposit_usd: D) -> Optional[SizeBand]:
    """The size band for a client's lifetime credited deposits at opt-in; None below the lowest tier."""
    for min_dep, lo, hi, label in SIZE_BANDS:
        if deposit_usd >= min_dep:
            return SizeBand(min_dep, lo, hi, label)
    return None


def hold_seconds(deal: Deal) -> int:
    return int((deal.close_time - deal.open_time).total_seconds())


def is_hedged(deal: Deal, others: Iterable[Deal]) -> bool:
    """A deal is hedged when the same login held an opposite-side position on the same symbol during any part of
    this deal's life. Inferred from closed deals: two deals overlap when each opened before the other closed. A deal
    never hedges itself, and two closes of the same position (a partial close) are the same side, so never hedge
    each other either."""
    for o in others:
        if o.deal_id == deal.deal_id or o.login != deal.login or o.symbol != deal.symbol or o.side == deal.side:
            continue
        if deal.position_ticket is not None and o.position_ticket == deal.position_ticket:
            continue
        if o.open_time < deal.close_time and deal.open_time < o.close_time:
            return True
    return False


def failing_rules(deal: Deal, tier: Optional[SizeBand], ctx: Context) -> list[str]:
    """Every rule this deal fails, in the published order (empty = it qualifies). The first entry is the reason the
    client sees; the whole list is what lever_impact.py needs to ask "what would this deal do with one rule off"."""
    fails = []
    if ctx.hedged:
        fails.append("hedged")
    if hold_seconds(deal) < MIN_HOLD_SECONDS:
        fails.append("hold")
    if tier is None or not (tier.min_lot <= deal.volume <= tier.max_lot):
        fails.append("size")
    if weight_of(deal.symbol, deal.asset_class, deal.instrument) <= ZERO:
        fails.append("instrument")
    opened_inside = ctx.open_anytime or ctx.window_start <= deal.open_time
    if not (opened_inside and ctx.window_start <= deal.close_time <= ctx.window_end):
        fails.append("window")
    if server_day(deal.close_time) in ctx.paused_days:
        fails.append("equity_floor")
    return fails


def qualifying_lots(deal: Deal, tier: Optional[SizeBand], ctx: Context) -> tuple[D, Optional[str]]:
    """Weighted lots this deal contributes, or (0, reason). Reasons in the published order."""
    fails = failing_rules(deal, tier, ctx)
    if fails:
        return ZERO, fails[0]
    return (deal.volume * weight_of(deal.symbol, deal.asset_class, deal.instrument)).quantize(D("0.0001")), None


@dataclass(frozen=True)
class Totals:
    """A client's qualifying lots, qualifying trades and distinct symbols over the window."""
    lots: D = ZERO
    trades: int = 0
    symbols: int = 0


def hedge_applies(tier: int) -> bool:
    return next(h for t, _, _, _, h in LADDER if t == tier)


def tier_reached(no_hedge: Totals, with_hedge: Optional[Totals] = None, require_trades: bool = True, require_symbols: bool = True, require_hedge: bool = True) -> Optional[int]:
    """Highest ladder tier whose lots, trade count AND distinct-symbol count are met (step-down: progress is never
    wasted). `no_hedge` counts the deals that passed every rule; `with_hedge` counts those that passed every rule
    but the hedge exclusion, and is what tiers 1-2 are judged on (the hedge guard applies at tiers 3-4 only). The
    three flags exist for lever_impact.py only."""
    reached = None
    for tier, lots, trades, symbols, hedge in LADDER:
        tot = no_hedge if (hedge and require_hedge) or with_hedge is None else with_hedge
        if tot.lots >= lots and (not require_trades or tot.trades >= trades) and (not require_symbols or tot.symbols >= symbols):
            reached = tier
    return reached


def next_tier(no_hedge: Totals, with_hedge: Optional[Totals] = None) -> Optional[tuple[int, D]]:
    """The next ladder step not yet reached on lots, judged on the totals that tier uses, for the day-10 / day-17
    prompts."""
    for tier, lots, _, _, hedge in LADDER:
        tot = no_hedge if hedge or with_hedge is None else with_hedge
        if tot.lots < lots:
            return tier, lots - tot.lots
    return None


def equity_floor(tier: Optional[SizeBand]) -> D:
    return (tier.min_deposit * EQUITY_FLOOR_PCT) if tier else ZERO


def paused_days_from_equity(equity_at_rollover: dict[date, D], tier: Optional[SizeBand]) -> frozenset[date]:
    """Days whose closes count 0: the rollover equity that opened the day was below the floor. Volume already
    counted on earlier days is never removed (the rule only pauses counting)."""
    if tier is None:
        return frozenset()
    floor = equity_floor(tier)
    return frozenset(d for d, eq in equity_at_rollover.items() if eq < floor)


def window_for(opted_in_at: datetime, days: int = 21) -> tuple[datetime, datetime]:
    return opted_in_at, opted_in_at + timedelta(days=days)


assert tuple(REASONS) == ("hedged", "hold", "size", "instrument", "window", "equity_floor")
