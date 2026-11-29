import { afterEach, describe, expect, it, vi } from 'vitest';
import { cycleKicker, cycleSpan, getLotRewardsStatus, isLotRewardsOpen, liveUntil } from './lotRewardsStatus';

const status = (state: 'running' | 'closing' | 'closed_now' | 'closed', cycle = {}) => ({ state, closedNowAt: null, cycle, enrolled: null, day: null, updatedAt: null });

describe('lotRewardsStatus', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('is open while running or closing, closed otherwise, and open when unknown', () => {
    expect(isLotRewardsOpen(null)).toBe(true);
    expect(isLotRewardsOpen(status('running'))).toBe(true);
    expect(isLotRewardsOpen(status('closing'))).toBe(true);
    expect(isLotRewardsOpen(status('closed_now'))).toBe(false);
    expect(isLotRewardsOpen(status('closed'))).toBe(false);
  });

  it('formats the live cycle dates in server time, falling back to the published cycle-1 text', () => {
    const c2 = status('running', { start: '2026-12-20T00:00:00+03:00', end: '2027-01-09T23:59:59+03:00' });
    expect(liveUntil(c2)).toBe('Live until 9 Jan');
    expect(cycleKicker(c2)).toBe('LIVE · 20 December – 9 January 2027');
    expect(cycleSpan(c2)).toBe('between 20 December and 9 January');
    expect(liveUntil(null)).toBe('Live until 19 December');
    expect(cycleKicker(status('running'))).toBe('LIVE · 29 November – 19 December 2026');
    expect(cycleSpan(status('running', { start: 'garbage' }))).toBe('between 29 November and 19 December');
  });

  it('returns null when the growth service cannot be reached or answers badly', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new Error('ECONNREFUSED')));
    expect(await getLotRewardsStatus()).toBeNull();
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: false }));
    expect(await getLotRewardsStatus()).toBeNull();
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: true, json: async () => ({ state: 'closed', cycle: { n: 1 } }) }));
    expect(await getLotRewardsStatus()).toEqual({ state: 'closed', closedNowAt: null, cycle: { n: 1 }, enrolled: null, day: null, updatedAt: null });
  });
});
