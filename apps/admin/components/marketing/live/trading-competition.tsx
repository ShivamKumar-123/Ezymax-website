"use client";

import * as React from "react";
import { AlertTriangle, CalendarClock, CircleDollarSign, Flag, PackageCheck, PauseCircle, Power, RefreshCw, Save, Trophy, Users } from "lucide-react";
import { Button, Card, Chip, DataTable, KpiCard, PageHeader, type ChipTone, type Column } from "@ezymex/ui";
import { Pager, TableSkeleton, useApi, when } from "@/components/live/kit";
import { M, mkSend } from "./api";
import { MkError, NumF, ReadOnlyNote, SelectF, TextF, int, num, usd, useAction, usePerms } from "./kit";

/* The owner's switch, prize table and cover gate for the Trading Competition (services/growth: competition). The
 * ranking rules are frozen per window in the runner; this page moves the state, edits the prize table (names,
 * costs, images), clears a PAUSE, marks physical prizes dispatched and shows what the runner reports after every
 * run. Physical prizes are never auto-fulfilled. The book's trading P&L is never part of these numbers. */

export type CompetitionState = "running" | "closing" | "closed_now" | "closed";
export type Gate = "open" | "cash" | "rolled" | "n/a";
export type Tone = "ok" | "amber" | "red" | "n/a";
export type PrizeIcon = "bike" | "ship" | "car" | "laptop" | "gamepad" | "plane" | "beach" | "gift";

export type TierStatus = {
  depositUsd: number;
  entrants: number;
  qualified: number;
  feeRevenueUsd: number;
  commissionUsd: number;
  markupUsd: number;
  prizeCostUsd: number | null;
  prizeCostKnown: boolean;
  cover: number | null;
  coverTone: Tone;
  gate: Gate;
  cashPoolUsd: number;
  minEntrants: number;
};
export type LeaderRow = { rank: number; name: string; lots: number };
export type Prize = { id?: number; depositTier: number; positionFrom: number; positionTo: number; name: string; prizeCostUsd: number | null; image: string | null; icon: PrizeIcon | null };
export type Winner = {
  n: number;
  depositTier: number;
  position: number;
  userId: number;
  pseudonym: string;
  lots: number;
  prizeName: string | null;
  awardKind: "prize" | "cash" | "rolled";
  cashUsd: number;
  dispatchStatus: "pending" | "dispatched" | "n/a";
  dispatchedAt: string | null;
  dispatchedBy: string | null;
  note: string | null;
};
export type WindowRow = { n: number; startsAt: string; endsAt: string; rulesVersion: string; entrants: number; qualified: number; paidCashUsd: number; revenueFeeUsd: number | null; prizeCostUsd: number | null; closedAt: string; note: string | null };

export type Competition = {
  state: CompetitionState;
  changedAt: string;
  changedBy: string;
  closedNowAt: string | null;
  pauseClearedAt: string | null;
  pauseClearedBy: string | null;
  window: { n?: number; start?: string; end?: string; rulesVersion?: string; allowEarlyClose?: boolean };
  status: {
    day?: number;
    endDay?: number;
    entrants?: number;
    qualified?: number;
    tiers?: TierStatus[];
    paused?: boolean;
    pausedReason?: string | null;
    lastSuccessfulRun?: string | null;
    lastError?: string | null;
    lastErrorAt?: string | null;
    warnings?: string[];
    configHash?: string;
    termsVersion?: string;
    leaderboard?: Record<string, LeaderRow[]>;
    websiteCheck?: { ok?: boolean; checkedAt?: string; detail?: string } | null;
    updatedAt?: string;
  };
  prizes: Prize[];
  winners: Winner[];
  history: WindowRow[];
  updatedAt?: string;
};

const STATE: Record<CompetitionState, { label: string; tone: ChipTone }> = {
  running: { label: "Running", tone: "up" },
  closing: { label: "Closing at end of window", tone: "warn" },
  closed_now: { label: "Closed now — settling reached positions", tone: "warn" },
  closed: { label: "Closed", tone: "neutral" },
};
const GATE: Record<Gate, { label: string; tone: ChipTone }> = {
  open: { label: "Prizes in full", tone: "up" },
  cash: { label: "Cash alternative", tone: "warn" },
  rolled: { label: "Rolled to next window", tone: "neutral" },
  "n/a": { label: "Not computed yet", tone: "neutral" },
};
const ICONS: { value: PrizeIcon; label: string }[] = [
  { value: "bike", label: "Motorbike" },
  { value: "ship", label: "Cruise / ship" },
  { value: "car", label: "Car" },
  { value: "laptop", label: "Laptop" },
  { value: "gamepad", label: "Console" },
  { value: "plane", label: "Jet / flight" },
  { value: "beach", label: "Trip / beach" },
  { value: "gift", label: "Gift" },
];
const TIERS = [100, 300, 1000] as const;
const STALE_HOURS = 26;
const RULES_URL = "https://ezymex.com/trading-competition/rules";

const day = (iso?: string | null) => (iso ? when(iso).slice(0, 11) : "—");
const hoursSince = (iso?: string | null) => (iso ? (Date.now() - new Date(iso).getTime()) / 3_600_000 : null);
const cover = (v: number | null | undefined) => (v === null || v === undefined ? "—" : `${v.toFixed(2)}×`);
const tierLabel = (t: number) => `$${t.toLocaleString("en-US")}`;
const position = (from: number, to: number) => (from === to ? ordinal(from) : `${ordinal(from)}–${ordinal(to)}`);
function ordinal(n: number) {
  const s = ["th", "st", "nd", "rd"] as const;
  const v = n % 100;
  return `${n}${s[(v - 20) % 10] ?? s[v] ?? s[0]}`;
}
const toneClass = (t: Tone | undefined) => (t === "red" ? "text-down" : t === "amber" ? "text-warn" : "");

/* ------------------------------------------------------------------ cover gate */
function CoverGate({ tiers }: { tiers: TierStatus[] }) {
  return (
    <Card className="mt-4 px-5 py-5 sm:px-6">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="text-[14px] font-semibold">Cover gate · prizes are awarded in full only when a tier&apos;s fee revenue is ≥ 2.0× its prize cost</div>
        <div className="flex gap-2 text-[11px] text-fg-3"><span>■ measured</span><span>■ calculated</span></div>
      </div>
      {tiers.length === 0 ? (
        <p className="mt-3 text-[12.5px] text-fg-3">No run reported yet.</p>
      ) : (
        <div className="mt-3 overflow-x-auto">
          <table className="w-full text-[12.5px]">
            <thead className="text-left text-[11px] uppercase tracking-wide text-fg-3">
              <tr>
                <th className="py-1 pr-3">Tier</th>
                <th className="py-1 pr-3 text-right">Entrants</th>
                <th className="py-1 pr-3 text-right">Qualified (min 10)</th>
                <th className="py-1 pr-3 text-right">Fee revenue</th>
                <th className="py-1 pr-3 text-right">Prize cost</th>
                <th className="py-1 pr-3 text-right">Cover</th>
                <th className="py-1 pr-3">Gate</th>
                <th className="py-1 text-right">Cash pool</th>
              </tr>
            </thead>
            <tbody>
              {tiers.map((t) => (
                <tr key={t.depositUsd} className="border-t border-line/60">
                  <td className="py-1.5 pr-3 font-medium">Deposit {tierLabel(t.depositUsd)}</td>
                  <td className="k-num py-1.5 pr-3 text-right">{int(t.entrants)}</td>
                  <td className={`k-num py-1.5 pr-3 text-right ${t.qualified < t.minEntrants ? "text-warn" : ""}`}>{int(t.qualified)}</td>
                  <td className="k-num py-1.5 pr-3 text-right">
                    {usd(t.feeRevenueUsd)}
                    <span className="ml-1 text-[11px] text-fg-3">commission {usd(t.commissionUsd)} measured + markup {usd(t.markupUsd)} calculated</span>
                  </td>
                  <td className="k-num py-1.5 pr-3 text-right">{t.prizeCostKnown ? usd(t.prizeCostUsd) : <span className="text-fg-3">not set — cash alternative only</span>}</td>
                  <td className={`k-num py-1.5 pr-3 text-right ${toneClass(t.coverTone)}`}>{t.prizeCostKnown ? cover(t.cover) : "—"}</td>
                  <td className="py-1.5 pr-3">
                    <Chip size="sm" dot tone={GATE[t.gate]?.tone ?? "neutral"}>
                      {GATE[t.gate]?.label ?? t.gate}
                    </Chip>
                  </td>
                  <td className="k-num py-1.5 text-right">{t.gate === "cash" ? usd(t.cashPoolUsd) : "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <p className="mt-3 text-[12px] text-fg-3">
        Cover = the tier&apos;s fee revenue over the window ÷ its total prize cost · amber &lt; 2.5× · red &lt; 2.0× (= the published cash alternative: each winning position receives position share × 25% × the tier&apos;s fee revenue; shares 1st 60%, 2nd 20%, 3rd 10%, 4th–10th split 10%). Fewer than 10 qualified entrants: the tier&apos;s prizes roll to the next window. A tier without a prize cost on file is treated as cash alternative only.
      </p>
      <p className="mt-2 text-[11.5px] text-fg-3">Trading P&amp;L of the book is not part of these numbers.</p>
    </Card>
  );
}

/* ------------------------------------------------------------------ prize table editor */
type Draft = { key: string; depositTier: string; positionFrom: string; positionTo: string; name: string; prizeCostUsd: string; image: string; icon: PrizeIcon };

const toDraft = (p: Prize, i: number): Draft => ({ key: `${p.id ?? "n"}-${i}`, depositTier: String(p.depositTier), positionFrom: String(p.positionFrom), positionTo: String(p.positionTo), name: p.name, prizeCostUsd: p.prizeCostUsd === null ? "" : String(p.prizeCostUsd), image: p.image ?? "", icon: p.icon ?? "gift" });

function validate(rows: Draft[]): string | null {
  for (const r of rows) {
    const tier = Number(r.depositTier);
    const from = Number(r.positionFrom);
    const to = Number(r.positionTo);
    if (!TIERS.includes(tier as (typeof TIERS)[number])) return "Deposit tier must be 100, 300 or 1,000.";
    if (!Number.isInteger(from) || from < 1 || !Number.isInteger(to) || to < from || to > 100) return `Positions must be whole numbers, 1 to 100, from ≤ to (${r.name || "unnamed row"}).`;
    if (!r.name.trim() || r.name.trim().length > 120) return "Every prize needs a name (up to 120 characters).";
    if (r.prizeCostUsd.trim() !== "" && !(Number.isFinite(Number(r.prizeCostUsd)) && Number(r.prizeCostUsd) >= 0)) return `Prize cost must be a number ≥ 0 or empty (${r.name}).`;
    if (r.image.trim() !== "" && !/^\/images\/competition\/[A-Za-z0-9._\-\/]+\.(png|jpg|jpeg|webp|svg)$/.test(r.image.trim())) return `Image path must be under /images/competition/ (${r.name}).`;
  }
  const seen = new Set<string>();
  for (const r of rows) {
    const k = `${r.depositTier}:${r.positionFrom}`;
    if (seen.has(k)) return `Two rows start at the same position in the ${tierLabel(Number(r.depositTier))} tier.`;
    seen.add(k);
  }
  return null;
}

function PrizeEditor({ prizes, canWrite, onSaved }: { prizes: Prize[]; canWrite: boolean; onSaved: () => void }) {
  const act = useAction();
  const [rows, setRows] = React.useState<Draft[]>(() => prizes.map(toDraft));
  const [dirty, setDirty] = React.useState(false);
  React.useEffect(() => {
    if (!dirty) setRows(prizes.map(toDraft));
  }, [prizes, dirty]);
  const edit = (i: number, patch: Partial<Draft>) => {
    setDirty(true);
    setRows((rs) => rs.map((r, j) => (j === i ? { ...r, ...patch } : r)));
  };
  const add = () => {
    setDirty(true);
    setRows((rs) => [...rs, { key: `new-${Date.now()}-${rs.length}`, depositTier: "100", positionFrom: "1", positionTo: "1", name: "", prizeCostUsd: "", image: "", icon: "gift" }]);
  };
  const remove = (i: number) => {
    setDirty(true);
    setRows((rs) => rs.filter((_, j) => j !== i));
  };
  const problem = validate(rows);
  const save = () =>
    act.ask({
      title: "Save the prize table",
      description: <>The whole table is replaced: {rows.length} row{rows.length === 1 ? "" : "s"} across the three deposit tiers. Names show on ezymex.com immediately (the homepage reads the public status); costs never leave the Back Office. A tier without a cost on file is treated as <b>cash alternative only</b> by the cover gate, so nothing physical is promised without a cost.</>,
      confirmLabel: "Save prize table",
      confirmVariant: "ember",
      note: "required",
      run: (note: string) =>
        mkSend("competition/prizes", {
          reason: note,
          prizes: rows.map((r) => ({ depositTier: Number(r.depositTier), positionFrom: Number(r.positionFrom), positionTo: Number(r.positionTo), name: r.name.trim(), prizeCostUsd: r.prizeCostUsd.trim() === "" ? null : Number(r.prizeCostUsd), image: r.image.trim() === "" ? null : r.image.trim(), icon: r.icon })),
        }, "PUT"),
      success: "Prize table saved",
      onDone: () => {
        setDirty(false);
        onSaved();
      },
    });
  const byTier = (t: number) => rows.map((r, i) => ({ r, i })).filter(({ r }) => Number(r.depositTier) === t).sort((a, b) => Number(a.r.positionFrom) - Number(b.r.positionFrom));
  return (
    <Card className="mt-4 px-5 py-5 sm:px-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <div className="text-[14px] font-semibold">Prize table</div>
          <div className="mt-0.5 text-[12.5px] text-fg-2">Name and position per deposit tier (shown on ezymex.com), cost (Back Office only: the cover gate&apos;s input), optional image path under /images/competition/ and the icon shown when there is no image.</div>
        </div>
        {canWrite ? (
          <div className="flex gap-2">
            <Button variant="surface" onClick={add}>
              Add row
            </Button>
            <Button variant="ember" onClick={save} disabled={!dirty || !!problem} title={problem ?? undefined}>
              <Save /> Save prize table
            </Button>
          </div>
        ) : (
          <ReadOnlyNote what="edit prizes" />
        )}
      </div>
      {problem && dirty && <p className="mt-2 text-[12px] text-down">{problem}</p>}
      {rows.length === 0 && <p className="mt-3 text-[12.5px] text-fg-3">No prizes on file. The homepage shows the tiers without prizes until a table is saved.</p>}
      {TIERS.map((t) =>
        byTier(t).length === 0 ? null : (
          <div key={t} className="mt-4">
            <div className="mb-2 text-[12px] font-medium uppercase tracking-wide text-fg-3">Deposit {tierLabel(t)}</div>
            <div className="space-y-3">
              {byTier(t).map(({ r, i }) => (
                <div key={r.key} className="grid grid-cols-2 gap-3 rounded-[14px] border border-line/70 p-3 md:grid-cols-4 xl:grid-cols-8">
                  <SelectF<"100" | "300" | "1000"> label="Tier" value={r.depositTier as "100" | "300" | "1000"} onChange={(v) => edit(i, { depositTier: v })} options={[{ value: "100", label: "$100" }, { value: "300", label: "$300" }, { value: "1000", label: "$1,000" }]} />
                  <NumF label="From position" value={r.positionFrom} onChange={(v) => edit(i, { positionFrom: v })} step={1} disabled={!canWrite} />
                  <NumF label="To position" value={r.positionTo} onChange={(v) => edit(i, { positionTo: v })} step={1} disabled={!canWrite} />
                  <TextF label="Prize name" value={r.name} onChange={(v) => edit(i, { name: v })} maxLength={120} disabled={!canWrite} className="md:col-span-2" />
                  <NumF label="Cost" value={r.prizeCostUsd} onChange={(v) => edit(i, { prizeCostUsd: v })} prefix="$" hint={r.prizeCostUsd.trim() === "" ? "empty = cash only" : undefined} disabled={!canWrite} />
                  <TextF label="Image path" value={r.image} onChange={(v) => edit(i, { image: v })} placeholder="/images/competition/…" mono disabled={!canWrite} />
                  <div className="flex items-end gap-2">
                    <SelectF<PrizeIcon> label="Icon" value={r.icon} onChange={(v) => edit(i, { icon: v })} options={ICONS} className="min-w-0 flex-1" />
                    {canWrite && (
                      <Button variant="ghost" size="sm" onClick={() => remove(i)} aria-label={`Remove ${r.name || "row"}`}>
                        Remove
                      </Button>
                    )}
                  </div>
                  <div className="col-span-full text-[11.5px] text-fg-3">
                    {position(Number(r.positionFrom) || 1, Number(r.positionTo) || Number(r.positionFrom) || 1)} · {r.name.trim() || "unnamed"} · {r.prizeCostUsd.trim() === "" ? "no cost on file — cash alternative only" : `cost ${usd(Number(r.prizeCostUsd))}`}
                  </div>
                </div>
              ))}
            </div>
          </div>
        ),
      )}
      {act.node}
    </Card>
  );
}

/* ------------------------------------------------------------------ winners */
function Winners({ winners, canWrite, onDone }: { winners: Winner[]; canWrite: boolean; onDone: () => void }) {
  const act = useAction();
  const [page, setPage] = React.useState(1);
  const dispatch = (w: Winner) =>
    act.ask({
      title: `Mark dispatched: ${w.prizeName ?? "prize"}`,
      description: <>Window {w.n} · deposit {tierLabel(w.depositTier)} · {ordinal(w.position)} place · {w.pseudonym}. Write down the courier, tracking reference or hand-over details; the client&apos;s id is in the audit log, never on the public site.</>,
      confirmLabel: "Mark dispatched",
      confirmVariant: "ember",
      note: "required",
      noteLabel: "Dispatch note",
      run: (note: string) => mkSend(`competition/winners/${w.n}/${w.depositTier}/${w.position}/dispatch`, { note }),
      success: "Marked dispatched",
      onDone,
    });
  const cols: Column<Winner>[] = [
    { key: "n", header: "Window", cell: (r) => <span className="font-mono text-[12px]">#{r.n}</span> },
    { key: "t", header: "Tier", cell: (r) => <span className="text-[12.5px]">{tierLabel(r.depositTier)}</span> },
    { key: "p", header: "Position", cell: (r) => <span className="text-[12.5px]">{ordinal(r.position)}</span> },
    { key: "w", header: "Client", cell: (r) => <span className="text-[12.5px]">{r.pseudonym} <span className="font-mono text-[11px] text-fg-3">#{r.userId}</span></span> },
    { key: "l", header: "Lots", align: "right", cell: (r) => <span className="k-num">{num(r.lots)}</span> },
    { key: "z", header: "Prize", cell: (r) => <span className="text-[12.5px]">{r.prizeName ?? "—"}</span> },
    { key: "k", header: "Award", cell: (r) => <Chip size="sm" tone={r.awardKind === "prize" ? "gold" : r.awardKind === "cash" ? "up" : "neutral"}>{r.awardKind === "prize" ? "Physical prize" : r.awardKind === "cash" ? "Cash alternative" : "Rolled"}</Chip> },
    { key: "c", header: "Cash", align: "right", cell: (r) => <span className="k-num">{r.awardKind === "cash" ? usd(r.cashUsd) : "—"}</span> },
    {
      key: "d",
      header: "Dispatch",
      cell: (r) =>
        r.awardKind !== "prize" ? (
          <span className="text-fg-3">—</span>
        ) : r.dispatchStatus === "dispatched" ? (
          <span className="text-[12px] text-up">Dispatched {r.dispatchedAt ? when(r.dispatchedAt) : ""}{r.dispatchedBy ? ` by ${r.dispatchedBy}` : ""}</span>
        ) : canWrite ? (
          <Button variant="surface" size="sm" onClick={() => dispatch(r)}>
            <PackageCheck /> Mark dispatched
          </Button>
        ) : (
          <Chip size="sm" tone="warn">Pending</Chip>
        ),
    },
  ];
  return (
    <Card className="mt-4 px-4 py-5 sm:px-6">
      <div className="mb-3 text-[14px] font-semibold">Winners</div>
      <p className="mb-3 text-[12.5px] text-fg-2">Written by the runner at every window close. Physical prizes are never auto-fulfilled: mark each one dispatched here (audited). Cash alternatives are credited by the runner with an idempotent wallet key.</p>
      <DataTable columns={cols} rows={winners.slice((page - 1) * 25, page * 25)} dense rowKey={(r) => `${r.n}-${r.depositTier}-${r.position}`} empty={<div className="py-8 text-center text-[12.5px] text-fg-3">No window closed yet.</div>} />
      <Pager page={page} perPage={25} total={winners.length} onPage={setPage} />
      {act.node}
    </Card>
  );
}

/* ------------------------------------------------------------------ leaderboard preview */
function Leaderboard({ board }: { board: Record<string, LeaderRow[]> }) {
  return (
    <Card className="mt-4 px-5 py-5 sm:px-6">
      <div className="text-[14px] font-semibold">Leaderboard preview <span className="text-[12px] font-normal text-fg-3">(anonymised, as published: top 10 per tier)</span></div>
      <div className="mt-3 grid gap-4 md:grid-cols-3">
        {TIERS.map((t) => {
          const rows = board[String(t)] ?? [];
          return (
            <div key={t}>
              <div className="mb-1.5 text-[12px] font-medium uppercase tracking-wide text-fg-3">Deposit {tierLabel(t)}</div>
              {rows.length === 0 ? (
                <p className="text-[12.5px] text-fg-3">No qualified entrant yet.</p>
              ) : (
                <ol className="text-[12.5px]">
                  {rows.slice(0, 10).map((r) => (
                    <li key={r.rank} className="flex items-baseline justify-between border-t border-line/60 py-1"><span>{ordinal(r.rank)} · {r.name}</span><span className="k-num">{num(r.lots)} lots</span></li>
                  ))}
                </ol>
              )}
            </div>
          );
        })}
      </div>
    </Card>
  );
}

/* ------------------------------------------------------------------ the page */
export function LiveTradingCompetition() {
  const perms = usePerms();
  const act = useAction();
  const { data, error, loading, reload } = useApi<Competition>(M("competition"), { refreshMs: 30_000 });
  const [page, setPage] = React.useState(1);
  const d = data;
  const st = d?.status ?? {};
  const w = d?.window ?? {};
  const n = w.n ?? "—";
  const endDay = w.end ? day(w.end) : "—";
  const ageH = hoursSince(st.lastSuccessfulRun);
  const stale = ageH !== null ? ageH > STALE_HOURS : !st.lastSuccessfulRun;
  const pauseClearPending = !!(st.paused && d?.pauseClearedAt && (!st.updatedAt || new Date(d.pauseClearedAt) > new Date(st.updatedAt)));
  const lastCash = d?.history?.[0]?.paidCashUsd ?? null;

  const move = (state: CompetitionState, title: string, description: React.ReactNode, confirmLabel: string, success: string) =>
    act.ask({
      title,
      description,
      confirmLabel,
      confirmVariant: state === "running" ? "ember" : "surface",
      note: "required",
      run: (note: string) => mkSend("competition/state", { state, reason: note }, "PUT"),
      success,
      onDone: reload,
    });
  const closeAtEnd = () => move("closing", "Close the Trading Competition at the end of this window", <>The current window runs to its end on <b>{endDay}</b>; positions are settled the day after; <b>no new window starts</b>. The homepage section, nav link and rules page switch to “closed” after settlement. You can switch back to Running any time before the window ends.</>, "Close at end of window", "The competition will close at the end of this window");
  const keepRunning = () =>
    move("running", d?.state === "closed" ? "Start a new competition window" : "Keep the competition running", d?.state === "closed" ? <>A fresh 30-day window starts at the next 00:00 server time with the same frozen rules: new entrants (first-time deposits from then on), fresh ranking, fresh wallet keys. No e-mail is sent.</> : <>The scheduled close is cancelled: windows keep rolling over by themselves every 30 days.</>, d?.state === "closed" ? "Start new window" : "Keep running", d?.state === "closed" ? "A new window starts at the next 00:00 server time" : "The competition keeps running");
  const closeNow = () =>
    move("closed_now", "Close the competition now", <>Ranking <b>freezes at the moment you confirm</b> (server time is recorded). Positions reached are settled at the next run under the cover gate; no new entrants; the public pages switch to “closed” immediately. The published rules allow this (early-termination clause).</>, "Close now", "Competition closed; positions are settled at the next run");
  const clearPause = () =>
    act.ask({
      title: "Clear the PAUSE",
      description: <>The runner stopped itself: <b>{st.pausedReason || "no reason recorded"}</b>. No money moves and no winner is written while the PAUSE is present. Clearing it tells the runner to remove its PAUSE on its next run (00:35 server time) and continue — including the double-run match and the cover gate again. Write down what was checked.</>,
      confirmLabel: "Clear PAUSE",
      confirmVariant: "ember",
      note: "required",
      run: (note: string) => mkSend("competition/pause", { reason: note }, "PUT"),
      success: "PAUSE will be cleared by the runner on its next run",
      onDone: reload,
    });

  const cols: Column<WindowRow>[] = [
    { key: "n", header: "Window", cell: (r) => <span className="font-mono text-[12px]">#{r.n}</span> },
    { key: "d", header: "Dates", cell: (r) => <span className="text-[12px] text-fg-2">{day(r.startsAt)} → {day(r.endsAt)}</span> },
    { key: "r", header: "Rules", cell: (r) => <span className="font-mono text-[11.5px] text-fg-3">{r.rulesVersion}</span> },
    { key: "e", header: "Entrants", align: "right", cell: (r) => <span className="k-num">{int(r.entrants)}</span> },
    { key: "q", header: "Qualified", align: "right", cell: (r) => <span className="k-num">{int(r.qualified)}</span> },
    { key: "c", header: "Cash paid", align: "right", cell: (r) => <span className="k-num">{usd(r.paidCashUsd)}</span> },
    { key: "f", header: "Fee revenue", align: "right", cell: (r) => <span className="k-num text-fg-2">{usd(r.revenueFeeUsd)}</span> },
    { key: "p", header: "Prize cost", align: "right", cell: (r) => <span className="k-num text-fg-2">{usd(r.prizeCostUsd)}</span> },
    { key: "x", header: "Note", cell: (r) => <span className="text-[12px] text-fg-3">{r.note ?? ""}</span> },
  ];

  return (
    <div className="pb-16">
      <PageHeader
        title="Trading Competition"
        subtitle="Entry by first-time deposit tier ($100 / $300 / $1,000), ranked by qualifying lots over a 30-day window, prizes by position. Prizes are awarded in full only when the tier's fee revenue covers their cost 2.0×; otherwise the published cash alternative applies. Windows roll over while the switch is on."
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
                    <div className="text-[14px] font-semibold text-down">PAUSED — the runner stopped itself. No money moves and no winner is written while this is present.</div>
                    <div className="mt-1 text-[13px] text-fg-2">Reason: {st.pausedReason || "not recorded"}</div>
                    <div className="mt-1 text-[12px] text-fg-3">
                      {pauseClearPending ? <>Clear requested {when(d.pauseClearedAt!)} by {d.pauseClearedBy}; the runner removes the PAUSE on its next run (00:35 server time).</> : <>Clearing it here is audited; the runner continues on its next run and catches up what it missed.</>}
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
                  {st.lastError && <div className="text-fg-2">Last error{st.lastErrorAt ? ` ${when(st.lastErrorAt)}` : ""}: {st.lastError}. The next run catches up by itself (entry detection, ranking, notices, settlement and the website check are idempotent).</div>}
                </div>
              </div>
            </Card>
          )}
          {!!st.warnings?.length && (
            <Card className="mb-4 border-warn/40 bg-warn/[0.06] px-5 py-3 sm:px-6">
              <ul className="list-disc pl-5 text-[13px] text-fg-2">
                {st.warnings.map((x) => (
                  <li key={x}>{x}</li>
                ))}
              </ul>
            </Card>
          )}

          <Card className="px-5 py-5 sm:px-6">
            <div className="flex flex-wrap items-start justify-between gap-4">
              <div>
                <div className="flex flex-wrap items-center gap-3">
                  <span className="text-[16px] font-semibold">Trading Competition</span>
                  <Chip tone={STATE[d.state].tone}>● {STATE[d.state].label}</Chip>
                  <Chip tone={st.paused ? "down" : stale ? "warn" : "neutral"}>Last run {st.lastSuccessfulRun ? when(st.lastSuccessfulRun) : "—"}</Chip>
                </div>
                <div className="mt-2 text-[13px] text-fg-2">
                  Window {n} · {day(w.start)} – {day(w.end)} · day {st.day ?? "—"} of {st.endDay ?? 30} ·{" "}
                  <span className="font-mono text-[12px]">
                    Rules {w.rulesVersion ?? "—"} · config {st.configHash ?? "—"} · terms {st.termsVersion ?? "—"}
                  </span>
                </div>
                <div className="mt-1 text-[12.5px] text-fg-3">
                  {d.state === "running" && <>Settlement the day after {endDay}; the next window starts the same day automatically</>}
                  {d.state === "closing" && <>Current window ends {endDay}; positions are settled the day after; no new window starts</>}
                  {d.state === "closed_now" && <>Ranking froze {d.closedNowAt ? when(d.closedNowAt) : "—"}; positions are settled at the next run</>}
                  {d.state === "closed" && <>Nothing runs. Switching to Running starts a fresh window at the next 00:00 server time.</>}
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
                        <CalendarClock /> Close at end of window
                      </Button>
                      <Button variant="down-outline" onClick={closeNow} disabled={!w.allowEarlyClose} title={w.allowEarlyClose ? undefined : "The published rules of this window have no early-termination clause."}>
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
                      <Power /> Start new window
                    </Button>
                  )}
                  <Button variant="surface" onClick={() => window.open(RULES_URL, "_blank", "noopener")}>
                    View rules
                  </Button>
                </div>
              ) : (
                <ReadOnlyNote what="change the competition" />
              )}
            </div>
          </Card>

          <div className="mt-4 grid grid-cols-2 gap-4 xl:grid-cols-4">
            <KpiCard label="Entrants" icon={<Users />} value={<span className="k-num">{int(st.entrants)}</span>} chip="first-time deposits in the window" />
            <KpiCard label="Qualified" icon={<Flag />} value={<span className="k-num">{int(st.qualified)}</span>} chip="≥ 1 qualifying trade" delay={0.04} />
            <KpiCard label="Cash paid (last window)" icon={<CircleDollarSign />} value={<span className="k-num">{usd(lastCash)}</span>} chip={d.history[0] ? `window #${d.history[0].n}` : "no window closed yet"} delay={0.08} />
            <KpiCard label="Prizes to dispatch" icon={<Trophy />} value={<span className="k-num">{int(d.winners.filter((x) => x.awardKind === "prize" && x.dispatchStatus === "pending").length)}</span>} chip="physical prizes pending" chipTone={d.winners.some((x) => x.awardKind === "prize" && x.dispatchStatus === "pending") ? "warn" : "neutral"} delay={0.12} />
          </div>

          <CoverGate tiers={st.tiers ?? []} />
          <PrizeEditor prizes={d.prizes} canWrite={perms.write} onSaved={reload} />
          <Winners winners={d.winners} canWrite={perms.write} onDone={reload} />
          <Leaderboard board={st.leaderboard ?? {}} />

          <Card className="mt-4 px-4 py-5 sm:px-6">
            <div className="mb-3 text-[14px] font-semibold">Window history</div>
            <DataTable columns={cols} rows={d.history.slice((page - 1) * 25, page * 25)} dense rowKey={(r) => String(r.n)} empty={<div className="py-8 text-center text-[12.5px] text-fg-3">No closed window yet. Window {n} closes on {endDay}.</div>} />
            <Pager page={page} perPage={25} total={d.history.length} onPage={setPage} />
          </Card>
        </div>
      )}
      {act.node}
    </div>
  );
}
