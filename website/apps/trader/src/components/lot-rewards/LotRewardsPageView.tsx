import Image from 'next/image';
import { PageHero } from '@/components/ui/PageHero';
import { SectionHead, Reveal } from '@/components/ui/Section';
import { PixelStat } from '@/components/motion/PixelStat';
import { Button } from '@/components/ui/Button';
import { RiskNote } from '@/components/ui/RiskNote';
import { CtaBand } from '@/components/ui/CtaBand';
import { LegalDoc, LegalSection, LegalP, legalAnchor } from '@/app/(legal)/_legal/LegalDoc';
import { LOGIN_HREF, REGISTER_HREF } from '@/lib/crm';
import { FULL_RULES, HOW, LOT_REWARDS, RULES_FOOTER, STEP_DOWN, TIERS, WHAT_COUNTS } from '@/content/lotRewards';
import '@/app/(legal)/legal.css';
import { CLOSED_MESSAGE, cycleKicker, isLotRewardsOpen, type LotRewardsPublic } from '@/lib/lotRewardsStatus';

const TOC = FULL_RULES.map((s) => ({ id: legalAnchor(s.heading), label: s.heading }));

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
  return (
    <>
      <PageHero
        kicker={cycleKicker(status)}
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
          <SectionHead id="ladder-title" kicker="The ladder" lines={['Four tiers.', <span key="b" className="text-fg-3">One is yours to reach.</span>]} lead="Reach the qualifying lots inside the window, with the minimum trades and symbols for that tier, and the reward below is credited to your wallet." />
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
            {HOW.map((s, i) => (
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

      {/* ── Full rules, verbatim ───────────────────────────────────────── */}
      <section className="section pt-0" aria-labelledby="rules-title">
        <div className="container-site">
          <SectionHead id="rules-title" kicker="Full rules" lines={['The rules, in full.', <span key="b" className="text-fg-3">As published.</span>]} lead="The same text every client sees in the Client Area. Nothing on this page differs from it." />
          <div className="legal-page mt-12">
            <LegalDoc toc={TOC}>
              {FULL_RULES.map((s) => (
                <LegalSection key={s.heading} id={legalAnchor(s.heading)} heading={s.heading}>
                  {s.table ? (
                    <>
                      <LegalP>{s.paragraphs[0]}</LegalP>
                      <div className="overflow-x-auto">
                        <table className="w-full min-w-[560px] border-collapse text-left text-[0.95rem]">
                          <thead>
                            <tr className="text-[0.72rem] uppercase tracking-[0.16em] text-fg-3">
                              <th className="py-2 pr-4 font-semibold">Tier</th>
                              <th className="py-2 pr-4 font-semibold">Qualifying lots</th>
                              <th className="py-2 pr-4 font-semibold">Qualifying trades (minimum)</th>
                              <th className="py-2 pr-4 font-semibold">Different symbols (minimum)</th>
                              <th className="py-2 font-semibold">Reward</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-white/[0.07]">
                            {TIERS.map((t) => (
                              <tr key={t.tier} className="text-fg-2">
                                <td className="py-2.5 pr-4 text-fg">{t.tier}</td>
                                <td className="py-2.5 pr-4">{t.lots}</td>
                                <td className="py-2.5 pr-4">{t.trades}</td>
                                <td className="py-2.5 pr-4">{t.symbols}</td>
                                <td className="py-2.5 text-fg">${t.reward}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                      {s.paragraphs.slice(1).map((p) => (
                        <LegalP key={p.slice(0, 40)}>{p}</LegalP>
                      ))}
                    </>
                  ) : (
                    s.paragraphs.map((p) => (
                      <LegalP key={p.slice(0, 40)}>{s.heading === 'Risk warning' ? <strong>{p}</strong> : p}</LegalP>
                    ))
                  )}
                </LegalSection>
              ))}
              <p className="mk-body text-[0.85rem]">{RULES_FOOTER}</p>
            </LegalDoc>
          </div>
          <RiskNote className="mt-14 !max-w-3xl !text-[0.92rem] !text-fg-2" />
        </div>
      </section>

      <CtaBand lines={['Reach a tier', 'this month.']} lead="Open an account, verify it, deposit $100 or more and trade on live: you are in automatically, with the same rules as every other client." secondary={{ label: 'Log in', href: LOGIN_HREF }} />
    </>
  );
}
