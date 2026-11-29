import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import { readFileSync, readdirSync, statSync } from 'node:fs';
import path from 'node:path';
import { LotRewardsBandView } from './LotRewardsBand';
import type { LotRewardsPublic } from '@/lib/lotRewardsStatus';
import { TIERS } from '@/content/lotRewards';

/** Every file under a folder (the page and the band must not hot-link anything). */
function walk(dir: string): string[] {
  return readdirSync(dir).flatMap((f) => {
    const p = path.join(dir, f);
    return statSync(p).isDirectory() ? walk(p) : [p];
  });
}

describe('LotRewardsBand', () => {
  it('renders the four tiers and links to the public page', () => {
    render(<LotRewardsBandView status={null} />);
    for (const t of TIERS) {
      expect(screen.getByText(`Tier ${t.tier} · ${t.lots} qualifying lots`)).toBeInTheDocument();
      expect(screen.getByText(`$${t.reward.toLocaleString('en-US')}`)).toBeInTheDocument();
    }
    expect(screen.getByText('See how it works').closest('a')).toHaveAttribute('href', '/lot-rewards');
    expect(screen.getByText(/All eligible clients are in automatically/)).toBeInTheDocument();
    expect(screen.getByText(/Risk warning:/)).toBeInTheDocument();
    expect(screen.getByText('Lot Rewards · Live until 19 December')).toBeInTheDocument();
  });

  it('takes the live cycle dates from the public status', () => {
    const status: LotRewardsPublic = { state: 'running', closedNowAt: null, cycle: { n: 2, start: '2026-12-20T00:00:00+03:00', end: '2027-01-09T23:59:59+03:00' }, enrolled: 34, day: 3, updatedAt: null };
    render(<LotRewardsBandView status={status} />);
    expect(screen.getByText('Lot Rewards · Live until 9 Jan')).toBeInTheDocument();
    expect(screen.getByText(/between 20 December and 9 January/)).toBeInTheDocument();
  });

  it('says closed, and nothing else, when the owner closed it', () => {
    for (const state of ['closed', 'closed_now'] as const) {
      const { unmount, container } = render(<LotRewardsBandView status={{ state, closedNowAt: null, cycle: {}, enrolled: null, day: null, updatedAt: null }} />);
      expect(screen.getByText('Lot Rewards is currently closed — the next cycle will be announced here.')).toBeInTheDocument();
      expect(container.textContent).not.toMatch(/\$717|See how it works/);
      unmount();
    }
  });

  it('uses no external image, script or font', () => {
    const root = path.resolve(__dirname, '../..');
    const files = [path.join(root, 'components/home/LotRewardsBand.tsx'), path.join(root, 'components/lot-rewards/LotRewardsPageView.tsx'), ...walk(path.join(root, 'app/lot-rewards')), path.join(root, 'content/lotRewards.ts')];
    for (const f of files) {
      const src = readFileSync(f, 'utf8');
      expect(src, f).not.toMatch(/src=["']https?:\/\//);
      expect(src, f).not.toMatch(/url\(["']?https?:\/\//);
      expect(src, f).not.toMatch(/<script/);
    }
  });
});
