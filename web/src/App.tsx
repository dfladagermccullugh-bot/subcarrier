import {
  Activity,
  Bot,
  ChevronDown,
  ChevronUp,
  Cpu,
  Flame,
  Globe,
  KeyRound,
  Pause,
  Play,
  Plus,
  Radio,
  Search,
  Send,
  Sparkles,
  Trash2,
  Waves,
  Zap,
} from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "./api";
import { AudioClipButton } from "./components/AudioClipButton";
import { SettingsModal } from "./components/SettingsModal";
import { SimpleMarkdown } from "./components/SimpleMarkdown";
import { StreamsDrawer } from "./components/StreamsDrawer";
import type {
  ChatMessage,
  MissionItem,
  SignalHit,
  SystemStatus,
  ToolEvent,
  TranscriptPulse,
} from "./types";

const STARTER_PROMPTS = [
  "Watch all active news streams for discussions of energy grid strain, utility rate spikes, or power blackouts. Track framing and sentiment.",
  "Monitor live coverage for central bank rate speculation, bond market stress, or inflation warnings across business & news channels.",
  "Track any broadcast reactions, support, or pushback regarding state-level housing density or zoning reform bills.",
  "What are the active TV channels talking about right now? Summarize the latest firehose transcripts.",
];

function formatTimeAgo(iso: string | null | undefined): string {
  if (!iso) return "";
  const diffSec = Math.max(0, Math.floor((Date.now() - new Date(iso).getTime()) / 1000));
  if (diffSec < 15) return "just now";
  if (diffSec < 60) return `${diffSec}s ago`;
  if (diffSec < 3600) return `${Math.floor(diffSec / 60)}m ago`;
  return `${Math.floor(diffSec / 3600)}h ago`;
}

function sentimentBadgeClass(sentiment: string): string {
  switch (sentiment.toLowerCase()) {
    case "positive":
    case "supportive":
      return "border-emerald-500/40 bg-emerald-500/15 text-emerald-300";
    case "negative":
    case "critical":
      return "border-rose-500/40 bg-rose-500/15 text-rose-300";
    case "alarmed":
      return "border-amber-500/50 bg-amber-500/20 text-amber-300";
    default:
      return "border-zinc-700 bg-zinc-800/80 text-zinc-300";
  }
}

export function App() {
  const [status, setStatus] = useState<SystemStatus | null>(null);
  const [wsConnected, setWsConnected] = useState(false);

  // Left pane: Chief Orchestrator Chat
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [chatInput, setChatInput] = useState("");
  const [chatSending, setChatSending] = useState(false);
  const [liveAgentTool, setLiveAgentTool] = useState<ToolEvent | null>(null);
  const chatEndRef = useRef<HTMLDivElement | null>(null);

  // Right pane: Missions vs Firehose
  const [rightTab, setRightTab] = useState<"missions" | "firehose">("missions");
  const [missions, setMissions] = useState<MissionItem[]>([]);
  const [expandedMissionId, setExpandedMissionId] = useState<string | null>(null);
  const [showNewMission, setShowNewMission] = useState(false);
  const [newMissionPrompt, setNewMissionPrompt] = useState("");
  const [creatingMission, setCreatingMission] = useState(false);

  // Firehose state
  const [pulses, setPulses] = useState<TranscriptPulse[]>([]);
  const [firehoseQuery, setFirehoseQuery] = useState("");
  const [searchingFirehose, setSearchingFirehose] = useState(false);

  // Drawers & Modals
  const [streamsOpen, setStreamsOpen] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [bannerError, setBannerError] = useState<string | null>(null);

  const refreshAll = useCallback(async () => {
    try {
      const [st, ms, chHist, pls] = await Promise.all([
        api.getStatus(),
        api.getMissions(),
        api.getChatHistory(),
        api.getPulses(undefined, undefined, 40),
      ]);
      setStatus(st);
      setMissions(ms.items);
      setMessages(chHist.items);
      setPulses(pls.items);
      if (ms.items.length > 0 && !expandedMissionId) {
        setExpandedMissionId(ms.items[0].id);
      }
    } catch (err) {
      console.error("Initial load error:", err);
    }
  }, [expandedMissionId]);

  useEffect(() => {
    refreshAll();
    const poll = setInterval(() => {
      api.getStatus().then(setStatus).catch(() => {});
    }, 10000);
    return () => clearInterval(poll);
  }, [refreshAll]);

  // Live WebSocket subscription
  useEffect(() => {
    let ws: WebSocket | null = null;
    let retryTimer: ReturnType<typeof setTimeout> | null = null;
    let unmounted = false;

    const connect = () => {
      if (unmounted) return;
      const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
      ws = new WebSocket(`${proto}//${window.location.host}/ws/live`);

      ws.onopen = () => setWsConnected(true);
      ws.onclose = () => {
        setWsConnected(false);
        if (!unmounted) {
          retryTimer = setTimeout(connect, 3000);
        }
      };

      ws.onmessage = (ev) => {
        try {
          const msg = JSON.parse(ev.data);
          const { type, data } = msg;

          if (type === "connected" && data) {
            setStatus(data as SystemStatus);
          } else if (type === "pulse" && data) {
            setPulses((prev) => {
              if (firehoseQuery.trim()) return prev;
              const filtered = prev.filter((p) => p.id !== data.id);
              return [data as TranscriptPulse, ...filtered].slice(0, 80);
            });
            setStatus((prev) =>
              prev
                ? {
                    ...prev,
                    pulses_total: prev.pulses_total + 1,
                    pulses_last_60m: prev.pulses_last_60m + 1,
                  }
                : prev
            );
          } else if (type === "signal_hit" && data) {
            const hit = data as SignalHit;
            setMissions((prev) =>
              prev.map((m) =>
                m.id === hit.mission_id
                  ? {
                      ...m,
                      hit_count: (m.hit_count || 0) + 1,
                      recent_hits: [hit, ...(m.recent_hits || []).filter((h) => h.id !== hit.id)].slice(0, 12),
                    }
                  : m
              )
            );
          } else if (type === "mission_updated" && data) {
            const updated = data as MissionItem;
            api.getMissionDetail(updated.id).then((full) => {
              setMissions((prev) => {
                const exists = prev.some((m) => m.id === full.id);
                if (!exists) return [full, ...prev];
                return prev.map((m) => (m.id === full.id ? full : m));
              });
            });
          } else if (type === "mission_deleted" && data?.id) {
            setMissions((prev) => prev.filter((m) => m.id !== data.id));
          } else if (type === "agent_activity" && data) {
            const evTool = data as ToolEvent;
            setLiveAgentTool(evTool.state === "running" ? evTool : null);
          } else if (type === "system_status") {
            api.getStatus().then(setStatus).catch(() => {});
          }
        } catch {
          // ignore malformed frame
        }
      };
    };

    connect();
    return () => {
      unmounted = true;
      if (retryTimer) clearTimeout(retryTimer);
      if (ws) ws.close();
    };
  }, [firehoseQuery]);

  useEffect(() => {
    chatEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, liveAgentTool]);

  const handleToggleIngestion = async () => {
    setBannerError(null);
    try {
      if (status?.ingestion_running) {
        await api.stopIngestion();
      } else {
        await api.startIngestion();
      }
      const st = await api.getStatus();
      setStatus(st);
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Failed to toggle ingestion";
      setBannerError(msg);
      if (msg.toLowerCase().includes("key")) {
        setSettingsOpen(true);
      }
    }
  };

  const sendChatMessage = async (textOverride?: string) => {
    const text = (textOverride ?? chatInput).trim();
    if (!text || chatSending) return;
    setChatInput("");
    setChatSending(true);
    setBannerError(null);

    const optimisticUser: ChatMessage = {
      id: Date.now(),
      session_id: "default",
      role: "user",
      content: text,
      created_at: new Date().toISOString(),
    };
    setMessages((prev) => [...prev, optimisticUser]);

    try {
      const res = await api.sendChat(text);
      setMessages((prev) => [...prev, res.message]);
      const [ms, st] = await Promise.all([api.getMissions(), api.getStatus()]);
      setMissions(ms.items);
      setStatus(st);
      if (ms.items.length > 0 && !expandedMissionId) {
        setExpandedMissionId(ms.items[0].id);
      }
    } catch (err) {
      setBannerError(err instanceof Error ? err.message : "Chat error");
    } finally {
      setLiveAgentTool(null);
      setChatSending(false);
    }
  };

  const handleDirectMissionCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newMissionPrompt.trim() || creatingMission) return;
    setCreatingMission(true);
    try {
      const created = await api.createMission(newMissionPrompt.trim());
      const full = await api.getMissionDetail(created.id);
      setMissions((prev) => [full, ...prev.filter((m) => m.id !== full.id)]);
      setExpandedMissionId(full.id);
      setNewMissionPrompt("");
      setShowNewMission(false);
    } catch (err) {
      setBannerError(err instanceof Error ? err.message : "Failed to create mission");
    } finally {
      setCreatingMission(false);
    }
  };

  const handleSearchFirehose = async (e?: React.FormEvent) => {
    e?.preventDefault();
    setSearchingFirehose(true);
    try {
      const res = await api.getPulses(firehoseQuery.trim() || undefined, undefined, 50);
      setPulses(res.items);
    } finally {
      setSearchingFirehose(false);
    }
  };

  const needsSetup = status && (!status.llm_configured || !status.asr.has_any_provider);

  return (
    <div className="flex h-screen flex-col overflow-hidden bg-zinc-950 text-zinc-100">
      {/* Top Nervous System Telemetry Header */}
      <header className="flex flex-wrap items-center justify-between gap-3 border-b border-zinc-800/90 bg-zinc-950/95 px-5 py-3">
        <div className="flex items-center gap-3">
          <div className="relative flex h-9 w-9 items-center justify-center rounded-xl border border-emerald-500/30 bg-emerald-500/10">
            <Activity className="h-5 w-5 text-emerald-400" />
            {status?.ingestion_running && (
              <span className="absolute -right-0.5 -top-0.5 h-2.5 w-2.5 rounded-full bg-emerald-400 animate-ping" />
            )}
          </div>
          <div>
            <div className="flex items-center gap-2">
              <h1 className="text-sm font-bold tracking-tight text-white">TV GARDEN</h1>
              <span className="rounded-full border border-zinc-800 bg-zinc-900 px-2 py-0.5 text-[10px] font-mono uppercase tracking-wider text-emerald-400">
                Global Nervous System v2
              </span>
            </div>
            <p className="text-[11px] text-zinc-400">
              Agentic Real-Time Broadcast Intelligence • Standing Queries & Live Stream Synapses
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          {/* Live Telemetry Pills */}
          <div className="hidden md:flex items-center gap-4 rounded-xl border border-zinc-800/90 bg-zinc-900/60 px-3.5 py-1.5 text-xs">
            <div className="flex items-center gap-1.5">
              <span
                className={`h-2 w-2 rounded-full ${
                  wsConnected ? "bg-emerald-400" : "bg-rose-500"
                }`}
              />
              <span className="text-zinc-400">Veins:</span>
              <span className="font-mono font-semibold text-white">
                {status?.active_workers ?? 0}/{status?.active_channels_count ?? 0}
              </span>
            </div>
            <div className="h-3.5 w-px bg-zinc-800" />
            <div className="flex items-center gap-1.5">
              <Waves className="h-3.5 w-3.5 text-sky-400" />
              <span className="text-zinc-400">Pulses (1h):</span>
              <span className="font-mono font-semibold text-white">
                {status?.pulses_last_60m ?? 0}
              </span>
              <span className="text-[10px] text-zinc-500">
                ({status?.pulses_per_min ?? 0}/m)
              </span>
            </div>
            <div className="h-3.5 w-px bg-zinc-800" />
            <div className="flex items-center gap-1.5">
              <Zap className="h-3.5 w-3.5 text-amber-400" />
              <span className="text-zinc-400">Missions:</span>
              <span className="font-mono font-semibold text-white">
                {status?.active_missions_count ?? 0}
              </span>
            </div>
          </div>

          <button
            type="button"
            onClick={handleToggleIngestion}
            className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-xs font-semibold transition ${
              status?.ingestion_running
                ? "border border-emerald-500/50 bg-emerald-500/20 text-emerald-300 hover:bg-rose-500/20 hover:border-rose-500/50 hover:text-rose-200"
                : "bg-emerald-600 text-white hover:bg-emerald-500 shadow-lg shadow-emerald-950/50"
            }`}
          >
            {status?.ingestion_running ? (
              <>
                <Pause className="h-3.5 w-3.5" />
                <span>Live Ingestion ON</span>
              </>
            ) : (
              <>
                <Play className="h-3.5 w-3.5" />
                <span>Engage Live Streams</span>
              </>
            )}
          </button>

          <button
            type="button"
            onClick={() => setStreamsOpen(true)}
            className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-1.5 text-xs font-medium text-zinc-200 hover:border-zinc-700 hover:bg-zinc-800"
          >
            <Globe className="h-3.5 w-3.5 text-sky-400" />
            <span>Streams ({status?.active_channels_count ?? 0})</span>
          </button>

          <button
            type="button"
            onClick={() => setSettingsOpen(true)}
            className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-medium transition ${
              needsSetup
                ? "border-amber-500/50 bg-amber-500/15 text-amber-300 animate-pulse"
                : "border-zinc-800 bg-zinc-900 text-zinc-200 hover:border-zinc-700 hover:bg-zinc-800"
            }`}
          >
            <KeyRound className="h-3.5 w-3.5" />
            <span>API Keys</span>
          </button>
        </div>
      </header>

      {bannerError && (
        <div className="flex items-center justify-between border-b border-rose-500/30 bg-rose-950/50 px-5 py-2 text-xs text-rose-200">
          <span>{bannerError}</span>
          <button type="button" onClick={() => setBannerError(null)} className="underline">
            Dismiss
          </button>
        </div>
      )}

      {needsSetup && !bannerError && (
        <div className="flex items-center justify-between border-b border-amber-500/30 bg-amber-950/30 px-5 py-2 text-xs text-amber-200">
          <span>
            {!status.llm_configured && !status.asr.has_any_provider
              ? "Setup step: Add your OpenRouter API key + at least one STT key (Soniox / Groq / Deepgram / ElevenLabs) to stream live TV intelligence."
              : !status.llm_configured
              ? "Add your OpenRouter API key to unlock Chief Agent reasoning & Gate 2 contextual LLM triage."
              : "Add at least one STT API key (Soniox v6 recommended) to begin transcribing live HLS channels."}
          </span>
          <button
            type="button"
            onClick={() => setSettingsOpen(true)}
            className="rounded bg-amber-500/20 px-2.5 py-0.5 font-semibold text-amber-300 hover:bg-amber-500/30"
          >
            Configure Keys →
          </button>
        </div>
      )}

      {/* Main Split Workspace */}
      <main className="grid flex-1 grid-cols-1 overflow-hidden lg:grid-cols-12">
        {/* LEFT / CENTER: Chief Orchestrator Agent Console */}
        <section className="flex flex-col overflow-hidden border-b border-zinc-800 lg:col-span-7 lg:border-b-0 lg:border-r">
          <div className="flex items-center justify-between border-b border-zinc-800/80 bg-zinc-900/30 px-5 py-2.5">
            <div className="flex items-center gap-2">
              <Bot className="h-4 w-4 text-emerald-400" />
              <span className="text-xs font-semibold text-zinc-200">Chief Intelligence Orchestrator</span>
              <span className="rounded bg-zinc-800/90 px-1.5 py-0.5 font-mono text-[10px] text-zinc-400">
                {status?.chief_model || "openrouter"}
              </span>
            </div>
            {messages.length > 0 && (
              <button
                type="button"
                onClick={async () => {
                  await api.clearChatHistory();
                  setMessages([]);
                }}
                className="text-[11px] text-zinc-500 hover:text-zinc-300"
              >
                Clear Console
              </button>
            )}
          </div>

          <div className="flex-1 overflow-y-auto px-5 py-4 space-y-4">
            {messages.length === 0 ? (
              <div className="mx-auto max-w-xl py-8 space-y-6">
                <div className="space-y-2">
                  <div className="inline-flex items-center gap-2 rounded-full border border-emerald-500/30 bg-emerald-500/10 px-3 py-1 text-xs font-medium text-emerald-300">
                    <Sparkles className="h-3.5 w-3.5" />
                    Agent-First Broadcast Command
                  </div>
                  <h2 className="text-xl font-semibold text-white">
                    What should the Global Nervous System watch for you?
                  </h2>
                  <p className="text-sm text-zinc-400 leading-relaxed">
                    Give a plain-English directive. The Chief Agent will filter or activate live TV streams,
                    spawn persistent <strong className="text-zinc-200">Mission Sub-Agents</strong>, run hybrid semantic +
                    contextual triage on incoming broadcast chunks, and maintain live intelligence briefs.
                  </p>
                </div>

                <div className="grid grid-cols-1 gap-2.5">
                  {STARTER_PROMPTS.map((p, i) => (
                    <button
                      key={i}
                      type="button"
                      onClick={() => sendChatMessage(p)}
                      className="group flex items-start gap-3 rounded-xl border border-zinc-800/90 bg-zinc-900/50 p-3.5 text-left text-xs text-zinc-300 transition hover:border-emerald-500/50 hover:bg-zinc-900"
                    >
                      <Zap className="mt-0.5 h-4 w-4 shrink-0 text-emerald-400/80 group-hover:text-emerald-300" />
                      <span className="leading-relaxed">{p}</span>
                    </button>
                  ))}
                </div>
              </div>
            ) : (
              messages.map((m) => (
                <div
                  key={m.id}
                  className={`flex flex-col ${m.role === "user" ? "items-end" : "items-start"}`}
                >
                  <div
                    className={`max-w-[88%] rounded-2xl px-4 py-3 ${
                      m.role === "user"
                        ? "bg-emerald-600/20 border border-emerald-500/40 text-zinc-100"
                        : "bg-zinc-900/85 border border-zinc-800 text-zinc-200"
                    }`}
                  >
                    {m.metadata?.tool_events && m.metadata.tool_events.length > 0 && (
                      <div className="mb-2.5 flex flex-wrap gap-1.5 border-b border-zinc-800/90 pb-2">
                        {m.metadata.tool_events.map((te, idx) => (
                          <span
                            key={idx}
                            className="inline-flex items-center gap-1 rounded-md border border-emerald-500/30 bg-emerald-500/10 px-2 py-0.5 font-mono text-[10px] text-emerald-300"
                          >
                            <Cpu className="h-3 w-3" />
                            {te.result_preview || te.tool}
                          </span>
                        ))}
                      </div>
                    )}
                    <SimpleMarkdown text={m.content} />
                  </div>
                  <span className="mt-1 px-1 text-[10px] text-zinc-500">
                    {m.role === "user" ? "You" : "Chief Orchestrator"} • {formatTimeAgo(m.created_at)}
                  </span>
                </div>
              ))
            )}

            {(chatSending || liveAgentTool) && (
              <div className="flex items-center gap-2.5 rounded-xl border border-zinc-800 bg-zinc-900/60 px-4 py-2.5 text-xs text-emerald-300 w-fit">
                <span className="h-2 w-2 rounded-full bg-emerald-400 animate-ping" />
                <span className="font-mono">
                  {liveAgentTool
                    ? `Executing ${liveAgentTool.tool}...`
                    : "Chief Orchestrator analyzing broadcast state..."}
                </span>
              </div>
            )}
            <div ref={chatEndRef} />
          </div>

          {/* Command Input */}
          <form
            onSubmit={(e) => {
              e.preventDefault();
              sendChatMessage();
            }}
            className="border-t border-zinc-800 bg-zinc-950 p-4"
          >
            <div className="flex items-end gap-2 rounded-xl border border-zinc-800 bg-zinc-900/80 px-3.5 py-2.5 focus-within:border-emerald-500/60">
              <textarea
                rows={2}
                value={chatInput}
                onChange={(e) => setChatInput(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !e.shiftKey) {
                    e.preventDefault();
                    sendChatMessage();
                  }
                }}
                placeholder="Direct the Chief Agent: 'Monitor these news streams forreactions to Bill HB-1420, track sentiment and framing...'"
                className="max-h-32 flex-1 resize-none bg-transparent text-sm text-white placeholder-zinc-500 focus:outline-none"
              />
              <button
                type="submit"
                disabled={chatSending || !chatInput.trim()}
                className="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-emerald-600 text-white transition hover:bg-emerald-500 disabled:opacity-40"
              >
                <Send className="h-4 w-4" />
              </button>
            </div>
          </form>
        </section>

        {/* RIGHT: Active Mission Sub-Agents & Live Broadcast Firehose */}
        <section className="flex flex-col overflow-hidden bg-zinc-950/60 lg:col-span-5">
          <div className="flex items-center justify-between border-b border-zinc-800/80 bg-zinc-900/30 px-4 py-2">
            <div className="flex items-center gap-1">
              <button
                type="button"
                onClick={() => setRightTab("missions")}
                className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                  rightTab === "missions"
                    ? "bg-emerald-500/15 text-emerald-300 border border-emerald-500/30"
                    : "text-zinc-400 hover:text-zinc-200"
                }`}
              >
                <Zap className="h-3.5 w-3.5" />
                <span>Mission Sub-Agents ({missions.length})</span>
              </button>

              <button
                type="button"
                onClick={() => setRightTab("firehose")}
                className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                  rightTab === "firehose"
                    ? "bg-sky-500/15 text-sky-300 border border-sky-500/30"
                    : "text-zinc-400 hover:text-zinc-200"
                }`}
              >
                <Radio className="h-3.5 w-3.5" />
                <span>Live Firehose ({pulses.length})</span>
              </button>
            </div>

            {rightTab === "missions" && (
              <button
                type="button"
                onClick={() => setShowNewMission((v) => !v)}
                className="inline-flex items-center gap-1 rounded-md border border-zinc-700 bg-zinc-900 px-2.5 py-1 text-xs font-medium text-zinc-200 hover:border-emerald-500/50 hover:text-emerald-300"
              >
                <Plus className="h-3.5 w-3.5" />
                <span>Spawn</span>
              </button>
            )}
          </div>

          {rightTab === "missions" ? (
            <div className="flex-1 overflow-y-auto p-4 space-y-3">
              {showNewMission && (
                <form
                  onSubmit={handleDirectMissionCreate}
                  className="rounded-xl border border-emerald-500/40 bg-zinc-900/90 p-3.5 space-y-2.5"
                >
                  <div className="text-xs font-semibold text-emerald-300">
                    Spawn Persistent Standing-Query Sub-Agent
                  </div>
                  <textarea
                    rows={2}
                    value={newMissionPrompt}
                    onChange={(e) => setNewMissionPrompt(e.target.value)}
                    placeholder="Describe the concept, policy, event, or sentiment shift to watch continuously..."
                    className="w-full rounded-lg border border-zinc-800 bg-zinc-950 p-2.5 text-xs text-white focus:border-emerald-500 focus:outline-none"
                  />
                  <div className="flex justify-end gap-2">
                    <button
                      type="button"
                      onClick={() => setShowNewMission(false)}
                      className="rounded-md px-2.5 py-1 text-xs text-zinc-400 hover:text-white"
                    >
                      Cancel
                    </button>
                    <button
                      type="submit"
                      disabled={creatingMission || !newMissionPrompt.trim()}
                      className="rounded-md bg-emerald-600 px-3 py-1 text-xs font-semibold text-white hover:bg-emerald-500 disabled:opacity-50"
                    >
                      {creatingMission ? "Compiling Anchors..." : "Deploy Sub-Agent"}
                    </button>
                  </div>
                </form>
              )}

              {missions.length === 0 ? (
                <div className="rounded-xl border border-dashed border-zinc-800 p-8 text-center space-y-2">
                  <Zap className="mx-auto h-6 w-6 text-zinc-600" />
                  <p className="text-xs font-medium text-zinc-300">No Active Mission Sub-Agents Yet</p>
                  <p className="text-xs text-zinc-500">
                    Ask the Chief Agent on the left to monitor any policy, theme, or breaking event—or click{" "}
                    <strong className="text-zinc-300">+ Spawn</strong> above.
                  </p>
                </div>
              ) : (
                missions.map((m) => {
                  const isExpanded = expandedMissionId === m.id;
                  return (
                    <div
                      key={m.id}
                      className={`rounded-xl border transition ${
                        m.status === "active"
                          ? "border-zinc-800 bg-zinc-900/65 hover:border-zinc-700"
                          : "border-zinc-800/60 bg-zinc-900/30 opacity-75"
                      }`}
                    >
                      <div
                        onClick={() => setExpandedMissionId(isExpanded ? null : m.id)}
                        className="flex cursor-pointer items-start justify-between gap-3 p-3.5"
                      >
                        <div className="min-w-0 flex-1">
                          <div className="flex items-center gap-2">
                            <span
                              className={`h-2 w-2 shrink-0 rounded-full ${
                                m.status === "active"
                                  ? "bg-emerald-400 shadow-[0_0_6px_#34d399]"
                                  : "bg-zinc-600"
                              }`}
                            />
                            <h3 className="truncate text-sm font-semibold text-white">{m.title}</h3>
                            <span className="rounded bg-zinc-800 px-1.5 py-0.5 font-mono text-[10px] uppercase text-zinc-400">
                              {m.status}
                            </span>
                          </div>
                          <p className="mt-1 line-clamp-1 text-xs text-zinc-400">{m.objective_prompt}</p>
                        </div>

                        <div className="flex items-center gap-2 shrink-0">
                          <div className="text-right">
                            <div className="font-mono text-xs font-semibold text-emerald-400">
                              {m.hit_count} hits
                            </div>
                            <div className="text-[10px] text-zinc-500">{m.cluster_count} clusters</div>
                          </div>
                          {isExpanded ? (
                            <ChevronUp className="h-4 w-4 text-zinc-500" />
                          ) : (
                            <ChevronDown className="h-4 w-4 text-zinc-500" />
                          )}
                        </div>
                      </div>

                      {isExpanded && (
                        <div className="border-t border-zinc-800/80 px-3.5 py-3 space-y-3.5">
                          {/* Mission Controls & Lexical Anchors */}
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <div className="flex flex-wrap gap-1">
                              {m.bm25_keywords.slice(0, 8).map((kw, i) => (
                                <span
                                  key={i}
                                  className="rounded bg-zinc-800/90 px-1.5 py-0.5 font-mono text-[10px] text-zinc-400"
                                >
                                  {kw}
                                </span>
                              ))}
                            </div>
                            <div className="flex items-center gap-1.5">
                              <button
                                type="button"
                                onClick={async () => {
                                  const next = m.status === "active" ? "paused" : "active";
                                  const updated = await api.updateMission(m.id, next);
                                  setMissions((prev) =>
                                    prev.map((x) => (x.id === m.id ? { ...x, status: updated.status } : x))
                                  );
                                }}
                                className="rounded border border-zinc-700 bg-zinc-900 px-2 py-0.5 text-[11px] text-zinc-300 hover:bg-zinc-800"
                              >
                                {m.status === "active" ? "Pause" : "Resume"}
                              </button>
                              <button
                                type="button"
                                onClick={async () => {
                                  await api.deleteMission(m.id);
                                  setMissions((prev) => prev.filter((x) => x.id !== m.id));
                                }}
                                className="rounded border border-zinc-800 p-1 text-zinc-500 hover:border-rose-500/40 hover:text-rose-400"
                                title="Delete mission"
                              >
                                <Trash2 className="h-3.5 w-3.5" />
                              </button>
                            </div>
                          </div>

                          {/* Living Synthesis Brief */}
                          {m.living_brief_md && (
                            <div className="rounded-lg border border-zinc-800 bg-zinc-950/80 p-3">
                              <div className="mb-1.5 flex items-center justify-between">
                                <span className="text-[10px] font-mono uppercase tracking-wider text-emerald-400">
                                  Living Intelligence Brief
                                </span>
                                <span className="text-[10px] text-zinc-500">
                                  Updated {formatTimeAgo(m.updated_at)}
                                </span>
                              </div>
                              <SimpleMarkdown text={m.living_brief_md} />
                            </div>
                          )}

                          {/* Story Clusters ("Who Said It First" + Velocity) */}
                          {m.clusters && m.clusters.length > 0 && (
                            <div className="space-y-1.5">
                              <div className="text-[10px] font-mono uppercase tracking-wider text-zinc-400">
                                Emerging Story Arcs & First-Seen Attribution
                              </div>
                              {m.clusters.map((cl) => (
                                <div
                                  key={cl.id}
                                  className="rounded-lg border border-zinc-800/90 bg-zinc-950/60 p-2.5 text-xs"
                                >
                                  <div className="flex items-center justify-between gap-2">
                                    <span className="font-medium text-zinc-100">{cl.cluster_title}</span>
                                    <span className="inline-flex items-center gap-1 rounded bg-amber-500/15 px-1.5 py-0.5 font-mono text-[10px] text-amber-300">
                                      <Flame className="h-3 w-3" />
                                      v={cl.velocity_score}
                                    </span>
                                  </div>
                                  <div className="mt-1 flex flex-wrap items-center gap-2 text-[11px] text-zinc-400">
                                    <span>
                                      First seen:{" "}
                                      <strong className="text-zinc-200">{cl.first_seen_channel_name}</strong>
                                    </span>
                                    <span>•</span>
                                    <span>{cl.channel_diversity} network(s)</span>
                                    <span>•</span>
                                    <span>{cl.hit_count} mentions</span>
                                  </div>
                                </div>
                              ))}
                            </div>
                          )}

                          {/* Verified Broadcast Signal Hits */}
                          {m.recent_hits && m.recent_hits.length > 0 && (
                            <div className="space-y-2">
                              <div className="text-[10px] font-mono uppercase tracking-wider text-zinc-400">
                                Verified Broadcast Synapses (Grounded Quotes)
                              </div>
                              {m.recent_hits.map((hit) => (
                                <div
                                  key={hit.id}
                                  className="rounded-lg border border-zinc-800 bg-zinc-950/90 p-3 space-y-2"
                                >
                                  <div className="flex flex-wrap items-center justify-between gap-2">
                                    <div className="flex items-center gap-1.5">
                                      <span className="text-xs font-semibold text-white">
                                        {hit.channel_name}
                                      </span>
                                      <span className="rounded bg-zinc-800 px-1.5 py-0.5 font-mono text-[10px] text-zinc-400">
                                        {hit.country}
                                      </span>
                                      <span
                                        className={`rounded border px-1.5 py-0.5 text-[10px] font-medium ${sentimentBadgeClass(
                                          hit.sentiment
                                        )}`}
                                      >
                                        {hit.sentiment} / {hit.stance}
                                      </span>
                                    </div>
                                    <span className="text-[10px] text-zinc-500">
                                      {formatTimeAgo(hit.created_at)}
                                    </span>
                                  </div>

                                  <blockquote className="border-l-2 border-emerald-500/60 pl-2.5 text-xs italic text-zinc-200">
                                    "{hit.verified_quote}"
                                  </blockquote>

                                  {hit.why_relevant && (
                                    <p className="text-[11px] text-zinc-400">{hit.why_relevant}</p>
                                  )}

                                  <div className="flex items-center justify-between pt-0.5">
                                    <div className="flex flex-wrap gap-1">
                                      {hit.entities.slice(0, 4).map((ent, i) => (
                                        <span
                                          key={i}
                                          className="rounded bg-zinc-900 px-1.5 py-0.5 text-[10px] text-zinc-400"
                                        >
                                          {ent}
                                        </span>
                                      ))}
                                    </div>
                                    <AudioClipButton url={hit.audio_url} label="Listen Clip" />
                                  </div>
                                </div>
                              ))}
                            </div>
                          )}
                        </div>
                      )}
                    </div>
                  );
                })
              )}
            </div>
          ) : (
            /* LIVE TRANSCRIPT FIREHOSE & HYBRID SEARCH */
            <div className="flex flex-1 flex-col overflow-hidden">
              <form onSubmit={handleSearchFirehose} className="border-b border-zinc-800 p-3 flex gap-2">
                <div className="relative flex-1">
                  <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-zinc-500" />
                  <input
                    value={firehoseQuery}
                    onChange={(e) => setFirehoseQuery(e.target.value)}
                    placeholder="Hybrid semantic + BM25 search across live transcripts..."
                    className="w-full rounded-lg border border-zinc-800 bg-zinc-900 py-1.5 pl-8 pr-3 text-xs text-white focus:border-sky-500 focus:outline-none"
                  />
                </div>
                <button
                  type="submit"
                  disabled={searchingFirehose}
                  className="rounded-lg bg-zinc-800 px-3 py-1.5 text-xs font-medium text-zinc-200 hover:bg-zinc-700"
                >
                  {searchingFirehose ? "..." : "Search"}
                </button>
                {firehoseQuery && (
                  <button
                    type="button"
                    onClick={() => {
                      setFirehoseQuery("");
                      api.getPulses(undefined, undefined, 40).then((r) => setPulses(r.items));
                    }}
                    className="rounded-lg border border-zinc-800 px-2.5 py-1.5 text-xs text-zinc-400 hover:text-white"
                  >
                    Live
                  </button>
                )}
              </form>

              <div className="flex-1 overflow-y-auto divide-y divide-zinc-800/60 px-4">
                {pulses.length === 0 ? (
                  <div className="py-12 text-center space-y-2">
                    <Waves className="mx-auto h-6 w-6 text-zinc-700" />
                    <p className="text-xs text-zinc-400">
                      {status?.ingestion_running
                        ? "Listening to armed TV streams... First VAD speech chunks arrive in ~13 seconds."
                        : "Live ingestion is standing by. Click 'Engage Live Streams' above to start transcribing."}
                    </p>
                  </div>
                ) : (
                  pulses.map((p) => (
                    <div key={p.id} className="py-3 space-y-1.5">
                      <div className="flex items-center justify-between gap-2">
                        <div className="flex items-center gap-2">
                          <span className="text-xs font-semibold text-sky-300">{p.channel_name}</span>
                          <span className="rounded bg-zinc-800 px-1.5 py-0.5 font-mono text-[10px] text-zinc-400">
                            {p.country || "GL"} • {p.lang_src}
                          </span>
                          <span className="font-mono text-[10px] text-zinc-500">{p.asr_provider}</span>
                        </div>
                        <span className="text-[10px] text-zinc-500">{formatTimeAgo(p.created_at)}</span>
                      </div>

                      <p className="text-xs leading-relaxed text-zinc-200">{p.text_en}</p>
                      {p.lang_src !== "en" && p.text_src !== p.text_en && (
                        <p className="text-[11px] text-zinc-500 italic">{p.text_src}</p>
                      )}

                      <div className="flex items-center justify-between pt-0.5">
                        <span className="text-[10px] text-zinc-500">{p.duration_sec}s speech chunk</span>
                        <AudioClipButton url={p.audio_url} label="Play Audio" />
                      </div>
                    </div>
                  ))
                )}
              </div>
            </div>
          )}
        </section>
      </main>

      <StreamsDrawer
        open={streamsOpen}
        onClose={() => setStreamsOpen(false)}
        onChanged={() => api.getStatus().then(setStatus)}
      />

      <SettingsModal
        open={settingsOpen}
        onClose={() => setSettingsOpen(false)}
        onSaved={() => api.getStatus().then(setStatus)}
      />
    </div>
  );
}
