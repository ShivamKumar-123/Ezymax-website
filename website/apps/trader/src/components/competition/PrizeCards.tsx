import Image from 'next/image';
import { Bike, Car, Gamepad2, Gift, Laptop, Plane, Ship, TreePalm, type LucideIcon } from 'lucide-react';
import { cn } from '@/lib/cn';
import type { CompetitionPrize } from '@/lib/competitionStatus';

/**
 * The prize board of one deposit tier: one card per published position band (owner-edited in the Back Office).
 * A card is the prize's photograph - the owner's self-hosted image, a file under `/images/competition/…` or one
 * uploaded in the Back Office and served by this app's `/api/prize-image/<id>` proxy - with the position and the
 * prize name over it; a prize without an image keeps the neutral icon tile on the same 4:3 card. The box is
 * always reserved at 4:3, so a card never shifts while the image loads. Cards are not links; no prize is typed here.
 */
const ICONS: Record<string, LucideIcon> = { bike: Bike, ship: Ship, car: Car, laptop: Laptop, gamepad: Gamepad2, plane: Plane, beach: TreePalm, gift: Gift };

const EDGE = 'relative h-full rounded-3xl p-px transition-transform duration-500 ease-out hover:-translate-y-1.5';
const EDGE_PLAIN = 'bg-[linear-gradient(160deg,rgba(255,255,255,0.16),rgba(255,255,255,0.05)_38%,rgba(255,255,255,0.03))]';
const EDGE_TOP = 'bg-[conic-gradient(from_140deg_at_50%_50%,#ff5a1f,#ff8a3d_30%,rgba(255,255,255,0.16)_55%,#ff5a1f_100%)] shadow-[0_30px_90px_-40px_rgba(255,90,31,0.75)]';
const SURFACE = 'relative aspect-[4/3] w-full overflow-hidden rounded-[23px] bg-[linear-gradient(180deg,#15151a_0%,#0b0b0e_100%)]';
const GRID = 'grid grid-cols-1 gap-3 sm:grid-cols-2 sm:gap-4 lg:gap-5';

export function PrizeIcon({ icon, className }: { icon: string | null; className?: string }) {
  const Icon = (icon && ICONS[icon]) || Gift;
  return <Icon size={22} strokeWidth={1.6} className={className} aria-hidden />;
}

export function PrizeCard({ p, top }: { p: CompetitionPrize; top: boolean }) {
  return (
    <div className={cn('group', EDGE, top ? EDGE_TOP : EDGE_PLAIN)}>
      <div className={SURFACE} data-testid={`prize-card-${p.positionFrom}`}>
        {p.image ? (
          <Image
            src={p.image}
            alt={p.name}
            fill
            unoptimized
            loading="lazy"
            sizes="(min-width: 1024px) 26vw, (min-width: 640px) 44vw, 92vw"
            className="object-cover transition-transform duration-700 ease-out group-hover:scale-[1.04]"
            data-testid={`prize-image-${p.positionFrom}`}
          />
        ) : (
          <span className={cn('absolute inset-0 grid place-items-center', top ? 'text-ember-2' : 'text-fg-3')} aria-hidden>
            <span className={cn('grid h-16 w-16 place-items-center rounded-2xl border', top ? 'border-ember/40 bg-ember-soft shadow-[0_0_24px_rgba(255,90,31,0.25)]' : 'border-line bg-white/[0.04]')}>
              <PrizeIcon icon={p.icon} />
            </span>
          </span>
        )}
        {/* the text sits on the photograph: its own scrim and plate keep it legible on any image */}
        <span aria-hidden className="absolute inset-0 bg-[linear-gradient(180deg,rgba(7,7,10,0.5)_0%,rgba(7,7,10,0.05)_34%,rgba(7,7,10,0.62)_66%,rgba(7,7,10,0.92)_100%)]" />
        <span
          className={cn(
            'absolute left-3 top-3 inline-flex items-center rounded-full border px-3 py-1.5 font-display text-[12px] font-semibold uppercase leading-none tracking-[0.12em] backdrop-blur-sm sm:text-[13px]',
            top ? 'border-ember/50 bg-ink/75 text-ember-2' : 'border-white/15 bg-ink/70 text-fg',
          )}
        >
          {p.positionLabel}
        </span>
        <div className="absolute inset-x-0 bottom-0 p-4 sm:p-5">
          <p className="text-[10.5px] uppercase tracking-[0.16em] text-fg-3">Prize</p>
          <p className="mt-1 text-[1.02rem] font-medium leading-snug text-fg drop-shadow-[0_2px_10px_rgba(0,0,0,0.6)] sm:text-[1.12rem]">{p.name}</p>
        </div>
      </div>
    </div>
  );
}

export function PrizeCards({ prizes, className }: { prizes: CompetitionPrize[]; className?: string }) {
  return (
    <ul className={cn(GRID, className)} data-testid="prize-cards" aria-label="Prizes by position">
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
export function PrizeCardsSkeleton({ className, n = 2 }: { className?: string; n?: number }) {
  return (
    <ul className={cn(GRID, className)} data-testid="prize-cards-skeleton" aria-busy="true" aria-label="Prizes loading">
      {Array.from({ length: n }, (_, i) => (
        <li key={i} className={cn(EDGE, EDGE_PLAIN)} aria-hidden>
          <div className={cn(SURFACE, 'animate-pulse')}>
            <span className="absolute left-3 top-3 h-7 w-20 rounded-full bg-white/[0.07]" />
            <span className="absolute bottom-5 left-4 h-3 w-12 rounded bg-white/[0.05]" />
            <span className="absolute bottom-10 left-4 h-5 w-40 rounded bg-white/[0.07]" />
          </div>
        </li>
      ))}
    </ul>
  );
}
