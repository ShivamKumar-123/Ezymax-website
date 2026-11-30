import Link from 'next/link';
import type { ReactNode } from 'react';
import { ArrowUpRight } from 'lucide-react';
import { SectionHead } from '@/components/ui/Section';
import { Button } from '@/components/ui/Button';
import { RiskNote } from '@/components/ui/RiskNote';
import { TierPicker } from '@/components/competition/TierPicker';
import { PrizeCardsSkeleton } from '@/components/competition/PrizeCards';
import { REGISTER_HREF } from '@/lib/crm';
import { COMPETITION_COPY } from '@/content/competition';
import { COMPETITION_CLOSED_MESSAGE, COMPETITION_RULES_HREF, competitionDates, getCompetitionStatus, isCompetitionOpen, type CompetitionPublic } from '@/lib/competitionStatus';

/* ── Trading Competition: the homepage offer, directly above the Lot Rewards band ─────────────────────────── */
export async function TradingCompetitionBand() {
  return <TradingCompetitionBandView status={await getCompetitionStatus()} />;
}

/** The pulsing "LIVE CAMPAIGN" badge. */
export function LiveCampaignBadge({ className }: { className?: string }) {
  return (
    <span className={`inline-flex items-center gap-2.5 rounded-full border border-ember/40 bg-ember-soft px-3.5 py-1.5 text-[11px] font-semibold uppercase tracking-[0.16em] text-ember-2 ${className ?? ''}`}>
      <span className="relative flex h-2 w-2" aria-hidden>
        <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-ember opacity-70" />
        <span className="relative inline-flex h-2 w-2 rounded-full bg-ember" />
      </span>
      {COMPETITION_COPY.badge}
    </span>
  );
}

function Shell({ children, busy }: { children: ReactNode; busy?: boolean }) {
  return (
    <section id="trading-competition" className="relative overflow-hidden py-12 sm:py-16 lg:py-20" aria-labelledby="trading-competition-title" aria-busy={busy || undefined}>
      <div aria-hidden className="glow-ember left-[-20%] top-[-10%] h-[80%] w-[55%] opacity-30" />
      <div aria-hidden className="glow-ember right-[-25%] bottom-[-30%] h-[60%] w-[45%] opacity-15" />
      <div className="container-site relative">{children}</div>
    </section>
  );
}

function CtaRow() {
  return (
    <div className="mt-10 flex flex-wrap items-center gap-x-6 gap-y-4" data-reveal>
      <Button href={REGISTER_HREF}>{COMPETITION_COPY.cta}</Button>
      <Link href={COMPETITION_RULES_HREF} className="prose-link inline-flex items-center gap-1.5 text-[15px] text-fg">
        {COMPETITION_COPY.rules}
        <ArrowUpRight size={15} strokeWidth={2} aria-hidden />
      </Link>
    </div>
  );
}

export function TradingCompetitionBandView({ status }: { status: CompetitionPublic | null }) {
  if (!isCompetitionOpen(status)) {
    return (
      <Shell>
        <SectionHead id="trading-competition-title" kicker={`${COMPETITION_COPY.eyebrow} · closed`} lines={[COMPETITION_COPY.closedTitle[0], <span key="b" className="text-fg-3">{COMPETITION_COPY.closedTitle[1]}</span>]} lead={COMPETITION_CLOSED_MESSAGE} />
      </Shell>
    );
  }
  const d = competitionDates(status);
  const tiers = status?.tiers ?? [];
  return (
    <Shell>
      <div className="flex flex-col gap-5">
        <LiveCampaignBadge className="self-start" />
        <SectionHead id="trading-competition-title" lines={[COMPETITION_COPY.title]} lead={d ? d.windowBrief : COMPETITION_COPY.sublineFallback} />
      </div>
      <div className="mt-8 lg:mt-10">
        {tiers.length > 0 ? <TierPicker tiers={tiers} termsLine={status!.termsLine} eligibilityLine={status!.eligibilityLine} /> : <PrizeCardsSkeleton />}
      </div>
      <CtaRow />
      <RiskNote className="mt-8 !text-[0.72rem]" />
    </Shell>
  );
}

/** The band's footprint while the status streams in (Suspense fallback on the homepage). */
export function TradingCompetitionBandSkeleton() {
  return (
    <Shell busy>
      <div className="flex flex-col gap-5">
        <LiveCampaignBadge className="self-start" />
        <SectionHead id="trading-competition-title" lines={[COMPETITION_COPY.title]} lead={COMPETITION_COPY.sublineFallback} />
      </div>
      <div className="mt-8 flex flex-wrap gap-2 lg:mt-10" aria-hidden data-testid="tier-pills-skeleton">
        {[1, 2, 3].map((n) => (
          <span key={n} className="h-11 w-36 animate-pulse rounded-full bg-white/[0.06]" />
        ))}
      </div>
      <PrizeCardsSkeleton className="mt-6" />
      <CtaRow />
      <RiskNote className="mt-8 !text-[0.72rem]" />
    </Shell>
  );
}
