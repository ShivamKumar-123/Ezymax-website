"""The published rules text of a Trading Competition window (the public rules page's source and the Client Area
post), generated from the window's dates and the live prize table. Every condition that affects eligibility or an
award is in this text; nothing is applied that is not published here.

The wording has its own label, `termsVersion`: sha256[:12] of the generated text with the dates normalised, looked
up in config.TERMS_VERSIONS - "comp-terms-v1" is the launch wording; any change produces a new, unlabelled version
until the map is extended (tests/test_rules.py guards this).
"""

from __future__ import annotations

import hashlib
import pathlib
import sys
from datetime import date, timedelta

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import comp_config as config  # noqa: E402
from comp_ops import Window, long_date, short_date  # noqa: E402

# the canonical window the terms hash is computed on (dates fixed, so only the wording moves the hash)
_CANON = Window(n=1, start="2026-12-01T00:00:00+03:00", end="2026-12-30T23:59:59+03:00", rulesVersion="competition-rules-v1", allowEarlyClose=True)
_CANON_PRIZES = [
    {"depositTier": 100, "positionFrom": 1, "positionTo": 1, "name": "First prize"},
    {"depositTier": 300, "positionFrom": 1, "positionTo": 1, "name": "First prize"},
    {"depositTier": 1000, "positionFrom": 1, "positionTo": 1, "name": "First prize"},
]
SEPARATOR = "\n---\n"
EARLY_CLOSE_CLAUSE = "Ezymex may end a window early by notice in the Client Area; the ranking is then final at that time and awards are made on the published basis; nothing after it counts."


def terms_hash() -> str:
    """The wording only: the canonical window's text without its footer (which carries the version tokens, not
    wording) and without the terms token itself."""
    text = _render(_CANON, _CANON_PRIZES, "")
    body = text.split(SEPARATOR)[0]
    return hashlib.sha256(body.encode("utf-8")).hexdigest()[:12]


def terms_version() -> str:
    h = terms_hash()
    return config.TERMS_VERSIONS.get(h, f"comp-terms-{h}")


def rules_md(window: Window, prizes: list[dict]) -> str:
    return _render(window, prizes, f" · terms `{terms_version()}`")


def _position_label(a: int, b: int) -> str:
    def ord_(n: int) -> str:
        suffix = "th" if n % 100 in (11, 12, 13) else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
        return f"{n}{suffix}"

    return ord_(a) if a == b else f"{ord_(a)}–{ord_(b)}"


def prize_table(prizes: list[dict], tiers=None) -> str:
    """One pipe table of the live prize table: deposit tier, position, prize. Costs are never published."""
    rows = []
    tiers = tiers or config.DEPOSIT_TIERS
    for t in tiers:
        mine = sorted((p for p in prizes if int(p.get("depositTier", p.get("deposit_tier", 0))) == int(t) and p.get("active", True)), key=lambda p: int(p.get("positionFrom", p.get("position_from", 1))))
        for p in mine:
            a = int(p.get("positionFrom", p.get("position_from", 1)))
            b = int(p.get("positionTo", p.get("position_to", a)))
            rows.append(f"| ${int(t):,} | {_position_label(a, b)} | {p.get('name', '')} |")
    head = "| Deposit tier (first deposit) | Position | Prize |\n|---|---|---|"
    return head + ("\n" + "\n".join(rows) if rows else "")


def _render(window: Window, prizes: list[dict], terms_token: str) -> str:
    import rank as _rank

    r = _rank.Rules.of(window.api_window() if hasattr(window, 'api_window') else window)
    s, e = window.start_day(), window.end_day()
    award = e + timedelta(days=config.AWARD_DAY_OFFSET)
    notices = ", ".join(short_date(s + timedelta(days=d - 1)) for d in config.NOTICE_DAYS)
    tiers = ", ".join(f"${int(t):,}" for t in r.deposit_tiers)
    sh = r.shares
    ordinal = {1: "1st", 2: "2nd", 3: "3rd"}
    shares = ", ".join(f"{ordinal.get(p, f'{p}th')} {v * 100:.0f}%" for p, v in sorted(sh.items())) + f", and positions {r.positions_split[0]}–{r.positions_split[1]} split {r.split_share * 100:.0f}% equally"
    clause = f" {EARLY_CLOSE_CLAUSE}" if window.allowEarlyClose else ""
    grounds = ", ".join(config.DISQUALIFICATION_GROUNDS)
    return f"""# Trading Competition — rules (window {window.n})

**Competition period.** {long_date(s)}, 00:00:00 to {long_date(e)}, 23:59:59, server time (GMT+3).{clause}

**How you enter.** Your first-ever deposit on Ezymex, credited inside the competition period, enters you in the tier it reaches: {tiers}. One entry per client across all their accounts. A client who had any credited deposit before the period cannot enter by depositing again, and a later deposit never moves an entrant to a higher tier — the tier is fixed by the first deposit.

**Who takes part.** Self-directed retail accounts only: a verified (KYC-complete) client aged 18+, with an active real (live) trading account in a Standard, Pro, VIP or Cent group. Not eligible: clients introduced by a partner (IB-referred), managed accounts, copy-trading follower and PAMM investor accounts, MAM master accounts, prop accounts, Ezymex staff, partners trading on accounts they introduced, and clients in restricted regions. Eligibility is checked at entry and again before any award.

**Ranking.** Entrants are ranked within their tier by qualifying lots closed inside the period. A qualifying trade is a closed trade on a real account that passes every rule below: held at least 30 minutes, inside the size band of your tier, on a counted instrument, opened and closed inside the period, not hedged, and not closed on a day the equity floor applied. Volume counts on close.

**Lot weighting.** Each qualifying trade counts its volume in standard lots multiplied by: FX majors (EURUSD, GBPUSD, USDJPY, AUDUSD, USDCAD, USDCHF, NZDUSD) ×1.00; all other FX pairs ×0.80; gold, silver, platinum, palladium ×0.30; indices ×0.30; energies and commodities ×0.30. Cryptocurrencies, stock CFDs and Ezymex FX Options are **not counted**. On a Cent account 100 cent lots equal 1 standard lot before weighting.

**Minimum hold time.** 30 minutes from the position's open time to its close time, server time, as recorded by the trading engine. A position closed by stop loss, take profit, stop-out or by Ezymex before 30 minutes does not count; the rule is mechanical. Each partial close is evaluated on its own.

**Hedged positions.** Volume of a position that was hedged at any point of its life — an opposite-side position on the same symbol on the same account — is not counted for the ranking.

**Trade size band.** By the deposit band your first deposit falls in, as published: $100–$499 → 0.10–1.00 lot; $500–$1,999 → 0.20–3.00 lots; $2,000–$4,999 → 1.00–5.00 lots; $5,000+ → 1.00–20.00 lots. A trade outside your band is not counted.

**Equity floor and withdrawals.** Withdrawals are permitted throughout. Your account equity must be at least {config.EQUITY_FLOOR_PCT * 100:.0f}% of your tier's deposit at each daily rollover (00:00 server time); on a day that opens below the floor, that day's closes do not count for the ranking. Volume already counted is never removed.

**Ties.** Equal qualifying lots are separated by the earlier server-time close of the trade that reached that count.

**The prizes.**

{prize_table(prizes, r.deposit_tiers)}

Prizes are per tier and per position. A position with no qualified entrant is not awarded.

**Minimum entrants.** A tier awards its prizes only when it has at least {r.min_qualified} qualified entrants (an entrant with at least one qualifying trade). Below that, the tier's prizes roll to the next window and nothing is awarded in it.

**Cover gate and the cash alternative.** A tier's prizes are awarded in full when the trading fees (commission and spread) generated by that tier's entrants over the period are at least {r.cover_multiple}× the total cost of that tier's prizes. Otherwise each winning position receives a cash award instead: its share of {r.cash_share * 100:.0f}% of that tier's fee revenue, with shares {shares}; cash awards are credited to your wallet as withdrawable balance on {short_date(award)}.

**Fair play.** Grounds for disqualification: {grounds}. Latency arbitrage or any abuse of pricing is disqualified and recorded with its reason. Decisions are notified with the reason.

**How you are told.** In the Client Area only: this rules page, your position in in-app notices on {notices}, and the result after the period ends. No e-mail is sent for this competition.

**Verification.** Ezymex Finance computes every entrant's qualifying lots from the trading engine's deal records with the published rules after the period ends, and a second independent run must match before any award. Your trade log is available from support on request.

**Disputes.** Write to support@ezymex.com within 14 days of the result; disputes are answered within 14 days. Physical prizes are arranged with the winner directly after identity confirmation; a winner may ask for the published cash alternative instead.

**Risk warning: CFDs are complex instruments and come with a high risk of losing money rapidly due to leverage. Consider whether you understand how CFDs work and whether you can afford to take the high risk of losing your money.** A competition does not change that risk; never trade more than you can afford to lose to reach a position.

---

Rules version `{window.rulesVersion}` · config hash `{config.RULES_CONFIG_HASH}`{terms_token} · window {window.n} terms published {window.start_day().isoformat()}.
"""


def closed_line(window: Window, closed_now: bool) -> str:
    if closed_now:
        return f"**This window was closed early on {window.closedNowAt} by notice, as the competition period allows.** The ranking is final at that time and awards are made on the published basis. The Trading Competition is currently closed — the next window will be announced here."
    return f"**This window ended on {long_date(window.end_day())}.** Awards were made on {long_date(window.award_day())}. The Trading Competition is currently closed — the next window will be announced here."


if __name__ == "__main__":
    import argparse
    import json

    p = argparse.ArgumentParser(description="Print a window's rules text, or the terms hash.")
    p.add_argument("--ops")
    p.add_argument("--prizes", help="prizes.json (the admin table); default: the canonical placeholders")
    p.add_argument("--hash", action="store_true")
    a = p.parse_args()
    if a.hash:
        print(f"{terms_version()} {terms_hash()}")
        sys.exit(0)
    from comp_ops import Ops

    w = Ops(pathlib.Path(a.ops)).window if a.ops else Window.default()
    prizes = json.loads(pathlib.Path(a.prizes).read_text(encoding="utf-8")) if a.prizes else _CANON_PRIZES
    print(rules_md(w, prizes), end="")
