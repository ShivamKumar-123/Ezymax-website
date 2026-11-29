import { LOT_REWARDS } from '@/content/lotRewards';

/**
 * The Lot Rewards switch, as the growth service publishes it without a token (`GET /public/lot-rewards`): the
 * owner's state and the live cycle's dates. Read server-side, cached for a minute, so the landing follows the
 * switch without a rebuild. Unreachable = unknown: the page keeps showing the campaign (nothing is promised that the
 * published rules do not already promise), and the dates fall back to the published cycle-1 text.
 */
export type LotRewardsState = 'running' | 'closing' | 'closed_now' | 'closed';
export type LotRewardsPublic = {
  state: LotRewardsState;
  closedNowAt: string | null;
  cycle: { n?: number; start?: string; end?: string; rulesVersion?: string; allowEarlyClose?: boolean };
  enrolled: number | null;
  day: number | null;
  updatedAt: string | null;
};

export const LOT_REWARDS_STATUS_URL = process.env.LOT_REWARDS_STATUS_URL ?? 'http://127.0.0.1:8101/public/lot-rewards';

export async function getLotRewardsStatus(): Promise<LotRewardsPublic | null> {
  try {
    const r = await fetch(LOT_REWARDS_STATUS_URL, { next: { revalidate: 60 } });
    if (!r.ok) return null;
    const j = (await r.json()) as Partial<LotRewardsPublic>;
    if (!j || typeof j.state !== 'string') return null;
    return { state: j.state as LotRewardsState, closedNowAt: j.closedNowAt ?? null, cycle: j.cycle ?? {}, enrolled: j.enrolled ?? null, day: j.day ?? null, updatedAt: j.updatedAt ?? null };
  } catch {
    return null;
  }
}

/** Closed for clients: nothing counts and nothing new starts. `closing` still runs its cycle to the end. */
export function isLotRewardsOpen(s: LotRewardsPublic | null): boolean {
  return !s || s.state === 'running' || s.state === 'closing';
}

export const CLOSED_MESSAGE = 'Lot Rewards is currently closed — the next cycle will be announced here.';

/** The server-time calendar date of a cycle instant ("2026-12-19T23:59:59+03:00" → 19 Dec), formatted. */
function cycleDate(iso: string | undefined, opts: Intl.DateTimeFormatOptions): string | null {
  if (!iso || !/^\d{4}-\d{2}-\d{2}/.test(iso)) return null;
  const d = new Date(`${iso.slice(0, 10)}T12:00:00Z`);
  return Number.isNaN(d.getTime()) ? null : new Intl.DateTimeFormat('en-GB', { ...opts, timeZone: 'UTC' }).format(d);
}

/** "Live until 19 Dec" from the live cycle, else the published cycle-1 text. */
export function liveUntil(s: LotRewardsPublic | null): string {
  const end = cycleDate(s?.cycle?.end, { day: 'numeric', month: 'short' });
  return end ? `Live until ${end}` : LOT_REWARDS.liveUntil;
}

/** "LIVE · 29 November – 19 December 2026" from the live cycle, else the published cycle-1 text. */
export function cycleKicker(s: LotRewardsPublic | null): string {
  const start = cycleDate(s?.cycle?.start, { day: 'numeric', month: 'long' });
  const end = cycleDate(s?.cycle?.end, { day: 'numeric', month: 'long', year: 'numeric' });
  return start && end ? `LIVE · ${start} – ${end}` : LOT_REWARDS.kicker;
}

/** "between 29 November and 19 December" for running text. */
export function cycleSpan(s: LotRewardsPublic | null): string {
  const start = cycleDate(s?.cycle?.start, { day: 'numeric', month: 'long' });
  const end = cycleDate(s?.cycle?.end, { day: 'numeric', month: 'long' });
  return start && end ? `between ${start} and ${end}` : 'between 29 November and 19 December';
}
