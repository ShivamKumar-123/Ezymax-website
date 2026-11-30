import { Crown, Rocket, TrendingUp, Zap, type LucideIcon } from 'lucide-react';
import { Reveal } from '@/components/ui/Section';
import { PixelStat } from '@/components/motion/PixelStat';
import { cn } from '@/lib/cn';
import { COPY } from '@/content/lotRewards';
import type { LadderTier } from '@/lib/lotRewardsStatus';

/**
 * "Trade to Win": the four live tiers as a product shelf (the WINPROFX ladder layout) - each slot names the lots to
 * close "within N days" and what it pays: the wallet credit, or, when the owner labelled the tier with a product
 * (cycle 2+, `rules.prizeLabels`), the product with "worth $<reward>". Every number comes from the payload.
 */
const ICONS: LucideIcon[] = [Zap, TrendingUp, Rocket, Crown];
const EDGE = 'relative h-full rounded-3xl p-px transition-transform duration-500 ease-out hover:-translate-y-1.5';
const EDGE_PLAIN = 'bg-[linear-gradient(160deg,rgba(255,255,255,0.16),rgba(255,255,255,0.05)_38%,rgba(255,255,255,0.03))]';
const EDGE_TOP = 'bg-[conic-gradient(from_140deg_at_50%_50%,#ff5a1f,#ff8a3d_30%,rgba(255,255,255,0.16)_55%,#ff5a1f_100%)] shadow-[0_30px_90px_-40px_rgba(255,90,31,0.75)]';
const SURFACE = 'relative flex h-full min-h-[19rem] flex-col overflow-hidden rounded-[23px] bg-[linear-gradient(180deg,#15151a_0%,#0b0b0e_100%)] p-5 sm:p-6';

export function LadderSlot({ t, top, index, days, label }: { t: LadderTier; top: boolean; index: number; days: number | null; label?: string }) {
  const Icon = ICONS[Math.min(index, ICONS.length - 1)];
  return (
    <div className={cn('group', EDGE, top ? EDGE_TOP : EDGE_PLAIN)}>
      <div className={SURFACE} data-testid={`ladder-slot-${t.tier}`}>
        <span aria-hidden className="pointer-events-none absolute inset-x-0 top-0 h-px bg-[linear-gradient(90deg,transparent,rgba(255,255,255,0.25),transparent)]" />
        {top && <span aria-hidden className="pointer-events-none absolute -right-20 -top-20 h-56 w-56 rounded-full bg-ember/20 blur-3xl" />}
        {top && <span className="absolute left-1/2 top-0 -translate-x-1/2 whitespace-nowrap rounded-b-lg bg-ember px-3 py-1 text-[9.5px] font-semibold uppercase tracking-[0.16em] text-ink sm:text-[10px]">{COPY.topTier}</span>}
        <div className="relative flex items-center justify-between gap-2">
          <span className="inline-flex h-7 items-center gap-2 whitespace-nowrap rounded-full border border-line-2 bg-white/[0.03] px-2.5 text-[10px] font-medium uppercase tracking-[0.14em] text-fg-2 sm:text-[11px]">Tier {t.tier}</span>
          <span className={cn('grid h-9 w-9 shrink-0 place-items-center rounded-xl border', top ? 'border-ember/40 bg-ember-soft text-ember-2' : 'border-line bg-white/[0.04] text-fg-2')} aria-hidden>
            <Icon size={16} strokeWidth={1.8} />
          </span>
        </div>
        <p className="t-pixel relative mt-6 text-[2.3rem] text-fg sm:text-[2.6rem]">
          {t.lots} <span className="text-[1rem] text-fg-3">lots</span>
        </p>
        <p className="relative mt-1 text-[13px] text-fg-2">{days ? `within ${days} days` : 'inside the window'}</p>
        <p className="relative mt-5 text-[11px] uppercase tracking-[0.14em] text-fg-3">{label ? 'Prize' : COPY.rewardLabel}</p>
        {label ? (
          <>
            <p className="relative mt-1.5 text-[1.15rem] font-medium leading-snug text-fg">{label}</p>
            <p className="relative mt-1 text-[12.5px] text-fg-3">worth ${t.reward.toLocaleString('en-US')}</p>
          </>
        ) : (
          <PixelStat value={t.reward} prefix="$" className={cn('t-pixel relative mt-1.5 block text-[2.4rem] sm:text-[2.8rem]', top ? 'text-ember-grad' : 'text-fg')} />
        )}
        <p className="relative mt-auto pt-5 text-[12px] text-fg-3">
          min {t.trades} trades · {t.symbolsMin} symbol{t.symbolsMin === 1 ? '' : 's'}
        </p>
      </div>
    </div>
  );
}

export function LadderShelf({ tiers, days, prizeLabels, className }: { tiers: LadderTier[]; days: number | null; prizeLabels?: Record<string, string>; className?: string }) {
  const last = Math.max(...tiers.map((t) => t.tier));
  return (
    <ul className={cn('grid grid-cols-2 gap-3 sm:gap-4 lg:grid-cols-4 lg:gap-5', className)} data-testid="ladder-shelf" aria-label="Reward tiers">
      {tiers.map((t, i) => (
        <Reveal key={t.tier} as="li" delay={i * 0.08} className="flex">
          <div className="w-full">
            <LadderSlot t={t} top={t.tier === last} index={i} days={days} label={prizeLabels?.[String(t.tier)]?.trim() || undefined} />
          </div>
        </Reveal>
      ))}
    </ul>
  );
}
