"use client";

import * as React from "react";
import { AlertTriangle, CalendarClock, CircleDollarSign, Flag, PauseCircle, Power, RefreshCw, Users } from "lucide-react";
import { Button, Card, Chip, DataTable, KpiCard, PageHeader, type Column } from "@ezymex/ui";
import { Pager, TableSkeleton, useApi, when } from "@/components/live/kit";
import { M, mkSend } from "./api";
import { MkError, ReadOnlyNote, int, usd, useAction, usePerms } from "./kit";

/* The owner's switch for Lot Rewards (services/growth: lot_rewards). The qualifying rules are frozen per cycle in the
 * runner; this page only moves the state, clears a PAUSE, and shows what the runner reports after every run. */

export type LotRewardsState = "running" | "closing" | "closed_now" | "closed";
export type LotRewards = {
  state: LotRewardsState;
  changedAt: string;
  changedBy: string;
  closedNowAt: string | null;
  pauseClearedAt: string | null;
  pauseClearedBy: string | null;
  cycle: { n?: number; start?: string; end?: string; rulesVersion?: string; allowEarlyClose?: boolean };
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
