import { Clock, Globe2, Wallet } from 'lucide-react';
import { Reveal } from '@/components/ui/Section';
import { PixelStat } from '@/components/motion/PixelStat';
import { cn } from '@/lib/cn';
import { COPY } from '@/content/lotRewards';
import type { LadderTier } from '@/lib/lotRewardsStatus';

/**
 * The prize board: one card per ladder step, every number from the published rules text (`parseLadder`), never
 * typed here. The same cards open the homepage band and the public page's hero. Cards are not links; the CTA is.
 * The skeleton has the same footprint so the section never shifts while the status is fetched.
 */
const CARD_MIN_H = 'min-h-[15.5rem] sm:min-h-[17rem]';
const CARD = cn(
  'relative flex flex-col rounded-2xl border border-line bg-[linear-gradient(180deg,rgba(255,255,255,0.045),rgba(255,255,255,0.012))] p-4 sm:p-6',
  'transition-[transform,border-color] duration-500 ease-out hover:-translate-y-1 hover:border-line-2',
  CARD_MIN_H,
);

function symbolsLine(t: LadderTier): string {
  return `min ${t.trades} trades · ${t.symbolsMin} symbol${t.symbolsMin === 1 ? '' : 's'}`;
}

export function TierCard({ t, top }: { t: LadderTier; top: boolean }) {
  const inner = (
    <div className={cn(CARD, top && 'border-transparent bg-ink-2 hover:border-transparent')} data-testid={`tier-card-${t.tier}`}>
      <div className="flex flex-wrap items-center justify-between gap-1.5">
        <span className="inline-flex h-7 items-center whitespace-nowrap rounded-full border border-line-2 px-2 text-[10px] font-medium uppercase tracking-[0.12em] text-fg-2 sm:px-2.5 sm:text-[11px] sm:tracking-[0.14em]">Tier {t.tier}</span>
        {top && <span className="inline-flex h-7 items-center whitespace-nowrap rounded-full bg-ember-soft px-2 text-[10px] font-medium uppercase tracking-[0.12em] text-ember-2 sm:px-2.5 sm:text-[10.5px] sm:tracking-[0.14em]">{COPY.topTier}</span>}
      </div>
      <p className="mt-6 text-[12px] uppercase tracking-[0.12em] text-fg-3">{COPY.lotsLabel}</p>
      <p className="t-pixel mt-1.5 text-[1.9rem] text-fg sm:text-[2.2rem]">{t.lots}</p>
      <p className="mt-5 text-[12px] uppercase tracking-[0.12em] text-fg-3">{COPY.rewardLabel}</p>
      <PixelStat value={t.reward} prefix="$" className={cn('t-pixel mt-1.5 block text-[2.4rem] sm:text-[3rem] lg:text-[3.2rem]', top ? 'text-ember-grad' : 'text-fg')} />
      <p className="mt-auto pt-5 text-[12px] text-fg-3 sm:text-[12.5px]">{symbolsLine(t)}</p>
    </div>
  );
  if (!top) return inner;
  return (
    <div className="rounded-2xl bg-gradient-to-br from-ember via-ember-2 to-white/10 p-px shadow-[0_0_90px_-30px_rgba(255,90,31,0.7)]">
      {inner}
    </div>
  );
}

export function TierCards({ tiers, className }: { tiers: LadderTier[]; className?: string }) {
  const last = Math.max(...tiers.map((t) => t.tier));
  return (
    <ul className={cn('grid grid-cols-2 gap-3 sm:gap-4 lg:grid-cols-4', className)} data-testid="tier-cards" aria-label="Reward tiers">
      {tiers.map((t, i) => (
        <Reveal key={t.tier} as="li" delay={i * 0.08} className="flex">
          <div className="w-full">
            <TierCard t={t} top={t.tier === last} />
          </div>
        </Reveal>
      ))}
    </ul>
  );
}

/** Same footprint as four cards, shown while the status streams in, and when no rules text is available at all. */
export function TierCardsSkeleton({ className }: { className?: string }) {
  return (
    <ul className={cn('grid grid-cols-2 gap-3 sm:gap-4 lg:grid-cols-4', className)} data-testid="tier-cards-skeleton" aria-busy="true" aria-label="Reward tiers loading">
      {[1, 2, 3, 4].map((n) => (
        <li key={n} className={cn(CARD, 'animate-pulse hover:translate-y-0')} aria-hidden>
          <span className="h-7 w-16 rounded-full bg-white/[0.06]" />
          <span className="mt-6 h-3 w-20 rounded bg-white/[0.05]" />
          <span className="mt-2 h-8 w-12 rounded bg-white/[0.07]" />
          <span className="mt-5 h-3 w-16 rounded bg-white/[0.05]" />
          <span className="mt-2 h-11 w-28 rounded bg-white/[0.08]" />
          <span className="mt-auto h-3 w-32 rounded bg-white/[0.05]" />
        </li>
      ))}
    </ul>
  );
}

const PILL_ICONS = [Clock, Globe2, Wallet];

/** Three mini-stats under the cards: four words at most each. */
export function TierPills({ className }: { className?: string }) {
  return (
    <ul className={cn('flex flex-wrap gap-2', className)} aria-label="In short">
      {COPY.pills.map((p, i) => {
        const Icon = PILL_ICONS[i] ?? Clock;
        return (
          <li key={p} className="inline-flex items-center gap-2 rounded-full border border-line bg-white/[0.03] px-3.5 py-2 text-[13px] text-fg-2">
            <Icon size={15} strokeWidth={1.8} className="text-ember-2" aria-hidden />
            {p}
          </li>
        );
      })}
    </ul>
  );
}
