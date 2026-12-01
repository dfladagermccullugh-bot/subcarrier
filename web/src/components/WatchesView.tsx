import {
  ArrowUpRight,
  ChevronLeft,
  ChevronRight,
  Layers,
  Plus,
  RefreshCw,
  SlidersHorizontal,
  X,
} from "lucide-react";
import { useMemo, useState } from "react";
import type { DiscoverySuggestion, MissionItem, StreamBasketItem } from "../types";
import { formatTimeAgo, regimeMeta } from "../utils/format";
import { AudioClipButton } from "./AudioClipButton";
import { DiscoveryPills } from "./DiscoveryPills";
import { EditorialBrief } from "./EditorialBrief";
import { ExportMenu } from "./ExportMenu";
import { MiniAreaCurve } from "./SmoothTrendCurve";
import { StanceBalanceBar } from "./StanceBalanceBar";

export function WatchesView({
  missions,
  baskets,
  togglingIds,
  synthesizingId,
  onToggleWatch,
  onBindWatchBucket,
  onCreateNewWatch,
  onOpenInExplore,
  onOpenHarnessInspector,
  onRefreshWatch,
  onExportWatchDossier,
  onRunSuggestion,
}: {
  missions: MissionItem[];
  baskets: StreamBasketItem[];
  togglingIds: Record<string, boolean>;
  synthesizingId: string | null;
  onToggleWatch: (mission: MissionItem, nextEnabled: boolean) => void;
  onBindWatchBucket: (mission: MissionItem, basketId: string) => void;
  onCreateNewWatch: (prompt: string, basketId?: string) => void;
  onOpenInExplore: (missionId: string) => void;
  onOpenHarnessInspector: (missionId: string) => void;
  onRefreshWatch: (missionId: string) => void;
  onExportWatchDossier: (missionId: string) => void;
  onRunSuggestion: (mission: MissionItem, suggestion: DiscoverySuggestion) => void;
}) {
  const [statusFilter, setStatusFilter] = useState<"all" | "active" | "paused">("all");
  const [bucketFilter, setBucketFilter] = useState<string>("all");
  const [sortBy, setSortBy] = useState<"activity" | "recent">("activity");

  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [quotePage, setQuotePage] = useState(0);
  const [showFullDossier, setShowFullDossier] = useState(false);

  const [creating, setCreating] = useState(false);
  const [newPrompt, setNewPrompt] = useState("");
  const [newBucket, setNewBucket] = useState("default");

  const filteredMissions = useMemo(() => {
    return missions
      .filter((m) => {
        if (statusFilter === "active" && m.status !== "active") return false;
        if (statusFilter === "paused" && m.status === "active") return false;
        if (bucketFilter !== "all") {
          const bId = m.channel_scope?.basket_id || "default";
          if (bId !== bucketFilter) return false;
        }
        return true;
      })
      .sort((a, b) => {
        if (sortBy === "activity") {
          const shareDiff =
            (b.baseline?.share_1h_pct ?? 0) - (a.baseline?.share_1h_pct ?? 0);
          if (Math.abs(shareDiff) > 0.01) return shareDiff;
          return (b.hit_count || 0) - (a.hit_count || 0);
        }
        return (b.updated_at || "").localeCompare(a.updated_at || "");
      });
  }, [missions, statusFilter, bucketFilter, sortBy]);

  const selectedWatch = useMemo(
    () => missions.find((m) => m.id === selectedId) ?? null,
    [missions, selectedId]
  );

  const hits = selectedWatch?.recent_hits || [];
  const quotesPerPage = 3;
  const maxQuotePages = Math.max(1, Math.ceil(hits.length / quotesPerPage));
  const safeQuotePage = Math.min(quotePage, maxQuotePages - 1);
  const pagedQuotes = hits.slice(
    safeQuotePage * quotesPerPage,
    safeQuotePage * quotesPerPage + quotesPerPage
  );

  const activeCount = missions.filter((m) => m.status === "active").length;

  return (
    <div className="mx-auto max-w-6xl px-6 py-8 space-y-6">
      {/* Whisper-Quiet Filter & Action Strip (Google Trends Trending Now layout) */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2">
          <select
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value as "all" | "active" | "paused")}
            className="rounded-full border border-white/[0.1] bg-[#14141a] px-3.5 py-1.5 text-xs font-medium text-zinc-200 focus:outline-none"
          >
            <option value="all">All Watches ({missions.length})</option>
            <option value="active">Running ON ({activeCount})</option>
            <option value="paused">Paused OFF ({missions.length - activeCount})</option>
          </select>

          <select
            value={bucketFilter}
            onChange={(e) => setBucketFilter(e.target.value)}
            className="rounded-full border border-white/[0.1] bg-[#14141a] px-3.5 py-1.5 text-xs font-medium text-zinc-200 focus:outline-none"
          >
            <option value="all">All Channel Buckets</option>
            <option value="default">Global Default Bucket</option>
            {baskets.map((b) => (
              <option key={b.id} value={b.id}>
                Bucket: {b.name}
              </option>
            ))}
          </select>

          <select
            value={sortBy}
            onChange={(e) => setSortBy(e.target.value as "activity" | "recent")}
            className="rounded-full border border-white/[0.1] bg-[#14141a] px-3.5 py-1.5 text-xs font-medium text-zinc-200 focus:outline-none"
          >
            <option value="activity">Sort: Highest Activity</option>
            <option value="recent">Sort: Recently Updated</option>
          </select>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => setCreating((v) => !v)}
            className="inline-flex items-center gap-1.5 rounded-full bg-emerald-500 px-4 py-1.5 text-xs font-semibold text-zinc-950 transition hover:bg-emerald-400"
          >
            <Plus className="h-3.5 w-3.5" />
            <span>New Watch</span>
          </button>

          <ExportMenu
            queries={filteredMissions.map((m) => m.id)}
            missionIds={filteredMissions.map((m) => m.id)}
            hoursBack={24}
            label="Export"
          />
        </div>
      </div>

      {/* Inline Lightweight New Watch Composer */}
      {creating && (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (!newPrompt.trim()) return;
            onCreateNewWatch(
              newPrompt.trim(),
              newBucket !== "default" ? newBucket : undefined
            );
            setNewPrompt("");
            setCreating(false);
          }}
          className="flex flex-wrap items-center gap-2.5 rounded-2xl border border-white/[0.11] bg-[#14141a] p-3.5"
        >
          <input
            autoFocus
            value={newPrompt}
            onChange={(e) => setNewPrompt(e.target.value)}
            placeholder="Describe what this Watch should track on live TV…"
            className="min-w-[240px] flex-1 bg-transparent px-2 text-sm text-white placeholder-zinc-500 focus:outline-none"
          />
          <select
            value={newBucket}
            onChange={(e) => setNewBucket(e.target.value)}
            className="rounded-full border border-white/[0.1] bg-black/30 px-3 py-1.5 text-xs text-zinc-200"
          >
            <option value="default">Bucket: Global Default</option>
            {baskets.map((b) => (
              <option key={b.id} value={b.id}>
                Bucket: {b.name}
              </option>
            ))}
          </select>
          <button
            type="submit"
            disabled={!newPrompt.trim()}
            className="rounded-full bg-emerald-500 px-4 py-1.5 text-xs font-semibold text-zinc-950 hover:bg-emerald-400 disabled:opacity-40"
          >
            Start Watch
          </button>
          <button
            type="button"
            onClick={() => setCreating(false)}
            className="rounded-full p-1.5 text-zinc-500 hover:text-white"
          >
            <X className="h-4 w-4" />
          </button>
        </form>
      )}

      {/* Main Split: Breathable Watch Table + Optional Right Breakdown Sheet */}
      <div className="grid grid-cols-1 items-start gap-6 lg:grid-cols-12">
        <div
          className={`overflow-hidden rounded-2xl border border-white/[0.08] bg-[#121217] ${
            selectedWatch ? "lg:col-span-7" : "lg:col-span-12"
          }`}
        >
          {filteredMissions.length === 0 ? (
            <div className="px-6 py-16 text-center space-y-2">
              <p className="text-sm text-zinc-300">No Watches match this filter.</p>
              <p className="text-xs text-zinc-500">
                Click <strong>+ New Watch</strong> above to track any topic independently.
              </p>
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full border-collapse text-left">
                <thead>
                  <tr className="border-b border-white/[0.07] text-[11px] font-medium text-zinc-500">
                    <th className="py-3 pl-5 pr-3">Live</th>
                    <th className="px-3 py-3">Watch & Bucket</th>
                    <th className="px-3 py-3">Airtime</th>
                    {!selectedWatch && <th className="px-3 py-3">Net Stance</th>}
                    {!selectedWatch && <th className="px-3 py-3">Breakdown</th>}
                    <th className="px-3 py-3">Past 24h</th>
                    <th className="py-3 pl-2 pr-4 text-right">Export</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-white/[0.05]">
                  {filteredMissions.map((m) => {
                    const isOn = m.status === "active";
                    const isSelected = selectedWatch?.id === m.id;
                    const busyToggle = Boolean(togglingIds[m.id]);
                    const reg = regimeMeta(m.baseline);
                    const share = m.baseline?.share_1h_pct ?? 0;
                    const fold = m.baseline?.fold_change ?? 1;
                    const angles =
                      m.surface?.top_angles ??
                      (m.clusters || []).slice(0, 4).map((c) => ({
                        id: c.id,
                        title: c.cluster_title,
                        hit_count: c.hit_count,
                        first_channel: c.first_seen_channel_name,
                        channel_diversity: c.channel_diversity,
                      }));
                    const poles = m.baseline?.poles_1h || {
                      critical: 0,
                      neutral: 0,
                      supportive: 0,
                    };
                    const poleSum = poles.supportive + poles.neutral + poles.critical;
                    const computedNetStance =
                      m.surface?.net_stance_score ??
                      (poleSum > 0
                        ? Math.round((100 * (poles.supportive - poles.critical)) / poleSum)
                        : 0);

                    return (
                      <tr
                        key={m.id}
                        onClick={() => {
                          setSelectedId(isSelected ? null : m.id);
                          setQuotePage(0);
                          setShowFullDossier(false);
                        }}
                        className={`cursor-pointer transition ${
                          isSelected
                            ? "bg-white/[0.06]"
                            : "hover:bg-white/[0.03]"
                        }`}
                      >
                        {/* Independent Per-Watch ON/OFF Switch */}
                        <td className="py-4 pl-5 pr-3 align-middle">
                          <button
                            type="button"
                            role="switch"
                            aria-checked={isOn}
                            disabled={busyToggle}
                            onClick={(e) => {
                              e.stopPropagation();
                              onToggleWatch(m, !isOn);
                            }}
                            title={
                              isOn
                                ? "Running live — click to pause only this Watch"
                                : "Paused — click to run this Watch"
                            }
                            className={`relative inline-flex h-6 w-11 shrink-0 cursor-pointer items-center rounded-full border transition ${
                              isOn
                                ? "border-emerald-400/50 bg-emerald-500/85"
                                : "border-white/[0.12] bg-white/[0.08]"
                            } ${busyToggle ? "opacity-50" : ""}`}
                          >
                            <span
                              className={`inline-block h-4 w-4 transform rounded-full bg-white shadow transition ${
                                isOn ? "translate-x-5" : "translate-x-1"
                              }`}
                            />
                          </button>
                        </td>

                        {/* Watch Title + Per-Watch Bucket Selector */}
                        <td className="px-3 py-4 align-middle">
                          <div className="space-y-1 min-w-[180px]">
                            <div className="flex items-center gap-2">
                              <span
                                className={`text-sm font-semibold ${
                                  isOn ? "text-white" : "text-zinc-400"
                                }`}
                              >
                                {m.title}
                              </span>
                            </div>

                            <div
                              className="flex items-center gap-2 text-[11px] text-zinc-500"
                              onClick={(e) => e.stopPropagation()}
                            >
                              <Layers className="h-3 w-3 text-zinc-500" />
                              <select
                                value={m.channel_scope?.basket_id || "default"}
                                onChange={(e) => onBindWatchBucket(m, e.target.value)}
                                title="Assign a dedicated Channel Bucket to this Watch"
                                className="cursor-pointer rounded bg-transparent py-0.5 text-[11px] text-zinc-400 hover:text-zinc-200 focus:outline-none"
                              >
                                <option value="default" className="bg-[#18181f]">
                                  {m.coverage?.basket_name || "Default Bucket"}
                                </option>
                                {baskets.map((b) => (
                                  <option key={b.id} value={b.id} className="bg-[#18181f]">
                                    {b.name}
                                  </option>
                                ))}
                              </select>
                              <span>· {m.hit_count} hits</span>
                            </div>
                          </div>
                        </td>

                        {/* Volume & Delta */}
                        <td className="px-3 py-4 align-middle whitespace-nowrap">
                          <div className="font-mono text-sm font-semibold text-white tabular-nums">
                            {share}%
                          </div>
                          <div className="mt-0.5 flex items-center gap-1.5 text-[11px]">
                            <span
                              className={
                                isOn ? "text-emerald-400 font-medium" : "text-zinc-500"
                              }
                            >
                              {isOn ? reg.shortLabel : "Paused"}
                            </span>
                            {share > 0 && (
                              <span className="font-mono text-zinc-500">· {fold}×</span>
                            )}
                          </div>
                        </td>

                        {/* Survey Net Stance */}
                        {!selectedWatch && (
                          <td className="px-3 py-4 align-middle">
                            <StanceBalanceBar
                              supportive={poles.supportive}
                              neutral={poles.neutral}
                              critical={poles.critical}
                              netScore={computedNetStance}
                              compact={true}
                            />
                          </td>
                        )}

                        {/* Top Story Breakdown Pills */}
                        {!selectedWatch && (
                          <td className="px-3 py-4 align-middle max-w-[270px]">
                            <div className="flex flex-wrap gap-1.5">
                              {angles.slice(0, 2).map((ang) => (
                                <span
                                  key={ang.id}
                                  className="max-w-[200px] truncate rounded-full border border-white/[0.08] bg-white/[0.03] px-2.5 py-0.5 text-[11px] text-zinc-300"
                                >
                                  {ang.title}
                                </span>
                              ))}
                              {(m.cluster_count || 0) > 2 && (
                                <span className="px-1 py-0.5 text-[11px] text-zinc-500">
                                  +{(m.cluster_count || 0) - 2} more
                                </span>
                              )}
                              {angles.length === 0 && (
                                <span className="text-xs text-zinc-500">
                                  {isOn ? "Listening…" : "Idle"}
                                </span>
                              )}
                            </div>
                          </td>
                        )}

                        {/* Smooth 24h Area Curve */}
                        <td className="px-3 py-4 align-middle">
                          <MiniAreaCurve
                            timeline={m.baseline?.timeline}
                            muted={!isOn}
                            color="#10b981"
                          />
                        </td>

                        {/* Row Export */}
                        <td className="py-4 pl-2 pr-4 text-right align-middle">
                          <ExportMenu
                            compact={true}
                            queries={[m.id]}
                            missionIds={[m.id]}
                            onExportMarkdownDossier={() => onExportWatchDossier(m.id)}
                          />
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>

        {/* Right-Hand Signal Breakdown Sheet (Google Trends Trending Now Slide-Over Pattern) */}
        {selectedWatch && (
          <aside className="rounded-2xl border border-white/[0.1] bg-[#14141a] p-5 space-y-5 lg:col-span-5">
            <div className="flex items-start justify-between gap-3">
              <div className="space-y-1 min-w-0">
                <div className="flex items-center gap-2">
                  <span
                    className={`h-2 w-2 rounded-full ${
                      selectedWatch.status === "active" ? "bg-emerald-400" : "bg-zinc-500"
                    }`}
                  />
                  <span className="text-xs text-zinc-400">
                    {selectedWatch.status === "active" ? "Live Watch" : "Paused Watch"} · Updated{" "}
                    {formatTimeAgo(selectedWatch.updated_at)}
                  </span>
                </div>
                <h2 className="text-lg font-semibold text-white">{selectedWatch.title}</h2>
              </div>

              <button
                type="button"
                onClick={() => setSelectedId(null)}
                className="rounded-lg p-1.5 text-zinc-500 hover:bg-white/[0.07] hover:text-white"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            {/* 1-Sentence Executive Takeaway (Zero Prose Wall!) */}
            <p className="text-sm leading-relaxed text-zinc-200">
              {selectedWatch.surface?.headline_takeaway}
            </p>

            {/* 24h Curve + Stance Balance */}
            <div className="rounded-xl border border-white/[0.07] bg-black/25 p-3.5 space-y-4">
              <div className="flex items-center justify-between text-xs text-zinc-400">
                <span>Past 12–24 hours airtime trajectory</span>
                <span className="font-mono text-zinc-300">
                  {selectedWatch.baseline?.share_1h_pct ?? 0}% share
                </span>
              </div>
              <MiniAreaCurve
                timeline={selectedWatch.baseline?.timeline}
                width={340}
                height={76}
                muted={selectedWatch.status !== "active"}
              />

              <StanceBalanceBar
                supportive={selectedWatch.baseline?.poles_1h.supportive ?? 0}
                neutral={selectedWatch.baseline?.poles_1h.neutral ?? 0}
                critical={selectedWatch.baseline?.poles_1h.critical ?? 0}
                netScore={selectedWatch.surface?.net_stance_score ?? 0}
              />
            </div>

            {/* Optional Deep Dossier Disclosure (Hidden by default to preserve whitespace) */}
            {selectedWatch.living_brief_md && (
              <div className="border-t border-white/[0.06] pt-3">
                <div className="flex items-center justify-between">
                  <button
                    type="button"
                    onClick={() => setShowFullDossier((v) => !v)}
                    className="text-xs font-medium text-emerald-400 hover:text-emerald-300"
                  >
                    {showFullDossier ? "Hide full dossier ▴" : "Read full analytical brief ▸"}
                  </button>
                  <button
                    type="button"
                    disabled={synthesizingId === selectedWatch.id}
                    onClick={() => onRefreshWatch(selectedWatch.id)}
                    className="inline-flex items-center gap-1 text-xs text-zinc-400 hover:text-white disabled:opacity-50"
                  >
                    <RefreshCw
                      className={`h-3 w-3 ${
                        synthesizingId === selectedWatch.id ? "animate-spin" : ""
                      }`}
                    />
                    <span>Refresh</span>
                  </button>
                </div>

                {showFullDossier && (
                  <div className="mt-3 rounded-xl border border-white/[0.06] bg-black/20 p-3.5">
                    <EditorialBrief markdown={selectedWatch.living_brief_md} hits={hits} />
                  </div>
                )}
              </div>
            )}

            {/* Contextual Suggestions */}
            <DiscoveryPills
              suggestions={selectedWatch.suggestions?.slice(0, 2)}
              onSelect={(sug) => onRunSuggestion(selectedWatch, sug)}
            />

            {/* Paginated Top 3 "On the Air" Proof Quotes */}
            {hits.length > 0 && (
              <div className="space-y-3 border-t border-white/[0.06] pt-4">
                <div className="flex items-center justify-between text-xs">
                  <span className="font-medium text-zinc-300">On the air ({hits.length})</span>
                  {hits.length > quotesPerPage && (
                    <div className="flex items-center gap-1.5 text-zinc-400">
                      <span>
                        {safeQuotePage * quotesPerPage + 1}–
                        {Math.min(hits.length, (safeQuotePage + 1) * quotesPerPage)} of{" "}
                        {hits.length}
                      </span>
                      <button
                        type="button"
                        disabled={safeQuotePage === 0}
                        onClick={() => setQuotePage((p) => Math.max(0, p - 1))}
                        className="rounded p-0.5 hover:bg-white/[0.07] disabled:opacity-30"
                      >
                        <ChevronLeft className="h-3.5 w-3.5" />
                      </button>
                      <button
                        type="button"
                        disabled={safeQuotePage >= maxQuotePages - 1}
                        onClick={() => setQuotePage((p) => Math.min(maxQuotePages - 1, p + 1))}
                        className="rounded p-0.5 hover:bg-white/[0.07] disabled:opacity-30"
                      >
                        <ChevronRight className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  )}
                </div>

                <div className="space-y-2.5">
                  {pagedQuotes.map((hit) => (
                    <div
                      key={hit.id}
                      className="rounded-xl border border-white/[0.07] bg-white/[0.02] p-3 space-y-2"
                    >
                      <p className="line-clamp-3 text-xs leading-relaxed text-zinc-200">
                        “{hit.verified_quote}”
                      </p>
                      <div className="flex items-center justify-between text-[11px] text-zinc-500">
                        <span>
                          <strong className="font-medium text-zinc-300">{hit.channel_name}</strong>{" "}
                          · {hit.country} · {formatTimeAgo(hit.created_at)}
                        </span>
                        <AudioClipButton url={hit.audio_url} label="Play" />
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {/* Action Footer */}
            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-white/[0.07] pt-4">
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => onOpenInExplore(selectedWatch.id)}
                  className="inline-flex items-center gap-1.5 rounded-full bg-emerald-500 px-3.5 py-1.5 text-xs font-semibold text-zinc-950 transition hover:bg-emerald-400"
                >
                  <span>Explore & Compare</span>
                  <ArrowUpRight className="h-3.5 w-3.5" />
                </button>

                <button
                  type="button"
                  onClick={() => onOpenHarnessInspector(selectedWatch.id)}
                  className="inline-flex items-center gap-1.5 rounded-full border border-white/[0.1] bg-white/[0.04] px-3 py-1.5 text-xs text-zinc-200 transition hover:bg-white/[0.09]"
                >
                  <SlidersHorizontal className="h-3.5 w-3.5" />
                  <span>Tune Harness</span>
                </button>
              </div>

              <ExportMenu
                queries={[selectedWatch.id]}
                missionIds={[selectedWatch.id]}
                onExportMarkdownDossier={() => onExportWatchDossier(selectedWatch.id)}
              />
            </div>
          </aside>
        )}
      </div>
    </div>
  );
}
