import { PreviewCard } from "@base-ui/react/preview-card";
import { ArrowUpRight, ChevronRight, Compass, Cpu, GitCompare, History, Loader2, Pause, Play, PlusCircle, Radio, VolumeX } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { Streamdown } from "streamdown";
import type { DiscoverySuggestion, SignalHit, ToolEvent } from "../types";
import { formatTimeAgo, sentimentToneLabel } from "../utils/format";

export function AudioClipButton({ url, label = "Listen" }: { url: string | null; label?: string }) {
  const [playing, setPlaying] = useState(false);
  const [unavailable, setUnavailable] = useState(false);
  const audioRef = useRef<HTMLAudioElement | null>(null);

  useEffect(() => {
    setPlaying(false);
    setUnavailable(false);
    audioRef.current?.pause();
    audioRef.current = null;
    return () => { audioRef.current?.pause(); audioRef.current = null; };
  }, [url]);

  if (!url) return null;
  if (unavailable) {
    return (
      <span title="Audio clip rotated out of rolling buffer" className="inline-flex items-center gap-1 rounded-full border border-white/[0.06] bg-white/[0.02] px-2.5 py-0.5 text-[11px] text-zinc-500">
        <VolumeX className="h-3 w-3" /><span>Clip expired</span>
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
          a.onended = () => setPlaying(false);
          a.onerror = () => { setPlaying(false); setUnavailable(true); };
          audioRef.current = a;
        }
        if (playing) {
          audioRef.current.pause();
          audioRef.current.currentTime = 0;
          setPlaying(false);
        } else {
          audioRef.current.play().then(() => setPlaying(true)).catch(() => { setPlaying(false); setUnavailable(true); });
        }
      }}
      className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-medium transition ${
        playing ? "border-emerald-400/50 bg-emerald-500/20 text-emerald-200" : "border-white/[0.09] bg-white/[0.04] text-zinc-200 hover:border-white/[0.18] hover:bg-white/[0.08] hover:text-white"
      }`}
    >
      {playing ? <Pause className="h-3 w-3" /> : <Play className="h-3 w-3 fill-current text-emerald-400" />}
      <span>{playing ? "Playing…" : label}</span>
    </button>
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

export function AgentTrace({ events, liveStep }: { events?: ToolEvent[]; liveStep?: ToolEvent | null }) {
  const [expanded, setExpanded] = useState(false);
  const completed = events || [];
  if (liveStep) {
    return (
      <div className="inline-flex items-center gap-2 rounded-lg border border-white/[0.07] bg-white/[0.03] px-3 py-1.5 text-xs text-zinc-300">
        <Loader2 className="h-3.5 w-3.5 animate-spin text-emerald-400" />
        <span>{friendlyTool(liveStep.tool)}…</span>
      </div>
    );
  }
  if (!completed.length) return null;
  const last = completed[completed.length - 1];
  const summary = completed.length === 1 ? (last.result_preview || friendlyTool(last.tool)) : `${completed.length} agent actions · ${last.result_preview || friendlyTool(last.tool)}`;

  return (
    <div className="rounded-lg border border-white/[0.06] bg-white/[0.02] text-xs">
      <button type="button" onClick={() => setExpanded((v) => !v)} className="flex w-full items-center justify-between gap-2 px-3 py-1.5 text-left text-zinc-400 transition hover:text-zinc-200">
        <span className="inline-flex items-center gap-1.5 truncate"><Cpu className="h-3.5 w-3.5 shrink-0 text-emerald-400/80" /><span className="truncate">{summary}</span></span>
        <ChevronRight className={`h-3.5 w-3.5 shrink-0 transition-transform ${expanded ? "rotate-90" : ""}`} />
      </button>
      {expanded && (
        <div className="border-t border-white/[0.06] px-3 py-2 space-y-1.5">
          {completed.map((ev, i) => (
            <div key={i} className="flex items-start justify-between gap-3 text-[11px] text-zinc-400">
              <div className="min-w-0">
                <span className="font-medium text-zinc-200">{friendlyTool(ev.tool)}</span>
                {ev.result_preview && <span className="ml-1.5 text-zinc-400">— {ev.result_preview}</span>}
              </div>
              <span className="shrink-0 font-mono text-[11px] text-zinc-500">{ev.tool}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

export function StanceBalanceBar({ supportive, neutral, critical, netScore, compact = false }: { supportive: number; neutral: number; critical: number; netScore: number; compact?: boolean }) {
  const total = supportive + neutral + critical;
  if (total === 0) return <span className="text-xs text-zinc-500">No coded quotes</span>;
  const critPct = (critical / total) * 100, neuPct = (neutral / total) * 100, supPct = (supportive / total) * 100;
  const scoreLabel = netScore <= -20 ? `Critical (${netScore})` : netScore >= 20 ? `Supportive (+${netScore})` : `Balanced (${netScore > 0 ? `+${netScore}` : netScore})`;
  const scoreCls = netScore <= -20 ? "text-amber-300" : netScore >= 20 ? "text-emerald-300" : "text-zinc-300";

  if (compact) {
    return (
      <div className="space-y-1 min-w-[116px]">
        <div className={`text-xs font-medium tabular-nums ${scoreCls}`}>{scoreLabel}</div>
        <div className="flex h-1.5 w-28 overflow-hidden rounded-full bg-white/[0.06]">
          <div style={{ width: `${critPct}%` }} className="bg-amber-400/85" />
          <div style={{ width: `${neuPct}%` }} className="bg-zinc-500/80" />
          <div style={{ width: `${supPct}%` }} className="bg-emerald-400/85" />
        </div>
      </div>
    );
  }
  return (
    <div className="space-y-2">
      <div className="flex items-center justify-between text-xs">
        <span className="text-zinc-400">Net Broadcast Stance (−100 to +100)</span>
        <span className={`font-semibold tabular-nums ${scoreCls}`}>{scoreLabel}</span>
      </div>
      <div className="flex h-2.5 w-full overflow-hidden rounded-full bg-white/[0.06]">
        <div style={{ width: `${critPct}%` }} className="bg-amber-400/85 transition-all" title={`Critical / Skeptical: ${critical} (${Math.round(critPct)}%)`} />
        <div style={{ width: `${neuPct}%` }} className="bg-zinc-500/80 transition-all" title={`Neutral Reporting: ${neutral} (${Math.round(neuPct)}%)`} />
        <div style={{ width: `${supPct}%` }} className="bg-emerald-400/85 transition-all" title={`Supportive: ${supportive} (${Math.round(supPct)}%)`} />
      </div>
      <div className="flex justify-between text-[11px] text-zinc-500 tabular-nums">
        <span>Critical {Math.round(critPct)}%</span>
        <span>Neutral {Math.round(neuPct)}%</span>
        <span>Supportive {Math.round(supPct)}%</span>
      </div>
    </div>
  );
}

export function DiscoveryPills({ suggestions, busy, onSelect }: { suggestions?: DiscoverySuggestion[]; busy?: boolean; onSelect: (suggestion: DiscoverySuggestion) => void }) {
  if (!suggestions?.length) return null;
  const iconFor = (k: DiscoverySuggestion["kind"]) =>
    k === "framing" ? <GitCompare className="h-3.5 w-3.5 text-emerald-400/90" /> :
    k === "spinoff" ? <PlusCircle className="h-3.5 w-3.5 text-sky-400/90" /> :
    k === "rescan" ? <History className="h-3.5 w-3.5 text-amber-300/90" /> :
    k === "coverage" ? <Radio className="h-3.5 w-3.5 text-emerald-400/90" /> :
    <Compass className="h-3.5 w-3.5 text-zinc-300" />;

  return (
    <div className="space-y-2">
      <div className="text-xs font-medium text-zinc-500">Explore next</div>
      <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
        {suggestions.slice(0, 4).map((s) => (
          <button key={s.id} type="button" disabled={busy} onClick={() => onSelect(s)} className="group flex items-start justify-between gap-3 rounded-xl border border-white/[0.07] bg-white/[0.02] px-3.5 py-2.5 text-left transition hover:border-white/[0.15] hover:bg-white/[0.045] disabled:opacity-50">
            <div className="flex items-start gap-2.5 min-w-0">
              <span className="mt-0.5 shrink-0">{iconFor(s.kind)}</span>
              <div className="min-w-0">
                <div className="truncate text-xs font-medium text-zinc-100 group-hover:text-white">{s.label}</div>
                <p className="mt-0.5 line-clamp-2 text-[11px] leading-snug text-zinc-400">{s.description}</p>
              </div>
            </div>
            <ArrowUpRight className="mt-0.5 h-3.5 w-3.5 shrink-0 text-zinc-600 transition group-hover:text-zinc-300" />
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
    <div className="space-y-4">
      <div className="editorial-prose"><Streamdown mode="static" controls={false}>{markdown}</Streamdown></div>
      {outletSources.length > 0 && (
        <div className="flex flex-wrap items-center gap-1.5 pt-1">
          <span className="mr-1 text-[11px] font-medium text-zinc-500">Cited sources:</span>
          {outletSources.map((src) => {
            const tone = sentimentToneLabel(src.latestHit.sentiment, src.latestHit.stance);
            return (
              <PreviewCard.Root key={src.channelName}>
                <PreviewCard.Trigger delay={120} closeDelay={140} className="inline-flex cursor-pointer items-center gap-1.5 rounded-full border border-white/[0.08] bg-white/[0.03] px-2.5 py-0.5 text-xs text-zinc-300 transition hover:border-emerald-400/40 hover:bg-white/[0.06] hover:text-white">
                  <Radio className="h-3 w-3 text-emerald-400/80" />
                  <span>{src.channelName}</span>
                  {src.country && <span className="text-[11px] text-zinc-500">{src.country}</span>}
                  {src.count > 1 && <span className="rounded-full bg-white/[0.07] px-1.5 text-[11px] tabular-nums text-zinc-400">{src.count}</span>}
                </PreviewCard.Trigger>
                <PreviewCard.Portal>
                  <PreviewCard.Positioner sideOffset={8} className="z-50">
                    <PreviewCard.Popup className="w-80 rounded-xl border border-white/[0.11] bg-[#18181d] p-3.5 shadow-2xl shadow-black/70 outline-none">
                      <div className="flex items-center justify-between gap-2 text-xs">
                        <div className="flex items-center gap-1.5 font-medium text-white">
                          <span>{src.channelName}</span>
                          {src.country && <span className="rounded bg-white/[0.07] px-1.5 py-0.5 text-[11px] font-normal text-zinc-400">{src.country}</span>}
                        </div>
                        <span className="text-[11px] text-zinc-500">{formatTimeAgo(src.latestHit.created_at)}</span>
                      </div>
                      <p className="mt-2.5 border-l-2 border-emerald-400/60 pl-2.5 text-xs leading-relaxed text-zinc-200">“{src.latestHit.verified_quote}”</p>
                      <div className="mt-3 flex items-center justify-between gap-2 border-t border-white/[0.06] pt-2.5">
                        <span className={`text-[11px] ${tone.cls}`}>{tone.label} · {src.count} quote{src.count === 1 ? "" : "s"}</span>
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
