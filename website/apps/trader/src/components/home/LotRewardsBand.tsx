import { Reveal, SectionHead } from '@/components/ui/Section';
import { PixelStat } from '@/components/motion/PixelStat';
import { Button } from '@/components/ui/Button';
import { RiskNote } from '@/components/ui/RiskNote';
import { REGISTER_HREF } from '@/lib/crm';
import { LOT_REWARDS, TIERS } from '@/content/lotRewards';
import { CLOSED_MESSAGE, formatCycleDates, getLotRewardsStatus, isLotRewardsOpen, type LotRewardsPublic } from '@/lib/lotRewardsStatus';

/* ── Lot Rewards: the live cycle, between the numbers band and Why Ezymex ─── */
export async function LotRewardsBand() {
  return <LotRewardsBandView status={await getLotRewardsStatus()} />;
}

export function LotRewardsBandView({ status }: { status: LotRewardsPublic | null }) {
  if (!isLotRewardsOpen(status)) {
    return (
      <section id="lot-rewards" className="section relative overflow-hidden" aria-labelledby="lot-rewards-title">
        <div className="container-site relative">
          <SectionHead id="lot-rewards-title" kicker="Lot Rewards · closed" lines={['Lot Rewards is', <span key="b" className="text-fg-3">currently closed.</span>]} lead={CLOSED_MESSAGE} />
        </div>
      </section>
    );
  }
  const d = formatCycleDates(status?.cycle);
  return (
    <section id="lot-rewards" className="section relative overflow-hidden" aria-labelledby="lot-rewards-title">
      <div aria-hidden className="glow-ember right-[-20%] top-[-10%] h-[80%] w-[55%] opacity-30" />
      <div className="container-site relative">
        <div className="flex flex-col justify-between gap-8 lg:flex-row lg:items-end">
          <SectionHead
            id="lot-rewards-title"
            kicker={`Lot Rewards · ${d ? d.liveUntil : 'Live now'}`}
            lines={['Trade. Reach a tier.', <span key="b" className="text-fg-3">Get paid.</span>]}
            lead={`Close qualifying trades on your live account ${d ? d.span : 'inside the cycle window'} and reach a lot tier. The reward is credited to your wallet — withdrawable, no strings.`}
          />
          <div className="flex flex-wrap gap-3" data-reveal>
            <Button href={LOT_REWARDS.href} variant="outline">
              See how it works
            </Button>
            <Button href={REGISTER_HREF}>Open account</Button>
          </div>
        </div>

        <dl className="mt-14 grid grid-cols-2 gap-x-6 gap-y-10 lg:mt-20 lg:grid-cols-4">
          {TIERS.map((t, i) => (
            <Reveal key={t.tier} delay={i * 0.08}>
              <dt className="flex items-center gap-2 text-[13px] text-fg-2">
                <span className="h-1.5 w-1.5 rounded-full bg-ember" />
                Tier {t.tier} · {t.lots} qualifying lots
              </dt>
              <dd className="mt-3">
                <PixelStat value={t.reward} prefix="$" className="t-pixel block text-[2.6rem] text-fg sm:text-[3.4rem] lg:text-[3.8rem]" />
                <p className="mt-2 text-[13px] text-fg-3">wallet credit</p>
                <div className="stat-line mt-4" />
              </dd>
            </Reveal>
          ))}
        </dl>

        <div className="mt-10 flex flex-col gap-6 lg:flex-row lg:items-start lg:justify-between">
          <p className="t-body max-w-xl" data-reveal>
            All eligible clients are in automatically. You receive the highest tier you reach — nothing is all-or-nothing.
          </p>
          <RiskNote className="lg:max-w-md" />
        </div>
      </div>
    </section>
  );
}
