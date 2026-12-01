import { Popover } from "@base-ui/react/popover";
import {
  ArrowRight,
  ChevronDown,
  Loader2,
  Pause,
  Play,
  Plus,
  Sparkles,
  TrendingUp,
  X,
} from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Streamdown } from "streamdown";
import type {
  GlobalDiscoveryResponse,
  MissionItem,
  StreamBasketItem,
  SystemStatus,
  ToolEvent,
} from "../types";
import { formatTimeAgo } from "../utils/format";
import { AgentTrace } from "./AgentTrace";
import { AudioClipButton } from "./AudioClipButton";

export function HomeView({
  status,
  missions,
  baskets,
  discovery,
  agentBusy,
  liveToolStep,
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
  baskets: StreamBasketItem[];
  discovery: GlobalDiscoveryResponse | null;
  agentBusy: boolean;
  liveToolStep: ToolEvent | null;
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
    const items: string[] = [];
    for (const m of missions.slice(0, 3)) {
      items.push(m.title);
    }
    for (const sp of discovery?.spotted_on_air || []) {
      if (!items.includes(sp.topic)) items.push(sp.topic);
    }
    if (items.length === 0) {
      items.push(
        "Semiconductor export controls",
        "Tariffs & trade retaliation",
        "Central bank rate cuts",
        "Power grid strain"
      );
    }
    return items.slice(0, 5);
  }, [missions, discovery]);

  useEffect(() => {
    if (cyclePaused || focused || query.trim()) return;
    const t = setInterval(() => {
      setCycleIdx((i) => (i + 1) % rotatingExamples.length);
    }, 4500);
    return () => clearInterval(t);
  }, [cyclePaused, focused, query, rotatingExamples.length]);

  const activeExample = rotatingExamples[cycleIdx % rotatingExamples.length] || "Tariffs";
  const activeBasketName = status?.active_basket?.name || "Global TV";

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const target = query.trim() || activeExample;
    if (!target) return;
    const isQuestion =
      target.endsWith("?") ||
      /^(what|how|why|who|summarize|compare|contrast|explain)\b/i.test(target);
    if (isQuestion) {
      setQuery("");
      onAskQuestion(target);
    } else {
      onExploreTopic(target);
    }
  };

  // Curate max 3 clean horizontal showcase cards below the hero
  const showcaseCards = useMemo(() => {
    const cards: {
      key: string;
      title: string;
      takeaway: string;
      meta: string;
      badge: string;
      audioUrl: string | null;
      exploreTarget: string;
    }[] = [];

    for (const m of missions.slice(0, 3)) {
      const share = m.baseline?.share_1h_pct ?? 0;
      const fold = m.baseline?.fold_change ?? 1;
      const latestHit = m.recent_hits?.[0];
      cards.push({
        key: m.id,
        title: m.title,
        takeaway:
          m.surface?.headline_takeaway ||
          latestHit?.verified_quote ||
          "Tracking live broadcast mentions and framing shifts.",
        meta: latestHit
          ? `${latestHit.channel_name} · ${formatTimeAgo(latestHit.created_at)}`
          : `${m.hit_count} verified quotes`,
        badge: share > 0 ? `${share}% · ${fold}×` : m.status === "active" ? "Live" : "Paused",
        audioUrl: latestHit?.audio_url ?? null,
        exploreTarget: m.id,
      });
    }

    for (const sp of discovery?.spotted_on_air || []) {
      if (cards.length >= 3) break;
      cards.push({
        key: `sp-${sp.topic}`,
        title: sp.topic,
        takeaway: `Mentioned ${sp.mentions} times recently across ${sp.channels.join(", ")}.`,
        meta: sp.channels[0] || "Live TV",
        badge: "Spotted",
        audioUrl: null,
        exploreTarget: sp.topic,
      });
    }

    return cards.slice(0, 3);
  }, [missions, discovery]);

  return (
    <div className="flex min-h-[calc(100vh-3.5rem)] flex-col justify-between px-6 py-12 sm:px-12">
      {/* Generous Whitespace Hero (Google Trends Landing Proportions) */}
      <div className="mx-auto my-auto w-full max-w-5xl py-10 space-y-10">
        <div className="grid grid-cols-1 items-center gap-10 lg:grid-cols-12">
          {/* Left Typographic Statement + Inline Bucket Selector */}
          <div className="lg:col-span-5 space-y-2">
            <h1 className="text-3xl font-semibold leading-[1.2] tracking-tight text-zinc-100 sm:text-[38px]">
              Explore what{" "}
              <Popover.Root>
                <Popover.Trigger className="inline-flex cursor-pointer items-center gap-1.5 rounded-xl bg-emerald-400/15 px-3 py-0.5 text-emerald-300 transition hover:bg-emerald-400/25">
                  <span>{activeBasketName}</span>
                  <ChevronDown className="h-5 w-5 opacity-80" />
                </Popover.Trigger>
                <Popover.Portal>
                  <Popover.Positioner sideOffset={8} align="start" className="z-50">
                    <Popover.Popup className="w-72 rounded-2xl border border-white/[0.12] bg-[#17171d] p-1.5 text-xs text-zinc-200 shadow-2xl outline-none">
                      <div className="px-2.5 py-1.5 text-[11px] font-medium text-zinc-500">
                        Switch Active TV Bucket
                      </div>
                      {baskets.map((b) => (
                        <button
                          key={b.id}
                          type="button"
                          onClick={() => onApplyBasket(b.id)}
                          className="flex w-full items-center justify-between rounded-lg px-2.5 py-2 text-left transition hover:bg-white/[0.07]"
                        >
                          <span className="truncate font-medium">{b.name}</span>
                          {b.is_active_basket && (
                            <span className="text-[11px] text-emerald-400">Active</span>
                          )}
                        </button>
                      ))}
                      <div className="my-1 border-t border-white/[0.07]" />
                      <button
                        type="button"
                        onClick={onOpenCustomBuckets}
                        className="flex w-full items-center gap-1.5 rounded-lg px-2.5 py-2 text-left font-medium text-emerald-300 transition hover:bg-white/[0.07]"
                      >
                        <Plus className="h-3.5 w-3.5" />
                        <span>Custom Bucket Studio…</span>
                      </button>
                    </Popover.Popup>
                  </Popover.Positioner>
                </Popover.Portal>
              </Popover.Root>{" "}
              is airing right now
            </h1>
          </div>

          {/* Right Pill Search Input */}
          <div className="lg:col-span-7 space-y-3">
            <form onSubmit={handleSubmit}>
              <div
                className={`flex h-14 items-center gap-3 rounded-full border px-5 transition ${
                  focused
                    ? "border-emerald-400/55 bg-[#16161d] shadow-2xl shadow-black/60"
                    : "border-white/[0.13] bg-[#14141a] hover:border-white/[0.22]"
                }`}
              >
                <span className="h-2.5 w-2.5 shrink-0 rounded-full bg-emerald-400" />
                <input
                  value={query}
                  onFocus={() => setFocused(true)}
                  onBlur={() => setFocused(false)}
                  onChange={(e) => setQuery(e.target.value)}
                  placeholder={activeExample}
                  className="w-full bg-transparent text-base text-white placeholder-zinc-400 focus:outline-none"
                />

                {agentBusy ? (
                  <Loader2 className="h-5 w-5 shrink-0 animate-spin text-emerald-400" />
                ) : (
                  <div className="flex items-center gap-1.5 shrink-0">
                    <button
                      type="button"
                      onClick={() => onCreateWatch(query.trim() || activeExample)}
                      title="Start a persistent Live Watch for this topic"
                      className="hidden sm:inline-flex items-center gap-1 rounded-full border border-white/[0.1] bg-white/[0.04] px-3.5 py-2 text-xs font-medium text-zinc-200 transition hover:bg-white/[0.1]"
                    >
                      <Plus className="h-3.5 w-3.5 text-emerald-400" />
                      <span>Watch</span>
                    </button>

                    <button
                      type="submit"
                      className="inline-flex items-center gap-1.5 rounded-full bg-emerald-500 px-5 py-2 text-xs font-semibold text-zinc-950 transition hover:bg-emerald-400"
                    >
                      <span>Explore</span>
                    </button>
                  </div>
                )}
              </div>
            </form>

            {/* Subtle Cycling Dots + Pause (exact Google Trends Home touch) */}
            <div className="flex items-center justify-between px-3 text-xs text-zinc-500">
              <span>Type any topic to explore trends, or ask a direct question</span>
              <div className="flex items-center gap-2">
                <div className="flex items-center gap-1.5">
                  {rotatingExamples.map((ex, i) => (
                    <button
                      key={ex}
                      type="button"
                      onClick={() => {
                        setCycleIdx(i);
                        setQuery(ex);
                      }}
                      title={ex}
                      className={`h-2 rounded-full transition-all ${
                        i === cycleIdx % rotatingExamples.length
                          ? "w-5 bg-emerald-400"
                          : "w-2 bg-white/[0.16] hover:bg-white/[0.35]"
                      }`}
                    />
                  ))}
                </div>
                <button
                  type="button"
                  onClick={() => setCyclePaused((v) => !v)}
                  title={cyclePaused ? "Resume suggestions" : "Pause suggestions"}
                  className="rounded-full p-1 text-zinc-500 hover:bg-white/[0.06] hover:text-zinc-300"
                >
                  {cyclePaused ? <Play className="h-3 w-3" /> : <Pause className="h-3 w-3" />}
                </button>
              </div>
            </div>

            {agentBusy && liveToolStep && <AgentTrace liveStep={liveToolStep} />}
          </div>
        </div>

        {/* Dismissible Analyst Card if User Asked a Direct Question */}
        {latestReply && (
          <div className="rounded-2xl border border-emerald-400/25 bg-[#14161b] p-5 space-y-3">
            <div className="flex items-center justify-between gap-3">
              <div className="flex items-center gap-2 text-xs font-medium text-emerald-300">
                <Sparkles className="h-3.5 w-3.5" />
                <span>Analyst Answer · “{latestReply.prompt}”</span>
              </div>
              <button
                type="button"
                onClick={onDismissReply}
                className="rounded-lg p-1 text-zinc-500 hover:bg-white/[0.07] hover:text-white"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <AgentTrace events={latestReply.toolEvents} />
            <div className="editorial-prose">
              <Streamdown mode="static" controls={false}>
                {latestReply.reply}
              </Streamdown>
            </div>
          </div>
        )}
      </div>

      {/* Bottom 3-Card Signal Strip ("Why it's moving on air" — Zero Text Walls) */}
      {showcaseCards.length > 0 && (
        <div className="mx-auto w-full max-w-5xl border-t border-white/[0.06] pt-8 space-y-4">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2 text-xs font-medium text-zinc-400">
              <TrendingUp className="h-3.5 w-3.5 text-emerald-400" />
              <span>Active signals on live television</span>
            </div>
            <span className="text-[11px] text-zinc-500">Past 24 hours</span>
          </div>

          <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
            {showcaseCards.map((card) => (
              <div
                key={card.key}
                onClick={() => onExploreTopic(card.exploreTarget)}
                className="group flex cursor-pointer flex-col justify-between rounded-2xl border border-white/[0.08] bg-[#131318] p-4 transition hover:border-white/[0.18] hover:bg-[#17171e]"
              >
                <div className="space-y-2">
                  <div className="flex items-center justify-between gap-2">
                    <h3 className="truncate text-sm font-semibold text-white">{card.title}</h3>
                    <span className="shrink-0 rounded-full bg-white/[0.06] px-2.5 py-0.5 font-mono text-[11px] text-emerald-300">
                      {card.badge}
                    </span>
                  </div>
                  <p className="line-clamp-2 text-xs leading-relaxed text-zinc-400">
                    {card.takeaway}
                  </p>
                </div>

                <div className="mt-4 flex items-center justify-between gap-2 pt-2 text-[11px] text-zinc-500">
                  <span className="truncate">{card.meta}</span>
                  <div className="flex items-center gap-2 shrink-0">
                    {card.audioUrl && <AudioClipButton url={card.audioUrl} label="Play" />}
                    <ArrowRight className="h-3.5 w-3.5 text-zinc-600 transition group-hover:text-zinc-200" />
                  </div>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
