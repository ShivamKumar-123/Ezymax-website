/**
 * The guard: no cycle date is hard-coded anywhere on the public site. With the growth endpoint mocked for cycle 2
 * (20 Dec 2026 – 9 Jan 2027) every public surface shows cycle-2 dates and none of cycle 1's; the inverse with
 * cycle 1 mocked; and the source under src/ (outside tests) carries no cycle date literal at all.
 */
import { afterEach, describe, expect, it, vi } from 'vitest';
import { render } from '@testing-library/react';
import { readFileSync, readdirSync, statSync } from 'node:fs';
import path from 'node:path';
import LotRewardsPage, { generateMetadata } from '@/app/lot-rewards/page';
import { LotRewardsBand } from '@/components/home/LotRewardsBand';
import Nav from '@/components/chrome/Nav';
import Footer from '@/components/chrome/Footer';
import { getLotRewardsStatus, navProps } from '@/lib/lotRewardsStatus';
import cycle1 from '@/test/fixtures/lot-rewards-cycle1.json';
import cycle2 from '@/test/fixtures/lot-rewards-cycle2.json';

vi.mock('next/navigation', () => ({ usePathname: () => '/' }));

const CYCLE1 = ['29 November', '19 December', '19 Dec', '2026-11-29', '2026-12-19', 'cycle 1', 'Cycle 1'];
// cycle 1's own payout day is 20 December (derived, the day after its window), so the cycle-2 START is checked as the kicker writes it
const CYCLE2 = ['LIVE · 20 December', '9 January', '9 Jan', '2026-12-20', '2027-01-09', 'cycle 2', 'Cycle 2'];

async function surfaces(fixture: unknown): Promise<string> {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: true, json: async () => fixture }));
  const page = render(await LotRewardsPage()).container.textContent ?? '';
  const band = render(await LotRewardsBand()).container.textContent ?? '';
  const nav = navProps(await getLotRewardsStatus());
  const chrome = render(
    <>
      <Nav lotRewards={nav} />
      <Footer lotRewards={nav} />
    </>,
  ).container.textContent ?? '';
  const meta = JSON.stringify(await generateMetadata());
  return [page, band, chrome, meta].join('\n');
}

describe('Lot Rewards date guard', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('with cycle 2 live, every surface shows cycle-2 dates and no cycle-1 date', async () => {
    const html = await surfaces(cycle2);
    for (const s of CYCLE1) expect(html, `cycle-1 string "${s}" leaked`).not.toContain(s);
    for (const s of ['20 December 2026', '9 January 2027', '20 December – 9 January 2027 · 21 days', 'Lot Rewards · Cycle 2', 'Reach a tier by 9 January', '10 January 2027']) expect(html, s).toContain(s);
  });

  it('with cycle 1 live, every surface shows cycle-1 dates and no cycle-2 date', async () => {
    const html = await surfaces(cycle1);
    for (const s of CYCLE2) expect(html, `cycle-2 string "${s}" leaked`).not.toContain(s);
    for (const s of ['29 November 2026', '19 December 2026', '29 November – 19 December 2026 · 21 days', 'Lot Rewards · Cycle 1', 'Reach a tier by 19 December', '20 December 2026']) expect(html, s).toContain(s);
    // "20 December 2026" above is the payout day of cycle 1 (the day after the window) - a derived date, not a literal
  });

  it('the source under src/ carries no cycle date literal', () => {
    const root = path.resolve(__dirname, '..');
    const skip = (p: string) => /\.(test|spec)\.[jt]sx?$/.test(p) || p.includes(`${path.sep}test${path.sep}`);
    const walk = (dir: string): string[] => readdirSync(dir).flatMap((f) => (statSync(path.join(dir, f)).isDirectory() ? walk(path.join(dir, f)) : [path.join(dir, f)]));
    const offenders: string[] = [];
    for (const f of walk(root).filter((p) => /\.(ts|tsx|md|json)$/.test(p) && !skip(p))) {
      const rel = path.relative(root, f);
      // content/offer.ts is the deposit-offer popup's own end date (a different campaign), not a Lot Rewards date
      if (rel === path.join('content', 'offer.ts')) continue;
      const src = readFileSync(f, 'utf8');
      if (/2026-1[12]-\d\d|29 November|19 December/.test(src)) offenders.push(rel);
    }
    expect(offenders).toEqual([]);
  });
});
