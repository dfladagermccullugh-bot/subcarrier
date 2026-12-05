import { useQuery } from "@tanstack/react-query";
import { Plus, SlidersHorizontal, Sparkles, X } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { api } from "../api";
import type { MissionItem, StreamBasketItem } from "../types";
import { ExportMenu } from "./ExportMenu";
import { SettleCounter } from "./SettleCounter";
import { QuoteCard, StanceBalanceBar } from "./SignalWidgets";
import { MultiSeriesExploreChart, Pager } from "./SmoothTrendCurve";
import { Button, EmptyState, ExploreSkeleton, SegmentedControl, SelectField } from "./ui";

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
  const [hoursBack, setHoursBack] = useState(24);
  const [basketId, setBasketId] = useState("all");
  const [countryFilter, setCountryFilter] = useState("");
  const [languageFilter, setLanguageFilter] = useState("");
  const [metric, setMetric] = useState<"index" | "share" | "stance">("index");
  const [addingSlot, setAddingSlot] = useState(false);
  const [slotInput, setSlotInput] = useState("");
  const [activeSeriesIdx, setActiveSeriesIdx] = useState(0);
  const [selectedBucketIdx, setSelectedBucketIdx] = useState<number | null>(null);
  const [selectedOutlet, setSelectedOutlet] = useState<string | null>(null);
  const [outletPage, setOutletPage] = useState(0);
  const [anglePage, setAnglePage] = useState(0);

  const { data: comparison, isLoading, isFetching } = useQuery({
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

  useEffect(() => {
    setSelectedBucketIdx(null);
    setSelectedOutlet(null);
  }, [queries, hoursBack, basketId, countryFilter, languageFilter]);

  const seriesList = comparison?.series || [];
  const focusedSeries = seriesList[Math.min(activeSeriesIdx, Math.max(0, seriesList.length - 1))] || null;
  const currentQueries = () => (queries.length > 0 ? queries : seriesList.map((s) => s.query));
  const addSlot = (val: string) => {
    const c = val.trim();
    const cur = currentQueries();
    if (c && !cur.includes(c) && cur.length < 4) onQueriesChange([...cur, c]);
    setSlotInput("");
    setAddingSlot(false);
  };

  const pageSize = 5;
  const outlets = focusedSeries?.outlets || [];
  const safeOP = Math.min(outletPage, Math.max(0, Math.ceil(outlets.length / pageSize) - 1));
  const angles = focusedSeries?.rising_angles || [];
  const safeAP = Math.min(anglePage, Math.max(0, Math.ceil(angles.length / pageSize) - 1));
  const activeWatchIds = seriesList.filter((s) => s.kind === "watch").map((s) => s.id);

  const pinnedBucketIso = selectedBucketIdx !== null ? comparison?.buckets_utc?.[selectedBucketIdx] ?? null : null;
  const pinnedBucketLabel = useMemo(() => {
    if (!pinnedBucketIso || !comparison) return null;
    const d = new Date(pinnedBucketIso);
    return comparison.hours_back <= 24
      ? d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })
      : d.toLocaleDateString([], { month: "short", day: "numeric", hour: "numeric" });
  }, [pinnedBucketIso, comparison]);

  // Interactive quote cross-filtering: responds to clicked chart bucket AND clicked network row!
  const filteredQuotes = useMemo(() => {
    const base = focusedSeries?.sample_quotes || [];
    return base.filter((q) => {
      if (selectedOutlet && q.channel_name !== selectedOutlet) return false;
      if (pinnedBucketIso && comparison && q.created_at) {
        const bStart = new Date(pinnedBucketIso).getTime();
        const bEnd = bStart + comparison.bucket_minutes * 60_000;
        const qTs = new Date(q.created_at.endsWith("Z") || q.created_at.includes("+") ? q.created_at : `${q.created_at}Z`).getTime();
        if (!Number.isNaN(qTs) && (qTs < bStart || qTs >= bEnd)) return false;
      }
      return true;
    });
  }, [focusedSeries, selectedOutlet, pinnedBucketIso, comparison]);

  const metricDescription =
    metric === "index"
      ? "Peak-normalized broadcast share (100 = highest observed point in window)."
      : metric === "share"
        ? "Percentage of total transcribed TV speech segments matching each series."
        : "Net broadcast stance over time (% Supportive minus % Critical, −100 to +100).";

  return (
    <div className="mx-auto w-full max-w-[1120px] px-8 py-12 space-y-12">
      {/* One Clear Page Headline + Single Primary Export Action */}
      <div className="space-y-6">
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div className="space-y-2">
            <h1 className="type-headline">Explore</h1>
            <p className="type-meta text-[#59636a]">
              {comparison ? (
                <>
                  {comparison.window_mode === "live" ? "Live window" : "Last active window"} ·{" "}
                  <span className="type-mono text-[#1b2024]">
                    N = <SettleCounter value={comparison.total_segments_denominator} aria-label="Broadcast speech segments:" />
                  </span>{" "}
                  speech segments
                  {isFetching && " · Updating…"}
                </>
              ) : (
                "Compare broadcast attention, editorial stance, and first-mover pickup across networks."
              )}
            </p>
          </div>
          <div className="flex items-center gap-2">
            {seriesList.length >= 1 && (
              <Button
                variant="secondary"
                onClick={() =>
                  onAskAnalystAboutComparison(
                    `Compare broadcast coverage, framing splits, and key verbatim quotes across: ${seriesList.map((s) => s.label).join(" vs. ")}.`
                  )
                }
              >
                <Sparkles className="h-4 w-4 text-[#0b7c76]" aria-hidden="true" />
                <span>AI Compare</span>
              </Button>
            )}
            <ExportMenu
              primary
              queries={seriesList.map((s) => s.query)}
              missionIds={activeWatchIds}
              hoursBack={hoursBack}
              basketId={basketId}
              countries={countryFilter || undefined}
              languages={languageFilter || undefined}
            />
          </div>
        </div>

        {/* Series Comparison Strip — Flat Hairline Tabs */}
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {seriesList.map((s, idx) => {
            const selected = idx === activeSeriesIdx;
            return (
              <div
                key={s.id}
                role="button"
                tabIndex={0}
                onClick={() => {
                  setActiveSeriesIdx(idx);
                  setSelectedOutlet(null);
                  setOutletPage(0);
                  setAnglePage(0);
                }}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    setActiveSeriesIdx(idx);
                    setSelectedOutlet(null);
                    setOutletPage(0);
                    setAnglePage(0);
                  }
                }}
                className={`pressable flex cursor-pointer items-center justify-between gap-3 rounded-lg border px-4 py-3 ${
                  selected ? "border-[#1b2024] bg-[#f6f8f9]" : "border-[#e3e8ec] bg-white hover:border-[#c5ced4]"
                }`}
              >
                <div className="flex items-center gap-3 min-w-0">
                  <span className="h-2.5 w-2.5 shrink-0 rounded-full" style={{ backgroundColor: s.color }} />
                  <div className="min-w-0">
                    <div className="truncate type-meta font-semibold text-[#1b2024]">{s.label}</div>
                    <div className="type-mono text-[#59636a]">
                      <SettleCounter value={s.total_hits} /> hits · {s.kind === "watch" ? (s.watch_status === "active" ? "Live" : "Paused") : "Term"}
                    </div>
                  </div>
                </div>
                <div className="flex items-center gap-1 shrink-0">
                  {s.kind === "term" && (
                    <Button
                      variant="ghost"
                      size="sm"
                      onClick={(e) => {
                        e.stopPropagation();
                        onCreateWatchFromTerm(s.label);
                      }}
                    >
                      + Watch
                    </Button>
                  )}
                  {seriesList.length > 1 && (
                    <button
                      type="button"
                      aria-label={`Remove ${s.label} from comparison`}
                      onClick={(e) => {
                        e.stopPropagation();
                        onQueriesChange(currentQueries().filter((_, i) => i !== idx));
                        setActiveSeriesIdx(0);
                      }}
                      className="pressable inline-flex h-8 w-8 items-center justify-center rounded-lg text-[#59636a] hover:bg-[#edf1f3] hover:text-[#1b2024] cursor-pointer"
                    >
                      <X className="h-4 w-4" />
                    </button>
                  )}
                </div>
              </div>
            );
          })}

          {seriesList.length < 4 && (
            <div className="flex items-center rounded-lg border border-dashed border-[#c5ced4] bg-white px-4 py-3">
              {!addingSlot ? (
                <button
                  type="button"
                  onClick={() => setAddingSlot(true)}
                  className="pressable flex w-full items-center gap-2 text-left type-meta font-medium text-[#59636a] hover:text-[#1b2024] cursor-pointer"
                >
                  <Plus className="h-4 w-4 text-[#0b7c76]" aria-hidden="true" />
                  <span>Add comparison</span>
                </button>
              ) : (
                <form
                  onSubmit={(e) => {
                    e.preventDefault();
                    addSlot(slotInput);
                  }}
                  className="w-full space-y-2"
                >
                  <div className="flex items-center gap-2">
                    <input
                      autoFocus
                      value={slotInput}
                      onChange={(e) => setSlotInput(e.target.value)}
                      placeholder="Term or Watch…"
                      className="w-full bg-transparent type-meta text-[#1b2024] placeholder-[#59636a] focus:outline-none"
                    />
                    <button type="button" onClick={() => setAddingSlot(false)} aria-label="Cancel add comparison" className="text-[#59636a] hover:text-[#1b2024] cursor-pointer">
                      <X className="h-4 w-4" />
                    </button>
                  </div>
                  {missions.length > 0 && (
                    <div className="flex flex-wrap gap-2">
                      {missions
                        .filter((m) => !seriesList.some((s) => s.id === m.id))
                        .slice(0, 3)
                        .map((m) => (
                          <button
                            key={m.id}
                            type="button"
                            onClick={() => addSlot(m.id)}
                            className="pressable max-w-[140px] truncate rounded-md border border-[#e3e8ec] bg-[#f6f8f9] px-2 py-1 type-meta text-[#1b2024] hover:border-[#0b7c76] cursor-pointer"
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

        {/* Quiet Single-Row Controls */}
        <div className="flex flex-wrap items-center justify-between gap-3 border-y border-[#e3e8ec] py-4">
          <div className="flex flex-wrap items-center gap-2">
            <SelectField size="sm" value={basketId} onChange={(e) => setBasketId(e.target.value)} aria-label="Filter by Channel Bucket">
              <option value="all">All Channels</option>
              {baskets.map((b) => (
                <option key={b.id} value={b.id}>
                  {b.name}
                </option>
              ))}
            </SelectField>
            <SelectField size="sm" value={hoursBack} onChange={(e) => setHoursBack(Number(e.target.value))} aria-label="Time window">
              {([
                [1, "Past hour"],
                [6, "Past 6h"],
                [24, "Past 24h"],
                [168, "Past 7d"],
              ] as const).map(([v, l]) => (
                <option key={v} value={v}>
                  {l}
                </option>
              ))}
            </SelectField>
            <SelectField size="sm" value={countryFilter} onChange={(e) => setCountryFilter(e.target.value)} aria-label="Country scope">
              {([
                ["", "Worldwide"],
                ["US", "United States"],
                ["CA", "Canada"],
                ["GB", "United Kingdom"],
                ["SA", "Saudi Arabia"],
                ["QA", "Qatar"],
                ["FR", "France"],
              ] as const).map(([v, l]) => (
                <option key={v} value={v}>
                  {l}
                </option>
              ))}
            </SelectField>
            <SelectField size="sm" value={languageFilter} onChange={(e) => setLanguageFilter(e.target.value)} aria-label="Language scope">
              {([
                ["", "All Languages"],
                ["eng", "English"],
                ["ara", "Arabic"],
                ["spa", "Spanish"],
                ["fra", "French"],
              ] as const).map(([v, l]) => (
                <option key={v} value={v}>
                  {l}
                </option>
              ))}
            </SelectField>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <SegmentedControl
              ariaLabel="Chart metric"
              value={metric}
              onChange={setMetric}
              options={[
                { value: "index", label: "0–100 Index" },
                { value: "share", label: "% Airtime" },
                { value: "stance", label: "Net Stance" },
              ]}
            />
            {focusedSeries?.kind === "watch" && (
              <Button variant="ghost" size="sm" onClick={() => onOpenInspector(focusedSeries.id)}>
                <SlidersHorizontal className="h-4 w-4" aria-hidden="true" />
                <span>Harness</span>
              </Button>
            )}
          </div>
        </div>
      </div>

      {/* Main Comparison Body — Doubled Section Separation (space-y-12), Zero Nested Cards */}
      {isLoading || !comparison ? (
        <ExploreSkeleton />
      ) : (
        <div className="space-y-12">
          {/* 1. Interactive Broadcast Attention Chart */}
          <section className="space-y-6">
            <div className="flex flex-wrap items-end justify-between gap-4">
              <div className="space-y-1">
                <h2 className="type-title">Broadcast attention over time</h2>
                <p className="type-meta text-[#59636a]">{metricDescription} Click any point to filter on-air quotes below.</p>
              </div>
              {pinnedBucketLabel && (
                <button
                  type="button"
                  onClick={() => setSelectedBucketIdx(null)}
                  className="pressable inline-flex h-8 items-center gap-2 rounded-lg border border-[#0b7c76] bg-[#e8f8f7] px-3 type-meta font-semibold text-[#086560] cursor-pointer"
                >
                  <span>Window pinned: {pinnedBucketLabel}</span>
                  <X className="h-3.5 w-3.5" aria-hidden="true" />
                </button>
              )}
            </div>
            <MultiSeriesExploreChart
              comparison={comparison}
              metric={metric}
              selectedBucketIdx={selectedBucketIdx}
              onSelectBucket={setSelectedBucketIdx}
            />
          </section>

          {/* 2. Stance & Sentiment Balance — Flat Grid Separated by Hairlines */}
          {seriesList.length > 0 && (
            <section className="border-t border-[#e3e8ec] pt-12 space-y-6">
              <div className="space-y-1">
                <h2 className="type-title">Broadcast stance & sentiment balance</h2>
                <p className="type-meta text-[#59636a]">Survey-style Net Stance Index (% Supportive minus % Critical across coded broadcast clips).</p>
              </div>
              <div className="grid grid-cols-1 gap-8 md:grid-cols-2">
                {seriesList.map((s) => (
                  <div key={s.id} className="space-y-4">
                    <div className="flex items-center justify-between gap-4">
                      <span className="flex items-center gap-2 type-body font-semibold text-[#1b2024] min-w-0">
                        <span className="h-2.5 w-2.5 shrink-0 rounded-full" style={{ backgroundColor: s.color }} />
                        <span className="truncate">{s.label}</span>
                      </span>
                      <span className="type-mono text-[#59636a] shrink-0">{s.total_hits} mentions</span>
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

          {/* 3. Focused Series Deep Dive: Interactive Outlets + Rising Angles + Filtered Verbatim Proof */}
          {focusedSeries && (
            <div className="border-t border-[#e3e8ec] pt-12 space-y-12">
              {seriesList.length > 1 && (
                <div className="flex flex-wrap items-center gap-2 type-meta">
                  <span className="text-[#59636a] mr-2">Detailed breakdown:</span>
                  {seriesList.map((s, idx) => (
                    <button
                      key={s.id}
                      type="button"
                      onClick={() => {
                        setActiveSeriesIdx(idx);
                        setSelectedOutlet(null);
                        setOutletPage(0);
                        setAnglePage(0);
                      }}
                      className={`pressable inline-flex h-8 items-center gap-2 rounded-lg border px-3 cursor-pointer ${
                        idx === activeSeriesIdx
                          ? "border-[#1b2024] bg-[#f6f8f9] font-semibold text-[#1b2024]"
                          : "border-[#e3e8ec] bg-white text-[#59636a] hover:text-[#1b2024]"
                      }`}
                    >
                      <span className="h-2 w-2 rounded-full" style={{ backgroundColor: s.color }} />
                      <span>{s.label}</span>
                    </button>
                  ))}
                </div>
              )}

              <div className="grid grid-cols-1 gap-12 lg:grid-cols-2">
                {/* Intensity by Network (Clickable Cross-Filter!) */}
                <section className="space-y-6">
                  <div className="flex items-end justify-between gap-4">
                    <div className="space-y-1">
                      <h3 className="type-title">Intensity by network</h3>
                      <p className="type-meta text-[#59636a]">Click any network to filter quotes below.</p>
                    </div>
                    {selectedOutlet && (
                      <button
                        type="button"
                        onClick={() => setSelectedOutlet(null)}
                        className="pressable inline-flex h-8 items-center gap-1 rounded-lg border border-[#0b7c76] bg-[#e8f8f7] px-3 type-meta font-semibold text-[#086560] cursor-pointer"
                      >
                        <span>{selectedOutlet}</span>
                        <X className="h-3.5 w-3.5" aria-hidden="true" />
                      </button>
                    )}
                  </div>

                  {outlets.length === 0 ? (
                    <EmptyState
                      title="No network mentions in this window"
                      description="Broaden the time window to 7 days or remove country/language filters to inspect earlier coverage."
                      actionLabel={hoursBack < 168 ? "Expand to 7 days" : "Reset filters"}
                      onAction={() => {
                        if (hoursBack < 168) setHoursBack(168);
                        else {
                          setBasketId("all");
                          setCountryFilter("");
                          setLanguageFilter("");
                        }
                      }}
                    />
                  ) : (
                    <div className="divide-y divide-[#e3e8ec] border-y border-[#e3e8ec]">
                      {outlets.slice(safeOP * pageSize, (safeOP + 1) * pageSize).map((o, i) => {
                        const isPicked = selectedOutlet === o.channel_name;
                        return (
                          <button
                            key={o.channel_name}
                            type="button"
                            onClick={() => setSelectedOutlet(isPicked ? null : o.channel_name)}
                            className={`pressable flex w-full items-center gap-4 py-4 px-2 text-left cursor-pointer ${
                              isPicked ? "bg-[#e8f8f7]" : "hover:bg-[#f6f8f9]"
                            }`}
                          >
                            <span className="w-6 type-mono text-[#59636a]">{safeOP * pageSize + i + 1}</span>
                            <div className="min-w-0 flex-1 space-y-2">
                              <div className="flex items-center justify-between gap-4">
                                <span className="truncate type-meta font-semibold text-[#1b2024]">
                                  {o.channel_name} <span className="font-normal text-[#59636a]">({o.country})</span>
                                </span>
                                <span className="type-mono text-[#1b2024]">{o.hits}</span>
                              </div>
                              <div className="h-1.5 w-full overflow-hidden rounded-full bg-[#e3e8ec]">
                                <div style={{ width: `${o.relative_bar_pct}%`, backgroundColor: focusedSeries.color }} className="h-full rounded-full" />
                              </div>
                            </div>
                          </button>
                        );
                      })}
                    </div>
                  )}
                  <Pager page={safeOP} pageSize={pageSize} total={outlets.length} onChange={setOutletPage} />
                </section>

                {/* Rising Story Angles */}
                <section className="space-y-6">
                  <div className="space-y-1">
                    <h3 className="type-title">Rising story angles</h3>
                    <p className="type-meta text-[#59636a]">First-mover network attribution and pickup lag.</p>
                  </div>
                  {angles.length === 0 ? (
                    <EmptyState
                      title="No distinct story clusters yet"
                      description="Story clusters appear automatically as multiple broadcasts cover the same narrative angle."
                      actionLabel="Track as standing Watch"
                      onAction={() => onCreateWatchFromTerm(focusedSeries.label)}
                    />
                  ) : (
                    <div className="divide-y divide-[#e3e8ec] border-y border-[#e3e8ec]">
                      {angles.slice(safeAP * pageSize, (safeAP + 1) * pageSize).map((ang, i) => (
                        <div key={ang.id} className="flex items-center justify-between gap-4 py-4">
                          <div className="flex items-start gap-4 min-w-0">
                            <span className="mt-0.5 w-6 shrink-0 type-mono text-[#59636a]">{safeAP * pageSize + i + 1}</span>
                            <div className="min-w-0 space-y-1">
                              <div className="truncate type-meta font-semibold text-[#1b2024]">{ang.title}</div>
                              <div className="truncate type-meta text-[#59636a]">
                                1st: {ang.first_seen_channel}
                                {ang.pickup_lag_min !== null && <span className="type-mono"> · +{ang.pickup_lag_min}m lag</span>}
                              </div>
                            </div>
                          </div>
                          <div className="flex items-center gap-3 shrink-0">
                            <span className={`type-mono ${ang.badge === "Breakout" ? "font-semibold text-[#b45309]" : "text-[#59636a]"}`}>
                              {ang.badge}
                            </span>
                            <Button variant="secondary" size="sm" onClick={() => onCreateWatchFromTerm(ang.title)}>
                              + Watch
                            </Button>
                          </div>
                        </div>
                      ))}
                    </div>
                  )}
                  <Pager page={safeAP} pageSize={pageSize} total={angles.length} onChange={setAnglePage} />
                </section>
              </div>

              {/* Verbatim On-Air Proof — Reacts Live to Chart Scrub & Network Cross-Filter */}
              <section className="border-t border-[#e3e8ec] pt-12 space-y-4">
                <div className="flex flex-wrap items-baseline justify-between gap-4">
                  <div className="space-y-1">
                    <h3 className="type-title">Verbatim proof on air · {focusedSeries.label}</h3>
                    <p className="type-meta text-[#59636a]">
                      {pinnedBucketLabel || selectedOutlet ? (
                        <>
                          Showing <span className="type-mono text-[#1b2024]">{filteredQuotes.length}</span> matching clip(s)
                          {pinnedBucketLabel && ` in ${pinnedBucketLabel}`}
                          {selectedOutlet && ` on ${selectedOutlet}`}
                        </>
                      ) : (
                        "Audio-verified broadcast excerpts linked directly to their original capture."
                      )}
                    </p>
                  </div>
                  {(pinnedBucketLabel || selectedOutlet) && (
                    <Button
                      variant="ghost"
                      size="sm"
                      onClick={() => {
                        setSelectedBucketIdx(null);
                        setSelectedOutlet(null);
                      }}
                    >
                      Show all quotes
                    </Button>
                  )}
                </div>

                {filteredQuotes.length === 0 ? (
                  <EmptyState
                    title="No quotes in this filtered slice"
                    description="Clear the pinned time bucket or selected network filter to view all verified quotes in this window."
                    actionLabel="Clear slice filters"
                    onAction={() => {
                      setSelectedBucketIdx(null);
                      setSelectedOutlet(null);
                    }}
                  />
                ) : (
                  <div className="border-t border-[#e3e8ec]">
                    {filteredQuotes.slice(0, 6).map((q) => (
                      <QuoteCard
                        key={q.id}
                        quote={q.quote}
                        quoteSrc={q.quote_src}
                        langSrc={q.lang_src}
                        channelName={q.channel_name}
                        country={q.country}
                        sentiment={q.sentiment}
                        stance={q.stance}
                        createdAt={q.created_at}
                        audioUrl={q.audio_url}
                      />
                    ))}
                  </div>
                )}
              </section>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
