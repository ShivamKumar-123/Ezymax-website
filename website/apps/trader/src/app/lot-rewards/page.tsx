import type { Metadata } from 'next';
import { LotRewardsPageView } from '@/components/lot-rewards/LotRewardsPageView';
import { formatCycleDates, getLotRewardsStatus, isLotRewardsOpen } from '@/lib/lotRewardsStatus';

const OG_IMAGE = { url: '/images/lot-rewards/og.png', width: 1200, height: 630, alt: 'Lot Rewards: trade, reach a tier, get paid. Four tiers from $14 to $717.' };

/** Title and description follow the live cycle (dates from the growth service), never a literal. */
export async function generateMetadata(): Promise<Metadata> {
  const s = await getLotRewardsStatus();
  const d = formatCycleDates(s?.cycle);
  const open = isLotRewardsOpen(s);
  const title = open ? 'Lot Rewards — trade, reach a tier, get paid' : 'Lot Rewards — currently closed';
  const description = open
    ? `Every eligible Ezymex client is in automatically. Close qualifying trades inside the window, reach a lot tier, and the reward is credited to your wallet — withdrawable, no strings.${d ? ` Cycle ${d.n ?? ''} ${d.metaLive}.`.replace('Cycle  ', 'Cycle ') : ''}`
    : 'Lot Rewards is currently closed — the next cycle will be announced here.';
  return {
    title,
    description,
    alternates: { canonical: '/lot-rewards' },
    openGraph: { title: `${title} | Ezymex`, description, images: [OG_IMAGE] },
    twitter: { card: 'summary_large_image', images: [OG_IMAGE.url] },
  };
}

export default async function LotRewardsPage() {
  return <LotRewardsPageView status={await getLotRewardsStatus()} />;
}
