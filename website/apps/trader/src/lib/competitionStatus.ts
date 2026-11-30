import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { formatCycleDates, type LotRewardsState } from './lotRewardsStatus';

/**
 * The Trading Competition as the growth service publishes it without a token (`GET /public/competition`): the
 * owner's state, the live window, the three deposit tiers with their prize tables (owner-edited in the Back
 * Office), the anonymised standings ("Trader #n", never a name or an id) and the published rules text. Read
 * server-side, revalidated every minute; the same disk-cache fallback as Lot Rewards. Every date any surface
 * shows goes through `formatCycleDates` (the Lot Rewards formatter, which takes `{n, start, end}`); nothing on the
 * site types a date, a prize or a tier.
 */
export type CompetitionState = LotRewardsState;
export type CompetitionWindow = { n?: number; start?: string; end?: string; rulesVersion?: string; allowEarlyClose?: boolean };
export type CompetitionGate = 'open' | 'cash' | 'rolled' | 'n/a';
/** The proxy that serves a prize image the owner uploaded (growth's tokenless media route, fetched server-side). */
export const PRIZE_IMAGE_BASE = '/api/prize-image/';

/**
 * A prize image is either a file an engineer placed under `/images/competition/`, or one the owner uploaded in the
 * Back Office, which travels as `media:<24 hex>` and is served through this app's proxy. Anything else is dropped.
 */
export function prizeImage(value: string): string | null {
  if (!value) return null;
  if (value.startsWith('/images/competition/') && !value.includes('..')) return value;
  const m = /^media:([0-9a-f]{24})$/.exec(value);
  return m ? `${PRIZE_IMAGE_BASE}${m[1]}` : null;
}

export type CompetitionPrize = { positionFrom: number; positionTo: number; positionLabel: string; name: string; image: string | null; icon: string | null };
export type CompetitionTier = { depositUsd: number; entrants: number | null; qualified: number | null; gate: CompetitionGate; prizes: CompetitionPrize[] };
export type LeaderboardRow = { rank: number; name: string; lots: number };
export type CompetitionRules = { n: number; md: string; rulesVersion: string; configHash: string; termsVersion?: string; publishedAt: string };
export type CompetitionPublic = {
  state: CompetitionState;
  closedNowAt: string | null;
  window: CompetitionWindow;
  day: number | null;
  updatedAt: string | null;
  tiers: CompetitionTier[];
  leaderboard: Record<string, LeaderboardRow[]>;
  eligibilityLine: string;
  termsLine: string;
  rules: CompetitionRules | null;
  /** served from the disk cache because the growth service could not be reached */
  stale?: boolean;
  fetchedAt?: string;
};

export const COMPETITION_STATUS_URL = process.env.COMPETITION_STATUS_URL ?? 'http://127.0.0.1:8101/public/competition';
export const REVALIDATE_SECONDS = 60;

/** The two published lines, as the contract fixes them; the payload's own text wins when it carries one. */
export const ELIGIBILITY_LINE = 'Self-directed retail accounts only. IB-referred and managed accounts are not eligible.';
export const TERMS_LINE = 'Terms & Conditions apply. Only the first-time deposit counts for the competition.';
export const COMPETITION_CLOSED_MESSAGE = 'Trading Competition is currently closed — the next window will be announced here.';
export { COMPETITION_RULES_HREF, usdTier } from '@/content/competition';

const STATES: CompetitionState[] = ['running', 'closing', 'closed_now', 'closed'];
const GATES: CompetitionGate[] = ['open', 'cash', 'rolled', 'n/a'];

function cachePath(): string {
  return process.env.COMPETITION_CACHE ?? path.join(process.cwd(), '.cache', 'competition-status.json');
}

const num = (v: unknown): number | null => (typeof v === 'number' && Number.isFinite(v) ? v : null);
const str = (v: unknown, max = 200): string => (typeof v === 'string' ? v.slice(0, max) : '');

/** "1st", "2nd–10th" from the positions when the payload carries no label. */
export function positionLabel(from: number, to: number): string {
  const ord = (n: number) => {
    const r = n % 100;
    const s = r >= 11 && r <= 13 ? 'th' : ['th', 'st', 'nd', 'rd'][n % 10 > 3 ? 0 : n % 10];
    return `${n}${s}`;
  };
  return to > from ? `${ord(from)}–${ord(to)}` : ord(from);
}

function prize(p: unknown): CompetitionPrize | null {
  if (!p || typeof p !== 'object') return null;
  const o = p as Record<string, unknown>;
  const from = num(o.positionFrom);
  const name = str(o.name, 120).trim();
  if (from === null || from < 1 || !name) return null;
  const to = Math.max(from, num(o.positionTo) ?? from);
  const image = prizeImage(str(o.image, 300));
  const icon = str(o.icon, 20);
  return { positionFrom: from, positionTo: to, positionLabel: str(o.positionLabel, 30) || positionLabel(from, to), name, image, icon: icon || null };
}

function tier(t: unknown): CompetitionTier | null {
  if (!t || typeof t !== 'object') return null;
  const o = t as Record<string, unknown>;
  const dep = num(o.depositUsd);
  if (dep === null || dep <= 0) return null;
  const prizes = (Array.isArray(o.prizes) ? o.prizes : []).map(prize).filter((p): p is CompetitionPrize => p !== null).sort((a, b) => a.positionFrom - b.positionFrom);
  const gate = GATES.includes(o.gate as CompetitionGate) ? (o.gate as CompetitionGate) : 'n/a';
  return { depositUsd: dep, entrants: num(o.entrants), qualified: num(o.qualified), gate, prizes };
}

/** Standings carry a rank, a pseudonym and lots - and nothing else, whatever the service sends. */
function leaderboard(v: unknown): Record<string, LeaderboardRow[]> {
  const out: Record<string, LeaderboardRow[]> = {};
  if (!v || typeof v !== 'object') return out;
  for (const [k, rows] of Object.entries(v as Record<string, unknown>)) {
    if (!/^\d+$/.test(k) || !Array.isArray(rows)) continue;
    out[k] = rows
      .map((r) => (r && typeof r === 'object' ? (r as Record<string, unknown>) : null))
      .filter((r): r is Record<string, unknown> => r !== null)
      .map((r) => ({ rank: num(r.rank) ?? 0, name: str(r.name, 40), lots: num(r.lots) ?? 0 }))
      .filter((r) => r.rank > 0 && /^Trader #\d+$/.test(r.name))
      .slice(0, 10);
  }
  return out;
}

function normalise(j: Partial<CompetitionPublic> | null | undefined): CompetitionPublic | null {
  if (!j || typeof j !== 'object' || !STATES.includes(j.state as CompetitionState)) return null;
  const r = j.rules && typeof j.rules === 'object' && typeof (j.rules as CompetitionRules).md === 'string' ? (j.rules as CompetitionRules) : null;
  const tiers = (Array.isArray(j.tiers) ? j.tiers : []).map(tier).filter((t): t is CompetitionTier => t !== null).sort((a, b) => a.depositUsd - b.depositUsd);
  return {
    state: j.state as CompetitionState,
    closedNowAt: typeof j.closedNowAt === 'string' ? j.closedNowAt : null,
    window: j.window && typeof j.window === 'object' ? j.window : {},
    day: num(j.day),
    updatedAt: typeof j.updatedAt === 'string' ? j.updatedAt : null,
    tiers,
    leaderboard: leaderboard(j.leaderboard),
    eligibilityLine: str(j.eligibilityLine, 300) || ELIGIBILITY_LINE,
    termsLine: str(j.termsLine, 300) || TERMS_LINE,
    rules: r,
  };
}

function readCache(): CompetitionPublic | null {
  try {
    const p = cachePath();
    if (!existsSync(p)) return null;
    const c = JSON.parse(readFileSync(p, 'utf8')) as { fetchedAt: string; data: Partial<CompetitionPublic> };
    const d = normalise(c.data);
    return d ? { ...d, stale: true, fetchedAt: c.fetchedAt } : null;
  } catch {
    return null;
  }
}

function writeCache(data: CompetitionPublic): void {
  try {
    const p = cachePath();
    mkdirSync(path.dirname(p), { recursive: true });
    writeFileSync(p, JSON.stringify({ fetchedAt: new Date().toISOString(), data }), 'utf8');
  } catch {
    /* a read-only disk only costs the fallback */
  }
}

export async function getCompetitionStatus(): Promise<CompetitionPublic | null> {
  try {
    const r = await fetch(COMPETITION_STATUS_URL, { next: { revalidate: REVALIDATE_SECONDS } });
    if (!r.ok) return readCache();
    const d = normalise((await r.json()) as Partial<CompetitionPublic>);
    if (!d) return readCache();
    writeCache(d);
    return d;
  } catch {
    return readCache();
  }
}

/** Open for clients: `running` and `closing` (the window runs to its end); `closed_now` / `closed` are closed. */
export function isCompetitionOpen(s: CompetitionPublic | null): boolean {
  return !s || s.state === 'running' || s.state === 'closing';
}

/** Kept for the Back Office's "view terms" link and for tests; the public chrome does not list the page. */
export function competitionNavProps(s: CompetitionPublic | null): { open: boolean; note: string } {
  return { open: isCompetitionOpen(s), note: 'Ranked by lots · prizes by position' };
}

/** The live window's dates, through the one formatter (null when unknown). */
export function competitionDates(s: CompetitionPublic | null) {
  return formatCycleDates(s?.window);
}


