import type { Metadata } from 'next';
import { CompetitionTermsView } from '@/components/competition/CompetitionTermsView';
import { getCompetitionStatus } from '@/lib/competitionStatus';

/**
 * The competition's terms, out of sight: reached from the grey line under the homepage section and from the
 * Client Area, never from the navigation, the sitemap or a search engine.
 */
export const metadata: Metadata = {
  title: 'Trading Competition — terms',
  description: 'Terms and conditions.',
  alternates: { canonical: '/trading-competition/terms' },
  robots: { index: false, follow: false, googleBot: { index: false, follow: false } },
  openGraph: { title: 'Trading Competition — terms | Ezymex', description: 'Terms and conditions.' },
};

export default async function CompetitionTermsPage() {
  return <CompetitionTermsView status={await getCompetitionStatus()} />;
}
