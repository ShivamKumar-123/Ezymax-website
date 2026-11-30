"""The Lot Rewards programme as configured - every number the runner uses, in one place.

Status of each value: CONFIGURED means it is the programme's published rule; CALCULATED means it came out of the
calibration on 8-29 Nov 2026 live deals (client-reports/Ezymex-volume-campaign-design.md, sections 2 and 4);
APPROXIMATE means a conversion rate used to express a quote-currency spread in USD.

Nothing here is read from the environment. Changing a value here changes the next run, which is why cycle 1's
outputs record the config hash they were produced with (run_cycle.py writes it to every CSV header comment).
"""

from decimal import Decimal as D

# ----------------------------------------------------------------------------------------------- weighting (CONFIGURED)
FX_MAJORS = frozenset({"EURUSD", "GBPUSD", "USDJPY", "AUDUSD", "USDCAD", "USDCHF", "NZDUSD"})

# weight by asset class, after the FX major/minor split; 0 = excluded (recorded as reason "instrument")
WEIGHTS = {
    "fx-major": D("1.00"),
    "fx-minor": D("0.80"),
    "metals": D("0.30"),
    "indices": D("0.30"),
    "energies": D("0.30"),
    "crypto": D("0"),
    "stocks": D("0"),
}

# ----------------------------------------------------------------------------------------------- hold (CONFIGURED)
MIN_HOLD_SECONDS = 1800

# ----------------------------------------------------------------------------------------------- tiers and bands (CONFIGURED)
# (min lifetime credited deposits USD, min lot, max lot, label) - highest first; a deal outside the band counts 0
SIZE_BANDS = [
    (D("5000"), D("1.00"), D("20.00"), "$5,000+"),
    (D("2000"), D("1.00"), D("5.00"), "$2,000"),
    (D("500"), D("0.20"), D("3.00"), "$500"),
    (D("100"), D("0.10"), D("1.00"), "$100"),
]

# ----------------------------------------------------------------------------------------------- ladder (CONFIGURED)
# (tier number, qualifying lots, minimum qualifying trades, minimum distinct symbols, hedge exclusion applies) -
# lowest first.
# Distinct symbols scale with the tier (1 / 2 / 3 / 3, changed 2026-12-01 from a flat 3): at 2 lots there is no
# single-pair volume to guard against, and the flat rule excluded clients 691, 527 and 149 from tier 1 - the tier
# whose purpose is visible winners - while preventing no abuse (strict calibration of 8-29 Nov 2026).
# Hedge exclusion applies at tiers 3 and 4 only (changed 2026-12-02): rewards are set at revenue / 3-4, so hedged
# volume always costs the client more in spread and commission than any tier pays back; at tiers 1-2 the rule
# prevented no profitable abuse while touching 21 of 42 clients (many of them reversals the inference cannot tell
# from hedges) and blocking 5 completions. The guard stays at tiers 3-4 and on the leaderboard (Track B, the growth
# service's contests), whose prize values differ.
LADDER = [
    (1, D("2"), 3, 1, False),
    (2, D("15"), 6, 2, False),
    (3, D("40"), 10, 3, True),
    (4, D("100"), 15, 3, True),
]
EQUITY_FLOOR_PCT = D("0.50")  # of the tier's qualifying deposit, at daily rollover 00:00 server time

# reward per tier by basis; the owner picks the basis (R7: config, not code; default "fee")
REWARD_BASIS_DEFAULT = "fee"
REWARDS = {
    # $13.10 per qualifying lot (CALCULATED, markup + commission) x 3 (aggressive multiple)
    "fee": {1: D("8.75"), 2: D("65"), 3: D("175"), 4: D("435")},
    # $28.66 per qualifying lot (CALCULATED, full bid-ask + commission) x 4 (default multiple)
    "full_spread": {1: D("14"), 2: D("107"), 3: D("287"), 4: D("717")},
}
POOL_CAP_USD = None  # [PLACEHOLDER] owner decision; None = no cap applied by the runner (it reports the total instead)

WINDOW_DAYS = 21

# exclusion reasons, in the order they are tested (R2: every zero has one of these)
REASONS = ("hedged", "hold", "size", "instrument", "window", "equity_floor")
# the two ladder rules that act on a client's total rather than on a deal (lever_impact.py reports all eight)
LADDER_RULES = ("min_trades", "min_symbols")

# ----------------------------------------------------------------------------------------------- freeze (cycle 1)
# The rules above are frozen for cycle 1 as git tag `cycle-1-rules-v1`. RULES_CONFIG_HASH is the sha256[:12] of this
# file with the two RULES_* lines removed (run_cycle.py computes it the same way and writes both into every CSV);
# tests/test_freeze.py fails the moment any value in this file changes without this hash being updated on purpose.
RULES_VERSION = "cycle-1-rules-v1"
RULES_CONFIG_HASH = "d589602c8b69"  # frozen 2026-12-02 (git tag cycle-1-rules-v1)

# ----------------------------------------------------------------------------------------------- revenue (CONFIGURED / APPROXIMATE)
# trading group -> spread group in market-data (groups.spread_group)
SPREAD_GROUP = {"standard": "standard", "pro": "pro", "vip": "ecn", "cent": "cent", "copy": "standard"}
# spread_markups as configured on 29 Nov 2026 (points; '*' = group default) - run_cycle.py refreshes these from the DB
SPREAD_MARKUPS_SNAPSHOT = {
    "standard": {"*": 10, "XAUUSD": 29},
    "pro": {"*": 3, "XAUUSD": 14},
    "ecn": {"*": 0, "XAUUSD": 0},
    "cent": {"*": 10},
}
# USD value of one unit of quote currency, over the calibration window (APPROXIMATE; JPY from the terminal's own quote)
FX_USD = {
    "USD": D("1"), "JPY": D("1") / D("158"), "CAD": D("1") / D("1.40"), "CHF": D("1") / D("0.80"), "INR": D("1") / D("84.5"),
    "AUD": D("0.65"), "NZD": D("0.58"), "GBP": D("1.32"), "EUR": D("1.09"), "SGD": D("0.75"), "HKD": D("0.128"),
    "MXN": D("0.049"), "ZAR": D("0.055"), "TRY": D("0.029"), "SEK": D("0.092"), "NOK": D("0.091"), "DKK": D("0.146"),
    "PLN": D("0.25"), "CNH": D("0.139"),
}
# calibration results the acceptance test checks against (CALCULATED, design section 2 / 4)
CALIBRATION_TARGETS = {"qualifying_lots_total": D("271"), "p99": D("143"), "p90": D("3.3"), "median": D("0"), "clients_at_2_lots": 6, "fee_per_qualifying_lot": D("13.10")}

# groups whose accounts never take part (copy/PAMM investors, MAM masters, prop) and the only account kind that does
EXCLUDED_GROUPS = frozenset({"copy", "copy-netting", "pamm", "mam", "prop"})
LIVE_KIND = "live"

# ===== OPERATIONS (per cycle; not rules - below this marker nothing enters the rules hash) ======================
# The live cycle. Cycle 1 (set by the operator, client-reports/cycle-1-inputs.md) is the default written here; from
# the roll-over to cycle 2 the runner keeps the live cycle in <ops>/cycle.json and points LOT_REWARDS_CYCLE_FILE at
# it (ops_common.Ops does this, for itself and for the scripts it starts), so these values follow that file.
# Dates are server time (GMT+3). An early close (allowEarlyClose, cycle 2 on) freezes `end` at the instant of the
# owner's decision; cycle 1's published rules have no such clause, so cycle 1 cannot be closed early.
import json as _json  # noqa: E402  (below the marker: not part of the rules hash)
import os as _os  # noqa: E402


def _cycle_file() -> dict:
    f = _os.environ.get("LOT_REWARDS_CYCLE_FILE")
    if not f or not _os.path.exists(f):
        return {}
    with open(f, encoding="utf-8") as fh:
        return _json.load(fh)


_CYCLE = _cycle_file()
CYCLE_N = int(_CYCLE.get("n", 1))
CAMPAIGN_START = _CYCLE.get("start", "2026-11-29T00:00:00+03:00")  # cycle 1: live from 29 Nov, retroactive to midnight (operator)
CAMPAIGN_END = _CYCLE.get("end", "2026-12-19T23:59:59+03:00")  # 21 days
ALLOW_EARLY_CLOSE = bool(_CYCLE.get("allowEarlyClose", False))  # cycle 1: False (no clause in its rules)
PER_CLIENT_FEE_CAP = bool(_CYCLE.get("perClientFeeCap", False))  # cycle 1: False (not a published term of cycle 1); True from cycle 2
CLIENT_AREA_POST_ID = _CYCLE.get("postId", 3)  # the rules post in the Client Area (/updates/<id>)
DASHBOARD_BANNER_ID = _CYCLE.get("bannerId", 4)  # the dashboard banner of the live cycle
PUBLIC_RULES_URL = "https://ezymex.com/trade-to-win"  # the Lot Rewards page, reskinned as "Trade to Win" (the old path 301s here)
# The published text's own label (rules_text.terms_version): sha256[:12] of the wording -> label. A wording change
# yields a new hash and an unlabelled "terms-<hash>" until added here (tests/test_state.py guards the two known ones).
TERMS_VERSIONS = {"3e5fbe7e17f7": "terms-v1", "a0899518c9b5": "terms-v2", "19de28e47647": "terms-v3"}  # v1 = cycle 1's exact text; v2 = + early-termination clause; v3 = + per-client fee cap (cycle 2 on)
REWARD_BASIS = "full_spread"  # overrides REWARD_BASIS_DEFAULT for this cycle
POOL_CAP_USD = 1500  # overrides the placeholder above; allocation by completion time, then a waiting list
LEADERBOARD = "skip"  # Track B not run in cycle 1
OPTIN_MODE = "auto"  # every eligible client is enrolled at CAMPAIGN_START; later eligible clients on their first eligible day
NOTIFICATIONS = "in-app"  # in-app notifications and dashboard banners only; no email, ever
PAYOUT_MODE = "auto"  # payout.py --execute from daily.py on CAMPAIGN_END + 1 day, double-run match, cap, idempotent
PAYOUT_DAY_OFFSET = 1  # days after CAMPAIGN_END (12-20): payout; +2 (12-21): close
TRIPWIRE_MAX_REWARD_SHARE = D("0.6")  # payout.py refuses (PAUSE) when rewards > 60% of completers' measured fee revenue, on a cap breach, or on zero / missing revenue
PER_CLIENT_FEE_CAP_SHARE = D("0.5")  # from cycle 2 (cycle.json perClientFeeCap): reward <= 50% of the client's own qualifying-trade fees (published term)
EXPOSURE_PNL_USD = D("500")  # dealing-desk watch (not a campaign rule): flag enrolled clients with net closed P&L above this ...
EXPOSURE_MIN_RAW_LOTS = D("20")  # ... and at least this many raw lots in the window; flags never touch rewards
COVER_AMBER = D("2.0")  # owner P&L panel: cover (fee revenue / rewards) below this is amber ...
COVER_RED = D("1.67")  # ... and below this red (= 1 / TRIPWIRE_MAX_REWARD_SHARE)
TEST_USER_ID = None  # internal test account for the live test; None = money-path test stays a dry run
OPTINS_PATH = "/home/ezymex/lot-rewards/optins.csv"
GATE_0 = "waived-by-operator"  # existing restricted-regions handling and standard risk warning apply unchanged
# Who is enrolled: KYC verified, lifetime credited deposits >= $100 at CAMPAIGN_START, an active live account in a
# group that takes part, not staff, not a partner trading an account they introduced (the IB service's
# self-referral flag, unless cleared), not in a restricted region. The platform has no country block list in code
# today (per-client restrictions only), so `countries_excluded` is empty and recorded as such.
ELIGIBILITY = {
    "kyc_status": ["verified"],
    "min_lifetime_deposits_usd": 100,
    "groups_excluded": sorted(EXCLUDED_GROUPS),
    "exclude_staff_emails": True,
    "exclude_ib_self_referral": True,
    "countries_excluded": [],
    "user_status": ["active"],
}
