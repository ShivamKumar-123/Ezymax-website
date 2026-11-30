import Link from 'next/link';
import { ArrowUpRight } from 'lucide-react';
import { SectionHead } from '@/components/ui/Section';
import { Button } from '@/components/ui/Button';
import { RiskNote } from '@/components/ui/RiskNote';
import { LiveBadge, TierCards, TierCardsSkeleton, TierPills } from '@/components/lot-rewards/TierCards';
import { REGISTER_HREF } from '@/lib/crm';
import { COPY, LOT_REWARDS } from '@/content/lotRewards';
import { CLOSED_MESSAGE, getLotRewardsStatus, isLotRewardsOpen, ladderOf, type LotRewardsPublic } from '@/lib/lotRewardsStatus';

/* ── Lot Rewards: the prize board for the live cycle, between the numbers band and Why Ezymex ─────────────── */
export async function LotRewardsBand() {
  return <LotRewardsBandView status={await getLotRewardsStatus()} />;
}

const eyebrow = (n: number | null | undefined) => `${COPY.eyebrow}${n ? ` · Cycle ${n}` : ''}`;

export function LotRewardsBandView({ status }: { status: LotRewardsPublic | null }) {
  if (!isLotRewardsOpen(status)) {
    return (
      <section id="lot-rewards" className="relative overflow-hidden py-12 sm:py-16 lg:py-20" aria-labelledby="lot-rewards-title">
        <div className="container-site relative">
          <SectionHead id="lot-rewards-title" kicker={`${COPY.eyebrow} · closed`} lines={['Lot Rewards is', <span key="b" className="text-fg-3">currently closed.</span>]} lead={CLOSED_MESSAGE} />
        </div>
      </section>
    );
  }
  const tiers = ladderOf(status);
  return (
    <section id="lot-rewards" className="relative overflow-hidden pb-12 pt-4 sm:pb-16 sm:pt-6 lg:pb-20 lg:pt-8" aria-labelledby="lot-rewards-title">
      <div aria-hidden className="glow-ember right-[-20%] top-[-10%] h-[80%] w-[55%] opacity-30" />
      <div aria-hidden className="glow-ember left-[-25%] bottom-[-30%] h-[60%] w-[45%] opacity-15" />
      <div className="container-site relative">
        <div className="flex flex-col gap-6 lg:flex-row lg:items-end lg:justify-between">
          <SectionHead id="lot-rewards-title" kicker={eyebrow(status?.cycle?.n)} lines={[COPY.headline[0], <span key="b" className="text-fg-3">{COPY.headline[1]}</span>]} lead={COPY.subline} />
          <LiveBadge n={status?.cycle?.n} className="self-start lg:mb-2 lg:self-auto" />
        </div>

        {tiers ? <TierCards tiers={tiers} className="mt-8 lg:mt-10" /> : <TierCardsSkeleton className="mt-8 lg:mt-10" />}

        <TierPills className="mt-6" />

        <div className="mt-10 flex flex-wrap items-center gap-x-6 gap-y-4" data-reveal>
          <Button href={REGISTER_HREF}>{COPY.cta}</Button>
          <Link href={LOT_REWARDS.href} className="prose-link inline-flex items-center gap-1.5 text-[15px] text-fg">
            {COPY.rules}
            <ArrowUpRight size={15} strokeWidth={2} aria-hidden />
          </Link>
        </div>
        <RiskNote className="mt-8 !text-[0.72rem]" />
      </div>
    </section>
  );
}

/** The band's footprint while the status streams in (Suspense fallback on the homepage). */
export function LotRewardsBandSkeleton() {
  return (
    <section id="lot-rewards" className="relative overflow-hidden py-12 sm:py-16 lg:py-20" aria-labelledby="lot-rewards-title" aria-busy="true">
      <div className="container-site relative">
        <SectionHead id="lot-rewards-title" kicker={COPY.eyebrow} lines={[COPY.headline[0], <span key="b" className="text-fg-3">{COPY.headline[1]}</span>]} lead={COPY.subline} />
        <TierCardsSkeleton className="mt-8 lg:mt-10" />
        <TierPills className="mt-6" />
        <div className="mt-10 flex flex-wrap items-center gap-x-6 gap-y-4">
          <Button href={REGISTER_HREF}>{COPY.cta}</Button>
          <Link href={LOT_REWARDS.href} className="prose-link inline-flex items-center gap-1.5 text-[15px] text-fg">
            {COPY.rules}
            <ArrowUpRight size={15} strokeWidth={2} aria-hidden />
          </Link>
        </div>
        <RiskNote className="mt-8 !text-[0.72rem]" />
      </div>
    </section>
  );
}
