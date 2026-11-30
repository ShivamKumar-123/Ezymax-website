/**
 * Trading Competition — the short copy only. Every tier, prize, standing, date and rule sentence comes from the
 * growth service (`GET /public/competition`, lib/competitionStatus.ts); nothing here is a value of the programme.
 */
/** The public rules page (client-safe: the status lib reads the disk cache and is server-only). */
export const COMPETITION_RULES_HREF = '/trading-competition/rules';

/** The deposit tier as the pills write it, grouped; the amount itself always comes from the payload. */
export const usdTier = (n: number) => `$${n.toLocaleString('en-US')}`;

export const COMPETITION_COPY = {
  badge: 'Live campaign',
  eyebrow: 'Trading Competition',
  title: 'Trading Competition',
  /** one line under the title: what the programme is, in the words the rules use */
  tagline: 'Rank by qualifying lots. Prizes go by position.',
  /** the label over the deposit pills */
  tierLabel: 'Choose your deposit tier',
  pillPrefix: 'Deposit',
  prizesLabel: 'Prizes by position',
  cta: 'Join the competition',
  rules: 'Full rules',
  tcLink: 'Terms & Conditions',
  standings: 'Standings',
  noStandings: 'Standings appear after the first qualifying trades.',
  closedTitle: ['Trading Competition is', 'currently closed.'],
} as const;
