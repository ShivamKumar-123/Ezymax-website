/**
 * The guard: no cycle or window date is hard-coded anywhere on the public site. With the growth endpoints mocked
 * (Lot Rewards cycle 1 + Competition window 1, then cycle 2 + window 2) every public surface shows the live dates
 * and none of the other pair's; and the source under src/ (outside tests) carries no date literal at all.
 */
import { afterEach, describe, expect, it, vi } from 'vitest';
import { render } from '@testing-library/react';
import { readFileSync, readdirSync, statSync } from 'node:fs';
import path from 'node:path';
import TradeToWinPage, { generateMetadata as tradeToWinMetadata } from '@/app/trade-to-win/page';
import CompetitionTermsPage from '@/app/trading-competition/terms/page';
import { LotRewardsBand } from '@/components/home/LotRewardsBand';
import { TradingCompetitionBand } from '@/components/home/TradingCompetitionBand';
import Nav from '@/components/chrome/Nav';
import Footer from '@/components/chrome/Footer';
import { getLotRewardsStatus, navProps } from '@/lib/lotRewardsStatus';
import { getCompetitionStatus } from '@/lib/competitionStatus';
import cycle1 from '@/test/fixtures/lot-rewards-cycle1.json';
import cycle2 from '@/test/fixtures/lot-rewards-cycle2.json';
import window1 from '@/test/fixtures/competition-window1.json';
import window2 from '@/test/fixtures/competition-window2.json';

vi.mock('next/navigation', () => ({ usePathname: () => '/' }));

const CYCLE1 = ['29 November', '19 December', '19 Dec', '2026-11-29', '2026-12-19', 'cycle 1', 'Cycle 1'];
// cycle 1's own payout day is 20 December (derived, the day after its window), so the cycle-2 START is checked as the kicker writes it
const CYCLE2 = ['LIVE · 20 December', '9 January', '9 Jan', '2026-12-20', '2027-01-09', 'cycle 2', 'Cycle 2'];
// the competition's dates live in the terms text alone; the window-2 markers are the ones that text writes
const WINDOW1 = ['1 December', '30 December', '2026-12-01', '2026-12-30', 'window 1)', 'Window 1'];
// window 1's own cash-alternative day is 31 December (derived, the day after its window), so the window-2 START is checked as the kicker writes it
const WINDOW2 = ['29 January', '2026-12-31', '2027-01-29', 'window 2', 'Window 2'];

/** A string leaks when it appears not preceded by a digit ("9 January" inside "29 January" is not a leak). */
const leaks = (html: string, s: string) => new RegExp(`(^|[^0-9])${s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}`).test(html);

async function surfaces(lot: unknown, comp: unknown): Promise<string> {
  vi.stubGlobal('fetch', vi.fn().mockImplementation(async (url: unknown) => ({ ok: true, json: async () => (String(url).includes('competition') ? comp : lot) })));
  const page = render(await TradeToWinPage()).container.textContent ?? '';
  const rules = render(await CompetitionTermsPage()).container.textContent ?? '';
  const band = render(await LotRewardsBand()).container.textContent ?? '';
  const comp_ = render(await TradingCompetitionBand()).container.textContent ?? '';
  const nav = navProps(await getLotRewardsStatus());
  await getCompetitionStatus();
  const chrome = render(
    <>
      <Nav lotRewards={nav} />
      <Footer lotRewards={nav} />
    </>,
  ).container.textContent ?? '';
  const meta = JSON.stringify(await tradeToWinMetadata());
  return [page, rules, band, comp_, chrome, meta].join('\n');
}

describe('Lot Rewards + Trading Competition date guard', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('with cycle 2 and window 2 live, every surface shows their dates and none of cycle 1 or window 1', async () => {
    const html = await surfaces(cycle2, window2);
    for (const s of [...CYCLE1, ...WINDOW1]) expect(leaks(html, s), `"${s}" leaked`).toBe(false);
    for (const s of ['20 December 2026', '9 January 2027', 'Lot Rewards · Cycle 2', 'Reach a tier', '10 January 2027', '31 December 2026, 00:00:00 to 29 January 2027', 'window 2']) expect(html, s).toContain(s);
  });

  it('with cycle 1 and window 1 live, every surface shows their dates and none of cycle 2 or window 2', async () => {
    const html = await surfaces(cycle1, window1);
    for (const s of [...CYCLE2, ...WINDOW2]) expect(leaks(html, s), `"${s}" leaked`).toBe(false);
    for (const s of ['29 November 2026', '19 December 2026', 'Lot Rewards · Cycle 1', '20 December 2026', '1 December 2026, 00:00:00 to 30 December 2026', 'window 1']) expect(html, s).toContain(s);
    // "20 December 2026" above is the payout day of cycle 1 (the day after the window) - a derived date, not a literal
  });

  it('keeps the competition window off the homepage section and on the terms page', async () => {
    vi.stubGlobal('fetch', vi.fn().mockImplementation((u: string) => Promise.resolve({ ok: true, json: async () => (String(u).includes('competition') ? window1 : cycle1) })));
    const band = render(await TradingCompetitionBand()).container.textContent ?? '';
    const rules = render(await CompetitionTermsPage()).container.textContent ?? '';
    for (const s of ['1 December', '30 December', '30 days', '2026']) expect(band, s).not.toContain(s);
    for (const s of ['1 December 2026', '30 December 2026']) expect(rules, s).toContain(s);
    // the homepage carries no rules content either: only the grey line leads to them
    for (const s of ['Self-directed retail accounts only', 'Cover gate', 'Minimum entrants', 'Full rules']) expect(band, s).not.toContain(s);
    expect(band).toContain('Terms & Conditions');
  });

  it('lists Trade to Win while it is open, and never lists the competition at all', () => {
    const open = { open: true, note: 'x' };
    const closed = { open: false, note: 'x' };
    const nav = render(<Nav lotRewards={open} />).container.textContent ?? '';
    expect(nav).toContain('Trade to Win');
    expect(nav, 'the competition is not a navigable page').not.toContain('Trading Competition');
    const footer = render(<Footer lotRewards={open} />).container.textContent ?? '';
    expect(footer).toContain('Trade to Win');
    expect(footer).not.toContain('Trading Competition');
    const none = render(<Footer lotRewards={closed} />).container.textContent ?? '';
    expect(none).not.toContain('Trade to Win');
  });

  it('keeps the terms out of the sitemap and out of the index', async () => {
    const { default: sitemap } = await import('@/app/sitemap');
    const { default: robots } = await import('@/app/robots');
    expect(JSON.stringify(sitemap())).not.toContain('trading-competition');
    expect(JSON.stringify(robots())).toContain('/trading-competition/');
  });

  it('the source under src/ carries no cycle or window date literal', () => {
    const root = path.resolve(__dirname, '..');
    const skip = (p: string) => /\.(test|spec)\.[jt]sx?$/.test(p) || p.includes(`${path.sep}test${path.sep}`);
    const walk = (dir: string): string[] => readdirSync(dir).flatMap((f) => (statSync(path.join(dir, f)).isDirectory() ? walk(path.join(dir, f)) : [path.join(dir, f)]));
    const offenders: string[] = [];
    for (const f of walk(root).filter((p) => /\.(ts|tsx|md|json)$/.test(p) && !skip(p))) {
      const rel = path.relative(root, f);
      // content/offer.ts is the deposit-offer popup's own end date (a different campaign), not a programme date
      if (rel === path.join('content', 'offer.ts')) continue;
      const src = readFileSync(f, 'utf8');
      if (/2026-1[12]-\d\d|2027-01-\d\d|29 November|19 December|(^|[^0-9])1 December|30 December|31 December|29 January/m.test(src)) offenders.push(rel);
    }
    expect(offenders).toEqual([]);
  });
});
