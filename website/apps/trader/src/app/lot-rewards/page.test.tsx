import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import { metadata } from './page';
import { LotRewardsPageView } from '@/components/lot-rewards/LotRewardsPageView';
import { LOT_REWARDS, TIERS } from '@/content/lotRewards';

describe('/lot-rewards', () => {
  it('renders the four tiers, the live dates and the rules version', () => {
    render(<LotRewardsPageView status={null} />);
    expect(screen.getAllByText(LOT_REWARDS.kicker).length).toBeGreaterThan(0);
    for (const t of TIERS) {
      expect(screen.getAllByText(`$${t.reward.toLocaleString('en-US')}`).length).toBeGreaterThan(0);
    }
    expect(screen.getByText(/29 November 2026, 00:00:00 to 19 December 2026, 23:59:59, server time \(GMT\+3\)/)).toBeInTheDocument();
    expect(screen.getByText(/Rules version cycle-1-rules-v1 · config hash d589602c8b69/)).toBeInTheDocument();
    // the risk warning carries full weight twice on the page, plus the published rules' own section
    expect(screen.getAllByText(/Risk warning:/).length).toBeGreaterThanOrEqual(2);
  });

  it('is canonical at /lot-rewards with a self-hosted social image', () => {
    expect(metadata.alternates?.canonical).toBe('/lot-rewards');
    const og = metadata.openGraph?.images as { url: string }[];
    expect(og[0].url.startsWith('/images/lot-rewards/')).toBe(true);
  });

  it('shows only the closed message when the owner closed it', () => {
    const { container } = render(<LotRewardsPageView status={{ state: 'closed', closedNowAt: null, cycle: {}, enrolled: null, day: null, updatedAt: null }} />);
    expect(screen.getByText('Lot Rewards is currently closed — the next cycle will be announced here.')).toBeInTheDocument();
    expect(container.textContent).not.toMatch(/\$717|Campaign period/);
    expect(screen.getByText(/Risk warning:/)).toBeInTheDocument();
  });

  it('never calls the ladder a competition', () => {
    const { container } = render(<LotRewardsPageView status={null} />);
    const text = container.textContent ?? '';
    // "Leaderboard. There is no ranked competition in this cycle." is the published rule itself; outside it, none of these words
    const outside = text.replace(/There is no ranked competition in this cycle\./, '').replace(/Leaderboard/g, '');
    for (const w of ['win ', 'prize', 'competition', 'leaderboard']) {
      expect(outside.toLowerCase(), w).not.toContain(w);
    }
  });
});
