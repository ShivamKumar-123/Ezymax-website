import { afterEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import LotRewardsPage, { generateMetadata } from './page';
import { LotRewardsPageView } from '@/components/lot-rewards/LotRewardsPageView';
import { TIERS } from '@/content/lotRewards';
import type { LotRewardsPublic } from '@/lib/lotRewardsStatus';
import cycle1 from '@/test/fixtures/lot-rewards-cycle1.json';
import cycle2 from '@/test/fixtures/lot-rewards-cycle2.json';

const c1 = cycle1 as LotRewardsPublic;
const c2 = cycle2 as LotRewardsPublic;

describe('/lot-rewards', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('renders the four tiers, the live dates and the rules version from the endpoint', () => {
    render(<LotRewardsPageView status={c1} />);
    expect(screen.getAllByText('LIVE · 29 November – 19 December 2026').length).toBeGreaterThan(0);
    for (const t of TIERS) {
      expect(screen.getAllByText(`$${t.reward.toLocaleString('en-US')}`).length).toBeGreaterThan(0);
    }
    expect(screen.getAllByText(/29 November 2026, 00:00:00 to 19 December 2026, 23:59:59, server time \(GMT\+3\)/).length).toBeGreaterThan(0);
    expect(screen.getByTestId('rules-version')).toHaveTextContent('Rules cycle-1-rules-v1 · config d589602c8b69 · terms terms-v1 · cycle 1');
    expect(screen.getByText('Reach a tier by 19 December')).toBeInTheDocument();
    // the risk warning carries full weight twice on the page, plus the published rules' own section
    expect(screen.getAllByText(/Risk warning:/).length).toBeGreaterThanOrEqual(2);
  });

  it('renders the cycle-2 rules text with the early-termination clause and the cycle-2 dates', () => {
    render(<LotRewardsPageView status={c2} />);
    expect(screen.getAllByText('LIVE · 20 December – 9 January 2027').length).toBeGreaterThan(0);
    expect(screen.getByText(/Ezymex may end a cycle early by notice in the Client Area; tiers reached before the end time are paid in full; nothing counts after it\./)).toBeInTheDocument();
    expect(screen.getAllByText(/20 December 2026, 00:00:00 to 9 January 2027, 23:59:59/).length).toBeGreaterThan(0);
    expect(screen.getByText('Reach a tier by 9 January')).toBeInTheDocument();
    expect(screen.getByTestId('rules-version')).toHaveTextContent('Rules cycle-1-rules-v1 · config d589602c8b69 · terms terms-v3 · cycle 2');
    expect(screen.getByText('$717', { selector: 'td' })).toBeInTheDocument();
  });

  it('renders the fallback: stale rules with an as-of line, and an unavailable note without any', () => {
    const { unmount } = render(<LotRewardsPageView status={{ ...c2, stale: true, fetchedAt: '2026-12-21T10:00:00Z' }} />);
    expect(screen.getByTestId('rules-as-of')).toHaveTextContent('Rules as of 21 December 2026');
    expect(screen.getByTestId('rules-version')).toHaveTextContent('cycle 2');
    unmount();
    render(<LotRewardsPageView status={null} />);
    expect(screen.getByTestId('rules-unavailable')).toBeInTheDocument();
    expect(screen.getAllByText('LIVE NOW').length).toBeGreaterThan(0);
  });

  it('builds metadata from the live cycle with a self-hosted social image', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: true, json: async () => cycle2 }));
    const m = await generateMetadata();
    expect(m.alternates?.canonical).toBe('/lot-rewards');
    expect(m.description).toContain('Cycle 2 live 20 December – 9 January 2027');
    const og = m.openGraph?.images as { url: string }[];
    expect(og[0].url.startsWith('/images/lot-rewards/')).toBe(true);
    const page = await LotRewardsPage();
    render(page);
    expect(screen.getAllByText('LIVE · 20 December – 9 January 2027').length).toBeGreaterThan(0);
  });

  it('shows only the closed message when the owner closed it', () => {
    const { container } = render(<LotRewardsPageView status={{ ...c1, state: 'closed' }} />);
    expect(screen.getByText('Lot Rewards is currently closed — the next cycle will be announced here.')).toBeInTheDocument();
    expect(container.textContent).not.toMatch(/\$717|Campaign period/);
    expect(screen.getByText(/Risk warning:/)).toBeInTheDocument();
  });

  it('never calls the ladder a competition', () => {
    const { container } = render(<LotRewardsPageView status={c1} />);
    const text = container.textContent ?? '';
    // "Leaderboard. There is no ranked competition in this cycle." is the published rule itself; outside it, none of these words
    const outside = text.replace(/There is no ranked competition in this cycle\./, '').replace(/Leaderboard/g, '');
    for (const w of ['win ', 'prize', 'competition', 'leaderboard']) {
      expect(outside.toLowerCase(), w).not.toContain(w);
    }
  });
});
