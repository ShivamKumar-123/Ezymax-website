/**
 * Trading Competition — the short copy only. Every tier, prize, standing, date and rule sentence comes from the
 * growth service (`GET /public/competition`, lib/competitionStatus.ts); nothing here is a value of the programme.
 */
export const COMPETITION_COPY = {
  badge: 'Live campaign',
  eyebrow: 'Trading Competition',
  title: 'Trading Competition',
  /** when the live window is unknown (service and cache both unavailable) */
  sublineFallback: 'Live now — rank by lots inside the window.',
  pillPrefix: 'Deposit',
  prizesLabel: 'Prizes by position',
  cta: 'Join the competition',
  rules: 'Full rules',
  tcLink: 'Terms & Conditions',
  standings: 'Standings',
  noStandings: 'Standings appear after the first qualifying trades.',
  closedTitle: ['Trading Competition is', 'currently closed.'],
} as const;
