import { describe, expect, it } from 'vitest';
import { fireEvent, render, screen, within } from '@testing-library/react';
import { readFileSync } from 'node:fs';
import path from 'node:path';
import { TradingCompetitionBandSkeleton, TradingCompetitionBandView } from './TradingCompetitionBand';
import { prizeImage, type CompetitionPublic } from '@/lib/competitionStatus';
import window1 from '@/test/fixtures/competition-window1.json';
import window2 from '@/test/fixtures/competition-window2.json';

const w1 = window1 as CompetitionPublic;
const w2 = window2 as CompetitionPublic;
const names = (w: CompetitionPublic, dep: number) => w.tiers.find((t) => t.depositUsd === dep)!.prizes.map((p) => p.name);

describe('TradingCompetitionBand', () => {
  it('renders the live badge, the title and the three deposit pills from the payload', () => {
    render(<TradingCompetitionBandView status={w1} />);
    expect(screen.getByText('Live campaign')).toBeInTheDocument();
    expect(screen.getByRole('heading', { level: 2, name: 'Trading Competition' })).toBeInTheDocument();
    const tabs = screen.getAllByRole('tab');
    expect(tabs.map((t) => t.textContent)).toEqual(['Deposit $100', 'Deposit $300', 'Deposit $1,000']);
    expect(tabs[0]).toHaveAttribute('aria-selected', 'true');
    expect(tabs[1]).toHaveAttribute('aria-selected', 'false');
  });

  it('shows the selected tier’s prizes and switches them with the pills', () => {
    render(<TradingCompetitionBandView status={w1} />);
    const cards = () => within(screen.getByTestId('prize-cards')).getAllByRole('listitem');
    expect(cards()).toHaveLength(2);
    for (const n of names(w1, 100)) expect(screen.getByText(n)).toBeInTheDocument();
    expect(screen.getByText('1st')).toBeInTheDocument();
    expect(screen.getByText('2nd–10th')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('tab', { name: 'Deposit $300' }));
    expect(screen.getByRole('tab', { name: 'Deposit $300' })).toHaveAttribute('aria-selected', 'true');
    expect(cards()).toHaveLength(4);
    for (const n of names(w1, 300)) expect(screen.getByText(n)).toBeInTheDocument();
    for (const n of names(w1, 100)) expect(screen.queryByText(n)).toBeNull();
    fireEvent.click(screen.getByRole('tab', { name: 'Deposit $1,000' }));
    expect(cards()).toHaveLength(3);
    for (const n of names(w1, 1000)) expect(screen.getByText(n)).toBeInTheDocument();
    // cards are not links; the CTA is
    for (const c of cards()) expect(c.querySelector('a')).toBeNull();
    expect(screen.getByText('Join the competition').closest('a')).toHaveAttribute('href', expect.stringContaining('register'));
  });

  it('links Terms & Conditions to the rules page and shows the eligibility line', () => {
    render(<TradingCompetitionBandView status={w1} />);
    const tc = screen.getByText('Terms & Conditions');
    expect(tc.closest('a')).toHaveAttribute('href', '/trading-competition/rules');
    expect(screen.getByTestId('competition-terms-line')).toHaveTextContent('* Terms & Conditions apply. Only the first-time deposit counts for the competition.');
    expect(screen.getByTestId('competition-terms-line')).toHaveTextContent('* Terms & Conditions apply. Only the first-time deposit counts for the competition.');
    expect(screen.getByText('Terms & Conditions').closest('a')).toHaveAttribute('href', '/trading-competition/terms');
    expect(screen.getByText(/Risk warning:/)).toBeInTheDocument();
  });

  it('shows prizes and nothing of the rules: no eligibility line, no "Full rules", no date', () => {
    const { container } = render(<TradingCompetitionBandView status={w1} />);
    const text = container.textContent ?? '';
    expect(screen.queryByTestId('competition-eligibility-line')).toBeNull();
    expect(screen.queryByText('Full rules')).toBeNull();
    for (const s of ['Self-directed retail accounts only', 'IB-referred', 'qualifying lots', 'Rank by', 'Choose your deposit tier']) expect(text, s).not.toContain(s);
    // the only trace of the terms is the grey line, whose first words are the link
    const line = screen.getByTestId('competition-terms-line');
    expect(line.textContent).toBe('* Terms & Conditions apply. Only the first-time deposit counts for the competition.');
    expect(within(line).getByRole('link')).toHaveAttribute('href', '/trading-competition/terms');
    // and what the section does show
    expect(screen.getByText('Live campaign')).toBeInTheDocument();
    expect(screen.getAllByRole('tab')).toHaveLength(3);
    expect(screen.getByTestId('prize-cards')).toBeInTheDocument();
    expect(screen.getByText('Join the competition')).toBeInTheDocument();
  });

  it('never prints the window dates, whatever the payload carries (they are published on the rules page)', () => {
    // textContent concatenates (a prize name ending in a number, then a position label), so the guard is
    // on real date shapes, not on any four digits
    const dates = /\d{1,2} (November|December|January)|\b20\d\d\b|\d+ days/;
    for (const payload of [w1, w2, { ...w1, window: {} }]) {
      const { unmount, container } = render(<TradingCompetitionBandView status={payload as CompetitionPublic} />);
      expect(container.textContent, JSON.stringify(payload.window)).not.toMatch(dates);
      expect(screen.getAllByRole('tab').length).toBe(3);
      unmount();
    }
    const { container } = render(<TradingCompetitionBandSkeleton />);
    expect(container.textContent).not.toMatch(dates);
  });

  it('renders the skeleton with three pill placeholders and reserved cards, and the cards skeleton without tiers', () => {
    const { unmount } = render(<TradingCompetitionBandSkeleton />);
    expect(screen.getByTestId('tier-pills-skeleton').children).toHaveLength(3);
    expect(screen.getByTestId('prize-cards-skeleton')).toHaveAttribute('aria-busy', 'true');
    expect(screen.queryByRole('tab')).toBeNull();
    unmount();
    render(<TradingCompetitionBandView status={null} />);
    expect(screen.getByTestId('prize-cards-skeleton')).toBeInTheDocument();
    expect(screen.queryByTestId('prize-cards')).toBeNull();
  });

  it('says closed, and nothing else, when the owner closed it', () => {
    for (const state of ['closed', 'closed_now'] as const) {
      const { unmount, container } = render(<TradingCompetitionBandView status={{ ...w1, state }} />);
      expect(screen.getByText('Trading Competition is currently closed — the next window will be announced here.')).toBeInTheDocument();
      expect(container.textContent).not.toMatch(/Deposit \$|Join the competition|Live campaign/);
      for (const n of names(w1, 100)) expect(screen.queryByText(n)).toBeNull();
      unmount();
    }
  });

  it('types no prize name, tier amount or date into the components', () => {
    const root = path.resolve(__dirname, '../..');
    const src = ['components/home/TradingCompetitionBand.tsx', 'components/competition/TierPicker.tsx', 'components/competition/PrizeCards.tsx', 'components/competition/CompetitionRulesView.tsx', 'content/competition.ts', 'lib/competitionStatus.ts'].map((f) => readFileSync(path.join(root, f), 'utf8')).join('\n');
    for (const n of [...names(w1, 100), ...names(w1, 300), ...names(w1, 1000)]) expect(src, n).not.toContain(n);
    const code = src.replace(/\/\*[\s\S]*?\*\/|\/\/.*$/gm, '');  // the guard is about what the page renders, not what a comment explains
    expect(code).not.toMatch(/\$ ?(100|300|1,000|1000)\b/);
    expect(code).not.toMatch(/\d{1,2} (November|December|January)|2026-\d\d|2027-\d\d/);
  });

  it('renders a prize image in a reserved 4:3 box, lazily, with the prize name as its alt text', () => {
    const withImages = {
      ...w1,
      tiers: w1.tiers.map((t) => (t.depositUsd === 100 ? { ...t, prizes: t.prizes.map((p, i) => (i === 0 ? { ...p, image: '/api/prize-image/0123456789abcdef01234567' } : p)) } : t)),
    } as CompetitionPublic;
    const { container } = render(<TradingCompetitionBandView status={withImages} />);
    const img = screen.getByTestId('prize-image-1');
    expect(img.tagName).toBe('IMG');
    expect(img).toHaveAttribute('alt', withImages.tiers[0]!.prizes[0]!.name);
    expect(img).toHaveAttribute('loading', 'lazy');
    expect(img.className).toContain('object-cover');
    // the image fills the whole card, which is reserved at 4:3, and the text sits over it
    const card = screen.getByTestId('prize-card-1');
    expect(card.className).toContain('aspect-[4/3]');
    expect(card.contains(img)).toBe(true);
    expect(within(card).getByText(withImages.tiers[0]!.prizes[0]!.name)).toBeInTheDocument();
    expect(within(card).getByText(withImages.tiers[0]!.prizes[0]!.positionLabel)).toBeInTheDocument();
    // the second card has no image: the icon tile is the fallback, on the same card
    expect(screen.queryByTestId('prize-image-2')).toBeNull();
    expect(container.querySelector('[data-testid="prize-card-2"] svg')).not.toBeNull();
  });

  it('serves an uploaded prize image through the proxy and drops anything else', () => {
    expect(prizeImage('/images/competition/cruise.png')).toBe('/images/competition/cruise.png');
    expect(prizeImage('media:0123456789abcdef01234567')).toBe('/api/prize-image/0123456789abcdef01234567');
    expect(prizeImage('https://other.site/a.png')).toBeNull();
    expect(prizeImage('/images/competition/../../etc/passwd')).toBeNull();
    expect(prizeImage('media:nothex')).toBeNull();
    expect(prizeImage('')).toBeNull();
  });

});
