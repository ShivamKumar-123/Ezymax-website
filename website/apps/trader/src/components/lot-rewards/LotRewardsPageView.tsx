import Image from 'next/image';
import { PageHero } from '@/components/ui/PageHero';
import { SectionHead, Reveal } from '@/components/ui/Section';
import { PixelStat } from '@/components/motion/PixelStat';
import { Button } from '@/components/ui/Button';
import { RiskNote } from '@/components/ui/RiskNote';
import { CtaBand } from '@/components/ui/CtaBand';
import { LOGIN_HREF, REGISTER_HREF } from '@/lib/crm';
import { HOW, STEP_DOWN, TIERS, WHAT_COUNTS } from '@/content/lotRewards';
import { CLOSED_MESSAGE, formatCycleDates, isLotRewardsOpen, type LotRewardsPublic } from '@/lib/lotRewardsStatus';
import { RulesMarkdown } from './RulesMarkdown';
import '@/app/(legal)/legal.css';

const asOf = (iso?: string) => (iso ? new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC' }).format(new Date(iso)) : '');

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
              <Button href={REGISTER_HREF}>Open account</Button>
              <Button href={LOGIN_HREF} variant="outline" arrow={false}>
                Log in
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
  const how = HOW.map((s) => (s.n === '03' && d ? { ...s, t: `Reach a tier by ${d.endShort}` } : s));
  return (
    <>
      <PageHero
        kicker={d ? d.kicker : 'LIVE NOW'}
        lines={['Trade. Reach a tier.', <span key="b" className="text-fg-3">Get paid.</span>]}
        lead="Every eligible Ezymex client is in automatically. Close qualifying trades inside the window, reach a lot tier, and the reward is credited to your wallet — withdrawable, no strings."
        actions={
          <>
            <Button href={REGISTER_HREF}>Open account</Button>
            <Button href={LOGIN_HREF} variant="outline" arrow={false}>
              Log in
            </Button>
          </>
        }
        visual={
          <Image src="/images/lot-rewards/ladder.svg" alt="The four Lot Rewards tiers: 2, 15, 40 and 100 qualifying lots" width={960} height={640} priority className="h-auto w-full" />
        }
      />

      {/* ── The ladder ─────────────────────────────────────────────────── */}
      <section className="section pt-0" aria-labelledby="ladder-title">
        <div className="container-site">
          <SectionHead id="ladder-title" kicker="The ladder" lines={['Four tiers.', <span key="b" className="text-fg-3">One is yours to reach.</span>]} lead={`Reach the qualifying lots inside the window${d ? ` (${d.window})` : ''}, with the minimum trades and symbols for that tier, and the reward below is credited to your wallet${d ? ` on ${d.payoutLong}` : ' the day after the window ends'}.`} />
          <dl className="mt-12 grid gap-6 sm:grid-cols-2 lg:grid-cols-4">
            {TIERS.map((t, i) => (
              <Reveal key={t.tier} delay={i * 0.08} className="rounded-[28px] border border-white/[0.08] bg-[linear-gradient(180deg,#120d0b_0%,#0b0a0c_100%)] p-7">
                <dt className="kicker">Tier {t.tier}</dt>
                <dd>
                  <p className="mt-5 text-sm text-fg-2">
                    <span className="t-pixel text-[1.9rem] text-fg">{t.lots}</span> qualifying lots
                  </p>
                  <p className="mt-6 text-[13px] text-fg-3">Reward, wallet credit</p>
                  <PixelStat value={t.reward} prefix="$" className="t-pixel block text-[2.8rem] text-fg sm:text-[3.2rem]" />
                  <p className="mt-5 text-[13px] leading-relaxed text-fg-3">
                    Minimum {t.trades} qualifying trades · {t.symbols} different symbol{t.symbols.startsWith('1') ? '' : 's'}
                  </p>
                </dd>
              </Reveal>
            ))}
          </dl>
          <p className="t-body mt-8 max-w-2xl" data-reveal>
            {STEP_DOWN}
          </p>
          <RiskNote className="mt-8 !max-w-3xl !text-[0.92rem] !text-fg-2" />
        </div>
      </section>

      {/* ── How it works ───────────────────────────────────────────────── */}
      <section className="section relative overflow-hidden" aria-labelledby="how-title">
        <div aria-hidden className="glow-ember left-[-20%] top-[10%] h-[70%] w-[60%] opacity-30" />
        <div className="container-site relative">
          <SectionHead id="how-title" kicker="How it works" lines={['Three steps,', <span key="b" className="text-fg-3">no sign-up.</span>]} />
          <ol className="mt-12 grid gap-6 lg:grid-cols-3">
            {how.map((s, i) => (
              <Reveal key={s.n} as="li" delay={i * 0.1} className="rounded-[24px] border border-white/[0.08] p-7">
                <span className="t-pixel text-ember">{s.n}</span>
                <h3 className="t-h3 mt-4">{s.t}</h3>
                <p className="t-body mt-3">{s.d}</p>
              </Reveal>
            ))}
          </ol>
        </div>
      </section>

      {/* ── What counts ────────────────────────────────────────────────── */}
      <section className="section pt-0" aria-labelledby="counts-title">
        <div className="container-site">
          <SectionHead id="counts-title" kicker="What counts" lines={['Plain language.', <span key="b" className="text-fg-3">Every value from the rules.</span>]} lead="The full rules below are the published text; this is the same thing in short." />
          <dl className="mt-12 grid gap-x-10 gap-y-8 sm:grid-cols-2 lg:grid-cols-3">
            {WHAT_COUNTS.map((w, i) => (
              <Reveal key={w.t} delay={i * 0.05}>
                <dt className="flex items-center gap-2 text-[15px] font-medium text-fg">
                  <span className="h-1.5 w-1.5 rounded-full bg-ember" />
                  {w.t}
                </dt>
                <dd className="t-body mt-2 text-fg-2">{w.d}</dd>
              </Reveal>
            ))}
          </dl>
        </div>
      </section>

      {/* ── Full rules, from the published text ───────────────────────── */}
      <section className="section pt-0" aria-labelledby="rules-title">
        <div className="container-site">
          <SectionHead id="rules-title" kicker="Full rules" lines={['The rules, in full.', <span key="b" className="text-fg-3">As published.</span>]} lead="The same text every client sees in the Client Area. Nothing on this page differs from it." />
          <div className="legal-page mt-12">
            {status?.stale && (
              <p className="mk-body mb-6 text-[0.9rem] text-fg-3" data-testid="rules-as-of">
                Rules as of {asOf(status.fetchedAt)} — the live copy could not be refreshed just now.
              </p>
            )}
            {rules ? (
              <>
                <RulesMarkdown md={rules.md} />
                <p className="mk-body mt-6 text-[0.85rem] text-fg-3" data-testid="rules-version">
                  Rules {rules.rulesVersion} · config {rules.configHash}{rules.termsVersion ? ` · terms ${rules.termsVersion}` : ''} · cycle {rules.n}
                </p>
              </>
            ) : (
              <p className="mk-body text-[0.95rem] text-fg-2" data-testid="rules-unavailable">
                The published rules are temporarily unavailable here. The same text is in the Client Area under Updates, and support can send it on request.
              </p>
            )}
          </div>
          <RiskNote className="mt-14 !max-w-3xl !text-[0.92rem] !text-fg-2" />
        </div>
      </section>

      <CtaBand lines={['Reach a tier', 'this cycle.']} lead="Open an account, verify it, deposit $100 or more and trade on live: you are in automatically, with the same rules as every other client." secondary={{ label: 'Log in', href: LOGIN_HREF }} />
    </>
  );
}
