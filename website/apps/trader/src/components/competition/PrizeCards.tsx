import Image from 'next/image';
import { Bike, Car, Gamepad2, Gift, Laptop, Plane, Ship, TreePalm, type LucideIcon } from 'lucide-react';
import { cn } from '@/lib/cn';
import type { CompetitionPrize } from '@/lib/competitionStatus';

/**
 * The prize board of one deposit tier: one card per published position band (owner-edited in the Back Office).
 * A card shows the position, the prize name and either the owner's self-hosted image (`/images/competition/…`)
 * or a neutral icon tile by the prize's icon key. Cards are not links. No prize is typed here.
 */
const ICONS: Record<string, LucideIcon> = { bike: Bike, ship: Ship, car: Car, laptop: Laptop, gamepad: Gamepad2, plane: Plane, beach: TreePalm, gift: Gift };

const EDGE = 'relative h-full rounded-3xl p-px transition-transform duration-500 ease-out hover:-translate-y-1.5';
const EDGE_PLAIN = 'bg-[linear-gradient(160deg,rgba(255,255,255,0.16),rgba(255,255,255,0.05)_38%,rgba(255,255,255,0.03))]';
const EDGE_TOP = 'bg-[conic-gradient(from_140deg_at_50%_50%,#ff5a1f,#ff8a3d_30%,rgba(255,255,255,0.16)_55%,#ff5a1f_100%)] shadow-[0_30px_90px_-40px_rgba(255,90,31,0.75)]';
const SURFACE = 'relative flex h-full min-h-[13rem] flex-col overflow-hidden rounded-[23px] bg-[linear-gradient(180deg,#15151a_0%,#0b0b0e_100%)] p-5 sm:p-6';

export function PrizeIcon({ icon, className }: { icon: string | null; className?: string }) {
  const Icon = (icon && ICONS[icon]) || Gift;
  return <Icon size={22} strokeWidth={1.6} className={className} aria-hidden />;
}

export function PrizeCard({ p, top }: { p: CompetitionPrize; top: boolean }) {
  return (
    <div className={cn('group', EDGE, top ? EDGE_TOP : EDGE_PLAIN)}>
      <div className={SURFACE} data-testid={`prize-card-${p.positionFrom}`}>
        <span aria-hidden className="pointer-events-none absolute inset-x-0 top-0 h-px bg-[linear-gradient(90deg,transparent,rgba(255,255,255,0.25),transparent)]" />
        {top && <span aria-hidden className="pointer-events-none absolute -right-20 -top-20 h-56 w-56 rounded-full bg-ember/20 blur-3xl" />}
        <div className="relative flex items-start justify-between gap-3">
          <span className={cn('t-pixel text-[2.1rem] leading-none sm:text-[2.5rem]', top ? 'text-ember-grad' : 'text-fg')}>{p.positionLabel}</span>
          {p.image ? (
            <span className="relative h-16 w-16 shrink-0 overflow-hidden rounded-2xl border border-line bg-white/[0.03]">
              <Image src={p.image} alt="" fill sizes="64px" className="object-cover" />
            </span>
          ) : (
            <span className={cn('grid h-12 w-12 shrink-0 place-items-center rounded-2xl border', top ? 'border-ember/40 bg-ember-soft text-ember-2 shadow-[0_0_20px_rgba(255,90,31,0.25)]' : 'border-line bg-white/[0.04] text-fg-2 group-hover:text-fg')} aria-hidden>
              <PrizeIcon icon={p.icon} />
            </span>
          )}
        </div>
        <p className="relative mt-auto pt-6 text-[11px] uppercase tracking-[0.14em] text-fg-3">Prize</p>
        <p className="relative mt-1.5 text-[1.05rem] font-medium leading-snug text-fg sm:text-[1.15rem]">{p.name}</p>
      </div>
    </div>
  );
}

export function PrizeCards({ prizes, className }: { prizes: CompetitionPrize[]; className?: string }) {
  return (
    <ul className={cn('grid grid-cols-1 gap-3 sm:grid-cols-2 sm:gap-4 lg:grid-cols-4 lg:gap-5', className)} data-testid="prize-cards" aria-label="Prizes by position">
      {prizes.map((p) => (
        <li key={p.positionFrom} className="flex">
          <div className="w-full">
            <PrizeCard p={p} top={p.positionFrom === 1} />
          </div>
        </li>
      ))}
    </ul>
  );
}

/** Same footprint as a tier's prize cards, while the status streams in or when no payload is available. */
export function PrizeCardsSkeleton({ className, n = 3 }: { className?: string; n?: number }) {
  return (
    <ul className={cn('grid grid-cols-1 gap-3 sm:grid-cols-2 sm:gap-4 lg:grid-cols-4 lg:gap-5', className)} data-testid="prize-cards-skeleton" aria-busy="true" aria-label="Prizes loading">
      {Array.from({ length: n }, (_, i) => (
        <li key={i} className={cn(EDGE, EDGE_PLAIN)} aria-hidden>
          <div className={cn(SURFACE, 'animate-pulse')}>
            <span className="flex items-start justify-between">
              <span className="h-9 w-16 rounded bg-white/[0.07]" />
              <span className="h-12 w-12 rounded-2xl bg-white/[0.05]" />
            </span>
            <span className="mt-auto h-3 w-12 rounded bg-white/[0.05]" />
            <span className="mt-2 h-5 w-40 rounded bg-white/[0.07]" />
          </div>
        </li>
      ))}
    </ul>
  );
}
