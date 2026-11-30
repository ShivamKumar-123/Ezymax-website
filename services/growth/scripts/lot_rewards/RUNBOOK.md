# Lot Rewards — runbook (as deployed)

The volume campaign runs by itself: a cron on the VPS counts, enrols, prompts, pays, closes and rolls cycles; the
owner has one switch in the Back Office; the public site, the Client Area post and the dashboard banner follow the
live cycle. No e-mail is ever sent (R9). No rule changes: the qualifying rules are the frozen tag
`cycle-1-rules-v1` (config hash `d589602c8b69`, `tests/test_freeze.py`).

## Where things are

| | |
|---|---|
| Runner | `services/growth/scripts/lot_rewards/` on the VPS at `~/ezymex/...`, run as `ezymex` |
| Ops folder | `/home/ezymex/lot-rewards/` — `cycle.json` (the live cycle), `equity_snapshots.csv`, `PAUSE`, `archive/cycle-<n>/`; cycle 1's files at the root, later cycles in `cycles/<n>/` (optins.csv, runs/<date>/, payouts_*.csv, waiting_list.csv, finance.csv, tripwire.json, progress.json, results/, cycle-<n>-operations.log) |
| Switch + status | growth service, table `lot_rewards` (+ `lot_reward_cycles`, `lot_reward_rules`); Back Office **Marketing > Lot Rewards** (`admin.ezymex.com/marketing/lot-rewards`) |
| Public status | `GET http://127.0.0.1:8101/public/lot-rewards` (tokenless): state, cycle dates, headline counts, the live cycle's rules text |
| Client Area | post id 3 (`/updates/3`, the rules; content replaced on every roll), banner id 4 (dashboard; dates follow the cycle) |
| Website | ezymex.com `/lot-rewards`, the homepage band, nav + footer entry: all read the public status server-side (revalidate 60 s); disk cache `website/apps/trader/.cache/lot-rewards-status.json` for the unreachable case |

## Crons (UTC; server time is GMT+3)

```
0 21 * * *   snapshot_equity.py --ops /home/ezymex/lot-rewards --out /home/ezymex/lot-rewards/equity_snapshots.csv   # 00:00 server: equity floor
30 21 * * *  daily.py --ops /home/ezymex/lot-rewards                                                                   # 00:30 server: the day
```

Logs: `<cycle dir>/cycle-<n>-operations.log` (one line per run), `~/lot-rewards/daily.log`, `snapshot.log`.

## The day index and what fires

Day 1 = the cycle's start date (server time). Every run: export (psql, read-only), run_cycle, status push.
Day 7: active share (< 1/3 → FLAG for the next cycle, nothing changes). Day 10 / 17: per-client in-app prompts.
END+1: payout, close, roll (or close the switch). One-off actions are recorded in `progress.json` and caught up
on a later day if a run was missed (prompts and the day-7 check only inside the window; payout + close any day after
the end; the website check until it passes). Enrolment is recomputed every run (new eligible clients from today
00:00; a fresh cycle from its START).

## The state machine (`daily.plan`, `tests/test_state.py`, `tests/test_unattended.py`)

| Switch | In the window | After the end |
|---|---|---|
| running | count, enrol, prompts | payout → close → **roll** to cycle n+1 (starts END+1 00:00 server, 21 days) |
| closing | count, enrol, prompts | payout → close → switch `closed` (runner move); post says closed, banner expires |
| closed_now | count only (end frozen at the owner's instant) | payout next day → close → `closed` |
| closed | nothing | nothing; owner → running starts a fresh cycle today 00:00 server |
| API unreachable | count, enrol, prompts (WARN) | nothing moves: payout / close / roll wait for the API |

Owner moves (audited, with reason): running → closing, closing → running, running → closed_now (only when the
cycle's published rules carry the early-termination clause: cycle 2 on), closed → running.

## The roll (END+1, `running`)

1. `payout.py --execute`: two independent exports must be byte-identical; allocation in completion order under
   the pool cap; **profit tripwire** (below); idempotent wallet credits, key `growth:lotreward:<user>:<cycle start
   date>` (cycle 1 `…:2026-11-29`, cycle 2 `…:2026-12-20`: never the same key twice).
2. Close: `results/cycle-<n>-results.md`, lever impact, `archive/cycle-<n>/` (rules-published.md, inputs.md,
   results.md, finance.csv, lever_impact.csv; real IDs — anonymise before sharing), the row in the cycle history.
3. Roll: `cycle.json` → cycle n+1 (`cycles/<n+1>/`, empty optins.csv, fresh pool), rules text pushed to growth
   (`rules_text.py`: the same text with the new dates and, from cycle 2, the early-termination clause), post 3
   content replaced, banner 4 re-dated, then day 1 of the new cycle runs (enrolment as of START).
4. Website guard: ~90 s later the runner fetches ezymex.com/lot-rewards and / (cache-busted) and checks the new END
   is shown and the old END is gone; a failure is a warning on the admin card (money is unaffected) and the check
   repeats every run until it passes. No website deploy is needed: the pages read the public status.

## The profit tripwire (`payout.tripwire`, `tests/test_tripwire.py`)

Before any credit: refuse when rewards > `TRIPWIRE_MAX_REWARD_SHARE` (0.6) × the completers' measured fee revenue
(booked commission + markup on executed deals, `revenue_fee_usd`), when rewards > pool cap, or when that revenue
is zero / missing. Refusal = PAUSE with both numbers in the log and `tripwire.json`; the realised cover is written
to the cycle's `finance.csv`, `results.md` and the admin status.

## How the owner makes money (programme economics)

The formula: a tier reward is set at roughly a quarter of the fee revenue the qualifying lots behind it generate -
**reward ≈ qualifying lots × (revenue per lot ÷ 4)** (calibration: $13.10 fee revenue per qualifying lot measured
+ calculated; $28.66 on the full-spread basis). Per tier, modelled on those averages:

| Tier | Client closes | Owner earns, fee basis (measured commission + calculated markup) | Owner earns, full-spread basis (calculated) | Owner pays | Net, fee basis | Net, full-spread |
|---|---|---|---|---|---|---|
| 1 | 2 lots | $26 | $57 | $14 | $12 | $43 |
| 2 | 15 lots | $197 | $430 | $107 | $90 | $323 |
| 3 | 40 lots | $524 | $1,146 | $287 | $237 | $859 |
| 4 | 100 lots | $1,310 | $2,866 | $717 | $593 | $2,149 |

The four guards at payout, in order, each with the test that proves it:
1. **Per-client 50% fee cap** (cycle 2+, published term terms-v3): `reward = min(tier reward, 0.5 × the client's
   own qualifying-trade fees)` — `tests/test_profit.py::FeeCap.test_cap_math_and_flags`,
   `test_cycle_1_is_unaffected`, `test_published_from_cycle_2_as_terms_v3`.
2. **Aggregate tripwire 60%**: nothing is posted when rewards > 60% of the completers' fee revenue, or revenue is
   zero / missing — `tests/test_tripwire.py::test_tripwire_refuses_when_rewards_exceed_60pct_of_fee_revenue`,
   `test_tripwire_refuses_on_zero_or_null_revenue`.
3. **Pool cap $1,500**: allocation in completion order, never above the cap —
   `tests/test_ops.py::Allocation.test_cap_sends_the_rest_to_the_waiting_list`,
   `tests/test_tripwire.py::test_tripwire_refuses_on_cap_breach`.
4. **Double-run byte-match**: two independent exports must produce an identical finance.csv before any credit —
   `payout.py` (PAUSE on mismatch), `tests/test_payout_path.py`.

Visible every day on the admin card (Owner P&L: fee revenue measured + calculated, rewards earned, projected
rewards modelled from the current pace, net, cover with amber < 2.0× and red < 1.67×) and in the cycle history after
a close — `tests/test_profit.py::OwnerPnl`. **What the programme does not protect:** the trading book's
directional P&L — a high-volume client who is a net winner against the B-book. That is risk management, not
campaign design: the exposure watch (`exposure_watch.csv`, the "Dealing-desk watch" section on the card; flag =
net closed P&L > $500 and ≥ 20 raw lots) lists them for A-booking or hedging and never changes a reward
(`tests/test_profit.py::ExposureWatch`). Trading P&L of the book is not part of programme economics.

## PAUSE

`<ops>/PAUSE` (first token: when, then why) stops everything; the status reports `paused` + reason and the admin
card shows it red. Written by: payout mismatch, tripwire, wallet error, or by hand. **Cleared only from the admin
card** ("Clear PAUSE", marketing.write, audited `lot_rewards.pause_cleared`): the runner removes the file on its
next run when the mark is newer than the file, then catches up. Nothing moves while the file exists.

## Failure handling

Transient (export failed, API down, website check): non-zero exit, `lastError` + `lastErrorAt` in the status (amber
on the card), the next run catches up idempotently. `lastSuccessfulRun` older than 26 h = amber. Non-transient
(payout mismatch, tripwire, cap, wallet error) = PAUSE (red). No owner e-mail, no client e-mail.

## Rehearsal (sandbox, real data, no writes)

```
cp -r ~/lot-rewards ~/lr-sandbox && cd ~/ezymex/services/growth/scripts/lot_rewards
set -a; . ~/ezymex/.env.local; set +a
python3 daily.py --ops ~/lr-sandbox --simulate-date 2026-12-20 [--state running|closing|closed]
```
The clock is pinned to that day 00:30 server; everything is written inside the sandbox only; every external call
(status, rules, post, banner, history, website check) is logged as `WOULD …`; the payout runs as a dry run.

## Deploy (existing procedures only)

| Part | Build (as `ezymex`) | Restart (as `root`) |
|---|---|---|
| growth | `cd ~/ezymex && cargo build --release -p growth` (migrations apply on start) | `systemctl restart ezymex-growth` |
| admin | `cd ~/ezymex/apps/admin && npm run typecheck && npm run build` | `systemctl restart ezymex-admin` |
| website | `cd ~/ezymex/website/apps/trader && NEXT_DIST_DIR=.next-new NEXT_PUBLIC_APP_VERSION=<sha> npm run build`, then `mv .next .next-old && mv .next-new .next` | `systemctl restart ezymex-website` |
| runner | `git pull` (scripts run from the checkout); tests: `python3 -m unittest discover -s tests` | — |

Rollback: website `mv .next .next-bad && mv .next-old .next` + restart; growth / admin: check out the previous
commit, rebuild, restart. The runner's data is never rewritten by a deploy.

## Tests

`python3 -m unittest discover -s tests` (runner; freeze, qualify, revenue, ops, state, unattended, tripwire,
payout path); `cargo test -p growth --lib --test lot_rewards`; website `npx vitest run` (status lib, band, page,
date guard: with cycle 2 mocked no cycle-1 date appears anywhere; the source under src/ carries no cycle date).
