# Lot Rewards — cycle-1 runner (Phase A)

> Operations as deployed (crons, state machine, roll, tripwire, PAUSE, deploy, rollback): **[RUNBOOK.md](RUNBOOK.md)**.

The "Lot Rewards" volume campaign, run by hand for cycle 1: a client who closes enough *qualifying* lots (and enough
qualifying trades, on 3+ symbols) inside their own 21-day window receives the reward for the highest tier reached.
Design and calibration: `client-reports/Ezymex-volume-campaign-design.md` (sections 2–6). This folder is the
implementation of that design that needs no platform build: three pure modules, one CLI, tests, and the golden
fixtures Phase B (the Rust port in `calc.rs`) must reproduce deal by deal.

Nothing here writes to the engine, the wallet or any database (R6). Rewards are paid by Finance from `finance.csv`
through the wallet's existing credit path, with the idempotency key the sheet gives per client.

## Files

| File | What |
|---|---|
| `config.py` | Every number the programme uses: weighting, hold, bands, ladder, minimum trades, equity floor, reward basis and values, spread-markup snapshot, FX rates for quote currencies, the calibration targets. Marked CONFIGURED / CALCULATED / APPROXIMATE. |
| `qualify.py` | `qualifying_lots(deal, tier, ctx) -> (lots, reason)` and the ladder (`tier_reached`, `next_tier`), hedge inference, equity-floor pause days. Pure, no I/O. |
| `revenue.py` | Per-deal spread revenue on the `fee` basis (group markup × contract size × volume + commission) and the `full_spread` basis (raw bid-ask + markup + commission). Pure. Reproduces C6. |
| `run_cycle.py` | CLI: `export` (read-only, through `psql`), `run` (the cycle outputs), `calibrate` (the acceptance test). |
| `tests/` | `python -m unittest discover -s tests` — weighting, hold, size band, hedge overlap, partial close, exclusion order, ladder step-down, minimum trades per tier, revenue. `pytest tests` works too. |
| `fixtures/` | Golden outputs of the 8–29 Nov 2026 window (see "Acceptance test"). |

## The owner's switch and the cycles (from 29 Nov 2026)

The Back Office (Marketing > Lot Rewards) holds the switch; the growth service stores it (`lot_rewards` table,
`GET/PUT /v1/growth/admin/lot-rewards[/state|/status]`, `POST .../cycles`, tokenless `GET /public/lot-rewards`).
`daily.py` reads it every run and obeys the state matrix in its docstring (`plan()` in `daily.py`,
`tests/test_state.py`): running / closing / closed_now / closed, and "API unreachable" (keep counting, never pay,
close or start). It reports back after every run (`PUT .../status`), closes a finished cycle into the history and,
while running, rolls to cycle n+1 on END+1 (start END+1 00:00 server, 21 days, same rules tag, own folder
`<ops>/cycles/<n>`, fresh enrolment, pool and payout keys, a new rules post + dashboard banner from
`rules_text.py`). The live cycle is `<ops>/cycle.json`; `ops_common.Ops` points `LOT_REWARDS_CYCLE_FILE` at it so
`config.CAMPAIGN_START/END`, `CYCLE_N`, `ALLOW_EARLY_CLOSE`, post and banner ids follow it (below the rules
marker: the rules hash does not move). Cycle 1 has no early-termination clause, so "Close now" is refused for it;
from cycle 2 the published text carries the clause and `closed_now` freezes the end at the owner's instant.
The DONE marker is gone (the switch decides); PAUSE still stops everything (R11).

## Running cycle 1

On the VPS as `ezymex`, with the service environment loaded (the database URLs are read from the environment and
never printed; no Python database driver is installed, so `export` goes through `psql`):

```sh
set -a; . ~/ezymex/.env.local; set +a
cd ~/ezymex/services/growth/scripts/lot_rewards

# 1. export the facts for the period (earliest opt-in .. latest window end)
python3 run_cycle.py export --window-start 2026-12-15 --window-end 2027-01-31 --data /tmp/lr/data

# 2. qualify every deal for the opted-in clients, as of now (or --now 2027-01-05T00:00:00Z)
python3 run_cycle.py run --data /tmp/lr/data --optins optins.csv --out /tmp/lr/out --basis fee
```

`optins.csv` is the sheet Finance keeps: `user_id,opted_in_at,deposit_usd` (ISO instant; `deposit_usd` optional —
left empty, the runner sums the client's credited deposits up to the opt-in instant, which is the rule).

Outputs in `--out`:

| File | Rows | Use |
|---|---|---|
| `clients.csv` | one per opted-in client | tier, qualifying lots / trades / symbols, paused days, tier reached, reward, revenue on both bases, days left |
| `deals.csv` | one per closed deal of those clients | raw lots, weight, qualifying lots, and the exclusion reason when 0 (`hedged`, `hold`, `size`, `instrument`, `window`, `equity_floor`) — the client-facing log |
| `prompts_day10.csv`, `prompts_day17.csv` | clients at day ≥ 10 / ≥ 17 of their window with a window still open | lots to the next tier, days left, lots per day needed → segment email |
| `finance.csv` | one per completer, in completion order | the verification sheet: tier reached, reward, payout key `growth:lotreward:cycle1:<user_id>`, first/last qualifying close, columns for Finance to fill when paid |
| `summary.json` | | totals, pool-cap check, unmapped symbols, quote currencies without an FX rate |

Run `run` again at day 10, day 17 and after every window ends (same `--data` re-exported, same `optins.csv`). The
`config_hash` column on every row says which `config.py` produced it (R5: never change thresholds for open windows).

## What is measured, calculated, configured

- **Measured** (exported from the databases): deals (volume, side, open/close time, commission), accounts, credited
  deposits, ledger balance at each 00:00 server-time rollover, the live `spread_markups` table.
- **Calculated** by the runner: weighted and qualifying lots, hedge overlap, exclusion reasons, tier reached,
  revenue on both bases, prompts.
- **Configured** (`config.py`): the rules, the ladder, reward values, the FX rates used to express JPY/CAD/… quoted
  spreads in USD (APPROXIMATE, window averages), the pool cap (**[PLACEHOLDER]**, `None` = reported, not applied),
  the reward basis (default `fee`, owner decision **[PLACEHOLDER]**).

## Daily equity snapshot (Phase A.5) — the equity floor as published

The rule says *account equity* at daily rollover; the ledger only knows balance. `snapshot_equity.py` asks the
trading engine at 00:00 server time for each enrolled client's live accounts and records equity = balance + credit
+ floating P&L (the engine's own `equity`), summed per client, one row per (date, user_id) in `equity_snapshots.csv`.
Read-only (`GET /v1/accounts/{login}`), token from the environment, never printed. Idempotent: a (date, user_id)
already on file is never rewritten, so a second run in the same night changes nothing. A client whose engine call
failed is not written at all for that day (a partial sum would read as a floor breach); the exit code says so.

```sh
# enrolled clients from optins.csv; without the file, every live login with a deal in the last 21 days
python3 snapshot_equity.py --optins optins.csv --out equity_snapshots.csv
```

Crontab line for the `ezymex` user on the VPS — **print it, do not install it without the owner**
(00:00 server time is 21:00 UTC; the VPS clock is UTC):

```
0 21 * * * cd /home/ezymex/ezymex/services/growth/scripts/lot_rewards && set -a && . /home/ezymex/ezymex/.env.local && set +a && /usr/bin/python3 snapshot_equity.py --optins /home/ezymex/lot-rewards/optins.csv --out /home/ezymex/lot-rewards/equity_snapshots.csv >> /home/ezymex/lot-rewards/snapshot.log 2>&1
```

`run_cycle.py run` prefers `equity_snapshots.csv` (next to the data, or `--snapshots PATH`) for every day that has a
row and falls back to the ledger balance only for days without one. `clients.csv` records which source decided each
paused day in `equity_source` (`2026-12-02:engine;2026-12-03:ledger`). Start the cron before opt-in opens so the
history is there from day one.

Two limits of the data, stated plainly:

- **Days before snapshots began use ledger balance (lenient).** The floating P&L of positions open at 00:00 is not
  reconstructible from the ledger, so for any day without a snapshot the equity-floor check uses the balance of the
  client's live accounts at that instant. A client with a large open loss at rollover is treated more kindly than the
  rule says on those days, never more harshly. The 8–29 Nov fixtures are entirely ledger-based.
- **Hedging is inferred from closed deals**: opposite side, same symbol, same login, overlapping in time. The engine's
  position ticket is used only to stop the two closes of one partially closed position from hedging each other.

## Acceptance test (run after every change to `qualify.py` — R1)

```sh
python3 run_cycle.py export    --window-start 2026-11-08 --window-end 2026-11-29 --data /tmp/lr/data
python3 run_cycle.py calibrate --data /tmp/lr/data --out fixtures --legacy     # must PASS the document's figures
python3 run_cycle.py calibrate --data /tmp/lr/data --out fixtures              # the golden fixture (programme rules)
```

Every trader of the window is treated as opted in on 8 Nov 00:00 UTC, tier from deposits as of the window end
(how the calibration was done; `--tier-asof optin` applies the real rule).

`--legacy` reproduces the design document's calibration conditions and checks its targets — 271 qualifying lots,
p99 143 / p90 3.3 / median 0, six clients at ≥ 2 lots, $13.10 fee revenue per qualifying lot. Result on 29 Nov 2026:
**all six PASS** (270.7 / 142.7 / 3.3 / 0.0 / 6 / 13.10).

The strict run applies two rules the document's calibration did not: the *open* half of the window boundary (a deal
must open **and** close inside the window) and the equity floor. Under the programme rules the same window gives
**253.7 qualifying lots** before the floor and **251.6** after it — the difference is exactly 17.0 lots of positions
clients 6 (16.0) and 2 (1.0) had opened before 8 Nov and closed inside the window, plus 2.1 lots closed on days
three small clients' ledger balance sat under their floor (clients 103 and 885, $500 tier, floor $250; client 527,
$100 tier, floor $50). Client 6 still reaches tier 4 (167.1 lots, 25 trades, 4 symbols), client 2 tier 3 (63.4 lots).
`fixtures/calibration_2026-11-08.{clients,deals}.csv` are the strict run; the legacy run sits beside them with
`_legacy` in the name. Phase B's `calc.rs` golden test must match the strict `deals.csv` deal by deal.

**The fixtures are not in the repository.** They are client trading data (symbols, volumes, times, per deal) and the
repository is public, so `fixtures/` is git-ignored. The golden files — the strict and legacy runs, an anonymised
copy of each (`user_id`, `login`, `deal_id` replaced by sequential numbers) and the id mapping — are kept in the
owner's `client-reports/lot-rewards-fixtures/` outside the repo, and can be regenerated any time with the three
commands above. `tests/test_fixture.py` reads them from `LOT_REWARDS_FIXTURES` (or `./fixtures`) and checks the
fixture against the rules row by row — every zero has one of the six reasons, totals add up, the ladder is applied as
published — and is skipped when the files are not present. Phase B's golden test reads the same folder. The design document's "271" should read "271 before the window-open and equity-floor rules; 251.6 under the
published rules" — a one-line correction for the owner to approve, not applied here (the document is not rewritten
by this task).

## Lever impact table — regenerate after any rule change, review before each cycle's rules are published

```sh
python3 lever_impact.py --run /tmp/lr/out                                   # a cycle run
python3 lever_impact.py --run fixtures --stem calibration_2026-11-08        # the golden run
```

For each rule (`hedged`, `hold`, `size`, `instrument`, `window`, `equity_floor`, `min_trades`, `min_symbols`) and each
deposit tier: clients affected, qualifying lots the rule alone removes (deals that fail that rule and no other),
and completions changed (each client's tier re-evaluated with that one rule off, every other rule held). It is what
each lever *alone* costs in volume and winners — the question to ask before a threshold is changed, and the check
that a rule is earning its place. The table for 8–29 Nov 2026 (strict) is in the fixtures folder beside the golden
files; the headline is that `hold` removes 209 of the 251.6 qualifying lots' worth of volume but changes one
completion, while `min_symbols` at its original flat 3 cost three tier-1 winners and prevented nothing — which is
why it was scaled by tier on 1 Dec 2026 (config.py).

## Rules are frozen for cycle 1

Git tag `cycle-1-rules-v1`, `config.RULES_VERSION = "cycle-1-rules-v1"`, config hash `d589602c8b69` (sha256[:12] of
`config.py` without its two `RULES_*` lines; `run_cycle.py` recomputes it and writes `rules_version =
cycle-1-rules-v1@d589602c8b69` into every CSV it emits). `tests/test_freeze.py` fails if any value in `config.py`
moves. **Changes require day-21 data from a completed cycle and a regenerated lever-impact table.** The frozen
acceptance numbers and impact table are `cycle-1-rules-v1.{clients,deals,summary,lever_impact}` in the fixtures
folder (outside the repository).

Hedge exclusion scope (2 Dec 2026): for Lot Rewards the hedge rule applies at tiers 3–4 only; a deal that fails
nothing but the hedge rule counts toward tiers 1–2 (`qualifying_lots_t12`, `*_t12` columns). The leaderboard
(Track B, the growth service's contests) keeps the full hedge rule.

## Cycle operations (not rules)

Per-cycle values live in `config.py` **below the `# ===== OPERATIONS` marker** and never enter the rules hash:
`CAMPAIGN_START` / `CAMPAIGN_END` (server time), `REWARD_BASIS`, `POOL_CAP_USD`, `LEADERBOARD`, `OPTIN_MODE`,
`NOTIFICATIONS`, `OPTINS_PATH`, `GATE_0`, `ELIGIBILITY`. The runner caps every window at `CAMPAIGN_END` and takes
the reward basis from `REWARD_BASIS`. Cycle 1: 8–28 Dec 2026, `full_spread`, cap $1,500, no leaderboard, automatic
enrolment, in-app notifications only (never email).

`enrol.py` decides who is in (`OPTIN_MODE = auto`): `export` pulls KYC / staff e-mails / credited deposits / live
accounts / IB self-referral flags; `enrol --as-of CAMPAIGN_START` writes `optins.csv` for every eligible client
**and** `enrolment_decisions.csv` with a reason for every client, eligible or not, so support never has to guess;
`validate` re-checks an `optins.csv` row by row (tier at the opt-in instant, eligibility, window start/end) into
`optins_validated.csv`. Eligibility reasons, in order: `not_active`, `kyc_not_verified`, `staff`,
`ib_self_referral`, `restricted_region`, `no_live_account`, `only_excluded_groups`, `below_min_deposit`.

## Rules this code holds to

R1 re-run the acceptance test after any change here · R2 every zero has one of the six named reasons · R3 hold is
1800 s, no maximum hold, no trading-days rule · R4 revenue is spread + commission only, the trading P&L is never
read · R5 config is hashed onto every row · R6 read-only · R7 reward basis is config · R8 no secrets in output.
