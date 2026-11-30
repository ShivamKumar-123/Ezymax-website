import { afterEach, describe, expect, it, vi } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import TradeToWinPage, { generateMetadata } from './page';
import { LotRewardsPageView } from '@/components/lot-rewards/LotRewardsPageView';
import { parseLadder, type LotRewardsPublic } from '@/lib/lotRewardsStatus';
import cycle1 from '@/test/fixtures/lot-rewards-cycle1.json';
import cycle2 from '@/test/fixtures/lot-rewards-cycle2.json';

const c1 = cycle1 as LotRewardsPublic;
const c2 = cycle2 as LotRewardsPublic;

describe('/trade-to-win', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('renders the four ladder slots from the payload, "within N days", the live dates and the rules version', () => {
    render(<LotRewardsPageView status={c1} />);
    expect(screen.getAllByText('LIVE · 29 November – 19 December 2026').length).toBeGreaterThan(0);
    expect(screen.getByRole('heading', { level: 1, name: /Trade to Win\. Earn more\./ })).toBeInTheDocument();
    const ladder = parseLadder(c1.rules?.md)!;
    expect(within(screen.getByTestId('ladder-shelf')).getAllByRole('listitem')).toHaveLength(4);
    for (const t of ladder) {
      const slot = screen.getByTestId(`ladder-slot-${t.tier}`);
      expect(within(slot).getByLabelText(`$${t.reward.toLocaleString('en-US')}`)).toBeInTheDocument();
      expect(slot.textContent).toContain(`${t.lots} lots`);
      expect(within(slot).getByText('within 21 days')).toBeInTheDocument();
    }
    expect(screen.getByText(/Credited to your wallet on 20 December 2026\./)).toBeInTheDocument();
    expect(screen.getAllByText(/29 November 2026, 00:00:00 to 19 December 2026, 23:59:59, server time \(GMT\+3\)/).length).toBeGreaterThan(0);
    expect(screen.getByTestId('rules-version')).toHaveTextContent('Rules cycle-1-rules-v1 · config d589602c8b69 · terms terms-v1 · cycle 1');
    // the risk warning carries full weight twice on the page, plus the published rules' own section
    expect(screen.getAllByText(/Risk warning:/).length).toBeGreaterThanOrEqual(2);
  });

  it('shows the seven conditions from the published wording and the full rules collapsed by default', () => {
    const { container } = render(<LotRewardsPageView status={c1} />);
    expect(screen.getByRole('heading', { level: 2, name: 'Conditions' })).toBeInTheDocument();
    for (const t of ['Trading timeline', 'Eligible clients', 'Minimum hold time', 'Excluded instruments', 'Withdrawals', 'Fair play', 'Disputes']) expect(screen.getByRole('heading', { level: 3, name: t })).toBeInTheDocument();
    expect(screen.getByText(/Volume counts on close\. A position still open when the window ends is not counted/)).toBeInTheDocument();
    expect(screen.getByText(/appeal to support@ezymex\.com within 14 days, answered within 14 days\. Your trade log/)).toBeInTheDocument();
    const details = container.querySelector('details');
    expect(details).not.toBeNull();
    expect(details).not.toHaveAttribute('open');
    expect(within(details as HTMLElement).getByText('The rules, in full.', { exact: false })).toBeInTheDocument();
    expect(within(details as HTMLElement).getByText('$717', { selector: 'td' })).toBeInTheDocument();
    // headings in order: h1, then h2s, h3s under them
    const levels = Array.from(container.querySelectorAll('h1,h2,h3')).map((h) => Number(h.tagName[1]));
    expect(levels[0]).toBe(1);
    for (let i = 1; i < levels.length; i++) expect(levels[i] - levels[i - 1], `heading jump at ${i}`).toBeLessThanOrEqual(1);
    expect(container.querySelector('img[src*="ladder"]')).toBeNull();
  });

  it('shows an owner prize label on a tier with its cash worth, and cash where there is none', () => {
    const labelled = { ...c2, rules: { ...c2.rules!, prizeLabels: { '2': 'MacBook Air' } } };
    render(<LotRewardsPageView status={labelled} />);
    const slot2 = screen.getByTestId('ladder-slot-2');
    expect(within(slot2).getByText('MacBook Air')).toBeInTheDocument();
    expect(within(slot2).getByText('worth $107')).toBeInTheDocument();
    expect(within(slot2).queryByLabelText('$107')).toBeNull();
    expect(within(screen.getByTestId('ladder-slot-1')).getByLabelText('$14')).toBeInTheDocument();
    expect(within(screen.getByTestId('ladder-slot-4')).getByLabelText('$717')).toBeInTheDocument();
  });

  it('renders the cycle-2 rules text with the early-termination clause and the cycle-2 dates', () => {
    render(<LotRewardsPageView status={c2} />);
    expect(screen.getAllByText('LIVE · 20 December – 9 January 2027').length).toBeGreaterThan(0);
    expect(screen.getByText(/Ezymex may end a cycle early by notice in the Client Area; tiers reached before the end time are paid in full; nothing counts after it\./)).toBeInTheDocument();
    expect(screen.getAllByText(/20 December 2026, 00:00:00 to 9 January 2027, 23:59:59/).length).toBeGreaterThan(0);
    expect(screen.getByText(/Credited to your wallet on 10 January 2027\./)).toBeInTheDocument();
    expect(screen.getByTestId('rules-version')).toHaveTextContent('Rules cycle-1-rules-v1 · config d589602c8b69 · terms terms-v3 · cycle 2');
    expect(screen.getByText('$717', { selector: 'td' })).toBeInTheDocument();
  });

  it('renders the fallback: stale rules with an as-of line, and the skeleton plus an unavailable note without any', () => {
    const { unmount } = render(<LotRewardsPageView status={{ ...c2, stale: true, fetchedAt: '2026-12-21T10:00:00Z' }} />);
    expect(screen.getByTestId('rules-as-of')).toHaveTextContent('Rules as of 21 December 2026');
    expect(screen.getByTestId('rules-version')).toHaveTextContent('cycle 2');
    expect(screen.getByTestId('ladder-shelf')).toBeInTheDocument();
    unmount();
    render(<LotRewardsPageView status={null} />);
    expect(screen.getByTestId('rules-unavailable')).toBeInTheDocument();
    expect(screen.getByTestId('tier-cards-skeleton')).toBeInTheDocument();
    expect(screen.queryByTestId('ladder-shelf')).toBeNull();
    expect(screen.getAllByText('LIVE NOW').length).toBeGreaterThan(0);
    expect(screen.queryAllByText('inside the window')).toHaveLength(0);
  });

  it('builds metadata from the live cycle with a self-hosted social image, the /trade-to-win canonical and no reward literal', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: true, json: async () => cycle2 }));
    const m = await generateMetadata();
    expect(m.alternates?.canonical).toBe('/trade-to-win');
    expect(m.description).toContain('Cycle 2 live 20 December – 9 January 2027');
    const og = m.openGraph?.images as { url: string; alt?: string }[];
    expect(og[0].url.startsWith('/images/lot-rewards/')).toBe(true);
    expect(JSON.stringify(m)).not.toMatch(/\$\d/);
    const page = await TradeToWinPage();
    render(page);
    expect(screen.getAllByText('LIVE · 20 December – 9 January 2027').length).toBeGreaterThan(0);
  });

  it('shows only the closed message when the owner closed it', () => {
    const { container } = render(<LotRewardsPageView status={{ ...c1, state: 'closed' }} />);
    expect(screen.getByText('Lot Rewards is currently closed — the next cycle will be announced here.')).toBeInTheDocument();
    expect(container.textContent).not.toMatch(/\$717|Campaign period|Top tier/);
    expect(screen.getByText(/Risk warning:/)).toBeInTheDocument();
  });

  it('never calls the ladder a competition', () => {
    const { container } = render(<LotRewardsPageView status={c1} />);
    const text = container.textContent ?? '';
    // "Leaderboard. There is no ranked competition in this cycle." is the published rule itself; outside it, none of these words
    const outside = text.replace(/There is no ranked competition in this cycle\./, '').replace(/Leaderboard/g, '');
    for (const w of ['prize', 'competition', 'leaderboard']) {
      expect(outside.toLowerCase(), w).not.toContain(w);
    }
  });
});
