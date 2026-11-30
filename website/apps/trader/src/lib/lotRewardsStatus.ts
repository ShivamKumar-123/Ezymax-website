import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import path from 'node:path';

/**
 * The Lot Rewards switch, as the growth service publishes it without a token (`GET /public/lot-rewards`): the
 * owner's state, the live cycle's dates and the live cycle's published rules text (pushed by the runner from its
 * frozen rules, never hand-edited). Read server-side, revalidated every minute, so every public surface follows the
 * switch and the cycle without a rebuild. Nothing on the site formats a cycle date on its own: `formatCycleDates`
 * is the one place.
 *
 * Unreachable: the last successfully fetched payload (a small disk cache next to the app) is served with
 * `stale: true` and the page says "as of <date>"; with no cache at all, the campaign shows without dates and the
 * rules section says they are temporarily unavailable.
 */
export type LotRewardsState = 'running' | 'closing' | 'closed_now' | 'closed';
export type LotRewardsCycle = { n?: number; start?: string; end?: string; rulesVersion?: string; allowEarlyClose?: boolean };
export type LotRewardsRules = { n: number; md: string; rulesVersion: string; configHash: string; termsVersion?: string; publishedAt: string };
export type LotRewardsPublic = {
  state: LotRewardsState;
  closedNowAt: string | null;
  cycle: LotRewardsCycle;
  enrolled: number | null;
  day: number | null;
  updatedAt: string | null;
  rules: LotRewardsRules | null;
  /** served from the disk cache because the growth service could not be reached */
  stale?: boolean;
  fetchedAt?: string;
};

export const LOT_REWARDS_STATUS_URL = process.env.LOT_REWARDS_STATUS_URL ?? 'http://127.0.0.1:8101/public/lot-rewards';
export const REVALIDATE_SECONDS = 60;

function cachePath(): string {
  return process.env.LOT_REWARDS_CACHE ?? path.join(process.cwd(), '.cache', 'lot-rewards-status.json');
}

function normalise(j: Partial<LotRewardsPublic>): LotRewardsPublic | null {
  if (!j || typeof j.state !== 'string') return null;
  const r = j.rules && typeof j.rules === 'object' && typeof (j.rules as LotRewardsRules).md === 'string' ? (j.rules as LotRewardsRules) : null;
  return { state: j.state as LotRewardsState, closedNowAt: j.closedNowAt ?? null, cycle: j.cycle ?? {}, enrolled: j.enrolled ?? null, day: j.day ?? null, updatedAt: j.updatedAt ?? null, rules: r };
}

function readCache(): LotRewardsPublic | null {
  try {
    const p = cachePath();
    if (!existsSync(p)) return null;
    const c = JSON.parse(readFileSync(p, 'utf8')) as { fetchedAt: string; data: Partial<LotRewardsPublic> };
    const d = normalise(c.data);
    return d ? { ...d, stale: true, fetchedAt: c.fetchedAt } : null;
  } catch {
    return null;
  }
}

function writeCache(data: LotRewardsPublic): void {
  try {
    const p = cachePath();
    mkdirSync(path.dirname(p), { recursive: true });
    writeFileSync(p, JSON.stringify({ fetchedAt: new Date().toISOString(), data }), 'utf8');
  } catch {
    /* a read-only disk only costs the fallback */
  }
}

export async function getLotRewardsStatus(): Promise<LotRewardsPublic | null> {
  try {
    const r = await fetch(LOT_REWARDS_STATUS_URL, { next: { revalidate: REVALIDATE_SECONDS } });
    if (!r.ok) return readCache();
    const d = normalise((await r.json()) as Partial<LotRewardsPublic>);
    if (!d) return readCache();
    writeCache(d);
    return d;
  } catch {
    return readCache();
  }
}

/** Closed for clients: nothing counts and nothing new starts. `closing` still runs its cycle to the end. */
export function isLotRewardsOpen(s: LotRewardsPublic | null): boolean {
  return !s || s.state === 'running' || s.state === 'closing';
}

export const CLOSED_MESSAGE = 'Lot Rewards is currently closed — the next cycle will be announced here.';

/* ── dates: one formatter for every surface ─────────────────────────────── */

/** The server-time calendar date of a cycle instant ("YYYY-MM-DDT23:59:59+03:00" → that day), as a UTC noon Date. */
function cycleDay(iso: string | undefined): Date | null {
  if (!iso || !/^\d{4}-\d{2}-\d{2}/.test(iso)) return null;
  const d = new Date(`${iso.slice(0, 10)}T12:00:00Z`);
  return Number.isNaN(d.getTime()) ? null : d;
}

const fmt = (d: Date, opts: Intl.DateTimeFormatOptions) => new Intl.DateTimeFormat('en-GB', { ...opts, timeZone: 'UTC' }).format(d);

export type CycleDates = {
  n: number | null;
  /** "20 December 2026" */
  startLong: string;
  endLong: string;
  /** "20 December" */
  startShort: string;
  endShort: string;
  /** "9 Jan" (nav note, kicker on the band) */
  endBrief: string;
  /** the day after the window ends, "10 January 2027" */
  payoutLong: string;
  /** "LIVE · 20 December – 9 January 2027" */
  kicker: string;
  /** "Live until 9 Jan" */
  liveUntil: string;
  /** "between 20 December and 9 January" */
  span: string;
  /** "20 December 2026, 00:00:00 to 9 January 2027, 23:59:59, server time (GMT+3)" */
  window: string;
  /** "live 20 December – 9 January 2027" for metadata */
  metaLive: string;
};

/** Every date string any surface shows, from the live cycle; null when the cycle's dates are unknown. */
export function formatCycleDates(cycle: LotRewardsCycle | null | undefined): CycleDates | null {
  const s = cycleDay(cycle?.start);
  const e = cycleDay(cycle?.end);
  if (!s || !e) return null;
  const pay = new Date(e.getTime() + 86_400_000);
  const startLong = fmt(s, { day: 'numeric', month: 'long', year: 'numeric' });
  const endLong = fmt(e, { day: 'numeric', month: 'long', year: 'numeric' });
  const startShort = fmt(s, { day: 'numeric', month: 'long' });
  const endShort = fmt(e, { day: 'numeric', month: 'long' });
  const endBrief = fmt(e, { day: 'numeric', month: 'short' });
  return {
    n: cycle?.n ?? null,
    startLong,
    endLong,
    startShort,
    endShort,
    endBrief,
    payoutLong: fmt(pay, { day: 'numeric', month: 'long', year: 'numeric' }),
    kicker: `LIVE · ${startShort} – ${endLong}`,
    liveUntil: `Live until ${endBrief}`,
    span: `between ${startShort} and ${endShort}`,
    window: `${startLong}, 00:00:00 to ${endLong}, 23:59:59, server time (GMT+3)`,
    metaLive: `live ${startShort} – ${endLong}`,
  };
}

/** What the nav and footer need: whether to list the page, and the note under the link. */
export function navProps(s: LotRewardsPublic | null): { open: boolean; note: string } {
  const d = formatCycleDates(s?.cycle);
  return { open: isLotRewardsOpen(s), note: d ? d.liveUntil : 'Trade, reach a tier, get paid' };
}
