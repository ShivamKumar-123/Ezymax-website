import { afterEach, describe, expect, it, vi } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import CompetitionTermsPage, { metadata } from './page';
import { CompetitionTermsView } from '@/components/competition/CompetitionTermsView';
import { getCompetitionStatus, type CompetitionPublic } from '@/lib/competitionStatus';
import window1 from '@/test/fixtures/competition-window1.json';
import window2 from '@/test/fixtures/competition-window2.json';

const w1 = window1 as CompetitionPublic;
const w2 = window2 as CompetitionPublic;

// The competition's conditions live here and nowhere else on the public site: a plain page, reached from the grey
// line under the homepage section and from the Client Area, kept out of the navigation and out of the index.
describe('/trading-competition/terms', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('renders the published text and the version line from the payload, and nothing else', () => {
    render(<CompetitionTermsView status={w1} />);
    expect(screen.getByRole('heading', { level: 1, name: 'Trading Competition — terms' })).toBeInTheDocument();
    const rules = screen.getByTestId('competition-rules');
    for (const h of ['Window', 'Entry', 'Ranking', 'Eligibility', 'Equity floor', 'Fair play', 'Cover gate', 'Cash alternative', 'Minimum entrants', 'How you are told', 'Verification', 'Disputes', 'Risk warning']) {
      expect(within(rules).getAllByText(h).length, h).toBeGreaterThan(0);
    }
    expect(within(rules).getByText(/at least 2\.0 times the tier's total prize cost/)).toBeInTheDocument();
    expect(within(rules).getByText(/1st 60%, 2nd 20%, 3rd 10%, 4th to 10th 10% split equally/)).toBeInTheDocument();
    expect(within(rules).getByText(/at least 10 qualified entrants/)).toBeInTheDocument();
    expect(within(rules).getByText(/Only the first-time deposit counts for the competition\./)).toBeInTheDocument();
    expect(within(rules).getByText(/1 December 2026, 00:00:00 to 30 December 2026, 23:59:59/)).toBeInTheDocument();
    expect(screen.getByTestId('competition-rules-version')).toHaveTextContent('Rules competition-rules-v1 · config 3f1c9a2b7e5d · terms comp-terms-v1 · window 1');
    // no hero, no prize cards, no standings: the terms are text
    expect(screen.queryByTestId('competition-prize-table')).toBeNull();
    expect(screen.queryByTestId('prize-cards')).toBeNull();
    expect(screen.queryByText('Join the competition')).toBeNull();
    expect(screen.queryByText('Live campaign')).toBeNull();
    const text = document.body.textContent ?? '';
    expect(text).not.toContain('Trader #7');
    expect(text).not.toContain('12.40 lots');
  });

  it('renders the window-2 text and version line', () => {
    render(<CompetitionTermsView status={w2} />);
    const rules = screen.getByTestId('competition-rules');
    expect(within(rules).getByText(/31 December 2026, 00:00:00 to 29 January 2027, 23:59:59/)).toBeInTheDocument();
    expect(screen.getByTestId('competition-rules-version')).toHaveTextContent('window 2');
  });

  it('renders the fallback: stale terms with an as-of line, and an unavailable note without any', () => {
    const { unmount } = render(<CompetitionTermsView status={{ ...w1, stale: true, fetchedAt: '2026-12-05T10:00:00Z' }} />);
    expect(screen.getByTestId('competition-rules-as-of')).toHaveTextContent('Terms as of 5 December 2026');
    expect(screen.getByTestId('competition-rules-version')).toHaveTextContent('window 1');
    unmount();
    render(<CompetitionTermsView status={null} />);
    expect(screen.getByTestId('competition-rules-unavailable')).toBeInTheDocument();
    expect(screen.queryByTestId('competition-rules-version')).toBeNull();
  });

  it('says so when the owner closed the competition, and still shows the published text', () => {
    render(<CompetitionTermsView status={{ ...w1, state: 'closed' }} />);
    expect(screen.getByTestId('competition-terms-closed')).toHaveTextContent('Trading Competition is currently closed — the next window will be announced here.');
    expect(screen.getByTestId('competition-rules')).toBeInTheDocument();
  });

  it('is a terms page: out of the index, generic metadata, no dates and no prizes', async () => {
    expect(metadata.robots).toMatchObject({ index: false, follow: false });
    expect(metadata.alternates?.canonical).toBe('/trading-competition/terms');
    expect(metadata.description).toBe('Terms and conditions.');
    const text = JSON.stringify(metadata);
    for (const s of ['December', 'January', '2026', '2027', 'Royal Enfield', 'Mercedes', 'prize']) expect(text, s).not.toContain(s);
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: true, json: async () => window1 }));
    render(await CompetitionTermsPage());
    expect(screen.getByRole('heading', { level: 1, name: 'Trading Competition — terms' })).toBeInTheDocument();
    expect(screen.getByTestId('competition-rules-version')).toHaveTextContent('window 1');
  });

  it('serves the payload the growth service publishes, unchanged', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: true, json: async () => window1 }));
    const s = await getCompetitionStatus();
    expect(s?.rules?.rulesVersion).toBe('competition-rules-v1');
    expect(s?.rules?.md).toContain('**Cover gate and the cash alternative.**');
  });
});
