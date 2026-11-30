# Trading Competition — runbook (as deployed)

A ranked programme beside Lot Rewards: a client's **first-ever deposit**, credited inside a 30-day window, enters
them in a deposit tier ($100 / $300 / $1,000); entrants are ranked by qualifying lots (the Lot Rewards
qualification, unchanged); prizes go by position. The owner has one switch in the Back Office; the public site,
the rules page and the homepage section follow the live window. No e-mail is ever sent. Physical prizes are never
fulfilled by software: the runner reports winners, the owner marks them dispatched.

## Where things are

| | |
|---|---|
| Runner | `services/growth/scripts/competition/` on the VPS at `~/ezymex/...`, run as `ezymex` |
| Ops folder | `/home/ezymex/competition/` — `window.json` (the live window), `equity_snapshots.csv`, `PAUSE`, `archive/window-<n>/` (+ `-anon/`); per window in `windows/<n>/`: `entrants.csv`, `runs/<date>/`, `winners.csv`, `winners-anon.csv`, `awards_*.csv`, `gate.json`, `progress.json`, `window-<n>-operations.log` |
| Switch + status | growth service, tables `competitions`, `competition_windows`, `competition_rules`, `competition_prizes`, `competition_entries`; Back Office **Marketing > Trading Competition** |
| Public status | `GET http://127.0.0.1:8101/public/competition` (tokenless): window, prize names per tier, anonymised leaderboard, the published rules text. Never an id, a name or a prize cost |
| Website | ezymex.com homepage section `#trading-competition`, `/trading-competition/rules`; both read the public status server-side (revalidate 60 s) with a disk-cache fallback |

## Crons (UTC; server time is GMT+3)

```
0  21 * * *  snapshot_equity.py --ops /home/ezymex/lot-rewards --out /home/ezymex/lot-rewards/equity_snapshots.csv
30 21 * * *  lot_rewards/daily.py --ops /home/ezymex/lot-rewards
35 21 * * *  competition/comp_daily.py --ops /home/ezymex/competition        # 00:35 server, after Lot Rewards
```

The competition reuses the Lot Rewards equity snapshots: `~/competition/equity_snapshots.csv` is a symlink to
`~/lot-rewards/equity_snapshots.csv`.

## The day index and what fires

Day 1 = the window's start date (server time). Every run: export (psql, read-only), rank, status push.
Days 7 / 15 / 22: one in-app notice per ranked entrant (position, lots, days left). END+1: award, close, roll.
One-off actions are recorded in `progress.json` and caught up on a later day if a run was missed.

## The state machine (`comp_daily.plan`, `tests/test_state.py`)

| Switch | In the window | After the end |
|---|---|---|
| running | count, notices | award → close → **roll** to window n+1 (starts END+1 00:00 server, 30 days) |
| closing | count, notices | award → close → switch `closed` (runner move) |
| closed_now | count only (the ranking froze at the owner's instant) | award next day → close → `closed` |
| closed | nothing | nothing; owner → running starts a fresh window today 00:00 server |
| API unreachable | count, notices (WARN) | nothing moves: award / close / roll wait for the API |

Owner moves (audited, with reason): running → closing, closing → running, running → closed_now (the published
rules carry the early-termination clause from window 1), closed → running.

## The award run (END+1, `award.py`, `tests/test_award.py`)

1. Two independent exports → two runs → the two `ranking.csv` must match byte for byte, else PAUSE and exit 2.
2. Per tier, the **published gate** (`rank.gate_for`):
   - fewer than **10 qualified entrants** → `rolled`: nothing is awarded, the tier's prizes roll to the next window;
   - fee revenue ≥ **2.0×** the tier's total prize cost → `open`: the prizes are awarded (status `pending`
     dispatch; the owner marks them dispatched in the Back Office, audited);
   - otherwise, or when **any prize in the tier has no cost on file** → `cash`: the published cash alternative —
     each winning position receives its share of **25%** of that tier's fee revenue (1st 60%, 2nd 20%, 3rd 10%,
     positions 4–10 split 10% equally), credited to the wallet.
3. Code-level ceiling: a tier's cash can never exceed 25% of its measured fee revenue, whatever the share table
   says (a doctored table raises and PAUSEs).
4. Idempotency key `growth:competition:<user_id>:<window start date>` — never the Lot Rewards key space.
5. `winners.csv` (real ids, ops folder only) and `winners-anon.csv` (pseudonyms) are written either way; the
   archive gets both, the anonymised copy is the one to share.

## PAUSE

`<ops>/PAUSE` stops everything; the status reports `paused` + reason and the admin card shows it red. Written by:
ranking mismatch, cash-ceiling breach, wallet error, or by hand. **Cleared only from the admin card** (audited
`competition.pause_cleared`): the runner removes the file on its next run when the mark is newer, then catches up.

## Prizes and costs (the owner's inputs)

Back Office › Marketing › Trading Competition › prize table: name, cost, image path (`/images/competition/…`),
icon. **A prize without a cost on file can only ever be the cash alternative** — nothing physical is promised
without a cost. Costs are never published: the rules page and the homepage show names and positions only.

## Rehearsal (sandbox, real data, no writes)

```
cp -r ~/competition ~/cp-sandbox && cd ~/ezymex/services/growth/scripts/competition
set -a; . ~/ezymex/.env.local; set +a
python3 comp_daily.py --ops ~/cp-sandbox --simulate-date 2026-12-31 [--state running|closing|closed]
```
The clock is pinned to that day 00:35 server; everything is written inside the sandbox only; every external call
(status, rules, window, winners, notices, website check) is logged as `WOULD …`; the award runs as a dry run.

## Deploy (existing procedures only)

| Part | Build (as `ezymex`) | Restart (as `root`) |
|---|---|---|
| growth | `cd ~/ezymex && cargo build --release -p growth` (migrations apply on start) | `systemctl restart ezymex-growth` |
| admin | `cd ~/ezymex/apps/admin && npm run typecheck && npm run build` | `systemctl restart ezymex-admin` |
| website | `cd ~/ezymex/website/apps/trader && NEXT_DIST_DIR=.next-new NEXT_PUBLIC_APP_VERSION=<sha> npm run build`, then swap `.next` | `systemctl restart ezymex-website` |
| runner | `git pull`; tests: `python3 -m unittest discover -s tests` in `scripts/competition` | — |

## Tests

`python3 -m unittest discover -s tests` in `scripts/competition` (entry, ranking + ties, the gate's three
branches, the cash math and its ceiling, the idempotency key, the state matrix, catch-up, the roll, PAUSE, the
rules text and its freeze); `cargo test -p growth --test competition`; website `npx vitest run`.
