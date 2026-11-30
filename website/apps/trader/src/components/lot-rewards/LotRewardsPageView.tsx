import { ChevronDown, Clock, Hash, Layers, LineChart, Lock, PiggyBank, Ruler, Scale, ShieldCheck, Trophy, UserCheck, Wallet, type LucideIcon } from 'lucide-react';
import { PageHero } from '@/components/ui/PageHero';
import { GridLines, Reveal } from '@/components/ui/Section';
import { Headline } from '@/components/motion/Headline';
import { Button } from '@/components/ui/Button';
import { RiskNote } from '@/components/ui/RiskNote';
import { CtaBand } from '@/components/ui/CtaBand';
import { LOGIN_HREF, REGISTER_HREF } from '@/lib/crm';
import { cn } from '@/lib/cn';
import { COPY, HOW, STEP_DOWN, WHAT_COUNTS } from '@/content/lotRewards';
import { CLOSED_MESSAGE, formatCycleDates, isLotRewardsOpen, ladderOf, type LotRewardsPublic } from '@/lib/lotRewardsStatus';
import { LiveBadge, Surface, TierCards, TierCardsSkeleton, TierPills } from './TierCards';
import { RulesMarkdown } from './RulesMarkdown';
import '@/app/(legal)/legal.css';

const asOf = (iso?: string) => (iso ? new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC' }).format(new Date(iso)) : '');

/** One icon per step and per "what counts" item, in the content's order. */
const STEP_ICONS: LucideIcon[] = [UserCheck, LineChart, Trophy];
const COUNT_ICONS: LucideIcon[] = [Scale, Clock, Ruler, Hash, Layers, Lock, ShieldCheck, Wallet, PiggyBank];

function IconTile({ icon: Icon, className }: { icon: LucideIcon; className?: string }) {
  return (
    <span className={cn('grid h-9 w-9 shrink-0 place-items-center rounded-xl border border-ember/30 bg-ember-soft text-ember-2', className)} aria-hidden>
      <Icon size={16} strokeWidth={1.8} />
    </span>
  );
}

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
      {/* ── Hero: tight, the cards right under the headline ───────────── */}
      <header className="relative isolate overflow-hidden">
        <div aria-hidden className="absolute inset-0 -z-10">
          <div className="glow-ember right-[-12%] top-[-30%] h-[70vh] w-[60vw] opacity-45 animate-glow-pulse" />
          <div className="glow-ember left-[-25%] top-[40%] h-[50vh] w-[40vw] opacity-15" />
        </div>
        <GridLines at={[0, 25, 75, 100]} className="-z-10 opacity-60" />
        <div className="container-site relative pb-10 pt-28 sm:pt-32 lg:pb-12">
          <div className="flex flex-col gap-6 lg:flex-row lg:items-end lg:justify-between">
            <div className="flex flex-col gap-5">
              <span className="kicker fade-up-now" style={{ ['--d' as string]: '0.05s' }}>
                {d ? d.kicker : 'LIVE NOW'}
              </span>
              <Headline as="h1" now lines={[COPY.headline[0], <span key="b" className="text-fg-3">{COPY.headline[1]}</span>]} delay={0.1} className="t-h1 max-w-[16ch] text-balance" />
              <p className="t-lead fade-up-now max-w-xl" style={{ ['--d' as string]: '0.4s' }}>
                {COPY.pageLead}
              </p>
              <div className="fade-up-now flex flex-wrap items-center gap-3" style={{ ['--d' as string]: '0.55s' }}>
                <Button href={REGISTER_HREF}>{COPY.cta}</Button>
                <Button href={LOGIN_HREF} variant="outline" arrow={false}>
                  {COPY.login}
                </Button>
              </div>
            </div>
            <LiveBadge n={status?.cycle?.n} className="fade-up-now self-start lg:mb-2 lg:self-auto" />
          </div>

          <h2 id="ladder-title" className="sr-only">
            Reward tiers
          </h2>
          {tiers ? <TierCards tiers={tiers} className="mt-10 lg:mt-12" /> : <TierCardsSkeleton className="mt-10 lg:mt-12" />}
          <TierPills className="mt-6" />
          <p className="t-body mt-8 max-w-2xl" data-reveal>
            {d ? `Credited to your wallet on ${d.payoutLong}. ` : ''}
            {STEP_DOWN}
          </p>
          <RiskNote className="mt-5 !max-w-3xl !text-[0.85rem]" />
        </div>
      </header>

      {/* ── How it works · What counts ────────────────────────────────── */}
      <section className="relative overflow-hidden py-12 sm:py-16" aria-labelledby="how-title">
        <div className="container-site relative grid gap-4 sm:gap-5 lg:grid-cols-[2fr_3fr]">
          <Reveal className="flex">
            <Surface as="article" className="w-full">
              <h2 id="how-title" className="kicker">
                How it works
              </h2>
              <ol className="mt-7 flex flex-col gap-6">
                {how.map((s, i) => (
                  <li key={s.n} className="flex gap-4">
                    <IconTile icon={STEP_ICONS[i] ?? Trophy} />
                    <div className="min-w-0">
                      <p className="t-pixel text-[0.8rem] text-ember">{s.n}</p>
                      <h3 className="mt-1 text-[15px] font-medium text-fg">{s.t}</h3>
                      <p className="mt-1 text-[13.5px] leading-relaxed text-fg-3">{s.d}</p>
                    </div>
                  </li>
                ))}
              </ol>
            </Surface>
          </Reveal>

          <Reveal delay={0.08} className="flex">
            <Surface as="article" className="w-full">
              <h2 id="counts-title" className="kicker">
                What counts
              </h2>
              <ul className="mt-7 grid gap-x-6 gap-y-5 sm:grid-cols-2">
                {WHAT_COUNTS.map((w, i) => (
                  <li key={w.t} className="flex gap-3.5">
                    <IconTile icon={COUNT_ICONS[i] ?? Scale} className="!h-8 !w-8 rounded-lg" />
                    <div className="min-w-0">
                      <h3 className="text-[14.5px] font-medium text-fg">{w.t}</h3>
                      <p className="mt-0.5 text-[12.5px] leading-relaxed text-fg-3">{w.d}</p>
                    </div>
                  </li>
                ))}
              </ul>
            </Surface>
          </Reveal>
        </div>
      </section>

      {/* ── Full rules, from the published text, collapsed ─────────────── */}
      <section className="pb-12 sm:pb-16" aria-labelledby="rules-title">
        <div className="container-site">
          <Surface inner="!p-0">
            <details className="group">
              <summary className="flex cursor-pointer list-none items-center justify-between gap-4 p-6 sm:p-8 [&::-webkit-details-marker]:hidden">
                <span className="flex min-w-0 flex-col gap-3">
                  <span className="kicker">Full rules</span>
                  <h2 id="rules-title" className="t-h3 text-balance">
                    The rules, in full. <span className="text-fg-3">As published.</span>
                  </h2>
                  <span className="t-body block">The same text every client sees in the Client Area. Nothing on this page differs from it.</span>
                </span>
                <span className="grid h-11 w-11 shrink-0 place-items-center rounded-full border border-line-2 bg-white/[0.03] text-fg transition-transform duration-500 ease-out group-open:rotate-180" aria-hidden>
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
          </Surface>
          {rules && (
            <p className="mt-6 text-[0.85rem] text-fg-3" data-testid="rules-version">
              Rules {rules.rulesVersion} · config {rules.configHash}{rules.termsVersion ? ` · terms ${rules.termsVersion}` : ''} · cycle {rules.n}
            </p>
          )}
          <RiskNote className="mt-8 !max-w-3xl !text-[0.92rem] !text-fg-2" />
        </div>
      </section>

      <CtaBand lines={['Reach a tier', 'this cycle.']} lead="Open an account, verify it, deposit $100 or more and trade on live: you are in automatically, with the same rules as every other client." secondary={{ label: COPY.login, href: LOGIN_HREF }} />
    </>
  );
}
