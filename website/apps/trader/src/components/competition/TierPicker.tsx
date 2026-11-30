'use client';

import Link from 'next/link';
import { useId, useState, type ReactNode } from 'react';
import { cn } from '@/lib/cn';
import { COMPETITION_COPY, COMPETITION_RULES_HREF, usdTier } from '@/content/competition';
import type { CompetitionTier } from '@/lib/competitionStatus';
import { PrizeCards } from './PrizeCards';

/**
 * The homepage section's two columns: on the left the heading, the three deposit pills (white pill = selected; a
 * tablist), the published terms line with "Terms & Conditions" linking to the rules page, the eligibility line and
 * the call to action; on the right the selected tier's prize cards. One column below the large breakpoint. Every
 * value is the payload's.
 */
export function TierPicker({
  tiers,
  termsLine,
  eligibilityLine,
  initial,
  header,
  footer,
}: {
  tiers: CompetitionTier[];
  termsLine: string;
  eligibilityLine: string;
  initial?: number;
  /** the badge and the title (rendered on the server) */
  header?: ReactNode;
  /** the call to action and the risk note */
  footer?: ReactNode;
}) {
  const [selected, setSelected] = useState<number>(initial ?? tiers[0]?.depositUsd ?? 0);
  const id = useId();
  const tier = tiers.find((t) => t.depositUsd === selected) ?? tiers[0];
  // the published sentence starts with the link's words; the rest is shown as it is
  const rest = termsLine.startsWith(COMPETITION_COPY.tcLink) ? termsLine.slice(COMPETITION_COPY.tcLink.length) : ` ${termsLine}`;
  return (
    <div className="grid items-center gap-10 lg:grid-cols-[minmax(0,0.92fr)_minmax(0,1.08fr)] lg:gap-12 xl:gap-16">
      <div className="flex flex-col gap-6">
        {header}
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
        <div>
          <p className="text-[12.5px] text-fg-3" data-testid="competition-terms-line">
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
        {footer}
      </div>

      <div role="tabpanel" id={`${id}-panel`} aria-labelledby={tier ? `${id}-tab-${tier.depositUsd}` : undefined}>
        {tier && <PrizeCards prizes={tier.prizes} />}
      </div>
    </div>
  );
}
