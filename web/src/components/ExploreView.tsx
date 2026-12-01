import { useQuery } from "@tanstack/react-query";
import {
  ChevronLeft,
  ChevronRight,
  Loader2,
  Plus,
  SlidersHorizontal,
  Sparkles,
  X,
} from "lucide-react";
import { useState } from "react";
import { api } from "../api";
import type { MissionItem, StreamBasketItem } from "../types";
import { AudioClipButton } from "./AudioClipButton";
import { ExportMenu } from "./ExportMenu";
import { MultiSeriesExploreChart } from "./SmoothTrendCurve";
import { StanceBalanceBar } from "./StanceBalanceBar";

export function ExploreView({
  queries,
  missions,
  baskets,
  onQueriesChange,
  onCreateWatchFromTerm,
  onOpenInspector,
  onAskAnalystAboutComparison,
}: {
  queries: string[];
  missions: MissionItem[];
  baskets: StreamBasketItem[];
  onQueriesChange: (next: string[]) => void;
  onCreateWatchFromTerm: (term: string) => void;
  onOpenInspector: (missionId?: string) => void;
  onAskAnalystAboutComparison: (prompt: string) => void;
}) {
  const [hoursBack, setHoursBack] = useState<number>(24);
  const [basketId, setBasketId] = useState<string>("all");
  const [countryFilter, setCountryFilter] = useState<string>("");
  const [languageFilter, setLanguageFilter] = useState<string>("");
  const [metric, setMetric] = useState<"index" | "share">("index");

  const [addingSlot, setAddingSlot] = useState(false);
  const [slotInput, setSlotInput] = useState("");
  const [activeSeriesIdx, setActiveSeriesIdx] = useState(0);
  const [outletPage, setOutletPage] = useState(0);
  const [anglePage, setAnglePage] = useState(0);

  const { data: comparison, isFetching } = useQuery({
    queryKey: ["explore", queries, hoursBack, basketId, countryFilter, languageFilter],
    queryFn: () =>
      api.exploreSignals({
        queries,
        hoursBack,
        basketId,
        countries: countryFilter || undefined,
        languages: languageFilter || undefined,
      }),
  });

  const seriesList = comparison?.series || [];
  const focusedSeries = seriesList[Math.min(activeSeriesIdx, Math.max(0, seriesList.length - 1))] || null;

  const addComparisonQuery = (val: string) => {
    const clean = val.trim();
    if (!clean) return;
    const current = queries.length > 0 ? queries : seriesList.map((s) => s.query);
    if (!current.includes(clean) && current.length < 4) {
      onQueriesChange([...current, clean]);
    }
    setSlotInput("");
    setAddingSlot(false);
  };

  const removeQueryAt = (idx: number) => {
    const current = queries.length > 0 ? queries : seriesList.map((s) => s.query);
    const next = current.filter((_, i) => i !== idx);
    onQueriesChange(next);
    setActiveSeriesIdx(0);
  };

  // 5-row pagination (exact Google Trends Explore card rhythm)
  const pageSize = 5;
  const outlets = focusedSeries?.outlets || [];
  const outletMaxPage = Math.max(1, Math.ceil(outlets.length / pageSize));
  const safeOutletPage = Math.min(outletPage, outletMaxPage - 1);
  const visibleOutlets = outlets.slice(
    safeOutletPage * pageSize,
    safeOutletPage * pageSize + pageSize
  );

  const angles = focusedSeries?.rising_angles || [];
  const angleMaxPage = Math.max(1, Math.ceil(angles.length / pageSize));
  const safeAnglePage = Math.min(anglePage, angleMaxPage - 1);
  const visibleAngles = angles.slice(
    safeAnglePage * pageSize,
    safeAnglePage * pageSize + pageSize
  );

  const activeWatchIds = seriesList
    .filter((s) => s.kind === "watch")
    .map((s) => s.id);

  return (
    <div className="mx-auto max-w-6xl px-6 py-8 space-y-6">
      {/* Top Comparison Slot Cards (exact Google Trends Explore header) */}
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {seriesList.map((s, idx) => (
          <div
            key={s.id}
            onClick={() => {
              setActiveSeriesIdx(idx);
              setOutletPage(0);
              setAnglePage(0);
            }}
            className={`group relative flex cursor-pointer items-center justify-between gap-3 rounded-2xl border p-4 transition ${
              idx === activeSeriesIdx
                ? "border-white/[0.2] bg-[#16161d]"
                : "border-white/[0.08] bg-[#121217] hover:border-white/[0.15]"
            }`}
          >
            <div className="flex items-center gap-3 min-w-0">
              <span
                className="h-3 w-3 shrink-0 rounded-full"
                style={{ backgroundColor: s.color }}
              />
              <div className="min-w-0">
                <div className="truncate text-sm font-semibold text-white">{s.label}</div>
                <div className="mt-0.5 flex items-center gap-2 text-[11px] text-zinc-500">
                  <span>
                    {s.kind === "watch"
                      ? s.watch_status === "active"
                        ? "Live Watch"
                        : "Paused Watch"
                      : "Search term"}
                  </span>
                  {s.delta_pct !== 0 && (
                    <span
                      className={
                        s.delta_pct > 0 ? "text-emerald-400 font-mono" : "text-zinc-400 font-mono"
                      }
                    >
                      {s.delta_pct > 0 ? `+${s.delta_pct}%` : `${s.delta_pct}%`}
                    </span>
                  )}
                </div>
              </div>
            </div>

            <div className="flex items-center gap-1 shrink-0">
              {s.kind === "term" && (
                <button
                  type="button"
                  onClick={(e) => {
                    e.stopPropagation();
                    onCreateWatchFromTerm(s.label);
                  }}
                  title="Promote this search term to a persistent Live Watch"
                  className="rounded-full border border-white/[0.1] px-2 py-0.5 text-[10px] font-medium text-emerald-300 hover:bg-white/[0.08]"
                >
                  + Watch
                </button>
              )}
              {seriesList.length > 1 && (
                <button
                  type="button"
                  onClick={(e) => {
                    e.stopPropagation();
                    removeQueryAt(idx);
                  }}
                  className="rounded-lg p-1 text-zinc-500 opacity-70 hover:bg-white/[0.08] hover:text-white hover:opacity-100"
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              )}
            </div>
          </div>
        ))}

        {/* + Add Comparison Slot */}
        {seriesList.length < 4 && (
          <div className="flex items-center rounded-2xl border border-dashed border-white/[0.12] bg-white/[0.02] p-3.5">
            {!addingSlot ? (
              <button
                type="button"
                onClick={() => setAddingSlot(true)}
                className="flex w-full items-center gap-2.5 px-1 py-1 text-left text-sm font-medium text-zinc-400 transition hover:text-white"
              >
                <Plus className="h-4 w-4 text-emerald-400" />
                <span>Add comparison</span>
              </button>
            ) : (
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  addComparisonQuery(slotInput);
                }}
                className="w-full space-y-2"
              >
                <div className="flex items-center gap-1.5">
                  <input
                    autoFocus
                    value={slotInput}
                    onChange={(e) => setSlotInput(e.target.value)}
                    placeholder="Type term or pick Watch…"
                    className="w-full bg-transparent text-xs text-white placeholder-zinc-500 focus:outline-none"
                  />
                  <button
                    type="button"
                    onClick={() => setAddingSlot(false)}
                    className="text-zinc-500 hover:text-white"
                  >
                    <X className="h-3.5 w-3.5" />
                  </button>
                </div>
                {missions.length > 0 && (
                  <div className="flex flex-wrap gap-1 pt-0.5">
                    {missions
                      .filter((m) => !seriesList.some((s) => s.id === m.id))
                      .slice(0, 3)
                      .map((m) => (
                        <button
                          key={m.id}
                          type="button"
                          onClick={() => addComparisonQuery(m.id)}
                          className="max-w-[130px] truncate rounded-full bg-white/[0.06] px-2 py-0.5 text-[10px] text-zinc-300 hover:bg-white/[0.12]"
                        >
                          {m.title}
                        </button>
                      ))}
                  </div>
                )}
              </form>
            )}
          </div>
        )}
      </div>

      {/* Whisper-Quiet 4-Pill Scope Filter + Metric & Export Bar */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-white/[0.07] bg-[#121217] px-4 py-2.5">
        <div className="flex flex-wrap items-center gap-2">
          <select
            value={basketId}
            onChange={(e) => setBasketId(e.target.value)}
            className="rounded-full border border-white/[0.09] bg-white/[0.03] px-3 py-1 text-xs text-zinc-200 focus:outline-none"
          >
            <option value="all" className="bg-[#16161d]">
              All Captured Channels
            </option>
            {baskets.map((b) => (
              <option key={b.id} value={b.id} className="bg-[#16161d]">
                Bucket: {b.name}
              </option>
            ))}
          </select>

          <select
            value={hoursBack}
            onChange={(e) => setHoursBack(Number(e.target.value))}
            className="rounded-full border border-white/[0.09] bg-white/[0.03] px-3 py-1 text-xs text-zinc-200 focus:outline-none"
          >
            <option value={1} className="bg-[#16161d]">
              Past hour
            </option>
            <option value={6} className="bg-[#16161d]">
              Past 6 hours
            </option>
            <option value={24} className="bg-[#16161d]">
              Past 24 hours
            </option>
            <option value={168} className="bg-[#16161d]">
              Past 7 days
            </option>
          </select>

          <select
            value={countryFilter}
            onChange={(e) => setCountryFilter(e.target.value)}
            className="rounded-full border border-white/[0.09] bg-white/[0.03] px-3 py-1 text-xs text-zinc-200 focus:outline-none"
          >
            <option value="" className="bg-[#16161d]">
              Worldwide
            </option>
            <option value="US" className="bg-[#16161d]">
              United States (US)
            </option>
            <option value="CA" className="bg-[#16161d]">
              Canada (CA)
            </option>
            <option value="GB" className="bg-[#16161d]">
              United Kingdom (GB)
            </option>
            <option value="SA" className="bg-[#16161d]">
              Saudi Arabia (SA)
            </option>
            <option value="QA" className="bg-[#16161d]">
              Qatar (QA)
            </option>
            <option value="FR" className="bg-[#16161d]">
              France (FR)
            </option>
          </select>

          <select
            value={languageFilter}
            onChange={(e) => setLanguageFilter(e.target.value)}
            className="rounded-full border border-white/[0.09] bg-white/[0.03] px-3 py-1 text-xs text-zinc-200 focus:outline-none"
          >
            <option value="" className="bg-[#16161d]">
              All Languages
            </option>
            <option value="eng" className="bg-[#16161d]">
              English
            </option>
            <option value="ara" className="bg-[#16161d]">
              Arabic
            </option>
            <option value="spa" className="bg-[#16161d]">
              Spanish
            </option>
            <option value="fra" className="bg-[#16161d]">
              French
            </option>
          </select>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {/* Scale Toggle: 0-100 Google Trends Index vs Econometric % Airtime */}
          <div className="inline-flex rounded-full border border-white/[0.09] bg-black/30 p-0.5 text-[11px]">
            <button
              type="button"
              onClick={() => setMetric("index")}
              className={`rounded-full px-2.5 py-1 transition ${
                metric === "index"
                  ? "bg-white/[0.12] font-medium text-white"
                  : "text-zinc-400 hover:text-zinc-200"
              }`}
            >
              0–100 Index
            </button>
            <button
              type="button"
              onClick={() => setMetric("share")}
              className={`rounded-full px-2.5 py-1 transition ${
                metric === "share"
                  ? "bg-white/[0.12] font-medium text-white"
                  : "text-zinc-400 hover:text-zinc-200"
              }`}
            >
              % Airtime
            </button>
          </div>

          {seriesList.length >= 1 && (
            <button
              type="button"
              onClick={() =>
                onAskAnalystAboutComparison(
                  `Compare broadcast coverage, framing splits, and key verbatim quotes across: ${seriesList
                    .map((s) => s.label)
                    .join(" vs. ")}.`
                )
              }
              className="inline-flex items-center gap-1.5 rounded-full border border-emerald-400/30 bg-emerald-500/10 px-3 py-1.5 text-xs font-medium text-emerald-300 transition hover:bg-emerald-500/20"
            >
              <Sparkles className="h-3.5 w-3.5" />
              <span>AI Compare</span>
            </button>
          )}

          {focusedSeries?.kind === "watch" && (
            <button
              type="button"
              onClick={() => onOpenInspector(focusedSeries.id)}
              title="Open Technical Harness & Signal Math (⌘I)"
              className="inline-flex items-center gap-1 rounded-full border border-white/[0.09] bg-white/[0.03] px-3 py-1.5 text-xs text-zinc-300 hover:bg-white/[0.08] hover:text-white"
            >
              <SlidersHorizontal className="h-3.5 w-3.5" />
              <span>Harness</span>
            </button>
          )}

          <ExportMenu
            queries={seriesList.map((s) => s.query)}
            missionIds={activeWatchIds}
            hoursBack={hoursBack}
            basketId={basketId}
            countries={countryFilter || undefined}
            languages={languageFilter || undefined}
          />
        </div>
      </div>

      {/* HERO CARD: Broadcast Attention Over Time */}
      <section className="rounded-2xl border border-white/[0.08] bg-[#121217] p-6 space-y-5">
        <div className="flex items-center justify-between gap-3">
          <div>
            <h2 className="text-base font-semibold text-white">Broadcast attention over time</h2>
            <p className="text-xs text-zinc-500">
              {metric === "index"
                ? "Numbers represent broadcast share relative to the peak point on the chart (100 = peak attention)."
                : "Percentage of total transcribed TV speech segments matching each topic (denominator-controlled)."}
              {comparison &&
                ` · N = ${comparison.total_segments_denominator.toLocaleString()} speech segments`}
            </p>
          </div>
          <div className="flex items-center gap-2">
            {isFetching && <Loader2 className="h-4 w-4 animate-spin text-zinc-500" />}
            <ExportMenu
              compact={true}
              queries={seriesList.map((s) => s.query)}
              missionIds={activeWatchIds}
              hoursBack={hoursBack}
              basketId={basketId}
              countries={countryFilter || undefined}
              languages={languageFilter || undefined}
            />
          </div>
        </div>

        {comparison ? (
          <MultiSeriesExploreChart comparison={comparison} metric={metric} />
        ) : (
          <div className="py-20 text-center text-xs text-zinc-500">Loading trend curves…</div>
        )}
      </section>

      {/* CARD 2: Survey-Style Net Stance & Framing Polarity Comparison */}
      {seriesList.length > 0 && (
        <section className="rounded-2xl border border-white/[0.08] bg-[#121217] p-6 space-y-4">
          <div>
            <h2 className="text-base font-semibold text-white">Broadcast stance & sentiment balance</h2>
            <p className="text-xs text-zinc-500">
              Survey-style Net Stance Index (% Supportive minus % Critical across verified broadcast segments)
            </p>
          </div>

          <div className="grid grid-cols-1 gap-5 md:grid-cols-2">
            {seriesList.map((s) => (
              <div
                key={s.id}
                className="rounded-xl border border-white/[0.06] bg-white/[0.02] p-4 space-y-3"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="flex items-center gap-2 text-sm font-medium text-white">
                    <span
                      className="h-2.5 w-2.5 rounded-full"
                      style={{ backgroundColor: s.color }}
                    />
                    <span className="truncate">{s.label}</span>
                  </span>
                  <span className="font-mono text-xs text-zinc-400">
                    {s.total_hits} mentions
                  </span>
                </div>
                <StanceBalanceBar
                  supportive={s.stance_breakdown.supportive}
                  neutral={s.stance_breakdown.neutral}
                  critical={s.stance_breakdown.critical}
                  netScore={s.net_stance_score}
                />
              </div>
            ))}
          </div>
        </section>
      )}

      {/* BOTTOM 2-CARD SYMMETRIC GRID (Paginated 5 rows max per card, Google Trends style) */}
      {focusedSeries && (
        <div className="space-y-3">
          {seriesList.length > 1 && (
            <div className="flex items-center gap-2 text-xs text-zinc-400">
              <span>Detailed breakdown for:</span>
              {seriesList.map((s, idx) => (
                <button
                  key={s.id}
                  type="button"
                  onClick={() => {
                    setActiveSeriesIdx(idx);
                    setOutletPage(0);
                    setAnglePage(0);
                  }}
                  className={`inline-flex items-center gap-1.5 rounded-full px-3 py-1 transition ${
                    idx === activeSeriesIdx
                      ? "bg-white/[0.11] font-medium text-white"
                      : "text-zinc-400 hover:bg-white/[0.05]"
                  }`}
                >
                  <span className="h-2 w-2 rounded-full" style={{ backgroundColor: s.color }} />
                  <span>{s.label}</span>
                </button>
              ))}
            </div>
          )}

          <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
            {/* LEFT CARD: Breakdown by TV Network */}
            <div className="flex flex-col justify-between rounded-2xl border border-white/[0.08] bg-[#121217] p-6 space-y-4">
              <div className="space-y-4">
                <div className="flex items-center justify-between">
                  <div>
                    <h3 className="text-base font-semibold text-white">Intensity by network</h3>
                    <p className="text-xs text-zinc-500">Top outlets airing “{focusedSeries.label}”</p>
                  </div>
                  <ExportMenu
                    compact={true}
                    queries={[focusedSeries.query]}
                    missionIds={focusedSeries.kind === "watch" ? [focusedSeries.id] : []}
                    hoursBack={hoursBack}
                  />
                </div>

                {visibleOutlets.length === 0 ? (
                  <p className="py-8 text-center text-xs text-zinc-500">
                    No network mentions in this time window.
                  </p>
                ) : (
                  <div className="divide-y divide-white/[0.05]">
                    {visibleOutlets.map((o, i) => (
                      <div key={o.channel_name} className="flex items-center gap-3 py-3 text-xs">
                        <span className="w-5 font-mono text-zinc-500">
                          {safeOutletPage * pageSize + i + 1}
                        </span>
                        <div className="min-w-0 flex-1">
                          <div className="flex items-center justify-between gap-2">
                            <span className="truncate font-medium text-zinc-100">
                              {o.channel_name}{" "}
                              <span className="font-normal text-zinc-500">({o.country})</span>
                            </span>
                            <span className="font-mono text-zinc-300 tabular-nums">
                              {o.hits}
                            </span>
                          </div>
                          <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-white/[0.05]">
                            <div
                              style={{
                                width: `${o.relative_bar_pct}%`,
                                backgroundColor: focusedSeries.color,
                              }}
                              className="h-full rounded-full"
                            />
                          </div>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              {outlets.length > pageSize && (
                <div className="flex items-center justify-center gap-3 pt-2 text-xs text-zinc-500">
                  <button
                    type="button"
                    disabled={safeOutletPage === 0}
                    onClick={() => setOutletPage((p) => Math.max(0, p - 1))}
                    className="rounded p-1 hover:bg-white/[0.07] disabled:opacity-30"
                  >
                    <ChevronLeft className="h-4 w-4" />
                  </button>
                  <span>
                    Showing {safeOutletPage * pageSize + 1}–
                    {Math.min(outlets.length, (safeOutletPage + 1) * pageSize)} of {outlets.length}
                  </span>
                  <button
                    type="button"
                    disabled={safeOutletPage >= outletMaxPage - 1}
                    onClick={() => setOutletPage((p) => Math.min(outletMaxPage - 1, p + 1))}
                    className="rounded p-1 hover:bg-white/[0.07] disabled:opacity-30"
                  >
                    <ChevronRight className="h-4 w-4" />
                  </button>
                </div>
              )}
            </div>

            {/* RIGHT CARD: Rising Angles & First-Mover Propagation Lag */}
            <div className="flex flex-col justify-between rounded-2xl border border-white/[0.08] bg-[#121217] p-6 space-y-4">
              <div className="space-y-4">
                <div className="flex items-center justify-between">
                  <div>
                    <h3 className="text-base font-semibold text-white">Rising story angles</h3>
                    <p className="text-xs text-zinc-500">
                      First-mover attribution & cross-network pickup speed
                    </p>
                  </div>
                </div>

                {visibleAngles.length === 0 ? (
                  <p className="py-8 text-center text-xs text-zinc-500">
                    No distinct story clusters formed in this window yet.
                  </p>
                ) : (
                  <div className="divide-y divide-white/[0.05]">
                    {visibleAngles.map((ang, i) => (
                      <div
                        key={ang.id}
                        className="flex items-center justify-between gap-3 py-3 text-xs"
                      >
                        <div className="flex items-start gap-3 min-w-0">
                          <span className="mt-0.5 w-5 shrink-0 font-mono text-zinc-500">
                            {safeAnglePage * pageSize + i + 1}
                          </span>
                          <div className="min-w-0">
                            <div className="truncate font-medium text-zinc-100">{ang.title}</div>
                            <div className="mt-0.5 truncate text-[11px] text-zinc-500">
                              1st: {ang.first_seen_channel}
                              {ang.pickup_lag_min !== null &&
                                ` · +${ang.pickup_lag_min}m pickup`}
                            </div>
                          </div>
                        </div>

                        <div className="flex items-center gap-2 shrink-0">
                          <span
                            className={`font-mono text-[11px] ${
                              ang.badge === "Breakout"
                                ? "font-semibold text-emerald-300"
                                : "text-zinc-400"
                            }`}
                          >
                            {ang.badge}
                          </span>
                          <button
                            type="button"
                            onClick={() => onCreateWatchFromTerm(ang.title)}
                            title="Spin off as dedicated Watch"
                            className="rounded-full border border-white/[0.09] px-2 py-0.5 text-[10px] text-zinc-300 hover:bg-white/[0.08] hover:text-white"
                          >
                            + Watch
                          </button>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              {angles.length > pageSize && (
                <div className="flex items-center justify-center gap-3 pt-2 text-xs text-zinc-500">
                  <button
                    type="button"
                    disabled={safeAnglePage === 0}
                    onClick={() => setAnglePage((p) => Math.max(0, p - 1))}
                    className="rounded p-1 hover:bg-white/[0.07] disabled:opacity-30"
                  >
                    <ChevronLeft className="h-4 w-4" />
                  </button>
                  <span>
                    Showing {safeAnglePage * pageSize + 1}–
                    {Math.min(angles.length, (safeAnglePage + 1) * pageSize)} of {angles.length}
                  </span>
                  <button
                    type="button"
                    disabled={safeAnglePage >= angleMaxPage - 1}
                    onClick={() => setAnglePage((p) => Math.min(angleMaxPage - 1, p + 1))}
                    className="rounded p-1 hover:bg-white/[0.07] disabled:opacity-30"
                  >
                    <ChevronRight className="h-4 w-4" />
                  </button>
                </div>
              )}
            </div>
          </div>

          {/* Compact Sample Verbatim Proof Row */}
          {focusedSeries.sample_quotes.length > 0 && (
            <div className="rounded-2xl border border-white/[0.08] bg-[#121217] p-6 space-y-3">
              <h3 className="text-sm font-semibold text-white">
                Verbatim proof on air · {focusedSeries.label}
              </h3>
              <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
                {focusedSeries.sample_quotes.slice(0, 3).map((q) => (
                  <div
                    key={q.id}
                    className="flex flex-col justify-between rounded-xl border border-white/[0.06] bg-white/[0.02] p-3.5 space-y-2.5"
                  >
                    <p className="line-clamp-3 text-xs leading-relaxed text-zinc-200">
                      “{q.quote}”
                    </p>
                    <div className="flex items-center justify-between text-[11px] text-zinc-500">
                      <span className="truncate font-medium text-zinc-300">
                        {q.channel_name} ({q.country})
                      </span>
                      <AudioClipButton url={q.audio_url} label="Play" />
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
