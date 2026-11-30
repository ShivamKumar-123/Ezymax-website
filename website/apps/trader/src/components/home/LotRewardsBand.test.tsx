import { describe, expect, it } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import { readFileSync, readdirSync, statSync } from 'node:fs';
import path from 'node:path';
import { LotRewardsBandSkeleton, LotRewardsBandView } from './LotRewardsBand';
import { parseLadder, type LotRewardsPublic } from '@/lib/lotRewardsStatus';
import cycle1 from '@/test/fixtures/lot-rewards-cycle1.json';
import cycle2 from '@/test/fixtures/lot-rewards-cycle2.json';

/** Every file under a folder (the page and the band must not hot-link anything). */
function walk(dir: string): string[] {
  return readdirSync(dir).flatMap((f) => {
    const p = path.join(dir, f);
    return statSync(p).isDirectory() ? walk(p) : [p];
  });
}

const c1 = cycle1 as LotRewardsPublic;
const c2 = cycle2 as LotRewardsPublic;

describe('LotRewardsBand', () => {
  it('renders four tier cards from the payload, the reward strings matching the published ladder', () => {
    render(<LotRewardsBandView status={c1} />);
    const ladder = parseLadder(c1.rules?.md);
    expect(ladder).toHaveLength(4);
    const cards = within(screen.getByTestId('tier-cards')).getAllByRole('listitem');
    expect(cards).toHaveLength(4);
    for (const t of ladder!) {
      const card = screen.getByTestId(`tier-card-${t.tier}`);
      expect(within(card).getByText(`Tier ${t.tier}`)).toBeInTheDocument();
      expect(within(card).getByText(String(t.lots))).toBeInTheDocument();
      expect(within(card).getByLabelText(`$${t.reward.toLocaleString('en-US')}`)).toBeInTheDocument();
      expect(within(card).getByText(`min ${t.trades} trades · ${t.symbolsMin} symbol${t.symbolsMin === 1 ? '' : 's'}`)).toBeInTheDocument();
    }
    expect(within(screen.getByTestId('tier-card-4')).getByText('Top tier')).toBeInTheDocument();
    expect(screen.queryByText('Top tier', { selector: '[data-testid="tier-card-1"] *' })).toBeNull();
    // the component itself types no reward, lot or version: the four numbers come from the fixture's rules text
    const src = readFileSync(path.join(__dirname, 'LotRewardsBand.tsx'), 'utf8') + readFileSync(path.join(__dirname, '../lot-rewards/TierCards.tsx'), 'utf8') + readFileSync(path.join(__dirname, '../../content/lotRewards.ts'), 'utf8');
    for (const t of ladder!) expect(src, `reward ${t.reward}`).not.toMatch(new RegExp(`\\$${t.reward}\\b`));
    // the rewards must not be typed as money anywhere; plain numbers in prose ("within 14 days") are fine
    expect(src, 'no reward typed as money').not.toMatch(/\$\s?(14|107|287|717)\b/);
  });

  it('shows the eyebrow, headline, window line, pills and the two CTAs, and nothing longer', () => {
    const { container } = render(<LotRewardsBandView status={c1} />);
    expect(screen.getByText('Lot Rewards · Cycle 1')).toBeInTheDocument();
    expect(screen.getByRole('heading', { level: 2, name: /Trade more\. Earn more\./ })).toBeInTheDocument();
    expect(screen.getByText('Live now — every eligible client is in automatically.')).toBeInTheDocument();
    for (const p of ['Hold ≥ 30 min', 'FX majors count 100%', 'Paid to your wallet']) expect(screen.getByText(p)).toBeInTheDocument();
    expect(screen.getByText('Full rules').closest('a')).toHaveAttribute('href', '/trade-to-win');
    expect(screen.getByText('Open account').closest('a')).toHaveAttribute('href', expect.stringContaining('register'));
    expect(screen.getByText(/Risk warning:/)).toBeInTheDocument();
    expect(container.textContent).not.toMatch(/how it works|what counts|All eligible clients are in automatically/i);
    // cards are not links
    for (const card of within(screen.getByTestId('tier-cards')).getAllByRole('listitem')) expect(card.querySelector('a')).toBeNull();
  });

  it('shows the cycle number from the public status and never a date, with or without a cycle', () => {
    for (const s of [c1, c2]) {
      const { unmount, container } = render(<LotRewardsBandView status={s} />);
      expect(container.textContent).not.toMatch(/\d{1,2} (November|December|January)|\d{4}/);
      unmount();
    }
    const { unmount } = render(<LotRewardsBandView status={c2} />);
    expect(screen.getByText('Lot Rewards · Cycle 2')).toBeInTheDocument();
    unmount();
    const { container } = render(<LotRewardsBandView status={null} />);
    expect(screen.getByText('Lot Rewards')).toBeInTheDocument();
    expect(screen.getByText('Live now — every eligible client is in automatically.')).toBeInTheDocument();
    expect(container.textContent).not.toMatch(/\d{1,2} (November|December|January)/);
  });

  it('renders the skeleton with four reserved cards while the status streams in, and when no rules text is available', () => {
    const { unmount } = render(<LotRewardsBandSkeleton />);
    const sk = screen.getByTestId('tier-cards-skeleton');
    expect(sk).toHaveAttribute('aria-busy', 'true');
    expect(sk.querySelectorAll('li')).toHaveLength(4);
    expect(screen.queryByTestId('tier-cards')).toBeNull();
    expect(screen.getByText('Open account')).toBeInTheDocument();
    unmount();
    render(<LotRewardsBandView status={{ ...c1, rules: null }} />);
    expect(screen.getByTestId('tier-cards-skeleton')).toBeInTheDocument();
    expect(screen.queryByTestId('tier-cards')).toBeNull();
  });

  it('says closed, and nothing else, when the owner closed it', () => {
    for (const state of ['closed', 'closed_now'] as const) {
      const { unmount, container } = render(<LotRewardsBandView status={{ ...c1, state }} />);
      expect(screen.getByText('Lot Rewards is currently closed — the next cycle will be announced here.')).toBeInTheDocument();
      expect(container.textContent).not.toMatch(/\$717|Full rules|Top tier/);
      unmount();
    }
  });

  it('uses no external image, script or font', () => {
    const root = path.resolve(__dirname, '../..');
    const files = [path.join(root, 'components/home/LotRewardsBand.tsx'), ...walk(path.join(root, 'components/lot-rewards')), ...walk(path.join(root, 'app/trade-to-win')), ...walk(path.join(root, 'app/trading-competition')), ...walk(path.join(root, 'components/competition')), path.join(root, 'components/home/TradingCompetitionBand.tsx'), path.join(root, 'content/lotRewards.ts')];
    for (const f of files) {
      const src = readFileSync(f, 'utf8');
      expect(src, f).not.toMatch(/src=["']https?:\/\//);
      expect(src, f).not.toMatch(/url\(["']?https?:\/\//);
      expect(src, f).not.toMatch(/<script/);
    }
  });
});
