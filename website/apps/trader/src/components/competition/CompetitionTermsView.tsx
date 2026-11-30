import { RulesMarkdown } from '@/components/lot-rewards/RulesMarkdown';
import { COMPETITION_CLOSED_MESSAGE, isCompetitionOpen, type CompetitionPublic } from '@/lib/competitionStatus';
import '@/app/(legal)/legal.css';

const asOf = (iso?: string) => (iso ? new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC' }).format(new Date(iso)) : '');

/**
 * The Trading Competition's published terms, plainly. Reached only from the grey line under the homepage
 * section and from the Client Area, so the page carries no hero, no prize table, no standings and no navigation
 * of its own: the text the growth service publishes, and the version line that identifies it.
 */
export function CompetitionTermsView({ status }: { status: CompetitionPublic | null }) {
  const rules = status?.rules ?? null;
  const open = isCompetitionOpen(status);
  return (
    <main className="container-site max-w-3xl pb-24 pt-28 sm:pt-32">
      <h1 className="t-h3 text-balance">Trading Competition — terms</h1>
      {!open && (
        <p className="t-body mt-4" data-testid="competition-terms-closed">
          {COMPETITION_CLOSED_MESSAGE}
        </p>
      )}
      <div className="legal-page mt-8 border-t border-line pt-8" data-testid="competition-rules">
        {status?.stale && (
          <p className="mk-body mb-6 text-[0.9rem] text-fg-3" data-testid="competition-rules-as-of">
            Terms as of {asOf(status.fetchedAt)} — the live copy could not be refreshed just now.
          </p>
        )}
        {rules ? (
          <RulesMarkdown md={rules.md} />
        ) : (
          <p className="mk-body text-[0.95rem] text-fg-2" data-testid="competition-rules-unavailable">
            The published terms are temporarily unavailable here. The same text is in the Client Area, and support can send it on request.
          </p>
        )}
      </div>
      {rules && (
        <p className="mt-8 text-[0.85rem] text-fg-3" data-testid="competition-rules-version">
          Rules {rules.rulesVersion} · config {rules.configHash}{rules.termsVersion ? ` · terms ${rules.termsVersion}` : ''} · window {rules.n}
        </p>
      )}
    </main>
  );
}
