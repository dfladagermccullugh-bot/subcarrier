import { Popover } from "@base-ui/react/popover";
import { ArrowRight, ChevronDown, Loader2, Pause, Play, Plus, Radio, X } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Streamdown } from "streamdown";
import type { GlobalDiscoveryResponse, LivePulseEvent, MissionItem, StreamBasketItem, SystemStatus, ToolEvent } from "../types";
import { formatTimeAgo, regimeMeta } from "../utils/format";
import { SettleCounter } from "./SettleCounter";
import { AgentTrace, AudioClipButton } from "./SignalWidgets";
import { Button, EmptyState, HomeSkeleton } from "./ui";

export function HomeView({
  status,
  missions,
  missionsLoading,
  baskets,
  discovery,
  lastLivePulse,
  agentBusy,
  liveToolSteps,
  latestReply,
  onExploreTopic,
  onCreateWatch,
  onAskQuestion,
  onApplyBasket,
  onOpenCustomBuckets,
  onDismissReply,
}: {
  status: SystemStatus | null;
  missions: MissionItem[];
  missionsLoading?: boolean;
  baskets: StreamBasketItem[];
  discovery: GlobalDiscoveryResponse | null;
  lastLivePulse?: LivePulseEvent | null;
  agentBusy: boolean;
  liveToolSteps: ToolEvent[];
  latestReply: { prompt: string; reply: string; toolEvents: ToolEvent[] } | null;
  onExploreTopic: (query: string) => void;
  onCreateWatch: (prompt: string) => void;
  onAskQuestion: (prompt: string) => void;
  onApplyBasket: (basketId: string) => void;
  onOpenCustomBuckets: () => void;
  onDismissReply: () => void;
}) {
  const [query, setQuery] = useState("");
  const [focused, setFocused] = useState(false);
  const [cyclePaused, setCyclePaused] = useState(false);
  const [cycleIdx, setCycleIdx] = useState(0);

  const rotatingExamples = useMemo(() => {
    const items = missions.slice(0, 3).map((m) => m.title);
    for (const sp of discovery?.spotted_on_air || []) {
      if (!items.includes(sp.topic)) items.push(sp.topic);
    }
    return items.length
      ? items.slice(0, 5)
      : ["Semiconductor export controls", "Tariffs & trade retaliation", "Central bank rate cuts", "Power grid strain"];
  }, [missions, discovery]);

  useEffect(() => {
    if (cyclePaused || focused || query.trim()) return;
    const t = setInterval(() => setCycleIdx((i) => (i + 1) % rotatingExamples.length), 4500);
    return () => clearInterval(t);
  }, [cyclePaused, focused, query, rotatingExamples.length]);

  const activeExample = rotatingExamples[cycleIdx % rotatingExamples.length] || "Tariffs";
  const activeBasketName = status?.active_basket?.name || "Global TV";
  const streamingCount = status ? Object.values(status.stream_states || {}).filter((s) => s.state === "streaming").length : 0;

  const showcaseCards = useMemo(() => {
    const cards = missions.slice(0, 3).map((m) => {
      const share = m.baseline?.share_1h_pct ?? 0;
      const latestHit = m.recent_hits?.[0];
      const reg = regimeMeta(m.baseline);
      return {
        key: m.id,
        title: m.title,
        takeaway: m.surface?.headline_takeaway || latestHit?.verified_quote || "Tracking live broadcast mentions and framing shifts.",
        meta: latestHit ? `${latestHit.channel_name} · ${formatTimeAgo(latestHit.created_at)}` : `${m.hit_count} verified quotes`,
        stat: share > 0 ? `${share}% · ${m.baseline?.fold_change ?? 1}×` : m.status === "active" ? "Listening" : "Paused",
        isAnomaly: reg.isAnomaly,
        audioUrl: latestHit?.audio_url ?? null,
        exploreTarget: m.id,
      };
    });
    for (const sp of discovery?.spotted_on_air || []) {
      if (cards.length >= 3) break;
      cards.push({
        key: `sp-${sp.topic}`,
        title: sp.topic,
        takeaway: `Mentioned ${sp.mentions} times recently across ${sp.channels.join(", ")}.`,
        meta: sp.channels[0] || "Live TV",
        stat: `${sp.mentions} mentions`,
        isAnomaly: false,
        audioUrl: null,
        exploreTarget: sp.topic,
      });
    }
    return cards.slice(0, 3);
  }, [missions, discovery]);

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const target = query.trim() || activeExample;
    if (!target) return;
    if (target.endsWith("?") || /^(what|how|why|who|summarize|compare|contrast|explain)\b/i.test(target)) {
      setQuery("");
      onAskQuestion(target);
    } else {
      onExploreTopic(target);
    }
  };

  return (
    <div className="mx-auto flex min-h-[calc(100vh-4rem)] w-full max-w-[1120px] flex-col justify-between px-8 py-16">
      {/* Hero Entry — One Display Headline, One Unified Input Bar, One Filled Primary Button */}
      <section className="my-auto py-8 space-y-8">
        <div className="max-w-2xl space-y-4">
          <h1 className="type-display">Monitor what live television is airing right now</h1>
          <p className="type-body text-[#40494f]">
            Search across transcribed global broadcasts, compare topic airtime, or ask the Chief Analyst a direct question.
          </p>
        </div>

        <div className="max-w-4xl space-y-4">
          <form onSubmit={handleSubmit}>
            <div
              className={`flex flex-col sm:flex-row sm:items-center gap-2 rounded-xl border bg-white p-2 transition-colors duration-150 ease-out ${
                focused ? "border-[#0b7c76]" : "border-[#c5ced4] hover:border-[#8d98a0]"
              }`}
            >
              {/* Quiet Channel Bucket Prefix */}
              <Popover.Root>
                <Popover.Trigger className="pressable inline-flex h-10 shrink-0 cursor-pointer items-center justify-between gap-2 rounded-lg bg-[#f6f8f9] px-4 type-meta font-semibold text-[#1b2024] hover:bg-[#edf1f3]">
                  <span className="truncate max-w-[180px]">{activeBasketName}</span>
                  <ChevronDown className="h-4 w-4 shrink-0 text-[#59636a]" aria-hidden="true" />
                </Popover.Trigger>
                <Popover.Portal>
                  <Popover.Positioner sideOffset={8} align="start" className="z-50">
                    <Popover.Popup
                      style={{ boxShadow: "var(--shadow-overlay)" }}
                      className="w-72 rounded-xl border border-[#e3e8ec] bg-white p-2 type-meta text-[#1b2024] outline-none"
                    >
                      <div className="px-3 py-2 font-semibold text-[#59636a]">Active Channel Bucket</div>
                      {baskets.map((b) => (
                        <button
                          key={b.id}
                          type="button"
                          onClick={() => onApplyBasket(b.id)}
                          className="pressable flex w-full items-center justify-between rounded-lg px-3 py-2 text-left hover:bg-[#f6f8f9] cursor-pointer"
                        >
                          <span className="truncate font-medium text-[#1b2024]">{b.name}</span>
                          {b.is_active_basket && <span className="font-semibold text-[#0b7c76]">Active</span>}
                        </button>
                      ))}
                      <div className="my-2 border-t border-[#e3e8ec]" />
                      <button
                        type="button"
                        onClick={onOpenCustomBuckets}
                        className="pressable flex w-full items-center gap-2 rounded-lg px-3 py-2 text-left font-semibold text-[#0b7c76] hover:bg-[#e8f8f7] cursor-pointer"
                      >
                        <Plus className="h-4 w-4" aria-hidden="true" />
                        <span>Custom Bucket Studio…</span>
                      </button>
                    </Popover.Popup>
                  </Popover.Positioner>
                </Popover.Portal>
              </Popover.Root>

              <div className="hidden sm:block h-6 w-[1px] bg-[#e3e8ec]" aria-hidden="true" />

              <input
                value={query}
                onFocus={() => setFocused(true)}
                onBlur={() => setFocused(false)}
                onChange={(e) => setQuery(e.target.value)}
                placeholder={activeExample}
                aria-label="Topic or question for live TV broadcasts"
                className="h-10 min-w-0 flex-1 bg-transparent px-2 type-body text-[#1b2024] placeholder-[#59636a] focus:outline-none"
              />

              {agentBusy ? (
                <div className="inline-flex h-10 items-center px-4">
                  <Loader2 className="h-5 w-5 animate-spin text-[#0b7c76]" aria-label="Working" />
                </div>
              ) : (
                <div className="flex items-center gap-2 shrink-0">
                  <Button
                    variant="secondary"
                    onClick={() => onCreateWatch(query.trim() || activeExample)}
                    title="Start a persistent standing Watch"
                  >
                    <Plus className="h-4 w-4 text-[#40494f]" aria-hidden="true" />
                    <span>Watch</span>
                  </Button>
                  <Button type="submit" variant="primary">
                    <span>Explore</span>
                  </Button>
                </div>
              )}
            </div>
          </form>

          {/* Quiet Example Cycle Hint */}
          <div className="flex flex-wrap items-center justify-between gap-4 px-2 type-meta text-[#59636a]">
            <span>Enter a topic to compare airtime, or end with “?” to query the Chief Analyst.</span>
            <div className="flex items-center gap-2">
              <div className="flex items-center gap-2">
                {rotatingExamples.map((ex, i) => (
                  <button
                    key={ex}
                    type="button"
                    onClick={() => {
                      setCycleIdx(i);
                      setQuery(ex);
                    }}
                    title={ex}
                    aria-label={`Try example: ${ex}`}
                    className={`h-2 rounded-full transition-all duration-150 ease-out cursor-pointer ${
                      i === cycleIdx % rotatingExamples.length ? "w-6 bg-[#0b7c76]" : "w-2 bg-[#c5ced4] hover:bg-[#8d98a0]"
                    }`}
                  />
                ))}
              </div>
              <button
                type="button"
                onClick={() => setCyclePaused((v) => !v)}
                aria-label={cyclePaused ? "Resume rotating suggestions" : "Pause rotating suggestions"}
                className="pressable inline-flex h-8 w-8 items-center justify-center rounded-lg text-[#59636a] hover:bg-[#edf1f3] hover:text-[#1b2024] cursor-pointer"
              >
                {cyclePaused ? <Play className="h-3.5 w-3.5 translate-x-[1px]" /> : <Pause className="h-3.5 w-3.5" />}
              </button>
            </div>
          </div>

          {agentBusy && liveToolSteps.length > 0 && <AgentTrace liveSteps={liveToolSteps} />}
        </div>

        {/* Calm Live Airwave Cadence Bar — Updates smoothly without flashing or scrolling marquee */}
        {(status?.ingestion_running || lastLivePulse) && (
          <div className="max-w-4xl flex flex-wrap items-center justify-between gap-4 border-y border-[#e3e8ec] py-4 type-meta">
            <div className="flex items-center gap-3 min-w-0 flex-1">
              <Radio className="h-4 w-4 shrink-0 text-[#0b7c76]" aria-hidden="true" />
              {lastLivePulse ? (
                <p className="truncate text-[#40494f]">
                  <strong className="font-semibold text-[#1b2024]">{lastLivePulse.channel_name}</strong>{" "}
                  <span className="type-mono text-[#59636a]">({lastLivePulse.country || "GL"} · {lastLivePulse.lang_src})</span>{" "}
                  — “{lastLivePulse.text_en}”
                </p>
              ) : (
                <span className="text-[#40494f]">
                  Listening live across{" "}
                  <strong className="type-mono font-semibold text-[#1b2024]">
                    <SettleCounter value={streamingCount || status?.active_channels_count || 0} />
                  </strong>{" "}
                  broadcast channels ·{" "}
                  <span className="type-mono text-[#1b2024]">
                    <SettleCounter value={status?.pulses_last_60m ?? 0} />
                  </span>{" "}
                  segments (60m)
                </span>
              )}
            </div>
            {lastLivePulse?.audio_url && <AudioClipButton url={lastLivePulse.audio_url} label="Listen" />}
          </div>
        )}

        {/* Chief Analyst Direct Answer */}
        {latestReply && (
          <div className="max-w-4xl border-y border-[#e3e8ec] bg-[#f6f8f9] p-6 space-y-4">
            <div className="flex items-center justify-between gap-4">
              <span className="type-meta font-semibold text-[#0b7c76]">Analyst Answer · “{latestReply.prompt}”</span>
              <Button variant="ghost" size="icon" onClick={onDismissReply} aria-label="Dismiss answer">
                <X className="h-4 w-4" />
              </Button>
            </div>
            <AgentTrace events={latestReply.toolEvents} />
            <div className="editorial-prose">
              <Streamdown mode="static" controls={false}>
                {latestReply.reply}
              </Streamdown>
            </div>
          </div>
        )}
      </section>

      {/* Active Signals Strip — Doubled Separation (mt-16 pt-12), Flat Architectural Columns */}
      <section className="mt-16 border-t border-[#e3e8ec] pt-12 space-y-6">
        <div className="flex items-baseline justify-between gap-4">
          <h2 className="type-title">Active signals on air</h2>
          <span className="type-mono text-[#59636a]">Past 24 hours</span>
        </div>

        {missionsLoading ? (
          <HomeSkeleton />
        ) : showcaseCards.length === 0 ? (
          <EmptyState
            title="No active broadcast signals yet"
            description="Create a standing Watch to track any topic, policy, or speaker across live international TV streams with audio-verified quotes."
            actionLabel={`Watch “${activeExample}”`}
            onAction={() => onCreateWatch(activeExample)}
          />
        ) : (
          <div className="grid grid-cols-1 gap-8 md:grid-cols-3">
            {showcaseCards.map((card) => (
              <div
                key={card.key}
                role="button"
                tabIndex={0}
                onClick={() => onExploreTopic(card.exploreTarget)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    onExploreTopic(card.exploreTarget);
                  }
                }}
                className="pressable group flex cursor-pointer flex-col justify-between border-t border-[#e3e8ec] pt-6 space-y-4 hover:border-[#0b7c76]"
              >
                <div className="space-y-2">
                  <div className="flex items-baseline justify-between gap-4">
                    <h3 className="truncate type-body font-semibold text-[#1b2024] group-hover:text-[#0b7c76] transition-colors">
                      {card.title}
                    </h3>
                    <span className={`shrink-0 type-mono ${card.isAnomaly ? "text-[#b45309] font-semibold" : "text-[#59636a]"}`}>
                      {card.stat}
                    </span>
                  </div>
                  <p className="line-clamp-2 type-meta text-[#40494f]">{card.takeaway}</p>
                </div>

                <div className="flex items-center justify-between gap-4 pt-2">
                  <span className="truncate type-meta text-[#59636a]">{card.meta}</span>
                  <div className="flex items-center gap-2 shrink-0">
                    {card.audioUrl && <AudioClipButton url={card.audioUrl} label="Listen" />}
                    <ArrowRight
                      className="h-4 w-4 text-[#59636a] transition-transform duration-150 ease-out group-hover:translate-x-0.5 group-hover:text-[#0b7c76]"
                      aria-hidden="true"
                    />
                  </div>
                </div>
              </div>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
