import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import { readFileSync, readdirSync, statSync } from 'node:fs';
import path from 'node:path';
import { LotRewardsBand } from './LotRewardsBand';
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
    render(<LotRewardsBand />);
    for (const t of TIERS) {
      expect(screen.getByText(`Tier ${t.tier} · ${t.lots} qualifying lots`)).toBeInTheDocument();
      expect(screen.getByText(`$${t.reward.toLocaleString('en-US')}`)).toBeInTheDocument();
    }
    expect(screen.getByText('See how it works').closest('a')).toHaveAttribute('href', '/lot-rewards');
    expect(screen.getByText(/All eligible clients are in automatically/)).toBeInTheDocument();
    expect(screen.getByText(/Risk warning:/)).toBeInTheDocument();
  });

  it('uses no external image, script or font', () => {
    const root = path.resolve(__dirname, '../..');
    const files = [path.join(root, 'components/home/LotRewardsBand.tsx'), ...walk(path.join(root, 'app/lot-rewards')), path.join(root, 'content/lotRewards.ts')];
    for (const f of files) {
      const src = readFileSync(f, 'utf8');
      expect(src, f).not.toMatch(/src=["']https?:\/\//);
      expect(src, f).not.toMatch(/url\(["']?https?:\/\//);
      expect(src, f).not.toMatch(/<script/);
    }
  });
});
