import { ArrowUpRight, Plus, RefreshCw, SlidersHorizontal, X } from "lucide-react";
import { useMemo, useState } from "react";
import type { DiscoverySuggestion, MissionItem, StreamBasketItem } from "../types";
import { formatTimeAgo, regimeMeta } from "../utils/format";
import { ExportMenu } from "./ExportMenu";
import { SettleCounter } from "./SettleCounter";
import { DiscoveryPills, EditorialBrief, QuoteCard, StanceBalanceBar } from "./SignalWidgets";
import { MiniAreaCurve, Pager } from "./SmoothTrendCurve";
import { Button, EmptyState, SelectField, WatchesSkeleton } from "./ui";

export function WatchesView({
  missions,
  loading,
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
  loading?: boolean;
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
  const [bucketFilter, setBucketFilter] = useState("all");
  const [sortBy, setSortBy] = useState<"activity" | "recent">("activity");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [quotePage, setQuotePage] = useState(0);
  const [showFullDossier, setShowFullDossier] = useState(false);
  const [creating, setCreating] = useState(false);
  const [newPrompt, setNewPrompt] = useState("");
  const [newBucket, setNewBucket] = useState("default");

  const filteredMissions = useMemo(
    () =>
      missions
        .filter(
          (m) =>
            (statusFilter === "all" || (statusFilter === "active" ? m.status === "active" : m.status !== "active")) &&
            (bucketFilter === "all" || (m.channel_scope?.basket_id || "default") === bucketFilter)
        )
        .sort((a, b) => {
          if (sortBy === "activity") {
            const d = (b.baseline?.share_1h_pct ?? 0) - (a.baseline?.share_1h_pct ?? 0);
            return Math.abs(d) > 0.01 ? d : (b.hit_count || 0) - (a.hit_count || 0);
          }
          return (b.updated_at || "").localeCompare(a.updated_at || "");
        }),
    [missions, statusFilter, bucketFilter, sortBy]
  );

  const selectedWatch = useMemo(() => missions.find((m) => m.id === selectedId) ?? null, [missions, selectedId]);
  const hits = selectedWatch?.recent_hits || [];
  const safeQP = Math.min(quotePage, Math.max(0, Math.ceil(hits.length / 3) - 1));
  const activeCount = missions.filter((m) => m.status === "active").length;

  return (
    <div className="mx-auto w-full max-w-[1120px] px-8 py-12 space-y-12">
      {/* One Clear Page Headline + One Filled Primary Action */}
      <div className="space-y-6">
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div className="space-y-2">
            <h1 className="type-headline">Watches</h1>
            <p className="type-meta text-[#59636a]">
              Standing broadcast monitors ·{" "}
              <span className="type-mono text-[#1b2024]">
                <SettleCounter value={activeCount} />
              </span>{" "}
              running of{" "}
              <span className="type-mono text-[#1b2024]">
                <SettleCounter value={missions.length} />
              </span>
            </p>
          </div>
          <div className="flex items-center gap-2">
            <ExportMenu queries={filteredMissions.map((m) => m.id)} missionIds={filteredMissions.map((m) => m.id)} hoursBack={24} label="Export" />
            <Button variant="primary" onClick={() => setCreating((v) => !v)}>
              <Plus className="h-4 w-4" aria-hidden="true" />
              <span>New Watch</span>
            </Button>
          </div>
        </div>

        {/* Quiet Filter Row */}
        <div className="flex flex-wrap items-center gap-4">
          <SelectField value={statusFilter} onChange={(e) => setStatusFilter(e.target.value as "all" | "active" | "paused")} aria-label="Filter by Watch status">
            <option value="all">All Watches ({missions.length})</option>
            <option value="active">Running ON ({activeCount})</option>
            <option value="paused">Paused OFF ({missions.length - activeCount})</option>
          </SelectField>
          <SelectField value={bucketFilter} onChange={(e) => setBucketFilter(e.target.value)} aria-label="Filter by Channel Bucket">
            <option value="all">All Channel Buckets</option>
            <option value="default">Global Default Bucket</option>
            {baskets.map((b) => (
              <option key={b.id} value={b.id}>
                {b.name}
              </option>
            ))}
          </SelectField>
          <SelectField value={sortBy} onChange={(e) => setSortBy(e.target.value as "activity" | "recent")} aria-label="Sort Watches">
            <option value="activity">Sort: Highest Activity</option>
            <option value="recent">Sort: Recently Updated</option>
          </SelectField>
        </div>

        {/* Inline Creation Bar */}
        {creating && (
          <form
            onSubmit={(e) => {
              e.preventDefault();
              if (!newPrompt.trim()) return;
              onCreateNewWatch(newPrompt.trim(), newBucket !== "default" ? newBucket : undefined);
              setNewPrompt("");
              setCreating(false);
            }}
            className="flex flex-wrap items-center gap-4 rounded-xl border border-[#c5ced4] bg-[#f6f8f9] p-4"
          >
            <input
              autoFocus
              value={newPrompt}
              onChange={(e) => setNewPrompt(e.target.value)}
              placeholder="Describe what this Watch should track on live television…"
              className="h-10 min-w-[240px] flex-1 rounded-lg border border-[#c5ced4] bg-white px-4 type-body text-[#1b2024] placeholder-[#59636a]"
            />
            <SelectField value={newBucket} onChange={(e) => setNewBucket(e.target.value)} aria-label="Select Channel Bucket">
              <option value="default">Global Default Bucket</option>
              {baskets.map((b) => (
                <option key={b.id} value={b.id}>
                  {b.name}
                </option>
              ))}
            </SelectField>
            <Button type="submit" variant="primary" disabled={!newPrompt.trim()}>
              Start Watch
            </Button>
            <Button variant="ghost" size="icon" onClick={() => setCreating(false)} aria-label="Cancel new Watch">
              <X className="h-4 w-4" />
            </Button>
          </form>
        )}
      </div>

      {/* Main Architectural Watch Table + Optional Slide-Over Dossier */}
      <div className="grid grid-cols-1 items-start gap-8 lg:grid-cols-12">
        <div className={selectedWatch ? "lg:col-span-7" : "lg:col-span-12"}>
          {loading ? (
            <WatchesSkeleton />
          ) : filteredMissions.length === 0 ? (
            <EmptyState
              title={missions.length === 0 ? "No Watches created yet" : "No Watches match these filters"}
              description={
                missions.length === 0
                  ? "A Watch continuously listens to your chosen TV Channel Bucket, surfacing verified quotes, stance balance, and attention spikes."
                  : "Adjust your status or Channel Bucket filters to view your other standing Watches."
              }
              actionLabel={missions.length === 0 ? "Create your first Watch" : "Reset filters"}
              onAction={() => {
                if (missions.length === 0) setCreating(true);
                else {
                  setStatusFilter("all");
                  setBucketFilter("all");
                }
              }}
            />
          ) : (
            <div className="overflow-x-auto border-y border-[#e3e8ec]">
              <table className="w-full border-collapse text-left">
                <thead>
                  <tr className="border-b border-[#e3e8ec] type-meta text-[#59636a]">
                    <th className="py-4 pr-3 font-medium">Live</th>
                    <th className="px-3 py-4 font-medium">Watch & Bucket</th>
                    <th className="px-3 py-4 text-right font-medium">Airtime</th>
                    {!selectedWatch && <th className="px-3 py-4 font-medium">Net Stance</th>}
                    {!selectedWatch && <th className="px-3 py-4 font-medium">Top Angles</th>}
                    <th className="px-3 py-4 text-right font-medium">Past 24h</th>
                    <th className="py-4 pl-3 text-right font-medium">Export</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#e3e8ec]">
                  {filteredMissions.map((m) => {
                    const isOn = m.status === "active";
                    const isSel = selectedWatch?.id === m.id;
                    const busy = Boolean(togglingIds[m.id]);
                    const reg = regimeMeta(m.baseline);
                    const share = m.baseline?.share_1h_pct ?? 0;
                    const fold = m.baseline?.fold_change ?? 1;
                    const angles = m.surface?.top_angles ?? (m.clusters || []).slice(0, 3).map((c) => ({ id: c.id, title: c.cluster_title }));
                    const poles = m.baseline?.poles_1h || { critical: 0, neutral: 0, supportive: 0 };
                    const pSum = poles.supportive + poles.neutral + poles.critical;
                    const netStance =
                      m.surface?.net_stance_score ?? (pSum > 0 ? Math.round((100 * (poles.supportive - poles.critical)) / pSum) : 0);

                    return (
                      <tr
                        key={m.id}
                        onClick={() => {
                          setSelectedId(isSel ? null : m.id);
                          setQuotePage(0);
                          setShowFullDossier(false);
                        }}
                        className={`cursor-pointer transition-colors duration-150 ease-out ${
                          isSel ? "bg-[#e8f8f7]/70" : "hover:bg-[#f6f8f9]"
                        }`}
                      >
                        <td className="py-6 pr-3 align-middle">
                          <button
                            type="button"
                            role="switch"
                            aria-label={`Toggle ${m.title} ${isOn ? "off" : "on"}`}
                            aria-checked={isOn}
                            disabled={busy}
                            onClick={(e) => {
                              e.stopPropagation();
                              onToggleWatch(m, !isOn);
                            }}
                            className={`pressable relative inline-flex h-6 w-11 shrink-0 cursor-pointer items-center rounded-full transition-colors ${
                              isOn ? "bg-[#12b3aa]" : "bg-[#c5ced4]"
                            } ${busy ? "opacity-50" : ""}`}
                          >
                            <span
                              className={`inline-block h-4 w-4 transform rounded-full bg-white transition-transform duration-150 ease-out ${
                                isOn ? "translate-x-6" : "translate-x-1"
                              }`}
                            />
                          </button>
                        </td>

                        <td className="px-3 py-6 align-middle">
                          <div className="space-y-1 max-w-[260px]">
                            <div className={`truncate type-body font-semibold ${isOn ? "text-[#1b2024]" : "text-[#59636a]"}`}>{m.title}</div>
                            <div className="flex items-center gap-2 whitespace-nowrap type-meta text-[#59636a]" onClick={(e) => e.stopPropagation()}>
                              <select
                                value={m.channel_scope?.basket_id || "default"}
                                onChange={(e) => onBindWatchBucket(m, e.target.value)}
                                aria-label={`Channel bucket for ${m.title}`}
                                className="max-w-[140px] truncate cursor-pointer rounded bg-transparent py-0.5 type-meta text-[#59636a] hover:text-[#1b2024]"
                              >
                                <option value="default">{m.coverage?.basket_name || "Default Bucket"}</option>
                                {baskets.map((b) => (
                                  <option key={b.id} value={b.id}>
                                    {b.name}
                                  </option>
                                ))}
                              </select>
                              <span className="type-mono whitespace-nowrap">
                                · <SettleCounter value={m.hit_count} /> hits
                              </span>
                            </div>
                          </div>
                        </td>

                        <td className="px-3 py-6 text-right align-middle whitespace-nowrap">
                          <div className="type-mono text-[16px] font-semibold text-[#1b2024]">{share}%</div>
                          <div className="mt-1 flex items-center justify-end gap-2 type-meta">
                            <span className={isOn ? reg.textClass : "text-[#59636a]"}>{isOn ? reg.shortLabel : "Paused"}</span>
                            {share > 0 && <span className="type-mono text-[#59636a]">· {fold}×</span>}
                          </div>
                        </td>

                        {!selectedWatch && (
                          <td className="px-3 py-6 align-middle">
                            <StanceBalanceBar supportive={poles.supportive} neutral={poles.neutral} critical={poles.critical} netScore={netStance} compact />
                          </td>
                        )}

                        {!selectedWatch && (
                          <td className="px-3 py-6 align-middle max-w-[210px]">
                            <div className="space-y-1">
                              {angles.slice(0, 2).map((ang) => (
                                <div key={ang.id} className="truncate type-meta text-[#40494f]">
                                  {ang.title}
                                </div>
                              ))}
                              {(m.cluster_count || 0) > 2 && (
                                <div className="type-mono text-[#59636a]">+{(m.cluster_count || 0) - 2} more</div>
                              )}
                              {angles.length === 0 && <span className="type-meta text-[#59636a]">{isOn ? "Listening…" : "Idle"}</span>}
                            </div>
                          </td>
                        )}

                        <td className="px-3 py-6 align-middle">
                          <div className="flex justify-end">
                            <MiniAreaCurve timeline={m.baseline?.timeline} width={116} muted={!isOn} color={reg.isAnomaly ? "#0b7c76" : "#12b3aa"} />
                          </div>
                        </td>

                        <td className="py-6 pl-3 text-right align-middle">
                          <ExportMenu compact queries={[m.id]} missionIds={[m.id]} onExportMarkdownDossier={() => onExportWatchDossier(m.id)} />
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>

        {/* Calm Cool-Paper Breakdown Sheet */}
        {selectedWatch && (
          <aside className="rounded-xl border border-[#e3e8ec] bg-[#f6f8f9] p-6 space-y-6 lg:col-span-5">
            <div className="flex items-start justify-between gap-4">
              <div className="space-y-2 min-w-0">
                <h2 className="type-title">{selectedWatch.title}</h2>
                <div className="flex items-center gap-2 type-meta text-[#59636a]">
                  <span className={`h-2 w-2 rounded-full ${selectedWatch.status === "active" ? "bg-[#12b3aa]" : "bg-[#c5ced4]"}`} />
                  <span>
                    {selectedWatch.status === "active" ? "Live Watch" : "Paused"} · Updated{" "}
                    <span className="type-mono">{formatTimeAgo(selectedWatch.updated_at)}</span>
                  </span>
                </div>
              </div>
              <Button variant="ghost" size="icon" onClick={() => setSelectedId(null)} aria-label="Close Watch breakdown">
                <X className="h-4 w-4" />
              </Button>
            </div>

            <p className="type-body text-[#1b2024]">{selectedWatch.surface?.headline_takeaway}</p>

            <div className="border-y border-[#e3e8ec] py-6 space-y-6">
              <div className="space-y-3">
                <div className="flex items-center justify-between type-meta">
                  <span className="text-[#59636a]">Past 12–24h airtime trajectory</span>
                  <span className="type-mono font-semibold text-[#1b2024]">{selectedWatch.baseline?.share_1h_pct ?? 0}% share</span>
                </div>
                <MiniAreaCurve timeline={selectedWatch.baseline?.timeline} width={344} height={72} muted={selectedWatch.status !== "active"} />
              </div>
              <StanceBalanceBar
                supportive={selectedWatch.baseline?.poles_1h.supportive ?? 0}
                neutral={selectedWatch.baseline?.poles_1h.neutral ?? 0}
                critical={selectedWatch.baseline?.poles_1h.critical ?? 0}
                netScore={selectedWatch.surface?.net_stance_score ?? 0}
              />
            </div>

            {selectedWatch.living_brief_md && (
              <div className="space-y-4">
                <div className="flex items-center justify-between">
                  <button
                    type="button"
                    onClick={() => setShowFullDossier((v) => !v)}
                    className="pressable type-meta font-semibold text-[#0b7c76] hover:text-[#086560] cursor-pointer"
                  >
                    {showFullDossier ? "Hide full analytical brief" : "Read full analytical brief"}
                  </button>
                  <Button
                    variant="ghost"
                    size="sm"
                    disabled={synthesizingId === selectedWatch.id}
                    onClick={() => onRefreshWatch(selectedWatch.id)}
                  >
                    <RefreshCw className={`h-3.5 w-3.5 ${synthesizingId === selectedWatch.id ? "animate-spin" : ""}`} aria-hidden="true" />
                    <span>Refresh</span>
                  </Button>
                </div>
                {showFullDossier && (
                  <div className="rounded-lg border border-[#e3e8ec] bg-white p-6">
                    <EditorialBrief markdown={selectedWatch.living_brief_md} hits={hits} />
                  </div>
                )}
              </div>
            )}

            <DiscoveryPills suggestions={selectedWatch.suggestions?.slice(0, 2)} onSelect={(sug) => onRunSuggestion(selectedWatch, sug)} />

            {hits.length > 0 && (
              <div className="space-y-2 border-t border-[#e3e8ec] pt-6">
                <div className="flex items-center justify-between">
                  <span className="type-meta font-semibold text-[#1b2024]">On the air ({hits.length})</span>
                  <Pager page={safeQP} pageSize={3} total={hits.length} onChange={setQuotePage} compact />
                </div>
                <div>
                  {hits.slice(safeQP * 3, (safeQP + 1) * 3).map((hit) => (
                    <QuoteCard
                      key={hit.id}
                      quote={hit.verified_quote}
                      quoteSrc={hit.quote_src}
                      langSrc={hit.lang_src}
                      channelName={hit.channel_name}
                      country={hit.country}
                      sentiment={hit.sentiment}
                      stance={hit.stance}
                      createdAt={hit.created_at}
                      audioUrl={hit.audio_url}
                    />
                  ))}
                </div>
              </div>
            )}

            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-[#e3e8ec] pt-6">
              <div className="flex items-center gap-2">
                <Button variant="secondary" size="sm" onClick={() => onOpenInExplore(selectedWatch.id)}>
                  <span>Explore & Compare</span>
                  <ArrowUpRight className="h-4 w-4" aria-hidden="true" />
                </Button>
                <Button variant="ghost" size="sm" onClick={() => onOpenHarnessInspector(selectedWatch.id)}>
                  <SlidersHorizontal className="h-4 w-4" aria-hidden="true" />
                  <span>Tune Harness</span>
                </Button>
              </div>
              <ExportMenu queries={[selectedWatch.id]} missionIds={[selectedWatch.id]} onExportMarkdownDossier={() => onExportWatchDossier(selectedWatch.id)} />
            </div>
          </aside>
        )}
      </div>
    </div>
  );
}
