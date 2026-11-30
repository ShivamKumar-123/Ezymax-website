import type { Metadata } from 'next';
import { CompetitionRulesView } from '@/components/competition/CompetitionRulesView';
import { competitionDates, getCompetitionStatus, isCompetitionOpen } from '@/lib/competitionStatus';

const OG_IMAGE = { url: '/images/competition/og.png', width: 1200, height: 630, alt: 'Trading Competition: ranked by lots, prizes by position.' };

/** Title and description follow the live window (dates from the growth service), never a literal. */
export async function generateMetadata(): Promise<Metadata> {
  const s = await getCompetitionStatus();
  const d = competitionDates(s);
  const open = isCompetitionOpen(s);
  const title = open ? 'Trading Competition — rules' : 'Trading Competition — currently closed';
  const description = open
    ? `The published terms of the Ezymex Trading Competition: entry by first-time deposit, ranking by qualifying lots, prizes by position, the cover gate and the cash alternative.${d ? ` Window ${d.n ?? ''} ${d.metaLive}.`.replace('Window  ', 'Window ') : ''}`
    : 'Trading Competition is currently closed — the next window will be announced here.';
  return {
    title,
    description,
    alternates: { canonical: '/trading-competition/rules' },
    openGraph: { title: `${title} | Ezymex`, description, images: [OG_IMAGE] },
    twitter: { card: 'summary_large_image', images: [OG_IMAGE.url] },
  };
}

export default async function CompetitionRulesPage() {
  return <CompetitionRulesView status={await getCompetitionStatus()} />;
}
