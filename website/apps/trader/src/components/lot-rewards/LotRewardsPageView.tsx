import { ChevronDown, Clock, Hash, Layers, Lock, PiggyBank, Ruler, Scale, ShieldCheck, Wallet } from 'lucide-react';
import { PageHero } from '@/components/ui/PageHero';
import { Reveal } from '@/components/ui/Section';
import { Button } from '@/components/ui/Button';
import { RiskNote } from '@/components/ui/RiskNote';
import { CtaBand } from '@/components/ui/CtaBand';
import { LOGIN_HREF, REGISTER_HREF } from '@/lib/crm';
import { COPY, HOW, STEP_DOWN, WHAT_COUNTS } from '@/content/lotRewards';
import { CLOSED_MESSAGE, formatCycleDates, isLotRewardsOpen, ladderOf, type LotRewardsPublic } from '@/lib/lotRewardsStatus';
import { TierCards, TierCardsSkeleton, TierPills } from './TierCards';
import { RulesMarkdown } from './RulesMarkdown';
import '@/app/(legal)/legal.css';

const asOf = (iso?: string) => (iso ? new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC' }).format(new Date(iso)) : '');

/** One icon per "what counts" item, in the content's order. */
const COUNT_ICONS = [Scale, Clock, Ruler, Hash, Layers, Lock, ShieldCheck, Wallet, PiggyBank];

const PANEL = 'rounded-2xl border border-line bg-[linear-gradient(180deg,rgba(255,255,255,0.04),rgba(255,255,255,0.01))] p-6 sm:p-8';

/** The public page. Closed (the owner's switch): the message and the account CTA, nothing that reads as a live offer. */
export function LotRewardsPageView({ status }: { status: LotRewardsPublic | null }) {
  if (!isLotRewardsOpen(status)) {
    return (
      <>
        <PageHero
          kicker="Lot Rewards · closed"
          lines={['Lot Rewards is', <span key="b" className="text-fg-3">currently closed.</span>]}
          lead={CLOSED_MESSAGE}
          actions={
            <>
              <Button href={REGISTER_HREF}>{COPY.cta}</Button>
              <Button href={LOGIN_HREF} variant="outline" arrow={false}>
                {COPY.login}
              </Button>
            </>
          }
        />
        <section className="section pt-0">
          <div className="container-site">
            <RiskNote className="!max-w-3xl !text-[0.92rem] !text-fg-2" />
          </div>
        </section>
      </>
    );
  }
  const d = formatCycleDates(status?.cycle);
  const rules = status?.rules ?? null;
  const tiers = ladderOf(status);
  const how = HOW.map((s) => (s.n === '03' && d ? { ...s, t: `Reach a tier by ${d.endShort}` } : s));
  return (
    <>
      <PageHero
        compact
        kicker={d ? d.kicker : 'LIVE NOW'}
        lines={[COPY.headline[0], <span key="b" className="text-fg-3">{COPY.headline[1]}</span>]}
        lead={COPY.pageLead}
        actions={
          <>
            <Button href={REGISTER_HREF}>{COPY.cta}</Button>
            <Button href={LOGIN_HREF} variant="outline" arrow={false}>
              {COPY.login}
            </Button>
          </>
        }
      />

      {/* ── The prize board ─────────────────────────────────────────────── */}
      <section className="section pt-0" aria-labelledby="ladder-title">
        <div className="container-site">
          <h2 id="ladder-title" className="sr-only">
            Reward tiers
          </h2>
          {tiers ? <TierCards tiers={tiers} /> : <TierCardsSkeleton />}
          <TierPills className="mt-6" />
          <p className="t-body mt-8 max-w-2xl" data-reveal>
            {d ? `Credited to your wallet on ${d.payoutLong}. ` : ''}
            {STEP_DOWN}
          </p>
          <RiskNote className="mt-6 !max-w-3xl !text-[0.85rem]" />
        </div>
      </section>

      {/* ── How it works · What counts ────────────────────────────────── */}
      <section className="section relative overflow-hidden pt-0" aria-labelledby="how-title">
        <div aria-hidden className="glow-ember left-[-20%] top-[10%] h-[70%] w-[60%] opacity-25" />
        <div className="container-site relative grid gap-4 sm:gap-5 lg:grid-cols-[2fr_3fr]">
          <Reveal as="article" className={PANEL}>
            <h2 id="how-title" className="kicker">
              How it works
            </h2>
            <ol className="mt-6 flex flex-col gap-5">
              {how.map((s) => (
                <li key={s.n} className="flex gap-4">
                  <span className="t-pixel shrink-0 pt-0.5 text-[1.1rem] text-ember">{s.n}</span>
                  <div className="min-w-0">
                    <h3 className="text-[15px] font-medium text-fg">{s.t}</h3>
                    <p className="mt-1 text-[13.5px] leading-relaxed text-fg-3">{s.d}</p>
                  </div>
                </li>
              ))}
            </ol>
          </Reveal>

          <Reveal as="article" delay={0.08} className={PANEL}>
            <h2 id="counts-title" className="kicker">
              What counts
            </h2>
            <ul className="mt-6 grid gap-x-6 gap-y-4 sm:grid-cols-2">
              {WHAT_COUNTS.map((w, i) => {
                const Icon = COUNT_ICONS[i] ?? Scale;
                return (
                  <li key={w.t} className="flex gap-3">
                    <span className="mt-0.5 inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-ember-soft text-ember-2">
                      <Icon size={14} strokeWidth={1.8} aria-hidden />
                    </span>
                    <div className="min-w-0">
                      <h3 className="text-[14.5px] font-medium text-fg">{w.t}</h3>
                      <p className="mt-0.5 text-[12.5px] leading-relaxed text-fg-3">{w.d}</p>
                    </div>
                  </li>
                );
              })}
            </ul>
          </Reveal>
        </div>
      </section>

      {/* ── Full rules, from the published text, collapsed ─────────────── */}
      <section className="section pt-0" aria-labelledby="rules-title">
        <div className="container-site">
          <details className={`group ${PANEL} !p-0`}>
            <summary className="flex cursor-pointer list-none items-center justify-between gap-4 p-6 sm:p-8 [&::-webkit-details-marker]:hidden">
              <span className="flex min-w-0 flex-col gap-3">
                <span className="kicker">Full rules</span>
                <h2 id="rules-title" className="t-h3 text-balance">
                  The rules, in full. <span className="text-fg-3">As published.</span>
                </h2>
                <span className="t-body block">The same text every client sees in the Client Area. Nothing on this page differs from it.</span>
              </span>
              <span className="inline-flex h-11 w-11 shrink-0 items-center justify-center rounded-full border border-line-2 text-fg transition-transform duration-500 ease-out group-open:rotate-180" aria-hidden>
                <ChevronDown size={18} strokeWidth={1.8} />
              </span>
            </summary>
            <div className="legal-page border-t border-line px-6 pb-8 pt-8 sm:px-8">
              {status?.stale && (
                <p className="mk-body mb-6 text-[0.9rem] text-fg-3" data-testid="rules-as-of">
                  Rules as of {asOf(status.fetchedAt)} — the live copy could not be refreshed just now.
                </p>
              )}
              {rules ? (
                <RulesMarkdown md={rules.md} />
              ) : (
                <p className="mk-body text-[0.95rem] text-fg-2" data-testid="rules-unavailable">
                  The published rules are temporarily unavailable here. The same text is in the Client Area under Updates, and support can send it on request.
                </p>
              )}
            </div>
          </details>
          {rules && (
            <p className="mt-6 text-[0.85rem] text-fg-3" data-testid="rules-version">
              Rules {rules.rulesVersion} · config {rules.configHash}{rules.termsVersion ? ` · terms ${rules.termsVersion}` : ''} · cycle {rules.n}
            </p>
          )}
          <RiskNote className="mt-10 !max-w-3xl !text-[0.92rem] !text-fg-2" />
        </div>
      </section>

      <CtaBand lines={['Reach a tier', 'this cycle.']} lead="Open an account, verify it, deposit $100 or more and trade on live: you are in automatically, with the same rules as every other client." secondary={{ label: COPY.login, href: LOGIN_HREF }} />
    </>
  );
}
