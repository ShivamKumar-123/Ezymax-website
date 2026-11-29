"""Spread and commission revenue of one executed deal, on two bases. Pure: no I/O.

    fee          = markup x contract size x volume (in USD) + commission     - what the group's price list charges
    full_spread  = (raw spread + markup) x contract size x volume + commission - the whole bid-ask the client crossed

Reproduces C6 of the design (section 4): over 8-29 Nov 2026 live deals the fee basis is $13.10 per qualifying lot
and the full-spread basis $28.66. The B-book trading result never enters here (R4).

Inputs the caller supplies from config files: the instrument row (digits, base_spread, asset_class) from
config/instruments.json, the contract size and quote currency from config/trading-specs.json, the group's spread
markup in points from market-data `spread_markups`, and the USD value of the quote currency (config.FX_USD).
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal as D
from typing import Mapping, Optional

from config import FX_USD, SPREAD_GROUP, SPREAD_MARKUPS_SNAPSHOT


@dataclass(frozen=True)
class Instrument:
    symbol: str
    asset_class: str
    digits: int
    base_spread: D  # raw spread in price units (instruments.json)
    contract_size: D
    quote_ccy: str


@dataclass(frozen=True)
class Revenue:
    markup_usd: D
    full_spread_usd: D
    commission_usd: D

    @property
    def fee(self) -> D:
        return self.markup_usd + self.commission_usd

    @property
    def full(self) -> D:
        return self.full_spread_usd + self.commission_usd


def markup_points(group_code: str, symbol: str, markups: Optional[Mapping[str, Mapping[str, int]]] = None) -> int:
    """The spread markup (points) a trading group pays on a symbol: the symbol's own row, else the group's '*'."""
    table = markups if markups is not None else SPREAD_MARKUPS_SNAPSHOT
    sg = SPREAD_GROUP.get(group_code, "standard")
    g = table.get(sg) or table.get("standard") or {}
    return int(g.get(symbol, g.get("*", 0)))


def deal_revenue(inst: Instrument, group_code: str, volume: D, commission: D, markups=None, fx: Mapping[str, D] = FX_USD) -> Revenue:
    """`volume` in standard lots (cent already divided by 100). Spread revenue is expressed in the quote currency
    then converted to USD at the configured rate; a quote currency without a rate is treated as USD-pegged and
    flagged by the caller (run_cycle.py lists them)."""
    point = D(10) ** -inst.digits
    mk = D(markup_points(group_code, inst.symbol, markups)) * point
    rate = fx.get(inst.quote_ccy, D("1"))
    notional_per_price_unit = inst.contract_size * volume * rate
    return Revenue(
        markup_usd=(mk * notional_per_price_unit).quantize(D("0.0001")),
        full_spread_usd=((inst.base_spread + mk) * notional_per_price_unit).quantize(D("0.0001")),
        commission_usd=D(commission),
    )
