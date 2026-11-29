/**
 * Lot Rewards — the rule constants that are identical across cycles (the frozen rules tag), and nothing else.
 *
 * No cycle date lives here: the live cycle's dates, state and full rules text come from the growth service
 * (`GET /public/lot-rewards`, see lib/lotRewardsStatus.ts) and every surface formats them through
 * `formatCycleDates`. Guaranteed-ladder language only: clients reach a tier and receive a credit — nothing here is
 * a competition.
 */

export const LOT_REWARDS = {
  poolCap: '$1,500',
  href: '/lot-rewards',
} as const;

/** The reward ladder, as published. Rewards are wallet credit in USD, step-down: the highest tier reached is paid. */
export const TIERS = [
  { tier: 1, lots: 2, trades: 3, symbols: '1 (any symbol)', reward: 14 },
  { tier: 2, lots: 15, trades: 6, symbols: '2', reward: 107 },
  { tier: 3, lots: 40, trades: 10, symbols: '3', reward: 287 },
  { tier: 4, lots: 100, trades: 15, symbols: '3', reward: 717 },
] as const;

export const STEP_DOWN = 'You receive the highest tier you reach. Reaching 39 lots pays the 15-lot tier — nothing is all-or-nothing.';

/** The three steps; the third names the cycle's end, which the page supplies from the live cycle. */
export const HOW = [
  { n: '01', t: 'You are in', d: 'Live, verified account with $100+ deposited — you’re in, no sign-up to the promotion.' },
  { n: '02', t: 'Trade inside the window', d: 'Closed trades held 30 minutes or more count.' },
  { n: '03', t: 'Reach a tier', d: 'The reward lands in your wallet after verification.' },
] as const;

/** Plain-language summary of what counts; each value is quoted from the rules. */
export const WHAT_COUNTS = [
  { t: 'Lot weighting', d: 'FX majors ×1.00 · all other FX pairs ×0.80 · gold, silver, platinum, palladium, indices, energies and commodities ×0.30. Cryptocurrencies, stock CFDs and Ezymex FX Options do not count.' },
  { t: '30-minute minimum hold', d: 'Open to close, server time. A position closed by stop loss, take profit or stop-out before 30 minutes does not count — the rule is mechanical.' },
  { t: 'Trade size band by deposit tier', d: '$100 tier 0.10–1.00 lot · $500 tier 0.20–3.00 lots · $2,000 tier 1.00–5.00 lots · $5,000+ tier 1.00–20.00 lots. Outside the band a trade counts 0.' },
  { t: 'Minimum qualifying trades', d: '3 / 6 / 10 / 15 for tiers 1 / 2 / 3 / 4.' },
  { t: 'Minimum different symbols', d: '1 / 2 / 3 / 3 for tiers 1 / 2 / 3 / 4.' },
  { t: 'Hedged positions', d: 'Not counted at tiers 3 and 4; counted at tiers 1 and 2 if the trade passes every other rule.' },
  { t: 'Equity floor', d: 'Equity at or above 50% of your tier’s qualifying deposit at each daily rollover (00:00 server time).' },
  { t: 'Counting and withdrawals', d: 'Volume counts on close. Withdrawals are permitted throughout the campaign.' },
  { t: 'Reward pool', d: '$1,500 in total, allocated in the order clients reached their tier; after that, a published waiting list.' },
] as const;
