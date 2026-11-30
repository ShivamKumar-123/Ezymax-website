"use client";

import * as React from "react";
import { AlertTriangle, ArrowDown, ArrowUp, CalendarClock, CircleDollarSign, Flag, GripVertical, PackageCheck, PauseCircle, Power, RefreshCw, Save, ShieldAlert, Trophy, Upload, Users, X } from "lucide-react";
import { toast } from "sonner";
import { Button, Card, Chip, DataTable, KpiCard, PageHeader, type ChipTone, type Column } from "@ezymex/ui";
import { TableSkeleton, useApi, when } from "@/components/live/kit";
import { M, errText, mkSend, mkUpload } from "./api";
import { MkError, NumF, ReadOnlyNote, SelectF, TextF, ToggleRow, int, num, usd, useAction, usePerms } from "./kit";

/* The owner's complete control panel for the Trading Competition (services/growth: competition). Entry is by
 * first-time deposit tier, ranking is by qualifying lots over the window, prizes go by position, and a tier's
 * prizes are awarded in full only when its fee revenue covers their cost. Everything structural is a "next
 * window" change: the published terms of the open window never move. Physical prizes are never auto-fulfilled.
 * The book's trading P&L is never part of these numbers. Every write is audited by the growth service. */

/* ------------------------------------------------------------------ types (the GET /competition payload) */

export type CompetitionState = "running" | "closing" | "closed_now" | "closed";
export type Gate = "open" | "cash" | "rolled" | "n/a";
export type Tone = "ok" | "amber" | "red" | "n/a";
export type PrizeIcon = "bike" | "ship" | "car" | "laptop" | "gamepad" | "plane" | "beach" | "gift";
export type CostSource = "estimate" | "owner";
export type Fulfilment = "pending" | "contacted" | "dispatched" | "delivered" | "n/a";
export type EntrantState = "active" | "equity_paused" | "disqualified";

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

export type Prize = {
  id?: number;
  windowFrom: number;
  depositTier: number;
  positionFrom: number;
  positionTo: number;
  name: string;
  prizeCostUsd: number | null;
  costSource: CostSource;
  image: string | null;
  mediaId: string | null;
  icon: PrizeIcon | null;
  active: boolean;
  sort: number;
};

export type Entrant = {
  n: number;
  userId: number;
  pseudonym: string;
  depositTier: number;
  enteredAt: string;
  firstDepositUsd: number;
  qualifyingLots: number;
  rawLots: number;
  qualifyingTrades: number;
  rank: number | null;
  state: EntrantState;
  feeRevenueUsd: number;
  dqReason: string | null;
  dqBy: string | null;
  dqAt: string | null;
  note: string | null;
};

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
  dispatchStatus: Fulfilment;
  tracking: string | null;
  walletTxn: string | null;
  replayed: boolean;
  dispatchedAt: string | null;
  dispatchedBy: string | null;
  note: string | null;
};

export type WindowRow = {
  n: number;
  startsAt: string;
  endsAt: string;
  rulesVersion: string;
  entrants: number;
  qualified: number;
  paidCashUsd: number;
  revenueFeeUsd: number | null;
  prizeCostUsd: number | null;
  cover: number | null;
  outcome: "prizes" | "cash" | "rolled" | "mixed" | null;
  closedAt: string;
  note: string | null;
};

export type NextSettings = {
  depositTiers?: number[] | null;
  windowDays?: number | null;
  minQualifiedEntrants?: number | null;
  coverMultiple?: number | null;
  cashShare?: number | null;
  positionShares?: Record<string, number> | null;
  splitShare?: number | null;
};

export type RulesDoc = { n?: number; md?: string; rulesVersion?: string; configHash?: string; termsVersion?: string; labelled?: boolean };

export type CompetitionWindow = {
  n?: number;
  start?: string;
  end?: string;
  rulesVersion?: string;
  allowEarlyClose?: boolean;
  depositTiers?: number[];
  windowDays?: number;
  minQualifiedEntrants?: number;
  coverMultiple?: number;
  cashShare?: number;
  positionShares?: Record<string, number>;
  splitShare?: number;
  positionsSplit?: [number, number] | number[];
};

export type Competition = {
  state: CompetitionState;
  changedAt: string;
  changedBy: string;
  closedNowAt: string | null;
  pauseClearedAt: string | null;
  pauseClearedBy: string | null;
  window: CompetitionWindow;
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
    nextRunAt?: string | null;
    fairPlayGrounds?: string[];
    warnings?: string[];
    configHash?: string;
    termsVersion?: string;
    leaderboard?: Record<string, LeaderRow[]>;
    websiteCheck?: { ok?: boolean; checkedAt?: string; detail?: string } | null;
    updatedAt?: string;
  };
  settings?: { next?: NextSettings | null; updatedAt?: string | null; updatedBy?: string | null } | null;
  prizes: Prize[];
  prizesNext?: Prize[];
  entrants?: Entrant[];
  winners: Winner[];
  history: WindowRow[];
  rulesPreview?: { live?: RulesDoc | null; next?: RulesDoc | null } | null;
  updatedAt?: string;
};

/* ------------------------------------------------------------------ constants and formatting */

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
const ENTRANT_STATE: Record<EntrantState, { label: string; tone: ChipTone }> = {
  active: { label: "Active", tone: "up" },
  equity_paused: { label: "Equity floor", tone: "warn" },
  disqualified: { label: "Disqualified", tone: "down" },
};
const FULFILMENT: Record<Fulfilment, { label: string; tone: ChipTone }> = {
  pending: { label: "Pending", tone: "warn" },
  contacted: { label: "Contacted", tone: "info" },
  dispatched: { label: "Dispatched", tone: "gold" },
  delivered: { label: "Delivered", tone: "up" },
  "n/a": { label: "—", tone: "neutral" },
};
const NEXT_FULFILMENT: Record<string, { to: "contacted" | "dispatched" | "delivered"; label: string }> = {
  pending: { to: "contacted", label: "Mark contacted" },
  contacted: { to: "dispatched", label: "Mark dispatched" },
  dispatched: { to: "delivered", label: "Mark delivered" },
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
const ICON_VALUES = ICONS.map((i) => i.value);
const FALLBACK_GROUNDS = [
  "latency arbitrage",
  "trading on a third party's account",
  "more than one client profile",
  "collusion between accounts to generate volume",
  "an unresolved identity check",
  "breach of the Client Agreement",
];
const DEFAULT_TIERS = [100, 300, 1000];
const STALE_HOURS = 26;
const RULES_URL = "https://ezymex.com/trading-competition/rules";
const MAX_PRIZE_IMAGE = 1024 * 1024;
const FOOTNOTE = "Trading P&L of the book is not part of programme economics.";

const day = (iso?: string | null) => (iso ? when(iso).slice(0, 11) : "—");
const hoursSince = (iso?: string | null) => (iso ? (Date.now() - new Date(iso).getTime()) / 3_600_000 : null);
const coverTxt = (v: number | null | undefined) => (v === null || v === undefined ? "—" : `${v.toFixed(2)}×`);
const tierLabel = (t: number) => `$${t.toLocaleString("en-US")}`;
const pctTxt = (v: number | null | undefined) => (typeof v === "number" && Number.isFinite(v) ? `${(v * 100).toFixed(0)}%` : "—");
function ordinal(n: number) {
  const s = ["th", "st", "nd", "rd"] as const;
  const v = n % 100;
  return `${n}${s[(v - 20) % 10] ?? s[v] ?? s[0]}`;
}
const position = (from: number, to: number) => (from === to ? ordinal(from) : `${ordinal(from)}–${ordinal(to)}`);
const toneClass = (t: Tone | undefined) => (t === "red" ? "text-down" : t === "amber" ? "text-warn" : "");
const imgSrc = (p: { mediaId?: string | null; image?: string | null }) => (p.mediaId ? M(`media/${p.mediaId}`) : p.image ? `https://ezymex.com${p.image}` : null);

/** Re-renders every minute, for the window countdown. */
function useMinuteTick() {
  const [, set] = React.useState(0);
  React.useEffect(() => {
    const t = setInterval(() => set((x) => x + 1), 60_000);
    return () => clearInterval(t);
  }, []);
}

function countdown(end?: string): string {
  if (!end) return "—";
  const ms = new Date(end).getTime() - Date.now();
  if (!Number.isFinite(ms)) return "—";
  if (ms <= 0) return "window ended";
  const d = Math.floor(ms / 86_400_000);
  const h = Math.floor((ms % 86_400_000) / 3_600_000);
  const m = Math.floor((ms % 3_600_000) / 60_000);
  return d > 0 ? `${d}d ${h}h left` : h > 0 ? `${h}h ${m}m left` : `${m}m left`;
}

/* ------------------------------------------------------------------ 3. cover gate */

function CoverGate({ tiers, prizes, multiple }: { tiers: TierStatus[]; prizes: Prize[]; multiple: number }) {
  const estimated = (t: number) => prizes.some((p) => p.depositTier === t && p.active && p.costSource === "estimate" && p.prizeCostUsd !== null);
  return (
    <Card className="mt-4 px-5 py-5 sm:px-6">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="text-[14px] font-semibold">Cover gate · prizes are awarded in full only when a tier&apos;s fee revenue is ≥ {multiple.toFixed(1)}× its prize cost</div>
        <div className="flex gap-2 text-[11px] text-fg-3">
          <span>■ measured</span>
          <span>■ calculated</span>
        </div>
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
                <th className="py-1 pr-3 text-right">Qualified</th>
                <th className="py-1 pr-3 text-right">Fee revenue</th>
                <th className="py-1 pr-3 text-right">Prize cost</th>
                <th className="py-1 pr-3 text-right">Needed at {multiple.toFixed(1)}×</th>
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
                  <td className={`k-num py-1.5 pr-3 text-right ${t.qualified < t.minEntrants ? "text-warn" : ""}`}>
                    {int(t.qualified)} <span className="text-[11px] text-fg-3">/ {t.minEntrants}</span>
                  </td>
                  <td className="k-num py-1.5 pr-3 text-right">
                    {usd(t.feeRevenueUsd)}
                    <span className="ml-1 text-[11px] text-fg-3">commission {usd(t.commissionUsd)} measured + markup {usd(t.markupUsd)} calculated</span>
                  </td>
                  <td className="k-num py-1.5 pr-3 text-right">
                    {t.prizeCostKnown ? (
                      <span className="inline-flex items-center gap-1.5">
                        {usd(t.prizeCostUsd)}
                        {estimated(t.depositUsd) && (
                          <Chip size="sm" tone="warn">
                            estimate — confirm
                          </Chip>
                        )}
                      </span>
                    ) : (
                      <span className="text-fg-3">not set — cash alternative only</span>
                    )}
                  </td>
                  <td className="k-num py-1.5 pr-3 text-right text-fg-2">{t.prizeCostKnown && t.prizeCostUsd !== null ? usd(t.prizeCostUsd * multiple) : "—"}</td>
                  <td className={`k-num py-1.5 pr-3 text-right ${toneClass(t.coverTone)}`}>{t.prizeCostKnown ? coverTxt(t.cover) : "—"}</td>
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
        Cover = the tier&apos;s fee revenue over the window ÷ its total prize cost. Below the published multiple the cash alternative applies: each winning position receives its share of the published share of that tier&apos;s fee revenue. Below the minimum qualified entrants the tier&apos;s prizes roll to the next window. A tier without a prize cost on file is treated as cash alternative only, so nothing physical is ever promised without a cost.
      </p>
      <p className="mt-2 text-[11.5px] text-fg-3">{FOOTNOTE}</p>
    </Card>
  );
}

/* ------------------------------------------------------------------ 4. prizes editor */

type Draft = {
  key: string;
  depositTier: string;
  positionFrom: string;
  positionTo: string;
  name: string;
  cost: string;
  costSource: CostSource;
  costTouched: boolean;
  image: string;
  mediaId: string;
  icon: PrizeIcon;
  active: boolean;
};

const toDraft = (p: Prize, i: number): Draft => ({
  key: `${p.id ?? "n"}-${p.depositTier}-${p.positionFrom}-${i}`,
  depositTier: String(p.depositTier),
  positionFrom: String(p.positionFrom),
  positionTo: String(p.positionTo),
  name: p.name,
  cost: p.prizeCostUsd === null ? "" : String(p.prizeCostUsd),
  costSource: p.costSource ?? "estimate",
  costTouched: false,
  image: p.image ?? "",
  mediaId: p.mediaId ?? "",
  icon: (p.icon && ICON_VALUES.includes(p.icon) ? p.icon : "gift") as PrizeIcon,
  active: p.active !== false,
});

function validate(rows: Draft[], tiers: number[]): string | null {
  for (const r of rows) {
    const tier = Number(r.depositTier);
    const from = Number(r.positionFrom);
    const to = Number(r.positionTo);
    if (!tiers.includes(tier)) return `Deposit tier must be one of ${tiers.map(tierLabel).join(", ")}.`;
    if (!Number.isInteger(from) || from < 1 || !Number.isInteger(to) || to < from || to > 100) return `Positions must be whole numbers, 1 to 100, from ≤ to (${r.name || "unnamed row"}).`;
    if (!r.name.trim() || r.name.trim().length > 120) return "Every prize needs a name (up to 120 characters).";
    if (r.cost.trim() !== "" && !(Number.isFinite(Number(r.cost)) && Number(r.cost) >= 0)) return `Prize cost must be a number ≥ 0 or empty (${r.name}).`;
    if (r.mediaId.trim() === "" && r.image.trim() !== "" && !/^\/images\/competition\/[A-Za-z0-9._/-]+\.(png|jpg|jpeg|webp|svg)$/.test(r.image.trim())) return `Image path must be under /images/competition/ (${r.name}).`;
  }
  const seen = new Set<string>();
  for (const r of rows) {
    const k = `${r.depositTier}:${r.positionFrom}`;
    if (seen.has(k)) return `Two rows start at the same position in the ${tierLabel(Number(r.depositTier))} tier.`;
    seen.add(k);
  }
  return null;
}

function ImageField({ row, canWrite, onChange }: { row: Draft; canWrite: boolean; onChange: (patch: Partial<Draft>) => void }) {
  const input = React.useRef<HTMLInputElement>(null);
  const [busy, setBusy] = React.useState(false);
  const src = imgSrc({ mediaId: row.mediaId || null, image: row.image || null });
  const pick = async (f: File | undefined) => {
    if (!f) return;
    if (!/^image\/(png|jpe?g|webp)$/.test(f.type)) {
      toast.error("PNG, JPG or WEBP only");
      return;
    }
    if (f.size > MAX_PRIZE_IMAGE) {
      toast.error("Prize images can be up to 1 MB", { description: `${f.name} is ${(f.size / 1024 / 1024).toFixed(1)} MB.` });
      return;
    }
    setBusy(true);
    const r = await mkUpload(f);
    setBusy(false);
    if (!r.ok) {
      toast.error("Upload failed", { description: errText(r.error) });
      return;
    }
    onChange({ mediaId: r.data.media.id, image: "" });
    toast.success("Image uploaded", { description: `${f.name} · ${(f.size / 1024).toFixed(0)} KB — save the table to publish it` });
  };
  return (
    <div className="flex min-w-0 flex-col gap-1.5">
      <div className="text-[12.5px] font-medium text-fg-2">Image</div>
      <div className="flex items-center gap-2">
        <span className="grid size-12 shrink-0 place-items-center overflow-hidden rounded-[10px] border border-line bg-surface-2">
          {src ? <img src={src} alt="" className="size-full object-cover" /> : <span className="text-[10px] text-fg-3">icon</span>}
        </span>
        {canWrite && (
          <>
            <input ref={input} type="file" accept="image/png,image/jpeg,image/webp" className="hidden" onChange={(e) => void pick(e.target.files?.[0])} />
            <Button variant="surface" size="sm" disabled={busy} onClick={() => input.current?.click()}>
              <Upload /> {busy ? "Uploading…" : "Upload"}
            </Button>
            {(row.mediaId || row.image) && (
              <Button variant="ghost" size="sm" onClick={() => onChange({ mediaId: "", image: "" })} aria-label="Use the icon tile instead">
                <X /> Icon tile
              </Button>
            )}
          </>
        )}
      </div>
      <TextF label="…or a path" value={row.image} onChange={(v) => onChange({ image: v, mediaId: "" })} placeholder="/images/competition/…" mono disabled={!canWrite || !!row.mediaId} />
    </div>
  );
}

function PrizeRows({ rows, tiers, canWrite, structural, onEdit, onMove, onDropAt, onRemove }: { rows: { r: Draft; i: number }[]; tiers: number[]; canWrite: boolean; structural: boolean; onEdit: (i: number, patch: Partial<Draft>) => void; onMove: (i: number, dir: -1 | 1) => void; onDropAt: (from: number, to: number) => void; onRemove: (i: number) => void }) {
  const [dragging, setDragging] = React.useState<number | null>(null);
  return (
    <div className="space-y-3">
      {rows.map(({ r, i }, idx) => (
        <div
          key={r.key}
          draggable={canWrite}
          onDragStart={() => setDragging(i)}
          onDragOver={(e) => e.preventDefault()}
          onDrop={(e) => {
            e.preventDefault();
            if (dragging === null || dragging === i) return;
            onDropAt(dragging, i);
            setDragging(null);
          }}
          className={`grid grid-cols-2 gap-3 rounded-[14px] border border-line/70 p-3 md:grid-cols-4 xl:grid-cols-6 ${r.active ? "" : "opacity-60"}`}
        >
          <div className="col-span-full flex flex-wrap items-center justify-between gap-2">
            <span className="inline-flex items-center gap-2 text-[12px] text-fg-3">
              {canWrite && <GripVertical className="size-3.5" aria-hidden />}
              <span className="font-medium text-fg-2">
                {tierLabel(Number(r.depositTier))} · {position(Number(r.positionFrom) || 1, Number(r.positionTo) || Number(r.positionFrom) || 1)}
              </span>
              {r.cost.trim() === "" ? <span>no cost on file — cash alternative only</span> : <span>cost {usd(Number(r.cost))}</span>}
              {r.cost.trim() !== "" && r.costSource === "estimate" && !r.costTouched && (
                <Chip size="sm" tone="warn">
                  estimate — confirm
                </Chip>
              )}
            </span>
            {canWrite && (
              <span className="flex items-center gap-1">
                <Button variant="ghost" size="xs" onClick={() => onMove(i, -1)} disabled={idx === 0} aria-label="Move up">
                  <ArrowUp />
                </Button>
                <Button variant="ghost" size="xs" onClick={() => onMove(i, 1)} disabled={idx === rows.length - 1} aria-label="Move down">
                  <ArrowDown />
                </Button>
                {structural && (
                  <Button variant="ghost" size="xs" onClick={() => onRemove(i)} aria-label={`Remove ${r.name || "row"}`}>
                    Remove
                  </Button>
                )}
              </span>
            )}
          </div>
          {structural && canWrite ? (
            <SelectF<string> label="Tier" value={r.depositTier} onChange={(v) => onEdit(i, { depositTier: v })} options={tiers.map((t) => ({ value: String(t), label: tierLabel(t) }))} />
          ) : (
            <TextF label="Tier" value={tierLabel(Number(r.depositTier))} onChange={() => undefined} disabled />
          )}
          <NumF label="From position" value={r.positionFrom} onChange={(v) => onEdit(i, { positionFrom: v })} step={1} disabled={!canWrite || !structural} />
          <NumF label="To position" value={r.positionTo} onChange={(v) => onEdit(i, { positionTo: v })} step={1} disabled={!canWrite || !structural} />
          <TextF label="Prize name" value={r.name} onChange={(v) => onEdit(i, { name: v })} maxLength={120} disabled={!canWrite} className="md:col-span-2" />
          <NumF label="Cost" value={r.cost} onChange={(v) => onEdit(i, { cost: v, costTouched: true, costSource: "owner" })} prefix="$" hint={r.cost.trim() === "" ? "empty = cash only" : r.costSource === "owner" ? "owner" : "estimate"} disabled={!canWrite} />
          {canWrite ? (
            <SelectF<PrizeIcon> label="Icon (no image)" value={r.icon} onChange={(v) => onEdit(i, { icon: v })} options={ICONS} />
          ) : (
            <TextF label="Icon (no image)" value={ICONS.find((x) => x.value === r.icon)?.label ?? r.icon} onChange={() => undefined} disabled />
          )}
          <ImageField row={r} canWrite={canWrite} onChange={(patch) => onEdit(i, patch)} />
          <div className="md:col-span-2">
            <ToggleRow label="Shown on the site" hint={r.active ? "Active" : "Hidden from the public page"} checked={r.active} onChange={(v) => onEdit(i, { active: v })} disabled={!canWrite} />
          </div>
        </div>
      ))}
    </div>
  );
}

function PrizeEditor({ liveN, prizes, prizesNext, tiers, canWrite, onSaved }: { liveN: number; prizes: Prize[]; prizesNext: Prize[]; tiers: number[]; canWrite: boolean; onSaved: () => void }) {
  const act = useAction();
  const [tab, setTab] = React.useState<"live" | "next">("live");
  const seed = React.useCallback((scope: "live" | "next") => (scope === "live" ? prizes : prizesNext.length > 0 ? prizesNext : prizes).map(toDraft), [prizes, prizesNext]);
  const [rows, setRows] = React.useState<Draft[]>(() => seed("live"));
  const [dirty, setDirty] = React.useState(false);
  React.useEffect(() => {
    if (!dirty) setRows(seed(tab));
  }, [seed, tab, dirty]);
  const switchTab = (t: "live" | "next") => {
    if (dirty && !window.confirm("Discard the unsaved changes in this tab?")) return;
    setDirty(false);
    setTab(t);
    setRows(seed(t));
  };
  const structural = tab === "next";
  const edit = (i: number, patch: Partial<Draft>) => {
    setDirty(true);
    setRows((rs) => rs.map((r, j) => (j === i ? { ...r, ...patch } : r)));
  };
  const move = (i: number, dir: -1 | 1) => {
    setDirty(true);
    setRows((rs) => {
      const mine = rs.map((r, j) => ({ r, j })).filter(({ r }) => r.depositTier === rs[i]!.depositTier);
      const at = mine.findIndex(({ j }) => j === i);
      const to = at + dir;
      if (at < 0 || to < 0 || to >= mine.length) return rs;
      const copy = [...rs];
      const a = mine[at]!.j;
      const b = mine[to]!.j;
      [copy[a], copy[b]] = [copy[b]!, copy[a]!];
      return copy;
    });
  };
  /** Drag and drop inside one tier: the dragged row lands where it was dropped. */
  const dropAt = (from: number, to: number) => {
    setDirty(true);
    setRows((rs) => {
      if (from === to || !rs[from] || !rs[to] || rs[from]!.depositTier !== rs[to]!.depositTier) return rs;
      const copy = [...rs];
      const [moved] = copy.splice(from, 1);
      copy.splice(to, 0, moved!);
      return copy;
    });
  };
  const remove = (i: number) => {
    setDirty(true);
    setRows((rs) => rs.filter((_, j) => j !== i));
  };
  const add = () => {
    setDirty(true);
    setRows((rs) => [...rs, { key: `new-${Date.now()}-${rs.length}`, depositTier: String(tiers[0] ?? 100), positionFrom: "1", positionTo: "1", name: "", cost: "", costSource: "owner", costTouched: true, image: "", mediaId: "", icon: "gift", active: true }]);
  };
  const problem = validate(rows, tiers);
  const byTier = (t: number) => rows.map((r, i) => ({ r, i })).filter(({ r }) => Number(r.depositTier) === t);

  const save = () =>
    act.ask({
      title: tab === "live" ? "Save the open window's prize details" : `Save the prize set for window ${liveN + 1}`,
      description:
        tab === "live" ? (
          <>
            Names, images, icons, costs and visibility of the <b>open window</b> are updated. The prize set itself (which positions exist) cannot change while the window runs — its published terms are fixed. Names and images show on ezymex.com within a minute; costs never leave the Back Office.
          </>
        ) : (
          <>
            This becomes the prize set of <b>window {liveN + 1}</b> and is published with that window&apos;s rules. The open window is untouched. A row without a cost on file is treated as <b>cash alternative only</b> by the cover gate.
          </>
        ),
      confirmLabel: "Save prizes",
      confirmVariant: "ember",
      note: "required",
      run: (note: string) =>
        mkSend(
          "competition/prizes",
          {
            scope: tab,
            reason: note,
            prizes: rows.map((r, i) => ({
              depositTier: Number(r.depositTier),
              positionFrom: Number(r.positionFrom),
              positionTo: Number(r.positionTo),
              name: r.name.trim(),
              prizeCostUsd: r.cost.trim() === "" ? null : Number(r.cost),
              costSource: r.costTouched ? "owner" : r.costSource,
              image: r.mediaId.trim() !== "" || r.image.trim() === "" ? null : r.image.trim(),
              mediaId: r.mediaId.trim() === "" ? null : r.mediaId.trim(),
              icon: r.icon,
              active: r.active,
              sort: i,
            })),
          },
          "PUT",
        ),
      success: tab === "live" ? "Prize details saved" : `Prize set saved for window ${liveN + 1}`,
      onDone: () => {
        setDirty(false);
        onSaved();
      },
    });

  return (
    <Card className="mt-4 px-5 py-5 sm:px-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="min-w-0">
          <div className="text-[14px] font-semibold">Prizes</div>
          <div className="mt-0.5 text-[12.5px] text-fg-2">
            {tab === "live" ? "Open window: name, image, icon, cost and visibility only." : `Next window: the whole set. Header label — takes effect: window ${liveN + 1}.`}
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <div role="tablist" aria-label="Prize set" className="flex rounded-full border border-line p-0.5">
            {(["live", "next"] as const).map((t) => (
              <button key={t} role="tab" aria-selected={tab === t} type="button" onClick={() => switchTab(t)} className={`h-8 rounded-full px-3.5 text-[12.5px] font-medium transition-colors ${tab === t ? "bg-surface-3 text-fg" : "text-fg-2 hover:text-fg"}`}>
                {t === "live" ? `Live window${liveN ? ` (${liveN})` : ""}` : `Next window (${liveN + 1})`}
              </button>
            ))}
          </div>
          {canWrite ? (
            <>
              {structural && (
                <Button variant="surface" onClick={add}>
                  Add row
                </Button>
              )}
              <Button variant="ember" onClick={save} disabled={!dirty || !!problem} title={problem ?? undefined}>
                <Save /> Save prizes
              </Button>
            </>
          ) : (
            <ReadOnlyNote what="edit prizes" />
          )}
        </div>
      </div>
      {!structural && <p className="mt-2 text-[12px] text-fg-3">The open window&apos;s published prize set cannot change — edit the next window&apos;s set.</p>}
      {structural && prizesNext.length === 0 && <p className="mt-2 text-[12px] text-fg-3">No pending set yet: this starts from the live set. Saving it publishes it with window {liveN + 1}.</p>}
      {problem && dirty && <p className="mt-2 text-[12px] text-down">{problem}</p>}
      {rows.length === 0 && <p className="mt-3 text-[12.5px] text-fg-3">No prizes on file.</p>}
      {tiers.map((t) =>
        byTier(t).length === 0 ? null : (
          <div key={t} className="mt-4">
            <div className="mb-2 text-[12px] font-medium uppercase tracking-wide text-fg-3">Deposit {tierLabel(t)}</div>
            <PrizeRows rows={byTier(t)} tiers={tiers} canWrite={canWrite} structural={structural} onEdit={edit} onMove={move} onDropAt={dropAt} onRemove={remove} />
          </div>
        ),
      )}
      {act.node}
    </Card>
  );
}

/* ------------------------------------------------------------------ 5. window & tiers (next window) */

type SettingsDraft = { depositTiers: string; windowDays: string; minQualifiedEntrants: string; coverMultiple: string; cashShare: string; share1: string; share2: string; share3: string; splitShare: string };

const pctStr = (v: number | null | undefined, fallback: number) => String(Math.round(((typeof v === "number" && Number.isFinite(v) ? v : fallback) as number) * 100));

function settingsDraft(next: NextSettings | null | undefined, live: CompetitionWindow): SettingsDraft {
  const ps = next?.positionShares ?? live.positionShares ?? {};
  return {
    depositTiers: (next?.depositTiers ?? live.depositTiers ?? DEFAULT_TIERS).join(", "),
    windowDays: String(next?.windowDays ?? live.windowDays ?? 30),
    minQualifiedEntrants: String(next?.minQualifiedEntrants ?? live.minQualifiedEntrants ?? 10),
    coverMultiple: String(next?.coverMultiple ?? live.coverMultiple ?? 2),
    cashShare: pctStr(next?.cashShare ?? live.cashShare, 0.25),
    share1: pctStr(ps["1"], 0.6),
    share2: pctStr(ps["2"], 0.2),
    share3: pctStr(ps["3"], 0.1),
    splitShare: pctStr(next?.splitShare ?? live.splitShare, 0.1),
  };
}

function validateSettings(d: SettingsDraft): string | null {
  const tiers = d.depositTiers.split(/[\s,;]+/).filter(Boolean).map(Number);
  if (tiers.length === 0 || tiers.some((t) => !Number.isFinite(t) || t <= 0)) return "Deposit tiers must be a list of positive amounts, e.g. 100, 300, 1000.";
  if (new Set(tiers).size !== tiers.length) return "Each deposit tier can appear only once.";
  const days = Number(d.windowDays);
  if (!Number.isInteger(days) || days < 1 || days > 365) return "Window length must be a whole number of days, 1 to 365.";
  const min = Number(d.minQualifiedEntrants);
  if (!Number.isInteger(min) || min < 0) return "Minimum qualified entrants must be a whole number ≥ 0.";
  const mult = Number(d.coverMultiple);
  if (!Number.isFinite(mult) || mult < 1) return "The cover multiple must be at least 1.0×.";
  const shares = [d.cashShare, d.share1, d.share2, d.share3, d.splitShare].map(Number);
  if (shares.some((s) => !Number.isFinite(s) || s < 0 || s > 100)) return "Shares are percentages between 0 and 100.";
  const total = Number(d.share1) + Number(d.share2) + Number(d.share3) + Number(d.splitShare);
  if (total > 100) return `The position shares add up to ${total}% — they cannot exceed 100% of the cash pool.`;
  return null;
}

function SettingsEditor({ live, settings, canWrite, nextN, onSaved }: { live: CompetitionWindow; settings: Competition["settings"]; canWrite: boolean; nextN: number; onSaved: () => void }) {
  const act = useAction();
  const next = settings?.next ?? null;
  const [d, setD] = React.useState<SettingsDraft>(() => settingsDraft(next, live));
  const [dirty, setDirty] = React.useState(false);
  React.useEffect(() => {
    if (!dirty) setD(settingsDraft(next, live));
  }, [next, live, dirty]);
  const edit = (patch: Partial<SettingsDraft>) => {
    setDirty(true);
    setD((x) => ({ ...x, ...patch }));
  };
  const problem = validateSettings(d);
  const liveNote = (v: React.ReactNode) => <span className="text-fg-3">live: {v}</span>;
  const save = () =>
    act.ask({
      title: `Save the settings for window ${nextN}`,
      description: (
        <>
          These apply from <b>window {nextN}</b> and are published with its rules. The open window keeps the terms its entrants agreed to. Changing the wording of a published value needs a new terms label before that window opens — the rules preview says so.
        </>
      ),
      confirmLabel: "Save next window settings",
      confirmVariant: "ember",
      note: "required",
      run: (note: string) =>
        mkSend(
          "competition/settings",
          {
            reason: note,
            next: {
              depositTiers: d.depositTiers.split(/[\s,;]+/).filter(Boolean).map(Number),
              windowDays: Number(d.windowDays),
              minQualifiedEntrants: Number(d.minQualifiedEntrants),
              coverMultiple: Number(d.coverMultiple),
              cashShare: Number(d.cashShare) / 100,
              positionShares: { "1": Number(d.share1) / 100, "2": Number(d.share2) / 100, "3": Number(d.share3) / 100 },
              splitShare: Number(d.splitShare) / 100,
            },
          },
          "PUT",
        ),
      success: `Settings saved for window ${nextN}`,
      onDone: () => {
        setDirty(false);
        onSaved();
      },
    });
  return (
    <Card className="mt-4 px-5 py-5 sm:px-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="min-w-0">
          <div className="text-[14px] font-semibold">
            Window &amp; tiers <span className="text-[12px] font-normal text-fg-3">— next window ({nextN})</span>
          </div>
          <div className="mt-0.5 text-[12.5px] text-fg-2">Every field here applies from the next window. The live value is shown beside each one.</div>
        </div>
        {canWrite ? (
          <Button variant="ember" onClick={save} disabled={!dirty || !!problem} title={problem ?? undefined}>
            <Save /> Save next window settings
          </Button>
        ) : (
          <ReadOnlyNote what="change the settings" />
        )}
      </div>
      {problem && dirty && <p className="mt-2 text-[12px] text-down">{problem}</p>}
      <div className="mt-4 grid grid-cols-2 gap-3 md:grid-cols-4">
        <TextF label="Deposit tiers (next window)" value={d.depositTiers} onChange={(v) => edit({ depositTiers: v })} hint={liveNote((live.depositTiers ?? DEFAULT_TIERS).map(tierLabel).join(" · "))} disabled={!canWrite} className="md:col-span-2" />
        <NumF label="Window length (next window)" value={d.windowDays} onChange={(v) => edit({ windowDays: v })} suffix="days" step={1} hint={liveNote(`${live.windowDays ?? 30} days`)} disabled={!canWrite} />
        <NumF label="Minimum qualified entrants" value={d.minQualifiedEntrants} onChange={(v) => edit({ minQualifiedEntrants: v })} step={1} hint={liveNote(live.minQualifiedEntrants ?? 10)} disabled={!canWrite} />
        <NumF label="Cover multiple" value={d.coverMultiple} onChange={(v) => edit({ coverMultiple: v })} suffix="×" step={0.1} hint={liveNote(`${(live.coverMultiple ?? 2).toFixed(1)}×`)} disabled={!canWrite} />
        <NumF label="Cash alternative share" value={d.cashShare} onChange={(v) => edit({ cashShare: v })} suffix="%" step={1} hint={liveNote(pctTxt(live.cashShare))} disabled={!canWrite} />
        <NumF label="1st place share" value={d.share1} onChange={(v) => edit({ share1: v })} suffix="%" step={1} hint={liveNote(pctTxt(live.positionShares?.["1"]))} disabled={!canWrite} />
        <NumF label="2nd place share" value={d.share2} onChange={(v) => edit({ share2: v })} suffix="%" step={1} hint={liveNote(pctTxt(live.positionShares?.["2"]))} disabled={!canWrite} />
        <NumF label="3rd place share" value={d.share3} onChange={(v) => edit({ share3: v })} suffix="%" step={1} hint={liveNote(pctTxt(live.positionShares?.["3"]))} disabled={!canWrite} />
        <NumF label={`${live.positionsSplit?.[0] ?? 4}–${live.positionsSplit?.[1] ?? 10} split share`} value={d.splitShare} onChange={(v) => edit({ splitShare: v })} suffix="%" step={1} hint={liveNote(pctTxt(live.splitShare))} disabled={!canWrite} />
      </div>
      <p className="mt-3 text-[12px] text-fg-3">
        The shares divide the cash alternative pool (the cash share of a tier&apos;s fee revenue), not the revenue itself.
        {settings?.updatedAt && <> Last changed {when(settings.updatedAt)}{settings.updatedBy ? ` by ${settings.updatedBy}` : ""}.</>}
      </p>
      {act.node}
    </Card>
  );
}

/* ------------------------------------------------------------------ 6. entrants */

/** A field inside an action dialog owns its state: the dialog keeps the element it was given, so a value held by
 *  the parent would never reach it. The parent reads the value from a ref when the action runs. */
function DialogSelect({ label, options, initial, onPick }: { label: string; options: string[]; initial: string; onPick: (v: string) => void }) {
  const [v, setV] = React.useState(initial);
  return (
    <SelectF<string>
      label={label}
      value={v}
      onChange={(x) => {
        setV(x);
        onPick(x);
      }}
      options={options.map((o) => ({ value: o, label: o }))}
    />
  );
}

function DialogText({ label, initial, placeholder, onType }: { label: string; initial: string; placeholder?: string; onType: (v: string) => void }) {
  const [v, setV] = React.useState(initial);
  return (
    <TextF
      label={label}
      value={v}
      onChange={(x) => {
        setV(x);
        onType(x);
      }}
      placeholder={placeholder}
      mono
    />
  );
}

function Entrants({ windowN, rows, grounds, board, canWrite, onDone }: { windowN: number; rows: Entrant[]; grounds: string[]; board: Record<string, LeaderRow[]>; canWrite: boolean; onDone: () => void }) {
  const act = useAction();
  const ground = React.useRef(grounds[0] ?? FALLBACK_GROUNDS[0]!);
  const [showBoard, setShowBoard] = React.useState(false);

  const disqualify = (e: Entrant) =>
    act.ask({
      title: `Disqualify ${e.pseudonym}`,
      description: (
        <>
          Window {e.n} · deposit {tierLabel(e.depositTier)} · client #{e.userId}. The entrant keeps their place in the table but is removed from the ranking at the next run; everyone below moves up. Reversible. The ground must be one the published rules list.
        </>
      ),
      body: <DialogSelect label="Ground (published fair-play list)" options={grounds} initial={ground.current} onPick={(v) => (ground.current = v)} />,
      confirmLabel: "Disqualify",
      confirmVariant: "sell",
      note: "required",
      noteLabel: "What was found",
      run: (note: string) => mkSend(`competition/entrants/${e.n}/${e.userId}/disqualify`, { reason: ground.current, note }),
      success: "Entrant disqualified",
      onDone,
    });
  const reinstate = (e: Entrant) =>
    act.ask({
      title: `Reinstate ${e.pseudonym}`,
      description: (
        <>
          The entrant is ranked again from the next run. Current ground: <b>{e.dqReason ?? "not recorded"}</b>.
        </>
      ),
      confirmLabel: "Reinstate",
      confirmVariant: "ember",
      note: "required",
      run: (note: string) => mkSend(`competition/entrants/${e.n}/${e.userId}/reinstate`, { reason: note }),
      success: "Entrant reinstated",
      onDone,
    });
  const addNote = (e: Entrant) =>
    act.ask({
      title: `Note on ${e.pseudonym}`,
      description: <>Kept in the Back Office and the audit log; never shown to the client.</>,
      confirmLabel: "Save note",
      confirmVariant: "surface",
      note: "required",
      noteLabel: "Note",
      run: (note: string) => mkSend(`competition/entrants/${e.n}/${e.userId}/note`, { note }),
      success: "Note saved",
      onDone,
    });

  const cols: Column<Entrant>[] = [
    { key: "who", header: "Entrant", sort: (r) => r.pseudonym, csv: (r) => `${r.pseudonym} #${r.userId}`, cell: (r) => (
      <span className="block min-w-0">
        <span className="block truncate text-[13px] font-medium text-fg">{r.pseudonym}</span>
        <span className="block font-mono text-[11px] text-fg-3">#{r.userId}</span>
      </span>
    ) },
    { key: "tier", header: "Tier", sort: (r) => r.depositTier, csv: (r) => r.depositTier, cell: (r) => <span className="text-[12.5px]">{tierLabel(r.depositTier)}</span> },
    { key: "entered", header: "Entered", sort: (r) => r.enteredAt, csv: (r) => r.enteredAt, cell: (r) => <span className="text-[12px] text-fg-2">{day(r.enteredAt)}</span> },
    { key: "dep", header: "First deposit", align: "right", sort: (r) => r.firstDepositUsd, csv: (r) => r.firstDepositUsd, cell: (r) => <span className="k-num">{usd(r.firstDepositUsd)}</span> },
    { key: "lots", header: "Qualifying lots", align: "right", sort: (r) => r.qualifyingLots, csv: (r) => r.qualifyingLots, cell: (r) => <span className="k-num">{num(r.qualifyingLots)}</span> },
    { key: "raw", header: "Raw lots", align: "right", sort: (r) => r.rawLots, csv: (r) => r.rawLots, cell: (r) => <span className="k-num text-fg-2">{num(r.rawLots)}</span> },
    { key: "trades", header: "Trades", align: "right", sort: (r) => r.qualifyingTrades, csv: (r) => r.qualifyingTrades, cell: (r) => <span className="k-num text-fg-2">{int(r.qualifyingTrades)}</span> },
    { key: "rank", header: "Rank", align: "right", sort: (r) => r.rank ?? 1e9, csv: (r) => r.rank ?? "", cell: (r) => <span className="k-num">{r.rank === null ? "—" : ordinal(r.rank)}</span> },
    { key: "fee", header: "Fee revenue", align: "right", sort: (r) => r.feeRevenueUsd, csv: (r) => r.feeRevenueUsd, cell: (r) => <span className="k-num text-fg-2">{usd(r.feeRevenueUsd)}</span> },
    { key: "state", header: "State", sort: (r) => r.state, csv: (r) => r.state, cell: (r) => (
      <span className="inline-flex flex-col gap-0.5">
        <Chip size="sm" dot tone={ENTRANT_STATE[r.state].tone}>
          {ENTRANT_STATE[r.state].label}
        </Chip>
        {r.state === "disqualified" && r.dqReason && <span className="max-w-44 truncate text-[11px] text-fg-3">{r.dqReason}</span>}
      </span>
    ) },
    { key: "do", header: "", cell: (r) =>
      !canWrite ? (
        <span className="text-fg-3">—</span>
      ) : (
        <span className="flex flex-wrap gap-1">
          {r.state === "disqualified" ? (
            <Button variant="surface" size="xs" onClick={() => reinstate(r)}>
              Reinstate
            </Button>
          ) : (
            <Button variant="down-outline" size="xs" onClick={() => disqualify(r)}>
              <ShieldAlert /> Disqualify
            </Button>
          )}
          <Button variant="ghost" size="xs" onClick={() => addNote(r)}>
            Note
          </Button>
        </span>
      ) },
  ];

  return (
    <Card className="mt-4 px-4 py-5 sm:px-6">
      <div className="mb-1 flex flex-wrap items-center justify-between gap-2 px-1">
        <div className="text-[14px] font-semibold">Entrants · window {windowN}</div>
        <button type="button" onClick={() => setShowBoard((x) => !x)} className="text-[12.5px] text-fg-2 hover:text-fg">
          {showBoard ? "Hide" : "Show"} the published standings (anonymised)
        </button>
      </div>
      <p className="mb-3 px-1 text-[12.5px] text-fg-2">Entry is the client&apos;s first-ever deposit inside the window; the tier never moves afterwards. Ranking and lots are computed by the runner from the engine&apos;s deal records — nothing here edits them.</p>
      {showBoard && (
        <div className="mb-4 grid gap-4 px-1 md:grid-cols-3">
          {Object.keys(board).length === 0 && <p className="text-[12.5px] text-fg-3">No standings published yet.</p>}
          {Object.entries(board).map(([tier, list]) => (
            <div key={tier}>
              <div className="mb-1.5 text-[12px] font-medium uppercase tracking-wide text-fg-3">Deposit {tierLabel(Number(tier))}</div>
              {list.length === 0 ? (
                <p className="text-[12.5px] text-fg-3">No qualified entrant yet.</p>
              ) : (
                <ol className="text-[12.5px]">
                  {list.slice(0, 10).map((r) => (
                    <li key={r.rank} className="flex items-baseline justify-between border-t border-line/60 py-1">
                      <span>
                        {ordinal(r.rank)} · {r.name}
                      </span>
                      <span className="k-num">{num(r.lots)} lots</span>
                    </li>
                  ))}
                </ol>
              )}
            </div>
          ))}
        </div>
      )}
      <DataTable
        columns={cols}
        rows={rows}
        dense
        pageSize={25}
        search={(r) => `${r.pseudonym} ${r.userId} ${tierLabel(r.depositTier)} ${r.state}`}
        searchPlaceholder="Search by pseudonym, id or tier…"
        exportName={`competition-window-${windowN}-entrants`}
        rowKey={(r) => `${r.n}-${r.userId}`}
        empty={<div className="py-8 text-center text-[12.5px] text-fg-3">No entrant yet. A client enters with their first-ever deposit inside the window.</div>}
      />
      {act.node}
    </Card>
  );
}

/* ------------------------------------------------------------------ 7. winners & fulfilment */

function Winners({ winners, canWrite, onDone }: { winners: Winner[]; canWrite: boolean; onDone: () => void }) {
  const act = useAction();
  const tracking = React.useRef("");
  const advance = (w: Winner) => {
    const step = NEXT_FULFILMENT[w.dispatchStatus];
    if (!step) return;
    tracking.current = w.tracking ?? "";
    act.ask({
      title: `${step.label}: ${w.prizeName ?? "prize"}`,
      description: (
        <>
          Window {w.n} · deposit {tierLabel(w.depositTier)} · {ordinal(w.position)} place · {w.pseudonym} (client #{w.userId}). Physical prizes are arranged with the winner directly; nothing here moves money.
        </>
      ),
      body: <DialogText label="Tracking / reference (optional)" initial={tracking.current} placeholder="Courier, AWB or hand-over reference" onType={(v) => (tracking.current = v)} />,
      confirmLabel: step.label,
      confirmVariant: "ember",
      note: "required",
      noteLabel: "What was done",
      run: (note: string) => mkSend(`competition/winners/${w.n}/${w.depositTier}/${w.position}/fulfilment`, { status: step.to, tracking: tracking.current.trim() || null, note }),
      success: `Marked ${step.to}`,
      onDone,
    });
  };
  const cols: Column<Winner>[] = [
    { key: "n", header: "Window", sort: (r) => r.n, csv: (r) => r.n, cell: (r) => <span className="font-mono text-[12px]">#{r.n}</span> },
    { key: "t", header: "Tier", sort: (r) => r.depositTier, csv: (r) => r.depositTier, cell: (r) => <span className="text-[12.5px]">{tierLabel(r.depositTier)}</span> },
    { key: "p", header: "Position", sort: (r) => r.position, csv: (r) => r.position, cell: (r) => <span className="text-[12.5px]">{ordinal(r.position)}</span> },
    { key: "w", header: "Client", sort: (r) => r.pseudonym, csv: (r) => `${r.pseudonym} #${r.userId}`, cell: (r) => (
      <span className="text-[12.5px]">
        {r.pseudonym} <span className="font-mono text-[11px] text-fg-3">#{r.userId}</span>
      </span>
    ) },
    { key: "l", header: "Lots", align: "right", sort: (r) => r.lots, csv: (r) => r.lots, cell: (r) => <span className="k-num">{num(r.lots)}</span> },
    { key: "z", header: "Prize", sort: (r) => r.prizeName ?? "", csv: (r) => r.prizeName ?? "", cell: (r) => <span className="text-[12.5px]">{r.prizeName ?? "—"}</span> },
    { key: "k", header: "Award", sort: (r) => r.awardKind, csv: (r) => r.awardKind, cell: (r) => (
      <Chip size="sm" tone={r.awardKind === "prize" ? "gold" : r.awardKind === "cash" ? "up" : "neutral"}>
        {r.awardKind === "prize" ? "Physical prize" : r.awardKind === "cash" ? "Cash alternative" : "Rolled"}
      </Chip>
    ) },
    { key: "c", header: "Cash", align: "right", sort: (r) => r.cashUsd, csv: (r) => r.cashUsd, cell: (r) => (
      <span className="k-num">
        {r.awardKind === "cash" ? usd(r.cashUsd) : "—"}
        {r.walletTxn && <span className="ml-1 font-mono text-[10.5px] text-fg-3">{r.walletTxn}</span>}
        {r.replayed && (
          <Chip size="sm" tone="neutral">
            replayed
          </Chip>
        )}
      </span>
    ) },
    { key: "f", header: "Fulfilment", sort: (r) => r.dispatchStatus, csv: (r) => `${r.dispatchStatus}${r.tracking ? ` (${r.tracking})` : ""}`, cell: (r) => (
      <span className="inline-flex flex-col gap-0.5">
        <Chip size="sm" dot tone={FULFILMENT[r.dispatchStatus]?.tone ?? "neutral"}>
          {FULFILMENT[r.dispatchStatus]?.label ?? r.dispatchStatus}
        </Chip>
        {r.tracking && <span className="max-w-40 truncate font-mono text-[10.5px] text-fg-3">{r.tracking}</span>}
        {r.dispatchedAt && <span className="text-[10.5px] text-fg-3">{when(r.dispatchedAt)}{r.dispatchedBy ? ` · ${r.dispatchedBy}` : ""}</span>}
      </span>
    ) },
    { key: "do", header: "", cell: (r) =>
      r.awardKind !== "prize" || !NEXT_FULFILMENT[r.dispatchStatus] ? (
        <span className="text-fg-3">—</span>
      ) : canWrite ? (
        <Button variant="surface" size="xs" onClick={() => advance(r)}>
          <PackageCheck /> {NEXT_FULFILMENT[r.dispatchStatus]!.label}
        </Button>
      ) : (
        <span className="text-fg-3">—</span>
      ) },
  ];
  return (
    <Card className="mt-4 px-4 py-5 sm:px-6">
      <div className="mb-1 px-1 text-[14px] font-semibold">Winners &amp; fulfilment</div>
      <p className="mb-3 px-1 text-[12.5px] text-fg-2">Written by the runner at every window close. Physical prizes are never auto-fulfilled: walk each one from pending to delivered here (audited). Cash alternatives are credited by the runner with an idempotent wallet key — a replayed key means it was already credited, never twice.</p>
      <DataTable
        columns={cols}
        rows={winners}
        dense
        pageSize={25}
        search={(r) => `${r.pseudonym} ${r.userId} ${r.prizeName ?? ""} ${r.dispatchStatus}`}
        searchPlaceholder="Search winners…"
        exportName="competition-winners"
        rowKey={(r) => `${r.n}-${r.depositTier}-${r.position}`}
        empty={<div className="py-8 text-center text-[12.5px] text-fg-3">No window closed yet.</div>}
      />
      {act.node}
    </Card>
  );
}

/* ------------------------------------------------------------------ 9. rules preview */

function RulesBlock({ title, doc, warn }: { title: string; doc: RulesDoc | null | undefined; warn?: boolean }) {
  return (
    <div className="min-w-0">
      <div className="mb-1.5 flex flex-wrap items-center gap-2">
        <span className="text-[12px] font-medium uppercase tracking-wide text-fg-3">{title}</span>
        {doc?.termsVersion && <span className="font-mono text-[11px] text-fg-3">{doc.termsVersion}</span>}
        {warn && (
          <Chip size="sm" tone="warn">
            new wording
          </Chip>
        )}
      </div>
      {doc?.md ? (
        <pre className="max-h-80 overflow-auto whitespace-pre-wrap rounded-[14px] border border-line bg-surface-2 p-3 text-[11.5px] leading-relaxed text-fg-2">{doc.md}</pre>
      ) : (
        <p className="text-[12.5px] text-fg-3">Not generated yet.</p>
      )}
      {doc?.rulesVersion && (
        <p className="mt-1.5 font-mono text-[11px] text-fg-3">
          Rules {doc.rulesVersion}
          {doc.configHash ? ` · config ${doc.configHash}` : ""}
          {doc.termsVersion ? ` · terms ${doc.termsVersion}` : ""}
          {doc.n ? ` · window ${doc.n}` : ""}
        </p>
      )}
    </div>
  );
}

function RulesPreview({ preview }: { preview: Competition["rulesPreview"] }) {
  const unlabelled = preview?.next?.labelled === false;
  return (
    <Card className="mt-4 px-5 py-5 sm:px-6">
      <div className="text-[14px] font-semibold">Rules preview</div>
      <p className="mt-0.5 text-[12.5px] text-fg-2">What the public rules page shows for the open window, and what it will show for the next one with the pending prize set and settings.</p>
      {unlabelled && (
        <div className="mt-3 flex items-start gap-2.5 rounded-[14px] border border-warn/40 bg-warn/[0.06] px-3.5 py-2.5 text-[12.5px] text-warn">
          <AlertTriangle className="mt-0.5 size-4 shrink-0" />
          <span>The wording changed: a new terms label must be added in config.TERMS_VERSIONS before this window opens.</span>
        </div>
      )}
      <div className="mt-4 grid gap-4 lg:grid-cols-2">
        <RulesBlock title="Open window" doc={preview?.live} />
        <RulesBlock title="Next window" doc={preview?.next} warn={unlabelled} />
      </div>
    </Card>
  );
}

/* ------------------------------------------------------------------ the page */

export function LiveTradingCompetition() {
  const perms = usePerms();
  const act = useAction();
  const { data, error, loading, reload } = useApi<Competition>(M("competition"), { refreshMs: 30_000 });
  useMinuteTick();
  const d = data;
  const st = d?.status ?? {};
  const w = d?.window ?? {};
  const liveN = w.n ?? 0;
  const n = w.n ?? "—";
  const endDay = w.end ? day(w.end) : "—";
  const tiers = w.depositTiers && w.depositTiers.length > 0 ? w.depositTiers : DEFAULT_TIERS;
  const multiple = w.coverMultiple ?? 2;
  const grounds = st.fairPlayGrounds && st.fairPlayGrounds.length > 0 ? st.fairPlayGrounds : FALLBACK_GROUNDS;
  const ageH = hoursSince(st.lastSuccessfulRun);
  const stale = ageH !== null ? ageH > STALE_HOURS : !st.lastSuccessfulRun;
  const pauseClearPending = !!(st.paused && d?.pauseClearedAt && (!st.updatedAt || new Date(d.pauseClearedAt) > new Date(st.updatedAt)));
  const lastCash = d?.history?.[0]?.paidCashUsd ?? null;
  const pendingPrizes = (d?.winners ?? []).filter((x) => x.awardKind === "prize" && x.dispatchStatus !== "delivered" && x.dispatchStatus !== "n/a").length;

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
  const closeAtEnd = () =>
    move(
      "closing",
      "Close the Trading Competition at the end of this window",
      <>
        The current window runs to its end on <b>{endDay}</b>; positions are settled the day after; <b>no new window starts</b>. The homepage section, nav link and rules page switch to “closed” after settlement. You can switch back to Running any time before the window ends.
      </>,
      "Close at end of window",
      "The competition will close at the end of this window",
    );
  const keepRunning = () =>
    move(
      "running",
      d?.state === "closed" ? "Start a new competition window" : "Keep the competition running",
      d?.state === "closed" ? (
        <>A fresh window starts at the next 00:00 server time with the pending prize set and settings: new entrants (first-time deposits from then on), fresh ranking, fresh wallet keys. No e-mail is sent.</>
      ) : (
        <>The scheduled close is cancelled: windows keep rolling over by themselves.</>
      ),
      d?.state === "closed" ? "Start new window" : "Keep running",
      d?.state === "closed" ? "A new window starts at the next 00:00 server time" : "The competition keeps running",
    );
  const closeNow = () =>
    move(
      "closed_now",
      "Close the competition now",
      <>
        Ranking <b>freezes at the moment you confirm</b> (server time is recorded). Positions reached are settled at the next run under the cover gate; no new entrants; the public pages switch to “closed” immediately. The published rules allow this (early-termination clause).
      </>,
      "Close now",
      "Competition closed; positions are settled at the next run",
    );
  const clearPause = () =>
    act.ask({
      title: "Clear the PAUSE",
      description: (
        <>
          The runner stopped itself: <b>{st.pausedReason || "no reason recorded"}</b>. No money moves and no winner is written while the PAUSE is present. Clearing it tells the runner to remove its PAUSE on its next run and continue — including the double-run match and the cover gate again. Write down what was checked.
        </>
      ),
      confirmLabel: "Clear PAUSE",
      confirmVariant: "ember",
      note: "required",
      run: (note: string) => mkSend("competition/pause", { reason: note }, "PUT"),
      success: "PAUSE will be cleared by the runner on its next run",
      onDone: reload,
    });

  const histCols: Column<WindowRow>[] = [
    { key: "n", header: "Window", sort: (r) => r.n, csv: (r) => r.n, cell: (r) => <span className="font-mono text-[12px]">#{r.n}</span> },
    { key: "d", header: "Dates", sort: (r) => r.startsAt, csv: (r) => `${r.startsAt} → ${r.endsAt}`, cell: (r) => (
      <span className="text-[12px] text-fg-2">
        {day(r.startsAt)} → {day(r.endsAt)}
      </span>
    ) },
    { key: "e", header: "Entrants", align: "right", sort: (r) => r.entrants, csv: (r) => r.entrants, cell: (r) => <span className="k-num">{int(r.entrants)}</span> },
    { key: "q", header: "Qualified", align: "right", sort: (r) => r.qualified, csv: (r) => r.qualified, cell: (r) => <span className="k-num">{int(r.qualified)}</span> },
    { key: "f", header: "Fee revenue", align: "right", sort: (r) => r.revenueFeeUsd ?? 0, csv: (r) => r.revenueFeeUsd ?? "", cell: (r) => <span className="k-num text-fg-2">{usd(r.revenueFeeUsd)}</span> },
    { key: "p", header: "Prize cost", align: "right", sort: (r) => r.prizeCostUsd ?? 0, csv: (r) => r.prizeCostUsd ?? "", cell: (r) => <span className="k-num text-fg-2">{usd(r.prizeCostUsd)}</span> },
    { key: "k", header: "Cover", align: "right", sort: (r) => r.cover ?? 0, csv: (r) => r.cover ?? "", cell: (r) => <span className="k-num">{coverTxt(r.cover)}</span> },
    { key: "o", header: "Outcome", sort: (r) => r.outcome ?? "", csv: (r) => r.outcome ?? "", cell: (r) => (r.outcome ? <Chip size="sm" tone={r.outcome === "prizes" ? "gold" : r.outcome === "cash" ? "up" : "neutral"}>{r.outcome === "prizes" ? "Prizes" : r.outcome === "cash" ? "Cash" : r.outcome === "mixed" ? "Mixed" : "Rolled"}</Chip> : <span className="text-fg-3">—</span>) },
    { key: "c", header: "Cash paid", align: "right", sort: (r) => r.paidCashUsd, csv: (r) => r.paidCashUsd, cell: (r) => <span className="k-num">{usd(r.paidCashUsd)}</span> },
  ];

  return (
    <div className="pb-16">
      <PageHeader
        title="Trading Competition"
        subtitle="Entry by first-time deposit tier, ranked by qualifying lots over the window, prizes by position. Prizes are awarded in full only when the tier's fee revenue covers their cost; otherwise the published cash alternative applies. Structural changes take effect from the next window — the open window's published terms never change."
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
          {/* 1. PAUSE · stale / last error · warnings */}
          {st.paused && (
            <Card className="mb-4 border-down/40 bg-down/[0.06] px-5 py-4 sm:px-6">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div className="flex items-start gap-3">
                  <PauseCircle className="mt-0.5 size-5 shrink-0 text-down" />
                  <div>
                    <div className="text-[14px] font-semibold text-down">PAUSED — the runner stopped itself. No money moves and no winner is written while this is present.</div>
                    <div className="mt-1 text-[13px] text-fg-2">Reason: {st.pausedReason || "not recorded"}</div>
                    <div className="mt-1 text-[12px] text-fg-3">
                      {pauseClearPending ? (
                        <>
                          Clear requested {when(d.pauseClearedAt!)} by {d.pauseClearedBy}; the runner removes the PAUSE on its next run.
                        </>
                      ) : (
                        <>Clearing it here is audited; the runner continues on its next run and catches up what it missed.</>
                      )}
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
                  {st.lastError && (
                    <div className="text-fg-2">
                      Last error{st.lastErrorAt ? ` ${when(st.lastErrorAt)}` : ""}: {st.lastError}. The next run catches up by itself (entry detection, ranking, notices, settlement and the website check are idempotent).
                    </div>
                  )}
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

          {/* 2. state */}
          <Card className="px-5 py-5 sm:px-6">
            <div className="flex flex-wrap items-start justify-between gap-4">
              <div>
                <div className="flex flex-wrap items-center gap-3">
                  <span className="text-[16px] font-semibold">Trading Competition</span>
                  <Chip tone={STATE[d.state].tone}>● {STATE[d.state].label}</Chip>
                  <Chip tone={st.paused ? "down" : stale ? "warn" : "neutral"}>Last run {st.lastSuccessfulRun ? when(st.lastSuccessfulRun) : "—"}</Chip>
                  {st.nextRunAt && <Chip tone="neutral">Next run {when(st.nextRunAt)}</Chip>}
                  {d.state === "running" && <Chip tone="info">{countdown(w.end)}</Chip>}
                </div>
                <div className="mt-2 text-[13px] text-fg-2">
                  Window {n} · {day(w.start)} – {day(w.end)} · day {st.day ?? "—"} of {st.endDay ?? w.windowDays ?? 30} ·{" "}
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
                  {st.websiteCheck && (
                    <>
                      {" "}
                      · ezymex.com check {st.websiteCheck.ok ? "ok" : `FAILED: ${st.websiteCheck.detail ?? ""}`}
                      {st.websiteCheck.checkedAt ? ` (${when(st.websiteCheck.checkedAt)})` : ""}
                    </>
                  )}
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
            <KpiCard label="Prizes to fulfil" icon={<Trophy />} value={<span className="k-num">{int(pendingPrizes)}</span>} chip="physical prizes not delivered yet" chipTone={pendingPrizes > 0 ? "warn" : "neutral"} delay={0.12} />
          </div>

          {/* 3 → 9 */}
          <CoverGate tiers={st.tiers ?? []} prizes={d.prizes ?? []} multiple={multiple} />
          <PrizeEditor liveN={liveN} prizes={d.prizes ?? []} prizesNext={d.prizesNext ?? []} tiers={tiers} canWrite={perms.write} onSaved={reload} />
          <SettingsEditor live={w} settings={d.settings ?? null} canWrite={perms.write} nextN={liveN + 1} onSaved={reload} />
          <Entrants windowN={liveN} rows={d.entrants ?? []} grounds={grounds} board={st.leaderboard ?? {}} canWrite={perms.write} onDone={reload} />
          <Winners winners={d.winners ?? []} canWrite={perms.write} onDone={reload} />

          <Card className="mt-4 px-4 py-5 sm:px-6">
            <div className="mb-3 px-1 text-[14px] font-semibold">Window history</div>
            <DataTable
              columns={histCols}
              rows={d.history}
              dense
              pageSize={25}
              exportName="competition-windows"
              rowKey={(r) => String(r.n)}
              empty={<div className="py-8 text-center text-[12.5px] text-fg-3">No closed window yet. Window {n} closes on {endDay}.</div>}
            />
          </Card>

          <RulesPreview preview={d.rulesPreview ?? null} />
        </div>
      )}
      {act.node}
    </div>
  );
}
