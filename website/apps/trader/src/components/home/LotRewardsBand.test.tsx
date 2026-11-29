import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import { readFileSync, readdirSync, statSync } from 'node:fs';
import path from 'node:path';
import { LotRewardsBandView } from './LotRewardsBand';
import { TIERS } from '@/content/lotRewards';
import type { LotRewardsPublic } from '@/lib/lotRewardsStatus';
import cycle1 from '@/test/fixtures/lot-rewards-cycle1.json';
import cycle2 from '@/test/fixtures/lot-rewards-cycle2.json';

/** Every file under a folder (the page and the band must not hot-link anything). */
function walk(dir: string): string[] {
  return readdirSync(dir).flatMap((f) => {
    const p = path.join(dir, f);
    return statSync(p).isDirectory() ? walk(p) : [p];
  });
}

describe('LotRewardsBand', () => {
  it('renders the four tiers and links to the public page', () => {
    render(<LotRewardsBandView status={cycle1 as LotRewardsPublic} />);
    for (const t of TIERS) {
      expect(screen.getByText(`Tier ${t.tier} · ${t.lots} qualifying lots`)).toBeInTheDocument();
      expect(screen.getByText(`$${t.reward.toLocaleString('en-US')}`)).toBeInTheDocument();
    }
    expect(screen.getByText('See how it works').closest('a')).toHaveAttribute('href', '/lot-rewards');
    expect(screen.getByText(/All eligible clients are in automatically/)).toBeInTheDocument();
    expect(screen.getByText(/Risk warning:/)).toBeInTheDocument();
    expect(screen.getByText('Lot Rewards · Live until 19 Dec')).toBeInTheDocument();
    expect(screen.getByText(/between 29 November and 19 December/)).toBeInTheDocument();
  });

  it('takes the live cycle dates from the public status, and shows none when they are unknown', () => {
    const { unmount } = render(<LotRewardsBandView status={cycle2 as LotRewardsPublic} />);
    expect(screen.getByText('Lot Rewards · Live until 9 Jan')).toBeInTheDocument();
    expect(screen.getByText(/between 20 December and 9 January/)).toBeInTheDocument();
    unmount();
    const { container } = render(<LotRewardsBandView status={null} />);
    expect(screen.getByText('Lot Rewards · Live now')).toBeInTheDocument();
    expect(container.textContent).not.toMatch(/\d{1,2} (November|December|January)/);
  });

  it('says closed, and nothing else, when the owner closed it', () => {
    for (const state of ['closed', 'closed_now'] as const) {
      const { unmount, container } = render(<LotRewardsBandView status={{ ...(cycle1 as LotRewardsPublic), state }} />);
      expect(screen.getByText('Lot Rewards is currently closed — the next cycle will be announced here.')).toBeInTheDocument();
      expect(container.textContent).not.toMatch(/\$717|See how it works/);
      unmount();
    }
  });

  it('uses no external image, script or font', () => {
    const root = path.resolve(__dirname, '../..');
    const files = [path.join(root, 'components/home/LotRewardsBand.tsx'), ...walk(path.join(root, 'components/lot-rewards')), ...walk(path.join(root, 'app/lot-rewards')), path.join(root, 'content/lotRewards.ts')];
    for (const f of files) {
      const src = readFileSync(f, 'utf8');
      expect(src, f).not.toMatch(/src=["']https?:\/\//);
      expect(src, f).not.toMatch(/url\(["']?https?:\/\//);
      expect(src, f).not.toMatch(/<script/);
    }
  });
});
