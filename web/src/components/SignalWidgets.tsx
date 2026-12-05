import { PreviewCard } from "@base-ui/react/preview-card";
import { ArrowUpRight, ChevronRight, Compass, Cpu, GitCompare, History, Pause, Play, PlusCircle, Radio, VolumeX } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { Streamdown } from "streamdown";
import type { DiscoverySuggestion, SignalHit, ToolEvent } from "../types";
import { formatTimeAgo, sentimentToneLabel } from "../utils/format";
import { TaskProgress, type Task } from "./TaskProgress";

function formatDuration(sec: number): string {
  if (!Number.isFinite(sec) || sec <= 0) return "";
  const m = Math.floor(sec / 60);
  const s = Math.round(sec % 60);
  return `${m}:${s < 10 ? "0" : ""}${s}`;
}

export function AudioClipButton({ url, label = "Listen" }: { url: string | null; label?: string }) {
  const [playing, setPlaying] = useState(false);
  const [unavailable, setUnavailable] = useState(false);
  const [progress, setProgress] = useState(0);
  const [duration, setDuration] = useState(0);
  const audioRef = useRef<HTMLAudioElement | null>(null);

  useEffect(() => {
    setPlaying(false);
    setUnavailable(false);
    setProgress(0);
    setDuration(0);
    audioRef.current?.pause();
    audioRef.current = null;
    return () => {
      audioRef.current?.pause();
      audioRef.current = null;
    };
  }, [url]);

  if (!url) return null;
  if (unavailable) {
    return (
      <span
        title="Audio clip rotated out of rolling buffer"
        className="inline-flex h-8 items-center gap-2 rounded-lg border border-[#e3e8ec] bg-[#f6f8f9] px-3 type-meta text-[#59636a]"
      >
        <VolumeX className="h-3.5 w-3.5" aria-hidden="true" />
        <span>Clip expired</span>
      </span>
    );
  }

  return (
    <button
      type="button"
      onClick={(e) => {
        e.stopPropagation();
        if (!audioRef.current) {
          const a = new Audio(url);
          a.onloadedmetadata = () => setDuration(a.duration || 0);
          a.ontimeupdate = () => {
            if (a.duration > 0) setProgress(Math.min(1, a.currentTime / a.duration));
          };
          a.onended = () => {
            setPlaying(false);
            setProgress(0);
          };
          a.onerror = () => {
            setPlaying(false);
            setUnavailable(true);
          };
          audioRef.current = a;
        }
        if (playing) {
          audioRef.current.pause();
          setPlaying(false);
        } else {
          audioRef.current
            .play()
            .then(() => setPlaying(true))
            .catch(() => {
              setPlaying(false);
              setUnavailable(true);
            });
        }
      }}
      aria-label={playing ? "Pause broadcast audio clip" : "Play broadcast audio clip"}
      className={`pressable inline-flex h-8 items-center gap-2 rounded-lg border px-3 type-meta cursor-pointer ${
        playing
          ? "border-[#0b7c76] bg-[#e8f8f7] text-[#086560]"
          : "border-[#c5ced4] bg-white text-[#1b2024] hover:border-[#0b7c76] hover:bg-[#e8f8f7]/60 hover:text-[#086560]"
      }`}
    >
      {playing ? (
        <Pause className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
      ) : (
        <Play className="h-3.5 w-3.5 shrink-0 translate-x-[1px] fill-current" aria-hidden="true" />
      )}
      {playing && (
        <span className="h-[2px] w-10 overflow-hidden rounded-full bg-[#c5ced4]" aria-hidden="true">
          <span
            className="block h-full bg-[#0b7c76] transition-[width] duration-150 ease-out"
            style={{ width: `${Math.round(progress * 100)}%` }}
          />
        </span>
      )}
      <span className={duration > 0 ? "type-mono" : ""}>
        {playing ? (duration > 0 ? formatDuration(duration * (1 - progress)) : "Playing") : duration > 0 ? formatDuration(duration) : label}
      </span>
    </button>
  );
}

export function QuoteCard({
  quote,
  quoteSrc,
  langSrc,
  channelName,
  country,
  sentiment,
  stance,
  createdAt,
  audioUrl,
}: {
  quote: string;
  quoteSrc?: string | null;
  langSrc?: string;
  channelName: string;
  country: string;
  sentiment: string;
  stance: string;
  createdAt: string | null;
  audioUrl: string | null;
}) {
  const [showOriginal, setShowOriginal] = useState(false);
  const hasOriginal = Boolean(quoteSrc && langSrc && !langSrc.toLowerCase().startsWith("en"));
  const tone = sentimentToneLabel(sentiment, stance);

  return (
    <article className="border-b border-[#e3e8ec] py-6 first:pt-2 last:border-b-0 space-y-4">
      <p className="type-body text-[#1b2024] max-w-[68ch]">“{showOriginal && quoteSrc ? quoteSrc : quote}”</p>
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="flex flex-wrap items-center gap-2 type-meta text-[#59636a]">
          <span className="font-semibold text-[#1b2024]">{channelName}</span>
          {country && <span>· {country}</span>}
          {createdAt && <span className="type-mono">· {formatTimeAgo(createdAt)}</span>}
          <span className={tone.cls}>· {tone.label}</span>
          {hasOriginal && (
            <button
              type="button"
              onClick={() => setShowOriginal((v) => !v)}
              className="pressable ml-2 rounded-md border border-[#e3e8ec] bg-[#f6f8f9] px-2 py-0.5 type-meta text-[#40494f] hover:border-[#c5ced4] hover:text-[#1b2024] cursor-pointer"
            >
              {showOriginal ? "Show English" : `Original (${langSrc?.toUpperCase()})`}
            </button>
          )}
        </div>
        <AudioClipButton url={audioUrl} label="Listen" />
      </div>
    </article>
  );
}

const TOOL_LABELS: Record<string, string> = {
  spawn_mission: "Created Watch",
  search_live_transcripts: "Searched live transcripts",
  get_mission_dossier: "Read Watch dossier",
  list_missions: "Checked active Watches",
  manage_streams: "Updated TV channels",
  control_mission: "Updated Watch state",
  get_system_pulse: "Checked airwave status",
};
const friendlyTool = (t: string) => TOOL_LABELS[t] || t.replace(/_/g, " ");

export function AgentTrace({
  events,
  liveSteps,
  liveStep,
}: {
  events?: ToolEvent[];
  liveSteps?: ToolEvent[];
  liveStep?: ToolEvent | null;
}) {
  const [expanded, setExpanded] = useState(false);
  const completed = events || [];
  const activeRun = liveSteps && liveSteps.length > 0 ? liveSteps : liveStep ? [liveStep] : [];

  if (activeRun.length > 0) {
    const tasks: Task[] = activeRun.map((ev, idx) => ({
      id: `${ev.tool}-${idx}`,
      label: ev.result_preview ? `${friendlyTool(ev.tool)} — ${ev.result_preview}` : `${friendlyTool(ev.tool)}…`,
      status: ev.state === "done" ? "done" : "active",
    }));
    return <TaskProgress tasks={tasks} aria-label="Chief Analyst progress" activeColor="#0b7c76" className="max-w-xl" />;
  }

  if (!completed.length) return null;
  const last = completed[completed.length - 1];
  const summary =
    completed.length === 1
      ? last.result_preview || friendlyTool(last.tool)
      : `${completed.length} actions · ${last.result_preview || friendlyTool(last.tool)}`;

  const doneTasks: Task[] = completed.map((ev, i) => ({
    id: `${ev.tool}-${i}`,
    label: (
      <span>
        <span className="font-semibold">{friendlyTool(ev.tool)}</span>
        {ev.result_preview && <span> — {ev.result_preview}</span>}
      </span>
    ),
    status: "done",
  }));

  return (
    <div className="space-y-2">
      <div className="rounded-lg border border-[#e3e8ec] bg-[#f6f8f9] type-meta">
        <button
          type="button"
          onClick={() => setExpanded((v) => !v)}
          className="pressable flex w-full items-center justify-between gap-2 px-4 py-2 text-left text-[#40494f] hover:text-[#1b2024] cursor-pointer"
        >
          <span className="inline-flex items-center gap-2 truncate">
            <Cpu className="h-4 w-4 shrink-0 text-[#0b7c76]" aria-hidden="true" />
            <span className="truncate">{summary}</span>
          </span>
          <ChevronRight className={`h-4 w-4 shrink-0 transition-transform duration-150 ease-out ${expanded ? "rotate-90" : ""}`} />
        </button>
      </div>
      {expanded && <TaskProgress tasks={doneTasks} defaultExpanded aria-label="Completed analyst steps" activeColor="#0b7c76" />}
    </div>
  );
}

export function StanceBalanceBar({
  supportive,
  neutral,
  critical,
  netScore,
  compact = false,
}: {
  supportive: number;
  neutral: number;
  critical: number;
  netScore: number;
  compact?: boolean;
}) {
  const total = supportive + neutral + critical;
  if (total === 0) return <span className="type-meta text-[#59636a]">No coded quotes</span>;
  const critPct = (critical / total) * 100;
  const neuPct = (neutral / total) * 100;
  const supPct = (supportive / total) * 100;
  const scoreLabel =
    netScore <= -20
      ? `Critical (${netScore})`
      : netScore >= 20
        ? `Supportive (+${netScore})`
        : `Balanced (${netScore > 0 ? `+${netScore}` : netScore})`;
  const scoreCls = netScore <= -20 ? "text-[#b45309]" : netScore >= 20 ? "text-[#0b7c76]" : "text-[#40494f]";

  if (compact) {
    return (
      <div className="space-y-2 min-w-[128px]">
        <div className={`type-meta font-semibold tabular-nums ${scoreCls}`}>{scoreLabel}</div>
        <div className="flex h-1.5 w-32 overflow-hidden rounded-full bg-[#e3e8ec]">
          <div style={{ width: `${critPct}%` }} className="bg-[#b45309]" />
          <div style={{ width: `${neuPct}%` }} className="bg-[#cbd3d8]" />
          <div style={{ width: `${supPct}%` }} className="bg-[#0b7c76]" />
        </div>
      </div>
    );
  }
  return (
    <div className="space-y-2">
      <div className="flex items-center justify-between type-meta">
        <span className="text-[#59636a]">Net Broadcast Stance (−100 to +100)</span>
        <span className={`font-semibold tabular-nums ${scoreCls}`}>{scoreLabel}</span>
      </div>
      <div className="flex h-2 w-full overflow-hidden rounded-full bg-[#e3e8ec]">
        <div style={{ width: `${critPct}%` }} className="bg-[#b45309]" title={`Critical / Skeptical: ${critical} (${Math.round(critPct)}%)`} />
        <div style={{ width: `${neuPct}%` }} className="bg-[#cbd3d8]" title={`Neutral Reporting: ${neutral} (${Math.round(neuPct)}%)`} />
        <div style={{ width: `${supPct}%` }} className="bg-[#0b7c76]" title={`Supportive: ${supportive} (${Math.round(supPct)}%)`} />
      </div>
      <div className="flex justify-between type-mono text-[#59636a]">
        <span>Critical {Math.round(critPct)}%</span>
        <span>Neutral {Math.round(neuPct)}%</span>
        <span>Supportive {Math.round(supPct)}%</span>
      </div>
    </div>
  );
}

export function DiscoveryPills({
  suggestions,
  busy,
  onSelect,
}: {
  suggestions?: DiscoverySuggestion[];
  busy?: boolean;
  onSelect: (suggestion: DiscoverySuggestion) => void;
}) {
  if (!suggestions?.length) return null;
  const iconFor = (k: DiscoverySuggestion["kind"]) =>
    k === "framing" ? (
      <GitCompare className="h-4 w-4 text-[#0b7c76]" />
    ) : k === "spinoff" ? (
      <PlusCircle className="h-4 w-4 text-[#1b2024]" />
    ) : k === "rescan" ? (
      <History className="h-4 w-4 text-[#40494f]" />
    ) : k === "coverage" ? (
      <Radio className="h-4 w-4 text-[#0b7c76]" />
    ) : (
      <Compass className="h-4 w-4 text-[#40494f]" />
    );

  return (
    <div className="space-y-4">
      <div className="type-meta font-semibold text-[#59636a]">Explore next</div>
      <div className="divide-y divide-[#e3e8ec] border-y border-[#e3e8ec]">
        {suggestions.slice(0, 4).map((s) => (
          <button
            key={s.id}
            type="button"
            disabled={busy}
            onClick={() => onSelect(s)}
            className="pressable group flex w-full items-start justify-between gap-4 py-4 px-2 text-left hover:bg-[#f6f8f9] disabled:opacity-50 cursor-pointer"
          >
            <div className="flex items-start gap-3 min-w-0">
              <span className="mt-0.5 shrink-0" aria-hidden="true">
                {iconFor(s.kind)}
              </span>
              <div className="min-w-0 space-y-1">
                <div className="truncate type-meta font-semibold text-[#1b2024]">{s.label}</div>
                <p className="line-clamp-2 type-meta text-[#59636a]">{s.description}</p>
              </div>
            </div>
            <ArrowUpRight className="mt-0.5 h-4 w-4 shrink-0 text-[#59636a] transition-colors group-hover:text-[#0b7c76]" aria-hidden="true" />
          </button>
        ))}
      </div>
    </div>
  );
}

export function EditorialBrief({ markdown, hits = [] }: { markdown: string; hits?: SignalHit[] }) {
  const outletSources = useMemo(() => {
    const byCh = new Map<string, { channelName: string; country: string; count: number; latestHit: SignalHit }>();
    for (const h of hits) {
      if (!h.channel_name) continue;
      const ex = byCh.get(h.channel_name);
      if (!ex) byCh.set(h.channel_name, { channelName: h.channel_name, country: h.country, count: 1, latestHit: h });
      else ex.count += 1;
    }
    return Array.from(byCh.values()).slice(0, 6);
  }, [hits]);

  if (!markdown) return null;
  return (
    <div className="space-y-6">
      <div className="editorial-prose">
        <Streamdown mode="static" controls={false}>
          {markdown}
        </Streamdown>
      </div>
      {outletSources.length > 0 && (
        <div className="flex flex-wrap items-center gap-2 pt-2">
          <span className="mr-2 type-meta text-[#59636a]">Cited sources:</span>
          {outletSources.map((src) => {
            const tone = sentimentToneLabel(src.latestHit.sentiment, src.latestHit.stance);
            return (
              <PreviewCard.Root key={src.channelName}>
                <PreviewCard.Trigger
                  delay={120}
                  closeDelay={140}
                  className="pressable inline-flex h-8 cursor-pointer items-center gap-2 rounded-lg border border-[#e3e8ec] bg-white px-3 type-meta text-[#1b2024] hover:border-[#0b7c76] hover:bg-[#e8f8f7]"
                >
                  <Radio className="h-3.5 w-3.5 text-[#0b7c76]" aria-hidden="true" />
                  <span>{src.channelName}</span>
                  {src.country && <span className="text-[#59636a]">{src.country}</span>}
                  {src.count > 1 && <span className="type-mono text-[#59636a]">({src.count})</span>}
                </PreviewCard.Trigger>
                <PreviewCard.Portal>
                  <PreviewCard.Positioner sideOffset={8} className="z-50">
                    <PreviewCard.Popup
                      style={{ boxShadow: "var(--shadow-overlay)" }}
                      className="w-80 rounded-xl border border-[#e3e8ec] bg-white p-4 outline-none space-y-4"
                    >
                      <div className="flex items-center justify-between gap-2 type-meta">
                        <span className="font-semibold text-[#1b2024]">
                          {src.channelName} {src.country && <span className="font-normal text-[#59636a]">({src.country})</span>}
                        </span>
                        <span className="type-mono text-[#59636a]">{formatTimeAgo(src.latestHit.created_at)}</span>
                      </div>
                      <p className="border-l-2 border-[#0b7c76] pl-4 type-meta text-[#1b2024] leading-relaxed">
                        “{src.latestHit.verified_quote}”
                      </p>
                      <div className="flex items-center justify-between gap-2 border-t border-[#e3e8ec] pt-3">
                        <span className={`type-meta ${tone.cls}`}>
                          {tone.label} · {src.count} quote{src.count === 1 ? "" : "s"}
                        </span>
                        <AudioClipButton url={src.latestHit.audio_url} label="Listen" />
                      </div>
                    </PreviewCard.Popup>
                  </PreviewCard.Positioner>
                </PreviewCard.Portal>
              </PreviewCard.Root>
            );
          })}
        </div>
      )}
    </div>
  );
}
