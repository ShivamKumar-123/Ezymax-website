import type { Metadata } from 'next';
import { LotRewardsPageView } from '@/components/lot-rewards/LotRewardsPageView';
import { getLotRewardsStatus } from '@/lib/lotRewardsStatus';

const DESCRIPTION =
  'Every eligible Ezymex client is in automatically. Close qualifying trades inside the window, reach a lot tier, and the reward is credited to your wallet — withdrawable, no strings. Live 29 November – 19 December 2026.';

export const metadata: Metadata = {
  title: 'Lot Rewards — trade, reach a tier, get paid',
  description: DESCRIPTION,
  alternates: { canonical: '/lot-rewards' },
  openGraph: {
    title: 'Lot Rewards — trade, reach a tier, get paid | Ezymex',
    description: DESCRIPTION,
    images: [{ url: '/images/lot-rewards/og.png', width: 1200, height: 630, alt: 'Lot Rewards: trade, reach a tier, get paid. Four tiers from $14 to $717.' }],
  },
  twitter: { card: 'summary_large_image', images: ['/images/lot-rewards/og.png'] },
};

export default async function LotRewardsPage() {
  return <LotRewardsPageView status={await getLotRewardsStatus()} />;
}
