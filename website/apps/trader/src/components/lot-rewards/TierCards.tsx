import { Clock, Crown, Globe2, Rocket, TrendingUp, Wallet, Zap, type LucideIcon } from 'lucide-react';
import type { ReactNode } from 'react';
import { Reveal } from '@/components/ui/Section';
import { PixelStat } from '@/components/motion/PixelStat';
import { cn } from '@/lib/cn';
import { COPY } from '@/content/lotRewards';
import type { LadderTier } from '@/lib/lotRewardsStatus';

/**
 * The prize board: one card per ladder step, every number from the published rules text (`parseLadder`), never
 * typed here. The same cards open the homepage band and the public page's hero. Cards are not links; the CTA is.
 * The skeleton has the same footprint so the section never shifts while the status is fetched.
 *
 * Each card is a layered surface: a 1px gradient edge, a deep ink gradient, an icon tile per step, a four-step
 * rail that fills with the tier (the ladder in one glance), the tier numeral as a watermark, the lots, the reward
 * as the largest element. The top tier carries an ember edge, a halo, a tab on its edge and the gradient numeral.
 * `Surface` is the same layered panel for the page's other blocks.
 */
const CARD_MIN_H = 'min-h-[16rem] sm:min-h-[18rem]';
const EDGE = 'relative h-full rounded-3xl p-px transition-transform duration-500 ease-out';
const EDGE_PLAIN = 'bg-[linear-gradient(160deg,rgba(255,255,255,0.16),rgba(255,255,255,0.05)_38%,rgba(255,255,255,0.03))]';
const EDGE_TOP = 'bg-[conic-gradient(from_140deg_at_50%_50%,#ff5a1f,#ff8a3d_30%,rgba(255,255,255,0.16)_55%,#ff5a1f_100%)] shadow-[0_30px_90px_-40px_rgba(255,90,31,0.75)]';
const SURFACE = 'relative flex h-full flex-col overflow-hidden rounded-[23px] bg-[linear-gradient(180deg,#15151a_0%,#0b0b0e_100%)]';

/** The layered panel used for every block on the page: gradient edge, ink surface, top sheen. */
export function Surface({ children, className, inner, as: Tag = 'div' }: { children: ReactNode; className?: string; inner?: string; as?: 'div' | 'article' | 'li' }) {
  return (
    <Tag className={cn(EDGE, EDGE_PLAIN, className)}>
      <div className={cn(SURFACE, 'p-6 sm:p-8', inner)}>
        <span aria-hidden className="pointer-events-none absolute inset-x-0 top-0 h-px bg-[linear-gradient(90deg,transparent,rgba(255,255,255,0.25),transparent)]" />
        {children}
      </div>
    </Tag>
  );
}

/** One icon per ladder step, lowest to highest. */
const TIER_ICONS: LucideIcon[] = [Zap, TrendingUp, Rocket, Crown];

function symbolsLine(t: LadderTier): string {
  return `min ${t.trades} trades · ${t.symbolsMin} symbol${t.symbolsMin === 1 ? '' : 's'}`;
}

export function TierCard({ t, top, steps, index }: { t: LadderTier; top: boolean; steps: number; index: number }) {
  const Icon = TIER_ICONS[Math.min(index, TIER_ICONS.length - 1)];
  return (
    <div className={cn('group hover:-translate-y-1.5', EDGE, top ? EDGE_TOP : EDGE_PLAIN)}>
      <div className={cn(SURFACE, 'p-5 sm:p-6', CARD_MIN_H)} data-testid={`tier-card-${t.tier}`}>
        <span aria-hidden className="pointer-events-none absolute inset-x-0 top-0 h-px bg-[linear-gradient(90deg,transparent,rgba(255,255,255,0.25),transparent)]" />
        {/* watermark numeral, bottom right */}
        <span aria-hidden className={cn('t-pixel pointer-events-none absolute -bottom-2 right-4 select-none text-[4.6rem] leading-none transition-colors duration-500 sm:text-[5.6rem]', top ? 'text-ember/[0.12] group-hover:text-ember/[0.2]' : 'text-white/[0.035] group-hover:text-white/[0.07]')}>
          {t.tier}
        </span>
        {top && <span aria-hidden className="pointer-events-none absolute -right-20 -top-20 h-56 w-56 rounded-full bg-ember/20 blur-3xl" />}
        {top && <span className="absolute left-1/2 top-0 -translate-x-1/2 whitespace-nowrap rounded-b-lg bg-ember px-3 py-1 text-[9.5px] font-semibold uppercase tracking-[0.16em] text-ink shadow-[0_0_24px_rgba(255,90,31,0.5)] sm:text-[10px]">{COPY.topTier}</span>}

        <div className="relative flex items-center justify-between gap-2">
          <span className="inline-flex h-7 items-center gap-2 whitespace-nowrap rounded-full border border-line-2 bg-white/[0.03] px-2.5 text-[10px] font-medium uppercase tracking-[0.14em] text-fg-2 sm:text-[11px]">
            <span className={cn('h-1.5 w-1.5 rounded-full', top ? 'bg-ember shadow-[0_0_8px_#ff5a1f]' : 'bg-fg-3')} aria-hidden />
            Tier {t.tier}
          </span>
          <span className={cn('grid h-9 w-9 shrink-0 place-items-center rounded-xl border transition-colors duration-500', top ? 'border-ember/40 bg-ember-soft text-ember-2 shadow-[0_0_20px_rgba(255,90,31,0.25)]' : 'border-line bg-white/[0.04] text-fg-2 group-hover:border-line-2 group-hover:text-fg')} aria-hidden>
            <Icon size={16} strokeWidth={1.8} />
          </span>
        </div>

        {/* the ladder rail: one segment per tier, filled up to this one */}
        <div className="relative mt-5 flex gap-1" aria-hidden>
          {Array.from({ length: steps }, (_, i) => i + 1).map((n) => (
            <span key={n} className={cn('h-1 flex-1 rounded-full transition-colors duration-500', n <= t.tier ? (top ? 'bg-ember-2 shadow-[0_0_10px_rgba(255,138,61,0.6)]' : 'bg-ember/70') : 'bg-white/[0.07]')} />
          ))}
        </div>

        <p className="relative mt-6 text-[11px] uppercase tracking-[0.14em] text-fg-3">{COPY.lotsLabel}</p>
        <p className="t-pixel relative mt-1.5 text-[1.9rem] text-fg sm:text-[2.2rem]">{t.lots}</p>

        <p className="relative mt-5 text-[11px] uppercase tracking-[0.14em] text-fg-3">{COPY.rewardLabel}</p>
        <PixelStat value={t.reward} prefix="$" className={cn('t-pixel relative mt-1.5 block text-[2.5rem] sm:text-[3.1rem] lg:text-[3.3rem]', top ? 'text-ember-grad drop-shadow-[0_0_18px_rgba(255,90,31,0.35)]' : 'text-fg')} />

        <p className="relative mt-auto flex items-center gap-2 pt-5 text-[12px] text-fg-3 sm:text-[12.5px]">
          <span className="hairline hidden h-px w-6 shrink-0 sm:block" aria-hidden />
          {symbolsLine(t)}
        </p>
      </div>
    </div>
  );
}

export function TierCards({ tiers, className }: { tiers: LadderTier[]; className?: string }) {
  const last = Math.max(...tiers.map((t) => t.tier));
  return (
    <ul className={cn('grid grid-cols-2 gap-3 sm:gap-4 lg:grid-cols-4 lg:gap-5', className)} data-testid="tier-cards" aria-label="Reward tiers">
      {tiers.map((t, i) => (
        <Reveal key={t.tier} as="li" delay={i * 0.08} className="flex">
          <div className="w-full">
            <TierCard t={t} top={t.tier === last} steps={tiers.length} index={i} />
          </div>
        </Reveal>
      ))}
    </ul>
  );
}

/** Same footprint as four cards, shown while the status streams in, and when no rules text is available at all. */
export function TierCardsSkeleton({ className }: { className?: string }) {
  return (
    <ul className={cn('grid grid-cols-2 gap-3 sm:gap-4 lg:grid-cols-4 lg:gap-5', className)} data-testid="tier-cards-skeleton" aria-busy="true" aria-label="Reward tiers loading">
      {[1, 2, 3, 4].map((n) => (
        <li key={n} className={cn(EDGE, EDGE_PLAIN)} aria-hidden>
          <div className={cn(SURFACE, 'animate-pulse p-5 sm:p-6', CARD_MIN_H)}>
            <span className="flex items-center justify-between">
              <span className="h-7 w-16 rounded-full bg-white/[0.06]" />
              <span className="h-9 w-9 rounded-xl bg-white/[0.05]" />
            </span>
            <span className="mt-5 h-1 w-full rounded-full bg-white/[0.05]" />
            <span className="mt-6 h-3 w-20 rounded bg-white/[0.05]" />
            <span className="mt-2 h-8 w-12 rounded bg-white/[0.07]" />
            <span className="mt-5 h-3 w-16 rounded bg-white/[0.05]" />
            <span className="mt-2 h-11 w-28 rounded bg-white/[0.08]" />
            <span className="mt-auto h-3 w-32 rounded bg-white/[0.05]" />
          </div>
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
          <li key={p} className="inline-flex items-center gap-2.5 rounded-full border border-line bg-white/[0.03] py-1.5 pl-1.5 pr-4 text-[13px] text-fg-2 transition-colors duration-300 hover:border-line-2">
            <span className="grid h-7 w-7 place-items-center rounded-full bg-ember-soft text-ember-2" aria-hidden>
              <Icon size={15} strokeWidth={1.8} />
            </span>
            {p}
          </li>
        );
      })}
    </ul>
  );
}

/** "Live now · Cycle n" with a pulsing dot, beside the section head. */
export function LiveBadge({ n, className }: { n?: number | null; className?: string }) {
  return (
    <span className={cn('glass inline-flex items-center gap-2.5 rounded-full px-4 py-2 text-[13px] text-fg-2', className)}>
      <span className="relative flex h-2 w-2" aria-hidden>
        <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-ember opacity-60" />
        <span className="relative inline-flex h-2 w-2 rounded-full bg-ember" />
      </span>
      Live now{n ? ` · Cycle ${n}` : ''}
    </span>
  );
}
