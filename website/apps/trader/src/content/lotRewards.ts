/**
 * Lot Rewards, cycle 1 — every number, date and rule on the public page and the homepage band.
 *
 * Source of truth: client-reports/cycle-1-rules-published.md (rules version cycle-1-rules-v1, config hash
 * d589602c8b69). The values here are copied from it, never derived; FULL_RULES is its text verbatim, section by
 * section, so the public page says exactly what the Client Area post says. Guaranteed-ladder language only:
 * clients reach a tier and receive a credit — nothing here is a competition.
 */

export const LOT_REWARDS = {
  kicker: 'LIVE · 29 November – 19 December 2026',
  liveUntil: 'Live until 19 December',
  window: '29 November 2026, 00:00:00 to 19 December 2026, 23:59:59, server time (GMT+3)',
  paidOn: '20 December (the day after the window ends)',
  poolCap: '$1,500',
  rulesVersion: 'cycle-1-rules-v1',
  configHash: 'd589602c8b69',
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

export const HOW = [
  { n: '01', t: 'You are in', d: 'Live, verified account with $100+ deposited — you’re in, no sign-up to the promotion.' },
  { n: '02', t: 'Trade inside the window', d: 'Closed trades held 30 minutes or more count.' },
  { n: '03', t: 'Reach a tier by 19 December', d: 'The reward lands in your wallet after verification.' },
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

/** cycle-1-rules-published.md, verbatim: one entry per bold-headed paragraph; the ladder table is TIERS. */
export const FULL_RULES: { heading: string; paragraphs: string[]; table?: true }[] = [
  { heading: 'Campaign period', paragraphs: ['29 November 2026, 00:00:00 to 19 December 2026, 23:59:59, server time (GMT+3).'] },
  {
    heading: 'Who takes part',
    paragraphs: [
      'All eligible clients are automatically included from 29 November; no action is needed. Eligible means: a verified (KYC-complete) client aged 18+, with an active real (live) trading account in a Standard, Pro, VIP or Cent group, and at least $100 of credited deposits in total by 29 November 00:00 server time. A client who first reaches $100 of credited deposits after 29 November is included from the following day, 00:00 server time, with the same end date. Not included: demo accounts, copy-trading follower and PAMM investor accounts, MAM master accounts, prop accounts, Ezymex staff, and partners trading on accounts they introduced. Eligibility is checked at inclusion, not at award. One entry per client across all their real accounts.',
    ],
  },
  { heading: 'Qualifying window', paragraphs: ['29 November 00:00:00 to 19 December 23:59:59 server time for everyone included on 29 November; from the inclusion day to 19 December for clients included later.'] },
  {
    heading: 'Qualifying trade',
    paragraphs: ['A closed trade on a real account that passes every rule below: not hedged (tiers 3 and 4 only — see "Hedged positions"), held at least 30 minutes, inside the size band for your tier, on a counted instrument, opened and closed inside the window, and not closed on a day the equity floor applied. Partial closes are evaluated separately.'],
  },
  {
    heading: 'Lot weighting',
    paragraphs: [
      'Each qualifying trade counts its volume in standard lots multiplied by: FX majors (EURUSD, GBPUSD, USDJPY, AUDUSD, USDCAD, USDCHF, NZDUSD) ×1.00; all other FX pairs ×0.80; gold, silver, platinum, palladium ×0.30; indices ×0.30; energies and commodities ×0.30. Cryptocurrencies (including BTCUSD, ETHUSD, XRPUSD, SOLUSD and every other crypto CFD), stock CFDs and Ezymex FX Options are not counted. On a Cent account 100 cent lots equal 1 standard lot before weighting. Worked examples: 1.00 lot EURUSD = 1.00 qualifying lot; 2.00 lots GBPJPY = 1.60; 1.00 lot XAUUSD = 0.30; 5.00 lots BTCUSD = 0.',
    ],
  },
  {
    heading: 'Minimum hold time',
    paragraphs: [
      "30 minutes from the position's open time to its close time, both server time, as recorded by the trading engine. The time of order placement is not used. Time while the market is closed counts toward the 30 minutes. A position closed by stop loss, take profit, stop-out, or by Ezymex under the Client Agreement before 30 minutes does not count; the rule is mechanical and applies whatever triggered the close. Each partial close is evaluated on its own: volume closed before 30 minutes does not count, volume closed after does.",
    ],
  },
  {
    heading: 'Hedged positions',
    paragraphs: ['A position is hedged for any period during which you hold an opposite-side position on the same symbol on the same account. For tiers 3 and 4, volume of a position that was hedged at any point of its life is not counted. For tiers 1 and 2 it is counted, provided the trade passes every other rule.'],
  },
  {
    heading: 'Trade size band',
    paragraphs: [
      'By deposit tier (credited deposits in total at inclusion): $100 tier 0.10–1.00 lot; $500 tier 0.20–3.00 lots; $2,000 tier 1.00–5.00 lots; $5,000+ tier 1.00–20.00 lots. Trades outside the band are not counted (a 0.05-lot trade on the $100 tier counts 0; a 50-lot trade on the $5,000+ tier counts 0 — it is not capped at 20, it is excluded). Deposits after inclusion do not change the tier for this cycle.',
    ],
  },
  { heading: 'Filter order', paragraphs: ['Hedge exclusion (where it applies), then hold time, then trade size, then instrument, then window, then equity floor. The first rule a trade fails is the reason recorded for it.'] },
  { heading: 'Volume counting', paragraphs: ['On close. A position still open when the window ends is not counted, whatever its age.'] },
  {
    heading: 'Equity floor',
    paragraphs: ["Your account equity must be at least 50% of your tier's qualifying deposit ($50 / $250 / $1,000 / $2,500) at each daily rollover (00:00 server time), measured across all your real accounts. While below, trades closed that day are not counted; counting resumes the day after equity is restored. Volume already counted is never removed."],
  },
  {
    heading: 'Reward ladder',
    table: true,
    paragraphs: [
      'You receive the reward for the highest tier you reached; reaching 39 lots pays the 15-lot tier — nothing is all-or-nothing.',
      'A qualifying trade is one closed trade that passed every rule above. There is no minimum number of trading days. Rewards are paid as withdrawable wallet credit, with no trading condition attached, on 20 December (the day after the window ends). Withdrawals are permitted throughout the campaign.',
    ],
  },
  {
    heading: 'Reward pool',
    paragraphs: ['$1,500 in total. Rewards are allocated in the order in which clients reached their tier (server time of the closing trade that reached it) until the pool is used; any client who reaches a tier after that is placed on a published waiting list and paid if the pool is extended.'],
  },
  { heading: 'Leaderboard', paragraphs: ['There is no ranked competition in this cycle.'] },
  {
    heading: 'How you are told',
    paragraphs: ['In the Client Area only: a Lot Rewards page with these rules, and in-app notices at day 10 (8 December) and day 17 (15 December) of the window showing lots to your next tier and days left. No e-mail is sent for this campaign.'],
  },
  {
    heading: 'Verification',
    paragraphs: ["Ezymex Finance computes every client's qualifying lots from the trading engine's deal records with the published rules after the window ends, and a second independent run must match before any reward is paid. Your trade log is available from support on request, showing each closed trade in the window with its qualifying lots or the rule that excluded it."],
  },
  {
    heading: 'Disqualification and appeal',
    paragraphs: ['Grounds: breach of the Client Agreement, use of more than one client profile, trading on a third party\'s account, collusion between accounts to generate volume, or an unresolved identity check. Decisions are notified with the reason; appeal to support@ezymex.com within 14 days, answered within 14 days.'],
  },
  {
    heading: 'Risk warning',
    paragraphs: ['CFDs are complex instruments and come with a high risk of losing money rapidly due to leverage. Consider whether you understand how CFDs work and whether you can afford to take the high risk of losing your money. Volume rewards do not change that risk; never trade more than you can afford to lose to reach a tier.'],
  },
];

export const RULES_FOOTER = 'Rules version cycle-1-rules-v1 · config hash d589602c8b69 · published 2026-11-29; live from 2026-11-29 00:00 server time by operator decision.';
