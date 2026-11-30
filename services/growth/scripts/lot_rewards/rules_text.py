"""The published rules text of a cycle (the Client Area post and the public page's source), generated from the
cycle's dates. The qualifying rules never change between cycles (frozen tag `cycle-1-rules-v1`, config hash);
only the dates, the day-10 / day-17 notice dates and, from cycle 2, the early-termination clause under "Campaign
period" differ. The *text* has its own label, `termsVersion`: a hash of the generated wording (dates normalised)
looked up in config.TERMS_VERSIONS - "terms-v1" is cycle 1's exact text, "terms-v2" the text with the clause; any
future wording change produces a new hash and so a new, unlabelled version until the map is extended (a test
guards this). Cycle 1 reproduces client-reports/cycle-1-rules-published.md byte for byte apart from the added
"terms `terms-v1`" token (tests/test_state.py)."""

from __future__ import annotations

import hashlib
import pathlib
import sys
from datetime import date, timedelta

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import config  # noqa: E402
from ops_common import Cycle  # noqa: E402

EARLY_CLOSE_CLAUSE = "Ezymex may end a cycle early by notice in the Client Area; tiers reached before the end time are paid in full; nothing counts after it."
FEE_CAP_TERM = "**Per-client fee cap.** A reward is capped at 50% of the trading fees (commission and spread) your qualifying trades generated in the window. If the cap applies, the capped amount is paid and shown in your Client Area."

# the two canonical cycles the terms hash is computed on (dates fixed, so only the wording moves the hash)
_CANON_V1 = Cycle(n=1, start="2026-11-29T00:00:00+03:00", end="2026-12-19T23:59:59+03:00", rulesVersion="cycle-1-rules-v1", allowEarlyClose=False)
_CANON_V2 = Cycle(n=2, start="2026-12-20T00:00:00+03:00", end="2027-01-09T23:59:59+03:00", rulesVersion="cycle-1-rules-v1", allowEarlyClose=True)
_CANON_V3 = Cycle(n=2, start="2026-12-20T00:00:00+03:00", end="2027-01-09T23:59:59+03:00", rulesVersion="cycle-1-rules-v1", allowEarlyClose=True, perClientFeeCap=True)
_CANON_PUBLISHED = date(2026, 12, 20)


def long_date(d: date) -> str:
    return f"{d.day} {d.strftime('%B')} {d.year}"


def short_date(d: date) -> str:
    return f"{d.day} {d.strftime('%B')}"


def terms_hash(allow_early_close: bool, per_client_fee_cap: bool = False) -> str:
    """sha256[:12] of the wording (the text rendered for a canonical cycle, without the terms token)."""
    canon = _CANON_V3 if per_client_fee_cap else _CANON_V2 if allow_early_close else _CANON_V1
    return hashlib.sha256(_render(canon, _CANON_PUBLISHED, "").encode("utf-8")).hexdigest()[:12]


def terms_version(cycle: Cycle) -> str:
    """"terms-v1" (cycle 1's text), "terms-v2" (with the clause), "terms-v3" (clause + per-client fee cap), or
    "terms-<hash>" for wording not yet labelled."""
    h = terms_hash(cycle.allowEarlyClose, cycle.perClientFeeCap)
    return config.TERMS_VERSIONS.get(h, f"terms-{h}")


def rules_md(cycle: Cycle, published: date | None = None) -> str:
    return _render(cycle, published, f" · terms `{terms_version(cycle)}`")


def _render(cycle: Cycle, published: date | None, terms_token: str) -> str:
    s, e = cycle.start_day(), cycle.end_day()
    pay = e + timedelta(days=1)
    d10, d17 = s + timedelta(days=9), s + timedelta(days=16)
    cap = f"${config.POOL_CAP_USD:,}"
    clause = f" {EARLY_CLOSE_CLAUSE}" if cycle.allowEarlyClose else ""
    fee_cap = f"\n\n{FEE_CAP_TERM}" if cycle.perClientFeeCap else ""
    if cycle.n == 1:
        footer = f"Rules version `{cycle.rulesVersion}` · config hash `{config.RULES_CONFIG_HASH}`{terms_token} · published 2026-11-29; live from 2026-11-29 00:00 server time by operator decision."
    else:
        footer = f"Rules version `{cycle.rulesVersion}` · config hash `{config.RULES_CONFIG_HASH}`{terms_token} · cycle {cycle.n} terms published {(published or cycle.start_day()).isoformat()}."
    return f"""# Lot Rewards — rules (cycle {cycle.n})

**Campaign period.** {long_date(s)}, 00:00:00 to {long_date(e)}, 23:59:59, server time (GMT+3).{clause}

**Who takes part.** All eligible clients are automatically included from {short_date(s)}; no action is needed. Eligible means: a verified (KYC-complete) client aged 18+, with an active real (live) trading account in a Standard, Pro, VIP or Cent group, and at least $100 of credited deposits in total by {short_date(s)} 00:00 server time. A client who first reaches $100 of credited deposits after {short_date(s)} is included from the following day, 00:00 server time, with the same end date. Not included: demo accounts, copy-trading follower and PAMM investor accounts, MAM master accounts, prop accounts, Ezymex staff, and partners trading on accounts they introduced. Eligibility is checked at inclusion, not at award. One entry per client across all their real accounts.

**Qualifying window.** {short_date(s)} 00:00:00 to {short_date(e)} 23:59:59 server time for everyone included on {short_date(s)}; from the inclusion day to {short_date(e)} for clients included later.

**Qualifying trade.** A closed trade on a real account that passes every rule below: not hedged (tiers 3 and 4 only — see "Hedged positions"), held at least 30 minutes, inside the size band for your tier, on a counted instrument, opened and closed inside the window, and not closed on a day the equity floor applied. Partial closes are evaluated separately.

**Lot weighting.** Each qualifying trade counts its volume in standard lots multiplied by: FX majors (EURUSD, GBPUSD, USDJPY, AUDUSD, USDCAD, USDCHF, NZDUSD) ×1.00; all other FX pairs ×0.80; gold, silver, platinum, palladium ×0.30; indices ×0.30; energies and commodities ×0.30. Cryptocurrencies (including BTCUSD, ETHUSD, XRPUSD, SOLUSD and every other crypto CFD), stock CFDs and Ezymex FX Options are **not counted**. On a Cent account 100 cent lots equal 1 standard lot before weighting. Worked examples: 1.00 lot EURUSD = 1.00 qualifying lot; 2.00 lots GBPJPY = 1.60; 1.00 lot XAUUSD = 0.30; 5.00 lots BTCUSD = 0.

**Minimum hold time.** 30 minutes from the position's open time to its close time, both server time, as recorded by the trading engine. The time of order placement is not used. Time while the market is closed counts toward the 30 minutes. A position closed by stop loss, take profit, stop-out, or by Ezymex under the Client Agreement before 30 minutes does not count; the rule is mechanical and applies whatever triggered the close. Each partial close is evaluated on its own: volume closed before 30 minutes does not count, volume closed after does.

**Hedged positions.** A position is hedged for any period during which you hold an opposite-side position on the same symbol on the same account. For tiers 3 and 4, volume of a position that was hedged at any point of its life is not counted. For tiers 1 and 2 it is counted, provided the trade passes every other rule.

**Trade size band.** By deposit tier (credited deposits in total at inclusion): $100 tier 0.10–1.00 lot; $500 tier 0.20–3.00 lots; $2,000 tier 1.00–5.00 lots; $5,000+ tier 1.00–20.00 lots. Trades outside the band are not counted (a 0.05-lot trade on the $100 tier counts 0; a 50-lot trade on the $5,000+ tier counts 0 — it is not capped at 20, it is excluded). Deposits after inclusion do not change the tier for this cycle.

**Filter order.** Hedge exclusion (where it applies), then hold time, then trade size, then instrument, then window, then equity floor. The first rule a trade fails is the reason recorded for it.

**Volume counting.** On close. A position still open when the window ends is not counted, whatever its age.

**Equity floor.** Your account equity must be at least 50% of your tier's qualifying deposit ($50 / $250 / $1,000 / $2,500) at each daily rollover (00:00 server time), measured across all your real accounts. While below, trades closed that day are not counted; counting resumes the day after equity is restored. Volume already counted is never removed.

**Reward ladder.** You receive the reward for the highest tier you reached; reaching 39 lots pays the 15-lot tier — nothing is all-or-nothing.

| Tier | Qualifying lots | Qualifying trades (minimum) | Different symbols (minimum) | Reward |
|---|---|---|---|---|
| 1 | 2 | 3 | 1 (any symbol) | $14 |
| 2 | 15 | 6 | 2 | $107 |
| 3 | 40 | 10 | 3 | $287 |
| 4 | 100 | 15 | 3 | $717 |

A qualifying trade is one closed trade that passed every rule above. There is no minimum number of trading days. Rewards are paid as withdrawable wallet credit, with no trading condition attached, on {short_date(pay)} (the day after the window ends). Withdrawals are permitted throughout the campaign.

**Reward pool.** {cap} in total. Rewards are allocated in the order in which clients reached their tier (server time of the closing trade that reached it) until the pool is used; any client who reaches a tier after that is placed on a published waiting list and paid if the pool is extended.{fee_cap}

**Leaderboard.** There is no ranked competition in this cycle.

**How you are told.** In the Client Area only: a Lot Rewards page with these rules, and in-app notices at day 10 ({short_date(d10)}) and day 17 ({short_date(d17)}) of the window showing lots to your next tier and days left. No e-mail is sent for this campaign.

**Verification.** Ezymex Finance computes every client's qualifying lots from the trading engine's deal records with the published rules after the window ends, and a second independent run must match before any reward is paid. Your trade log is available from support on request, showing each closed trade in the window with its qualifying lots or the rule that excluded it.

**Disqualification and appeal.** Grounds: breach of the Client Agreement, use of more than one client profile, trading on a third party's account, collusion between accounts to generate volume, or an unresolved identity check. Decisions are notified with the reason; appeal to support@ezymex.com within 14 days, answered within 14 days.

**Risk warning: CFDs are complex instruments and come with a high risk of losing money rapidly due to leverage. Consider whether you understand how CFDs work and whether you can afford to take the high risk of losing your money.** Volume rewards do not change that risk; never trade more than you can afford to lose to reach a tier.

---

{footer}
"""


def closed_line(cycle: Cycle, closed_now: bool) -> str:
    """The line appended to the cycle's rules post when the cycle has ended and no new cycle starts."""
    if closed_now:
        return f"**This cycle was closed early on {cycle.closedNowAt} by notice, as the campaign period allows.** Tiers reached before that time are paid in full on the next payout run; nothing after it counts. Lot Rewards is currently closed — the next cycle will be announced here."
    return f"**This cycle ended on {long_date(cycle.end_day())}.** Rewards for tiers reached were paid on {long_date(cycle.payout_day())}. Lot Rewards is currently closed — the next cycle will be announced here."


if __name__ == "__main__":
    import argparse

    p = argparse.ArgumentParser(description="Print the rules text of a cycle (default: the live one from --ops), or the terms hashes.")
    p.add_argument("--ops")
    p.add_argument("--cycle", type=int, help="print the text of this cycle number, rolled from the live one")
    p.add_argument("--hashes", action="store_true", help="print the two terms hashes (for config.TERMS_VERSIONS)")
    a = p.parse_args()
    if a.hashes:
        print(f"terms-v1 {terms_hash(False)}\nterms-v2 {terms_hash(True)}")
        sys.exit(0)
    from ops_common import Ops, next_cycle

    c = Ops(pathlib.Path(a.ops)).cycle if a.ops else Cycle.default()
    while a.cycle and c.n < a.cycle:
        c = next_cycle(c)
    print(rules_md(c), end="")
