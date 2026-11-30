'use client';

import Link from 'next/link';
import { useId, useState } from 'react';
import { cn } from '@/lib/cn';
import { COMPETITION_COPY } from '@/content/competition';
import { COMPETITION_RULES_HREF, usdTier, type CompetitionTier } from '@/lib/competitionStatus';
import { PrizeCards } from './PrizeCards';

/**
 * The three deposit pills (white pill = selected; a tablist) and the selected tier's prize cards, the grey terms
 * line with "Terms & Conditions" linking to the rules page, and the eligibility line. Every value is the payload's.
 */
export function TierPicker({ tiers, termsLine, eligibilityLine, initial }: { tiers: CompetitionTier[]; termsLine: string; eligibilityLine: string; initial?: number }) {
  const [selected, setSelected] = useState<number>(initial ?? tiers[0]?.depositUsd ?? 0);
  const id = useId();
  const tier = tiers.find((t) => t.depositUsd === selected) ?? tiers[0];
  // the published sentence starts with the link's words; the rest is shown as it is
  const rest = termsLine.startsWith(COMPETITION_COPY.tcLink) ? termsLine.slice(COMPETITION_COPY.tcLink.length) : ` ${termsLine}`;
  return (
    <div>
      <div role="tablist" aria-label="Deposit tier" className="flex flex-wrap gap-2">
        {tiers.map((t) => {
          const on = t.depositUsd === tier?.depositUsd;
          return (
            <button
              key={t.depositUsd}
              type="button"
              role="tab"
              id={`${id}-tab-${t.depositUsd}`}
              aria-selected={on}
              aria-controls={`${id}-panel`}
              onClick={() => setSelected(t.depositUsd)}
              className={cn(
                'inline-flex h-11 items-center rounded-full px-5 text-[14px] font-medium transition-colors duration-300',
                on ? 'bg-fg text-ink shadow-[0_8px_30px_-12px_rgba(255,255,255,0.6)]' : 'border border-line-2 bg-white/[0.03] text-fg-2 hover:border-fg-3 hover:text-fg',
              )}
            >
              {COMPETITION_COPY.pillPrefix} {usdTier(t.depositUsd)}
            </button>
          );
        })}
      </div>
      <div role="tabpanel" id={`${id}-panel`} aria-labelledby={tier ? `${id}-tab-${tier.depositUsd}` : undefined} className="mt-6">
        {tier && <PrizeCards prizes={tier.prizes} />}
        <p className="mt-6 text-[12.5px] text-fg-3" data-testid="competition-terms-line">
          *{' '}
          <Link href={COMPETITION_RULES_HREF} className="prose-link">
            {COMPETITION_COPY.tcLink}
          </Link>
          {rest}
        </p>
        <p className="mt-1.5 text-[13px] text-fg-2" data-testid="competition-eligibility-line">
          {eligibilityLine}
        </p>
      </div>
    </div>
  );
}
