import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { formatCycleDates, getLotRewardsStatus, isLotRewardsOpen, ladderOf, navProps, parseLadder } from './lotRewardsStatus';
import cycle2 from '@/test/fixtures/lot-rewards-cycle2.json';

const status = (state: 'running' | 'closing' | 'closed_now' | 'closed', cycle = {}) => ({ state, closedNowAt: null, cycle, enrolled: null, day: null, updatedAt: null, rules: null });

describe('lotRewardsStatus', () => {
  let dir: string;
  beforeEach(() => {
    dir = mkdtempSync(path.join(tmpdir(), 'lr-'));
    process.env.LOT_REWARDS_CACHE = path.join(dir, 'status.json');
  });
  afterEach(() => {
    vi.unstubAllGlobals();
    delete process.env.LOT_REWARDS_CACHE;
    rmSync(dir, { recursive: true, force: true });
  });

  it('is open while running or closing, closed otherwise, and open when unknown', () => {
    expect(isLotRewardsOpen(null)).toBe(true);
    expect(isLotRewardsOpen(status('running'))).toBe(true);
    expect(isLotRewardsOpen(status('closing'))).toBe(true);
    expect(isLotRewardsOpen(status('closed_now'))).toBe(false);
    expect(isLotRewardsOpen(status('closed'))).toBe(false);
  });

  it('formats every date string from the live cycle in server time, in one place', () => {
    const d = formatCycleDates(cycle2.cycle);
    expect(d).toEqual({
      n: 2,
      startLong: '20 December 2026',
      endLong: '9 January 2027',
      startShort: '20 December',
      endShort: '9 January',
      endBrief: '9 Jan',
      payoutLong: '10 January 2027',
      kicker: 'LIVE · 20 December – 9 January 2027',
      liveUntil: 'Live until 9 Jan',
      span: 'between 20 December and 9 January',
      window: '20 December 2026, 00:00:00 to 9 January 2027, 23:59:59, server time (GMT+3)',
      metaLive: 'live 20 December – 9 January 2027',
      days: 21,
      windowBrief: '20 December – 9 January 2027 · 21 days',
    });
    expect(formatCycleDates(null)).toBeNull();
    expect(formatCycleDates({})).toBeNull();
    expect(formatCycleDates({ start: 'garbage', end: '2027-01-09T23:59:59+03:00' })).toBeNull();
    expect(navProps(null)).toEqual({ open: true, note: 'Trade, reach a tier, get paid' });
    expect(navProps({ ...status('running', cycle2.cycle) })).toEqual({ open: true, note: 'Live until 9 Jan' });
    expect(navProps({ ...status('closed', cycle2.cycle) }).open).toBe(false);
  });

  it('reads the ladder from the published rules text and nowhere else', () => {
    const ladder = parseLadder(cycle2.rules.md);
    expect(ladder).toEqual([
      { tier: 1, lots: 2, trades: 3, symbols: '1 (any symbol)', symbolsMin: 1, reward: 14 },
      { tier: 2, lots: 15, trades: 6, symbols: '2', symbolsMin: 2, reward: 107 },
      { tier: 3, lots: 40, trades: 10, symbols: '3', symbolsMin: 3, reward: 287 },
      { tier: 4, lots: 100, trades: 15, symbols: '3', symbolsMin: 3, reward: 717 },
    ]);
    // a changed ladder in a later cycle's text is what the site shows, with no edit here
    const md = cycle2.rules.md.replace('| 4 | 100 | 15 | 3 | $717 |', '| 4 | 120 | 15 | 3 | $1,250 |');
    expect(parseLadder(md)?.[3]).toEqual({ tier: 4, lots: 120, trades: 15, symbols: '3', symbolsMin: 3, reward: 1250 });
    expect(parseLadder('')).toBeNull();
    expect(parseLadder(null)).toBeNull();
    expect(parseLadder(['| Tier | Lots |', '|---|---|', '| 1 | 2 |'].join('\n'))).toBeNull();
    expect(parseLadder(cycle2.rules.md.replace('| 3 | 40 | 10 | 3 | $287 |', ''))).toBeNull();
    expect(ladderOf(null)).toBeNull();
    expect(ladderOf(status('running', cycle2.cycle))).toBeNull();
    expect(ladderOf(cycle2 as never)).toHaveLength(4);
  });

  it('serves the growth payload and writes the disk cache', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: true, json: async () => cycle2 }));
    const s = await getLotRewardsStatus();
    expect(s?.state).toBe('running');
    expect(s?.rules?.n).toBe(2);
    expect(s?.stale).toBeUndefined();
    const cached = JSON.parse(readFileSync(process.env.LOT_REWARDS_CACHE!, 'utf8'));
    expect(cached.data.cycle.end).toBe('2027-01-09T23:59:59+03:00');
  });

  it('falls back to the last fetched payload, marked stale, when the service cannot be reached', async () => {
    writeFileSync(process.env.LOT_REWARDS_CACHE!, JSON.stringify({ fetchedAt: '2026-12-21T10:00:00Z', data: cycle2 }));
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new Error('ECONNREFUSED')));
    const s = await getLotRewardsStatus();
    expect(s?.stale).toBe(true);
    expect(s?.fetchedAt).toBe('2026-12-21T10:00:00Z');
    expect(s?.rules?.md).toContain('cycle 2');
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: false }));
    expect((await getLotRewardsStatus())?.stale).toBe(true);
  });

  it('returns null with neither service nor cache', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new Error('ECONNREFUSED')));
    expect(await getLotRewardsStatus()).toBeNull();
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: true, json: async () => ({ nonsense: 1 }) }));
    expect(await getLotRewardsStatus()).toBeNull();
  });
});
