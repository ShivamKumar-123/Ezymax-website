"use client";

import * as React from "react";
import { AlertTriangle, CalendarClock, ChevronDown, CircleDollarSign, Flag, PauseCircle, Power, RefreshCw, Users } from "lucide-react";
import { Button, Card, Chip, DataTable, KpiCard, PageHeader, type Column } from "@ezymex/ui";
import { Pager, TableSkeleton, useApi, when } from "@/components/live/kit";
import { M, mkSend } from "./api";
import { MkError, ReadOnlyNote, int, usd, useAction, usePerms } from "./kit";

/* The owner's switch for Lot Rewards (services/growth: lot_rewards). The qualifying rules are frozen per cycle in the
 * runner; this page only moves the state, clears a PAUSE, and shows what the runner reports after every run. */

export type OwnerPnl = {
  day: number;
  endDay: number;
  feeRevenueUsd: number;
  commissionUsd: number;
  markupUsd: number;
  feeRevenueCompletersUsd: number;
  rewardsEarnedUsd: number;
  rewardsCappedRows: number;
  poolCapUsd: number;
  projectedRewardsUsd: number;
  netUsd: number;
  cover: number | null;
  coverTone: "ok" | "amber" | "red" | "n/a";
  projectedCover: number | null;
  projectedCoverTone: "ok" | "amber" | "red" | "n/a";
  perClientFeeCap: boolean;
  labels: Record<string, string>;
};
export type ExposureRow = { userId: number; tier: string; qualifyingLots: number; rawLots: number; netPnlUsd: number; feeRevenueUsd: number; daysActive: number };

export type LotRewardsState = "running" | "closing" | "closed_now" | "closed";
export type LotRewards = {
  state: LotRewardsState;
  changedAt: string;
  changedBy: string;
  closedNowAt: string | null;
  pauseClearedAt: string | null;
  pauseClearedBy: string | null;
  cycle: { n?: number; start?: string; end?: string; rulesVersion?: string; allowEarlyClose?: boolean; perClientFeeCap?: boolean };
  status: {
    day?: number;
    enrolled?: number;
    active?: number;
    completers?: number;
    poolUsed?: number;
    poolCap?: number;
    nextPayout?: string;
    nextCycleStart?: string;
    paused?: boolean;
    pausedReason?: string | null;
    realisedCoverLastCycle?: number | null;
    realisedCover?: number | null;
    tripwire?: { rewardsUsd?: number; feeRevenueUsd?: number; maxShare?: number; result?: string } | null;
    lastSuccessfulRun?: string | null;
    lastError?: string | null;
    lastErrorAt?: string | null;
    warnings?: string[];
    configHash?: string;
    termsVersion?: string;
    ownerPnl?: OwnerPnl | null;
    exposureWatch?: ExposureRow[];
    websiteCheck?: { ok?: boolean; checkedAt?: string; detail?: string } | null;
    updatedAt?: string;
  };
  history: { n: number; startsAt: string; endsAt: string; rulesVersion: string; enrolled: number; completers: number; paidUsd: number; revenueFeeUsd: number | null; realisedCover: number | null; closedAt: string }[];
};

const STATE: Record<LotRewardsState, { label: string; tone: "up" | "warn" | "down" | "neutral" }> = {
  running: { label: "Running", tone: "up" },
  closing: { label: "Closing at end of cycle", tone: "warn" },
  closed_now: { label: "Closed now — paying reached tiers", tone: "warn" },
  closed: { label: "Closed", tone: "neutral" },
};

const EARLY_CLOSE_CLAUSE = "Ezymex may end a cycle early by notice in the Client Area; tiers reached before the end time are paid in full; nothing counts after it.";
const STALE_HOURS = 26;

const day = (iso?: string) => (iso ? when(iso).slice(0, 11) : "—");
const hoursSince = (iso?: string | null) => (iso ? (Date.now() - new Date(iso).getTime()) / 3_600_000 : null);
const cover = (v: number | null | undefined) => (v === null || v === undefined ? "—" : `${v.toFixed(1)}×`);

/* "How the owner makes money": the formula, the per-tier table and the four guards, as in RUNBOOK.md (modelled on the calibration averages). */
const ECON_TIERS = [
  { tier: 1, lots: 2, fee: 26, full: 57, pays: 14 },
  { tier: 2, lots: 15, fee: 197, full: 430, pays: 107 },
  { tier: 3, lots: 40, fee: 524, full: 1146, pays: 287 },
  { tier: 4, lots: 100, fee: 1310, full: 2866, pays: 717 },
];
const GUARDS = [
  ["Per-client 50% fee cap (cycle 2+, published term terms-v3)", "reward = min(tier reward, 0.5 × the client's own qualifying-trade fees)", "test_profit.py: FeeCap.test_cap_math_and_flags, test_cycle_1_is_unaffected"],
  ["Aggregate tripwire 60%", "nothing is posted when rewards exceed 60% of the completers' fee revenue, or revenue is zero / missing", "test_tripwire.py: test_tripwire_refuses_when_rewards_exceed_60pct_of_fee_revenue, test_tripwire_refuses_on_zero_or_null_revenue"],
  ["Pool cap $1,500", "allocation in completion order, never above the cap", "test_ops.py: Allocation.test_cap_sends_the_rest_to_the_waiting_list · test_tripwire.py: test_tripwire_refuses_on_cap_breach"],
  ["Double-run byte-match", "two independent exports must produce an identical finance.csv before any credit (PAUSE otherwise)", "payout.py · test_payout_path.py"],
];

function OwnerPnlPanel({ p, history }: { p: OwnerPnl; history: LotRewards["history"] }) {
  const [open, setOpen] = React.useState(false);
  const row = (label: string, value: React.ReactNode, note?: string, tone?: string) => (
    <div className="flex items-baseline justify-between gap-4 border-b border-line/60 py-1.5 text-[13px]">
      <span className="text-fg-2">{label}{note && <span className="ml-2 text-[11px] text-fg-3">{note}</span>}</span>
      <span className={`k-num font-medium ${tone === "red" ? "text-down" : tone === "amber" ? "text-warn" : ""}`}>{value}</span>
    </div>
  );
  return (
    <Card className="mt-4 px-5 py-5 sm:px-6">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="text-[14px] font-semibold">Owner P&amp;L · day {p.day}/{p.endDay}</div>
        <div className="flex gap-2 text-[11px] text-fg-3"><span>■ measured</span><span>■ calculated</span><span>■ modelled</span></div>
      </div>
      <div className="mt-3">
        {row("Fee revenue from enrolled clients", usd(p.feeRevenueUsd), `commission ${usd(p.commissionUsd)} measured + spread markup ${usd(p.markupUsd)} calculated`)}
        {row("of which from completers so far", usd(p.feeRevenueCompletersUsd), "measured + calculated, qualifying trades")}
        {row("Rewards earned so far (unpaid)", <>{usd(p.rewardsEarnedUsd)} <span className="text-fg-3">/ pool cap {usd(p.poolCapUsd)}</span></>, `calculated${p.perClientFeeCap ? `, per-client cap applied (${p.rewardsCappedRows} capped)` : ""}`)}
        {row("Projected rewards at cycle end", usd(p.projectedRewardsUsd), "modelled: current pace to day 21")}
        {row("Net to owner so far", usd(p.netUsd), "fee revenue − rewards earned")}
        {row("Cover (revenue ÷ rewards)", cover(p.cover), "amber < 2.0× · red < 1.67×", p.coverTone)}
        {row("Projected cover (revenue to date ÷ projected rewards)", cover(p.projectedCover), "modelled", p.projectedCoverTone)}
      </div>
      {(p.projectedCoverTone === "amber" || p.projectedCoverTone === "red") && (
        <p className={`mt-3 text-[12.5px] ${p.projectedCoverTone === "red" ? "text-down" : "text-warn"}`}>Projected cover low — payout will be limited by the tripwire and per-client cap; no action needed, nothing can be overpaid.</p>
      )}
      <p className="mt-3 text-[11.5px] text-fg-3">Trading P&amp;L of the book is not part of programme economics.</p>
      {history.length > 0 && (
        <div className="mt-4 overflow-x-auto">
          <table className="w-full text-[12.5px]">
            <thead className="text-left text-[11px] uppercase tracking-wide text-fg-3"><tr><th className="py-1 pr-3">Cycle</th><th className="py-1 pr-3 text-right">Fee revenue</th><th className="py-1 pr-3 text-right">Rewards paid</th><th className="py-1 pr-3 text-right">Net</th><th className="py-1 pr-3 text-right">Cover</th><th className="py-1 text-right">Completers</th></tr></thead>
            <tbody>
              {history.map((h) => (
                <tr key={h.n} className="border-t border-line/60"><td className="py-1 pr-3 font-mono">#{h.n}</td><td className="k-num py-1 pr-3 text-right">{usd(h.revenueFeeUsd)}</td><td className="k-num py-1 pr-3 text-right">{usd(h.paidUsd)}</td><td className="k-num py-1 pr-3 text-right">{h.revenueFeeUsd === null ? "—" : usd(h.revenueFeeUsd - h.paidUsd)}</td><td className="k-num py-1 pr-3 text-right">{cover(h.realisedCover)}</td><td className="k-num py-1 text-right">{int(h.completers)}</td></tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <button type="button" onClick={() => setOpen((o) => !o)} className="mt-4 flex items-center gap-1 text-[12.5px] text-fg-2 hover:text-fg">
        <ChevronDown className={`size-4 transition-transform ${open ? "rotate-180" : ""}`} /> How the owner makes money
      </button>
      {open && (
        <div className="mt-3 text-[12.5px] text-fg-2">
          <p>
            A tier reward is set at roughly a quarter of the fee revenue the qualifying lots behind it generate: <span className="font-mono">reward ≈ qualifying lots × (revenue per lot ÷ 4)</span>. Calibration: $13.10 fee revenue per qualifying lot (measured commission + calculated markup), $28.66 on the full-spread basis. The table is modelled on those averages.
          </p>
          <div className="mt-3 overflow-x-auto">
            <table className="w-full text-[12px]">
              <thead className="text-left text-[11px] uppercase tracking-wide text-fg-3"><tr><th className="py-1 pr-3">Tier</th><th className="py-1 pr-3">Client closes</th><th className="py-1 pr-3 text-right">Owner earns (fee basis)</th><th className="py-1 pr-3 text-right">Owner earns (full-spread)</th><th className="py-1 pr-3 text-right">Owner pays</th><th className="py-1 pr-3 text-right">Net (fee)</th><th className="py-1 text-right">Net (full-spread)</th></tr></thead>
              <tbody>
                {ECON_TIERS.map((t) => (
                  <tr key={t.tier} className="border-t border-line/60"><td className="py-1 pr-3">{t.tier}</td><td className="py-1 pr-3">{t.lots} lots</td><td className="k-num py-1 pr-3 text-right">{usd(t.fee, 0)}</td><td className="k-num py-1 pr-3 text-right">{usd(t.full, 0)}</td><td className="k-num py-1 pr-3 text-right">{usd(t.pays, 0)}</td><td className="k-num py-1 pr-3 text-right">{usd(t.fee - t.pays, 0)}</td><td className="k-num py-1 text-right">{usd(t.full - t.pays, 0)}</td></tr>
                ))}
              </tbody>
            </table>
          </div>
          <ol className="mt-3 list-decimal space-y-1 pl-5">
            {GUARDS.map(([name, what, test]) => (
              <li key={name}><b>{name}</b> — {what}. <span className="font-mono text-[11px] text-fg-3">{test}</span></li>
            ))}
          </ol>
          <p className="mt-3">What the programme does not protect: the trading book's directional P&amp;L — see the dealing-desk watch below.</p>
        </div>
      )}
    </Card>
  );
}

function ExposureWatch({ rows }: { rows: ExposureRow[] }) {
  return (
    <Card className="mt-4 px-5 py-5 sm:px-6">
      <div className="text-[14px] font-semibold">Dealing-desk watch <span className="text-[12px] font-normal text-fg-3">(not a campaign rule)</span></div>
      <p className="mt-1 text-[12.5px] text-fg-2">Enrolled clients with net closed P&amp;L above $500 and at least 20 raw lots in the window (measured, from closed deals). Consider A-booking or hedging these accounts. Flags never affect rewards.</p>
      {rows.length === 0 ? (
        <p className="mt-3 text-[12.5px] text-fg-3">No account flagged.</p>
      ) : (
        <div className="mt-3 overflow-x-auto">
          <table className="w-full text-[12.5px]">
            <thead className="text-left text-[11px] uppercase tracking-wide text-fg-3"><tr><th className="py-1 pr-3">Client</th><th className="py-1 pr-3">Tier</th><th className="py-1 pr-3 text-right">Qualifying lots</th><th className="py-1 pr-3 text-right">Raw lots</th><th className="py-1 pr-3 text-right">Net P&amp;L (window)</th><th className="py-1 pr-3 text-right">Fee revenue</th><th className="py-1 text-right">Days active</th></tr></thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.userId} className="border-t border-line/60"><td className="py-1 pr-3 font-mono">#{r.userId}</td><td className="py-1 pr-3">{r.tier}</td><td className="k-num py-1 pr-3 text-right">{r.qualifyingLots.toFixed(2)}</td><td className="k-num py-1 pr-3 text-right">{r.rawLots.toFixed(2)}</td><td className="k-num py-1 pr-3 text-right text-down">{usd(r.netPnlUsd)}</td><td className="k-num py-1 pr-3 text-right">{usd(r.feeRevenueUsd)}</td><td className="k-num py-1 text-right">{r.daysActive}</td></tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}

export function LiveLotRewards() {
  const perms = usePerms();
  const act = useAction();
  const { data, error, loading, reload } = useApi<LotRewards>(M("lot-rewards"), { refreshMs: 30_000 });
  const [page, setPage] = React.useState(1);
  const d = data;
  const st = d?.status ?? {};
  const cy = d?.cycle ?? {};
  const endDay = cy.end ? day(cy.end) : "—";
  const payoutDay = st.nextPayout ? day(st.nextPayout) : "—";
  const n = cy.n ?? "—";
  const ageH = hoursSince(st.lastSuccessfulRun);
  const stale = ageH !== null ? ageH > STALE_HOURS : !st.lastSuccessfulRun;
  const pauseClearPending = !!(st.paused && d?.pauseClearedAt && (!st.updatedAt || new Date(d.pauseClearedAt) > new Date(st.updatedAt)));

  const move = (state: LotRewardsState, title: string, description: React.ReactNode, confirmLabel: string, success: string) =>
    act.ask({
      title,
      description,
      confirmLabel,
      confirmVariant: state === "running" ? "ember" : "surface",
      note: "required",
      run: (note: string) => mkSend("lot-rewards/state", { state, reason: note }, "PUT"),
      success,
      onDone: reload,
    });

  const closeAtEnd = () =>
    move("closing", "Close Lot Rewards at the end of this cycle", <>The current cycle runs to its end on <b>{endDay}</b>; rewards are paid on <b>{payoutDay}</b>; <b>no new cycle starts</b>. The public page, nav link, post and banner switch to “closed” after the payout day. You can switch back to Running any time before the cycle ends.</>, "Close at end of cycle", "Lot Rewards will close at the end of this cycle");
  const keepRunning = () =>
    move("running", d?.state === "closed" ? "Start a new Lot Rewards cycle" : "Keep Lot Rewards running", d?.state === "closed" ? <>A fresh 21-day cycle starts at the next 00:00 server time with the same frozen rules: new enrolment, fresh pool. No e-mail is sent.</> : <>The scheduled close is cancelled: cycles keep rolling over by themselves every 21 days.</>, d?.state === "closed" ? "Start new cycle" : "Keep running", d?.state === "closed" ? "A new cycle starts at the next 00:00 server time" : "Lot Rewards keeps running");
  const closeNow = () =>
    move("closed_now", "Close Lot Rewards now", <>Counting <b>freezes at the moment you confirm</b> (server time is recorded). Tiers already reached are paid at the next payout run; no new enrolments; the public page, post and banner switch to “closed” immediately. The published rules allow this: <i>{EARLY_CLOSE_CLAUSE}</i></>, "Close now", "Lot Rewards closed; reached tiers are paid at the next payout run");
  const clearPause = () =>
    act.ask({
      title: "Clear the PAUSE",
      description: <>The runner stopped itself: <b>{st.pausedReason || "no reason recorded"}</b>. No money moves while the PAUSE is present. Clearing it tells the runner to remove its PAUSE on its next run (00:30 server time) and continue: counting, prompts and, if a payout was due, the payout — with its double-run match, tripwire and cap again. Write down what was checked.</>,
      confirmLabel: "Clear PAUSE",
      confirmVariant: "ember",
      note: "required",
      run: (note: string) => mkSend("lot-rewards/pause", { reason: note }, "PUT"),
      success: "PAUSE will be cleared by the runner on its next run",
      onDone: reload,
    });

  const cols: Column<LotRewards["history"][number]>[] = [
    { key: "n", header: "Cycle", cell: (r) => <span className="font-mono text-[12px]">#{r.n}</span> },
    { key: "d", header: "Dates", cell: (r) => <span className="text-[12px] text-fg-2">{day(r.startsAt)} → {day(r.endsAt)}</span> },
    { key: "r", header: "Rules", cell: (r) => <span className="font-mono text-[11.5px] text-fg-3">{r.rulesVersion}</span> },
    { key: "e", header: "Enrolled", align: "right", cell: (r) => <span className="k-num">{int(r.enrolled)}</span> },
    { key: "c", header: "Completers", align: "right", cell: (r) => <span className="k-num">{int(r.completers)}</span> },
    { key: "p", header: "Paid", align: "right", cell: (r) => <span className="k-num">{usd(r.paidUsd)}</span> },
    { key: "f", header: "Fee revenue", align: "right", cell: (r) => <span className="k-num text-fg-2">{usd(r.revenueFeeUsd)}</span> },
    { key: "k", header: "Realised cover", align: "right", cell: (r) => <span className="k-num">{cover(r.realisedCover)}</span> },
  ];

  return (
    <div className="pb-16">
      <PageHeader
        title="Lot Rewards"
        subtitle="Clients who close enough qualifying lots in a 21-day cycle receive a fixed wallet credit for the highest tier they reach. Cycles roll over by themselves while the switch is on."
        actions={
          <Button variant="surface" size="lg" onClick={reload}>
            <RefreshCw /> Refresh
          </Button>
        }
      />
      {error ? (
        <MkError error={error} onRetry={reload} />
      ) : !d ? (
        <TableSkeleton />
      ) : (
        <div className={loading ? "opacity-90" : undefined}>
          {st.paused && (
            <Card className="mb-4 border-down/40 bg-down/[0.06] px-5 py-4 sm:px-6">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div className="flex items-start gap-3">
                  <PauseCircle className="mt-0.5 size-5 shrink-0 text-down" />
                  <div>
                    <div className="text-[14px] font-semibold text-down">PAUSED — the runner stopped itself. No money moves while this is present.</div>
                    <div className="mt-1 text-[13px] text-fg-2">Reason: {st.pausedReason || "not recorded"}</div>
                    <div className="mt-1 text-[12px] text-fg-3">
                      {pauseClearPending ? <>Clear requested {when(d.pauseClearedAt!)} by {d.pauseClearedBy}; the runner removes the PAUSE on its next run (00:30 server time).</> : <>Clearing it here is audited; the runner continues on its next run and catches up what it missed.</>}
                    </div>
                  </div>
                </div>
                {perms.write && !pauseClearPending && (
                  <Button variant="ember" onClick={clearPause}>
                    Clear PAUSE
                  </Button>
                )}
              </div>
            </Card>
          )}
          {!st.paused && (stale || st.lastError) && (
            <Card className="mb-4 border-warn/40 bg-warn/[0.06] px-5 py-3 sm:px-6">
              <div className="flex items-start gap-3 text-[13px]">
                <AlertTriangle className="mt-0.5 size-4 shrink-0 text-warn" />
                <div>
                  {stale && <div className="font-medium text-warn">No successful run in the last {STALE_HOURS} hours{st.lastSuccessfulRun ? ` (last ${when(st.lastSuccessfulRun)})` : " (none reported yet)"}.</div>}
                  {st.lastError && <div className="text-fg-2">Last error{st.lastErrorAt ? ` ${when(st.lastErrorAt)}` : ""}: {st.lastError}. The next run catches up by itself (enrolment, prompts, payout, website check are idempotent).</div>}
                </div>
              </div>
            </Card>
          )}
          {!!st.warnings?.length && (
            <Card className="mb-4 border-warn/40 bg-warn/[0.06] px-5 py-3 sm:px-6">
              <ul className="list-disc pl-5 text-[13px] text-fg-2">
                {st.warnings.map((w) => (
                  <li key={w}>{w}</li>
                ))}
              </ul>
            </Card>
          )}

          <Card className="px-5 py-5 sm:px-6">
            <div className="flex flex-wrap items-start justify-between gap-4">
              <div>
                <div className="flex flex-wrap items-center gap-3">
                  <span className="text-[16px] font-semibold">Lot Rewards</span>
                  <Chip tone={STATE[d.state].tone}>● {STATE[d.state].label}</Chip>
                  <Chip tone={st.paused ? "down" : stale ? "warn" : "neutral"}>
                    Last run {st.lastSuccessfulRun ? when(st.lastSuccessfulRun) : "—"}
                  </Chip>
                </div>
                <div className="mt-2 text-[13px] text-fg-2">
                  Cycle {n} · {day(cy.start)} – {day(cy.end)} · day {st.day ?? "—"} of 21 ·{" "}
                  <span className="font-mono text-[12px]">
                    Rules {cy.rulesVersion ?? "—"} · config {st.configHash ?? "—"} · terms {st.termsVersion ?? "—"} · cycle {n}
                  </span>
                </div>
                <div className="mt-1 text-[12.5px] text-fg-3">
                  {d.state === "running" && <>Next payout {payoutDay} · next cycle starts {st.nextCycleStart ? day(st.nextCycleStart) : payoutDay} automatically</>}
                  {d.state === "closing" && <>Current cycle ends {endDay}; rewards are paid {payoutDay}; no new cycle starts</>}
                  {d.state === "closed_now" && <>Counting froze {d.closedNowAt ? when(d.closedNowAt) : "—"}; reached tiers are paid at the next payout run</>}
                  {d.state === "closed" && <>Nothing runs. Switching to Running starts a fresh cycle at the next 00:00 server time.</>}
                  {" · "}changed {when(d.changedAt)} by {d.changedBy}
                  {st.updatedAt && <> · status from the runner {when(st.updatedAt)}</>}
                  {st.websiteCheck && <> · ezymex.com check {st.websiteCheck.ok ? "ok" : `FAILED: ${st.websiteCheck.detail ?? ""}`}{st.websiteCheck.checkedAt ? ` (${when(st.websiteCheck.checkedAt)})` : ""}</>}
                </div>
              </div>
              {perms.write ? (
                <div className="flex flex-wrap gap-2">
                  {d.state === "running" && (
                    <>
                      <Button variant="surface" onClick={closeAtEnd}>
                        <CalendarClock /> Close at end of cycle
                      </Button>
                      <Button variant="down-outline" onClick={closeNow} disabled={!cy.allowEarlyClose} title={cy.allowEarlyClose ? undefined : "The published rules of this cycle have no early-termination clause. Available from the next cycle."}>
                        <Power /> Close now
                      </Button>
                    </>
                  )}
                  {d.state === "closing" && (
                    <Button variant="ember" onClick={keepRunning}>
                      <Power /> Keep running
                    </Button>
                  )}
                  {d.state === "closed" && (
                    <Button variant="ember" onClick={keepRunning}>
                      <Power /> Start new cycle
                    </Button>
                  )}
                  <Button variant="surface" onClick={() => window.open("https://ezymex.com/lot-rewards", "_blank", "noopener")}>
                    View rules
                  </Button>
                </div>
              ) : (
                <ReadOnlyNote what="Lot Rewards" />
              )}
            </div>
            {d.state === "running" && !cy.allowEarlyClose && (
              <p className="mt-4 text-[12px] text-fg-3">
                “Close now” is not available in this cycle: its published rules carry no early-termination clause. The clause is part of the rules from the next cycle on, so the button works from then.
              </p>
            )}
          </Card>

          <div className="mt-4 grid grid-cols-2 gap-4 xl:grid-cols-4">
            <KpiCard label="Enrolled" icon={<Users />} value={<span className="k-num">{int(st.enrolled)}</span>} chip={`${int(st.active)} active (≥ 1 qualifying trade)`} />
            <KpiCard label="Completers so far" icon={<Flag />} value={<span className="k-num">{int(st.completers)}</span>} chip="highest tier reached counts" delay={0.04} />
            <KpiCard label="Pool used" icon={<CircleDollarSign />} value={<span className="k-num">{usd(st.poolUsed ?? 0)}</span>} chip={`of ${usd(st.poolCap ?? 0)}`} delay={0.08} />
            <KpiCard
              label={st.realisedCover !== null && st.realisedCover !== undefined ? "Realised cover (this cycle)" : "Realised cover (last cycle)"}
              icon={<CalendarClock />}
              value={<span className="k-num">{cover(st.realisedCover ?? st.realisedCoverLastCycle)}</span>}
              chip={st.tripwire?.result ? `tripwire ${st.tripwire.result}: rewards ${usd(st.tripwire.rewardsUsd)} vs fee revenue ${usd(st.tripwire.feeRevenueUsd)} (max ${Math.round((st.tripwire.maxShare ?? 0.6) * 100)}%)` : "fee revenue ÷ rewards paid"}
              chipTone={st.tripwire?.result === "refused" ? "down" : "neutral"}
              delay={0.12}
            />
          </div>

          {st.ownerPnl && <OwnerPnlPanel p={st.ownerPnl} history={d.history} />}
          <ExposureWatch rows={st.exposureWatch ?? []} />

          <Card className="mt-4 px-4 py-5 sm:px-6">
            <div className="mb-3 text-[14px] font-semibold">Cycle history</div>
            <DataTable columns={cols} rows={d.history.slice((page - 1) * 25, page * 25)} dense rowKey={(r) => String(r.n)} empty={<div className="py-8 text-center text-[12.5px] text-fg-3">No closed cycle yet. Cycle {n} closes on {endDay}.</div>} />
            <Pager page={page} perPage={25} total={d.history.length} onPage={setPage} />
          </Card>
        </div>
      )}
      {act.node}
    </div>
  );
}
