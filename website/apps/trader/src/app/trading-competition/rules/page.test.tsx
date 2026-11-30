import { afterEach, describe, expect, it, vi } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import CompetitionRulesPage, { generateMetadata } from './page';
import { CompetitionRulesView } from '@/components/competition/CompetitionRulesView';
import { getCompetitionStatus, type CompetitionPublic } from '@/lib/competitionStatus';
import window1 from '@/test/fixtures/competition-window1.json';
import window2 from '@/test/fixtures/competition-window2.json';

const w1 = window1 as CompetitionPublic;
const w2 = window2 as CompetitionPublic;

// the window's dates are published here (the homepage section carries none)
describe('/trading-competition/rules', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('renders the published rules text, the prize table per tier, the standings and the version line from the payload', () => {
    render(<CompetitionRulesView status={w1} />);
    expect(screen.getAllByText('LIVE · 1 December – 30 December 2026').length).toBeGreaterThan(0);
    expect(screen.getByRole('heading', { level: 1, name: /Trading Competition — rules\./ })).toBeInTheDocument();
    const rules = screen.getByTestId('competition-rules');
    for (const h of ['Window', 'Entry', 'Ranking', 'Eligibility', 'Equity floor', 'Fair play', 'Cover gate', 'Cash alternative', 'Minimum entrants', 'How you are told', 'Verification', 'Disputes', 'Risk warning']) {
      expect(within(rules).getAllByText(h).length, h).toBeGreaterThan(0);
    }
    expect(within(rules).getByText(/at least 2\.0 times the tier's total prize cost/)).toBeInTheDocument();
    expect(within(rules).getByText(/1st 60%, 2nd 20%, 3rd 10%, 4th to 10th 10% split equally/)).toBeInTheDocument();
    expect(within(rules).getByText(/at least 10 qualified entrants/)).toBeInTheDocument();
    expect(within(rules).getByText(/Only the first-time deposit counts for the competition\./)).toBeInTheDocument();
    expect(screen.getByTestId('competition-rules-version')).toHaveTextContent('Rules competition-rules-v1 · config 3f1c9a2b7e5d · terms comp-terms-v1 · window 1');
    const table = screen.getByTestId('competition-prize-table');
    expect(within(table).getAllByRole('heading', { level: 3 }).map((h) => h.textContent)).toEqual(['Deposit $100', 'Deposit $300', 'Deposit $1,000']);
    for (const t of w1.tiers) for (const p of t.prizes) expect(within(table).getAllByText(p.name).length).toBeGreaterThan(0);
    expect(within(table).getByText('1. Trader #7')).toBeInTheDocument();
    expect(within(table).getByText('12.40 lots')).toBeInTheDocument();
    expect(within(table).getAllByText('Standings appear after the first qualifying trades.')).toHaveLength(1);
    expect(screen.getAllByText('Self-directed retail accounts only. IB-referred and managed accounts are not eligible.').length).toBeGreaterThan(0);
    expect(screen.getAllByText(/Risk warning:/).length).toBeGreaterThanOrEqual(2);
  });

  it('never shows a real name or id in the standings', () => {
    const leaked = { ...w1, leaderboard: { '100': [{ rank: 1, name: 'Trader #7', lots: 12.4 }, { rank: 2, name: 'Harsh K', lots: 9, userId: 926 } as never] } };
    const { container } = render(<CompetitionRulesView status={leaked} />);
    // the view renders whatever the lib normalised; the lib is what strips - so here the raw name must not be typed by the view either
    expect(container.textContent).toContain('Trader #7');
    expect(container.textContent).not.toContain('926');
    expect(container.textContent).not.toContain('Harsh K');
  });

  it('renders the window-2 text and dates', () => {
    render(<CompetitionRulesView status={w2} />);
    expect(screen.getAllByText('LIVE · 31 December – 29 January 2027').length).toBeGreaterThan(0);
    expect(screen.getByTestId('competition-rules-version')).toHaveTextContent('window 2');
    expect(within(screen.getByTestId('competition-rules')).getByText(/31 December 2026, 00:00:00 to 29 January 2027, 23:59:59/)).toBeInTheDocument();
  });

  it('renders the fallback: stale rules with an as-of line, and an unavailable note without any', () => {
    const { unmount } = render(<CompetitionRulesView status={{ ...w1, stale: true, fetchedAt: '2026-12-05T10:00:00Z' }} />);
    expect(screen.getByTestId('competition-rules-as-of')).toHaveTextContent('Rules as of 5 December 2026');
    expect(screen.getByTestId('competition-rules-version')).toHaveTextContent('window 1');
    unmount();
    render(<CompetitionRulesView status={null} />);
    expect(screen.getByTestId('competition-rules-unavailable')).toBeInTheDocument();
    expect(screen.queryByTestId('competition-rules-version')).toBeNull();
    expect(screen.getAllByText('LIVE NOW').length).toBeGreaterThan(0);
  });

  it('shows only the closed message when the owner closed it', () => {
    const { container } = render(<CompetitionRulesView status={{ ...w1, state: 'closed' }} />);
    expect(screen.getAllByText('Trading Competition is currently closed — the next window will be announced here.').length).toBeGreaterThan(0);
    expect(screen.queryByTestId('competition-prize-table')).toBeNull();
    expect(container.textContent).not.toMatch(/Join the competition|Live campaign/);
    // the published text stays readable after the close
    expect(screen.getByTestId('competition-rules-version')).toBeInTheDocument();
  });

  it('builds metadata from the live window with a self-hosted social image and no prize or amount literal', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: true, json: async () => window2 }));
    const m = await generateMetadata();
    expect(m.alternates?.canonical).toBe('/trading-competition/rules');
    expect(m.description).toContain('Window 2 live 31 December – 29 January 2027');
    const og = m.openGraph?.images as { url: string }[];
    expect(og[0].url).toBe('/images/competition/og.png');
    expect(JSON.stringify(m)).not.toMatch(/\$\d|Mercedes|Thar/);
    const page = await CompetitionRulesPage();
    render(page);
    expect(screen.getAllByText('LIVE · 31 December – 29 January 2027').length).toBeGreaterThan(0);
  });

  it('strips anything but rank, pseudonym and lots from the standings and ignores malformed tiers', async () => {
    const dirty = { ...window1, leaderboard: { '100': [{ rank: 1, name: 'Trader #7', lots: 12.4, userId: 926, email: 'x@y' }, { rank: 2, name: 'Harsh K', lots: 9 }] }, tiers: [...window1.tiers, { depositUsd: 'nope' }, null] };
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: true, json: async () => dirty }));
    process.env.COMPETITION_CACHE = `${process.cwd()}/.cache/test-competition-${process.pid}.json`;
    const s = await getCompetitionStatus();
    delete process.env.COMPETITION_CACHE;
    expect(s?.leaderboard['100']).toEqual([{ rank: 1, name: 'Trader #7', lots: 12.4 }]);
    expect(s?.tiers.map((t) => t.depositUsd)).toEqual([100, 300, 1000]);
  });
});
