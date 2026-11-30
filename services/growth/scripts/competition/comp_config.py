"""The Trading Competition as configured - every number the runner uses, in one place.

Ranked programme beside Lot Rewards: a client's FIRST-EVER deposit, credited inside the window, enters them in a
deposit tier; entrants are ranked by qualifying lots (the Lot Rewards qualification, unchanged); prizes go by
position; the owner never loses because a tier's physical prizes are awarded only when the tier's entrants
generated enough fee revenue (the published cover gate), else the published cash alternative applies.

Everything above the OPERATIONS marker is a published rule and enters RULES_CONFIG_HASH (tests/test_freeze.py);
below the marker are the per-window operations values (dates from window.json, labels, thresholds for the admin
panel's colours), which never move the hash.
"""

from decimal import Decimal as D

# ----------------------------------------------------------------------------------------------- entry (CONFIGURED)
# deposit tiers in USD: a client enters the highest tier their first-ever deposit reaches; later deposits never move
# them; existing clients (any credited deposit before the window) cannot enter by topping up
DEPOSIT_TIERS = (D("100"), D("300"), D("1000"))
WINDOW_DAYS = 30

# ----------------------------------------------------------------------------------------------- ranking (CONFIGURED)
# the metric is Lot Rewards' qualifying lots (qualify.qualifying_lots: weighting, 30-minute hold, the size band of
# the client's deposit tier, counted instruments, inside the window, equity floor); hedged volume is excluded for
# every entrant (the ranking is a competition, like Lot Rewards tiers 3-4)
HEDGE_EXCLUSION = True
# ties: the entrant who reached the final lot count earlier (server time of the closing trade) ranks higher
TIE_BREAK = "earlier_final_close"
# "qualified entrant": an entrant with at least this many qualifying trades (the minimum-entrants rule counts these)
QUALIFIED_MIN_TRADES = 1
# equity floor: below this share of the tier deposit at daily rollover (00:00 server time) the day's closes count 0
EQUITY_FLOOR_PCT = D("0.50")

# ----------------------------------------------------------------------------------------------- eligibility (CONFIGURED)
EXCLUDED_GROUPS = frozenset({"copy", "copy-netting", "pamm", "mam", "prop"})
ELIGIBILITY = {
    "kyc_status": ["verified"],
    "user_status": ["active"],
    "exclude_staff_emails": True,
    "exclude_ib_referred": True,  # a client with an IB / referrer upline is not self-directed for this programme
    "exclude_ib_self_referral": True,
    "groups_excluded": sorted(EXCLUDED_GROUPS),
    "countries_excluded": [],  # the platform has no country block list in code; per-client restrictions apply
}

# ----------------------------------------------------------------------------------------------- the cover gate (CONFIGURED)
# a tier's physical prizes are awarded in full only when the tier's entrants' measured fee revenue over the window
# (commission + spread markup, revenue.py) is at least COVER_MULTIPLE x the tier's total prize cost; otherwise the
# published cash alternative: each winning position receives POSITION_SHARES[position] x CASH_SHARE x the tier's
# fee revenue. An unset prize cost = cash alternative only (nothing physical is promised without a cost on file).
COVER_MULTIPLE = D("2.0")
CASH_SHARE = D("0.25")
POSITION_SHARES = {1: D("0.60"), 2: D("0.20"), 3: D("0.10")}
POSITIONS_SPLIT = (4, 10)  # positions 4-10 split this share equally ...
SPLIT_SHARE = D("0.10")  # ... (when a tier's prize table lists fewer positions, the split goes to those listed)
# fewer qualified entrants than this in a tier: that tier's prizes roll to the next window (nothing awarded)
MIN_QUALIFIED_ENTRANTS = 10

# ----------------------------------------------------------------------------------------------- fair play (CONFIGURED)
DISQUALIFICATION_GROUNDS = ("latency arbitrage", "trading on a third party's account", "more than one client profile", "collusion between accounts to generate volume", "an unresolved identity check", "breach of the Client Agreement")

# ----------------------------------------------------------------------------------------------- freeze
RULES_VERSION = "competition-rules-v1"
RULES_CONFIG_HASH = "70bc8b4728c6"  # frozen at launch (tests/test_freeze.py)

# ===== OPERATIONS (per window; not rules - below this marker nothing enters the rules hash) ====================
import json as _json  # noqa: E402
import os as _os  # noqa: E402


def _window_file() -> dict:
    f = _os.environ.get("COMPETITION_WINDOW_FILE")
    if not f or not _os.path.exists(f):
        return {}
    with open(f, encoding="utf-8") as fh:
        return _json.load(fh)


_WINDOW = _window_file()
WINDOW_N = int(_WINDOW.get("n", 1))
WINDOW_START = _WINDOW.get("start", "2026-12-01T00:00:00+03:00")  # window 1 (operator decision at launch)
WINDOW_END = _WINDOW.get("end", "2026-12-30T23:59:59+03:00")  # 30 days
ALLOW_EARLY_CLOSE = bool(_WINDOW.get("allowEarlyClose", True))  # the clause is part of the rules from window 1
PUBLIC_RULES_URL = "https://ezymex.com/trading-competition/terms"  # reached from the homepage line and the Client Area only
PUBLIC_PAGE_PATHS = ("/trading-competition/terms", "/")  # every page that must stop showing a closed window
PUBLIC_MUST_PATHS = ("/trading-competition/terms",)  # where the live window's dates are published
HOMEPAGE_PATH = "/"
SECTION_MARKER = 'id="trading-competition"'  # the homepage shows the section ...
DATE_FREE_PAGES = ("/",)  # ... and no date of any window
# the published text's own label (comp_rules_text.terms_version): sha256[:12] of the wording -> label
TERMS_VERSIONS = {"5f6cd1d8063b": "comp-terms-v1"}  # sha256[:12] of the launch wording
NOTICE_DAYS = (7, 15, 22)  # per-entrant in-app notices (rank, lots, days left); never e-mail
COVER_AMBER = D("2.5")  # admin panel: cover below this is amber ...
COVER_RED = D("2.0")  # ... and below this red (= the gate: cash alternative)
NOTIFICATIONS = "in-app"
AWARD_DAY_OFFSET = 1  # END + 1: the award run (double-run match, gate, cash credits), then close and roll
PAYOUT_MODE = "auto"
