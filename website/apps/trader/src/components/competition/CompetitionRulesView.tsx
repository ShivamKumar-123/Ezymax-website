import { GridLines } from '@/components/ui/Section';
import { Headline } from '@/components/motion/Headline';
import { Button } from '@/components/ui/Button';
import { RiskNote } from '@/components/ui/RiskNote';
import { CtaBand } from '@/components/ui/CtaBand';
import { Surface } from '@/components/lot-rewards/TierCards';
import { RulesMarkdown } from '@/components/lot-rewards/RulesMarkdown';
import { LiveCampaignBadge } from '@/components/home/TradingCompetitionBand';
import { PrizeIcon } from './PrizeCards';
import { LOGIN_HREF, REGISTER_HREF } from '@/lib/crm';
import { COMPETITION_COPY } from '@/content/competition';
import { COMPETITION_CLOSED_MESSAGE, competitionDates, isCompetitionOpen, usdTier, type CompetitionPublic } from '@/lib/competitionStatus';
import '@/app/(legal)/legal.css';

const asOf = (iso?: string) => (iso ? new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC' }).format(new Date(iso)) : '');

/**
 * /trading-competition/rules: the published terms. The prize table per tier, the standings and the full rules text
 * all come from the public payload; the version line names the rules version, config hash, terms label and window.
 */
export function CompetitionRulesView({ status }: { status: CompetitionPublic | null }) {
  const d = competitionDates(status);
  const open = isCompetitionOpen(status);
  const rules = status?.rules ?? null;
  const tiers = status?.tiers ?? [];
  return (
    <>
      <header className="relative isolate overflow-hidden">
        <div aria-hidden className="absolute inset-0 -z-10">
          <div className="glow-ember right-[-12%] top-[-30%] h-[70vh] w-[60vw] opacity-45 animate-glow-pulse" />
        </div>
        <GridLines at={[0, 25, 75, 100]} className="-z-10 opacity-60" />
        <div className="container-site relative pb-10 pt-28 sm:pt-32 lg:pb-12">
          <div className="flex flex-col gap-5">
            {open ? <LiveCampaignBadge className="self-start" /> : <span className="kicker">{COMPETITION_COPY.eyebrow} · closed</span>}
            <span className="kicker fade-up-now" style={{ ['--d' as string]: '0.05s' }}>
              {open ? (d ? d.kicker : 'LIVE NOW') : 'CLOSED'}
            </span>
            <Headline as="h1" now lines={[open ? `${COMPETITION_COPY.title} —` : COMPETITION_COPY.closedTitle[0], <span key="b" className="text-fg-3">{open ? 'rules.' : COMPETITION_COPY.closedTitle[1]}</span>]} delay={0.1} className="t-h1 max-w-[18ch] text-balance" />
            <p className="t-lead fade-up-now max-w-xl" style={{ ['--d' as string]: '0.4s' }}>
              {open ? status?.eligibilityLine : COMPETITION_CLOSED_MESSAGE}
            </p>
            <div className="fade-up-now flex flex-wrap items-center gap-3" style={{ ['--d' as string]: '0.55s' }}>
              <Button href={REGISTER_HREF}>{open ? COMPETITION_COPY.cta : 'Open account'}</Button>
              <Button href={LOGIN_HREF} variant="outline" arrow={false}>
                Log in
              </Button>
            </div>
          </div>
        </div>
      </header>

      {open && tiers.length > 0 && (
        <section className="pb-12 sm:pb-16" aria-labelledby="prizes-title">
          <div className="container-site">
            <h2 id="prizes-title" className="kicker">
              {COMPETITION_COPY.prizesLabel}
            </h2>
            <div className="mt-6 grid gap-4 sm:gap-5 lg:grid-cols-3" data-testid="competition-prize-table">
              {tiers.map((t) => {
                // belt and braces: only pseudonyms are ever rendered, whatever the payload carried
                const standings = (status?.leaderboard?.[String(t.depositUsd)] ?? []).filter((r) => /^Trader #\d+$/.test(r.name));
                return (
                  <Surface key={t.depositUsd} as="article">
                    <h3 className="t-h3">
                      {COMPETITION_COPY.pillPrefix} {usdTier(t.depositUsd)}
                    </h3>
                    <ul className="mt-5 divide-y divide-line/70">
                      {t.prizes.map((p) => (
                        <li key={p.positionFrom} className="flex items-center gap-3 py-3">
                          <span className="grid h-9 w-9 shrink-0 place-items-center rounded-xl border border-line bg-white/[0.04] text-ember-2" aria-hidden>
                            <PrizeIcon icon={p.icon} />
                          </span>
                          <span className="t-pixel w-20 shrink-0 text-[1.1rem] text-fg">{p.positionLabel}</span>
                          <span className="text-[14px] text-fg-2">{p.name}</span>
                        </li>
                      ))}
                    </ul>
                    <p className="mt-5 text-[11px] uppercase tracking-[0.14em] text-fg-3">{COMPETITION_COPY.standings}</p>
                    {standings.length === 0 ? (
                      <p className="mt-1.5 text-[12.5px] text-fg-3">{COMPETITION_COPY.noStandings}</p>
                    ) : (
                      <ol className="mt-1.5 text-[13px] text-fg-2">
                        {standings.map((r) => (
                          <li key={r.rank} className="flex justify-between py-0.5">
                            <span>
                              {r.rank}. {r.name}
                            </span>
                            <span className="k-num tabular-nums">{r.lots.toFixed(2)} lots</span>
                          </li>
                        ))}
                      </ol>
                    )}
                  </Surface>
                );
              })}
            </div>
            <RiskNote className="mt-6 !max-w-3xl !text-[0.85rem]" />
          </div>
        </section>
      )}

      <section className="pb-12 sm:pb-16" aria-labelledby="rules-title">
        <div className="container-site">
          <Surface>
            <span className="kicker">Full rules</span>
            <h2 id="rules-title" className="t-h3 mt-3 text-balance">
              The rules, in full. <span className="text-fg-3">As published.</span>
            </h2>
            <div className="legal-page mt-6 border-t border-line pt-6" data-testid="competition-rules">
              {status?.stale && (
                <p className="mk-body mb-6 text-[0.9rem] text-fg-3" data-testid="competition-rules-as-of">
                  Rules as of {asOf(status.fetchedAt)} — the live copy could not be refreshed just now.
                </p>
              )}
              {rules ? (
                <RulesMarkdown md={rules.md} />
              ) : (
                <p className="mk-body text-[0.95rem] text-fg-2" data-testid="competition-rules-unavailable">
                  The published rules are temporarily unavailable here. The same text is in the Client Area under Updates, and support can send it on request.
                </p>
              )}
            </div>
          </Surface>
          {rules && (
            <p className="mt-6 text-[0.85rem] text-fg-3" data-testid="competition-rules-version">
              Rules {rules.rulesVersion} · config {rules.configHash}{rules.termsVersion ? ` · terms ${rules.termsVersion}` : ''} · window {rules.n}
            </p>
          )}
          <RiskNote className="mt-8 !max-w-3xl !text-[0.92rem] !text-fg-2" />
        </div>
      </section>

      {open && <CtaBand lines={['Rank by lots', 'this window.']} lead="Open an account, verify it, make your first deposit inside the window and trade on live: your first-time deposit sets your tier." secondary={{ label: 'Log in', href: LOGIN_HREF }} />}
    </>
  );
}
