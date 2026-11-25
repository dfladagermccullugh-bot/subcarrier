import {
  Activity,
  Bell,
  Bot,
  ChevronDown,
  ChevronUp,
  Cpu,
  Download,
  Flame,
  Globe,
  KeyRound,
  Layers,
  Pause,
  Play,
  Plus,
  Radio,
  RefreshCw,
  Search,
  Send,
  Sparkles,
  Trash2,
  TrendingDown,
  TrendingUp,
  Waves,
  X,
  Zap,
} from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "./api";
import { AudioClipButton } from "./components/AudioClipButton";
import { SettingsModal } from "./components/SettingsModal";
import { SimpleMarkdown } from "./components/SimpleMarkdown";
import { StreamsDrawer } from "./components/StreamsDrawer";
import type {
  BaselineMovement,
  ChatMessage,
  MissionItem,
  SignalAlertItem,
  SignalCluster,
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

function regimePillMeta(b?: BaselineMovement): {
  label: string;
  cls: string;
  direction: "up" | "down" | "flat";
} {
  if (!b) {
    return {
      label: "CALIBRATING",
      cls: "border-zinc-800 bg-zinc-900 text-zinc-400",
      direction: "flat",
    };
  }
  switch (b.regime_state) {
    case "breakout":
      return {
        label: `BREAKOUT ${b.fold_change}x`,
        cls: "border-rose-500/50 bg-rose-500/20 text-rose-200",
        direction: "up",
      };
    case "surging":
      return {
        label: `SURGING ${b.z_score >= 0 ? "+" : ""}${b.z_score}σ`,
        cls: "border-amber-500/50 bg-amber-500/20 text-amber-200",
        direction: "up",
      };
    case "elevated":
      return {
        label: `ELEVATED ${b.fold_change}x`,
        cls: "border-emerald-500/45 bg-emerald-500/15 text-emerald-300",
        direction: "up",
      };
    case "cooling":
      return {
        label: `COOLING ${b.fold_change}x`,
        cls: "border-sky-500/40 bg-sky-500/15 text-sky-300",
        direction: "down",
      };
    case "steady":
      return {
        label: `STEADY ${b.share_1h_pct}%`,
        cls: "border-zinc-700 bg-zinc-800/80 text-zinc-300",
        direction: "flat",
      };
    default:
      return {
        label: "QUIET",
        cls: "border-zinc-800 bg-zinc-900/70 text-zinc-500",
        direction: "flat",
      };
  }
}

function BaselineSparkline({ baseline }: { baseline: BaselineMovement }) {
  const pts = baseline.timeline || [];
  if (pts.length === 0) return null;

  const w = 180;
  const h = 34;
  const maxVal = Math.max(
    0.5,
    baseline.share_baseline_pct * 1.4,
    ...pts.map((p) => p.share_pct)
  );
  const baseY = h - Math.min(h - 3, Math.max(2, (baseline.share_baseline_pct / maxVal) * (h - 6)));
  const barW = Math.max(4, Math.floor((w - pts.length * 2) / pts.length));

  return (
    <svg
      width={w}
      height={h}
      viewBox={`0 0 ${w} ${h}`}
      className="overflow-visible shrink-0"
      aria-label="12-hour normalized airtime share vs baseline"
    >
      {/* 24h EWM Baseline reference line */}
      <line
        x1={0}
        y1={baseY}
        x2={w}
        y2={baseY}
        stroke="#71717a"
        strokeWidth={1}
        strokeDasharray="3 2"
      />
      {pts.map((pt, idx) => {
        const barH = pt.share_pct > 0 ? Math.max(3, (pt.share_pct / maxVal) * (h - 4)) : 1.5;
        const x = idx * (barW + 2);
        const y = h - barH;
        const aboveBase = pt.share_pct > baseline.share_baseline_pct * 1.35 && pt.hits > 0;
        const fill =
          pt.hits === 0
            ? "#27272a"
            : aboveBase
            ? "#34d399"
            : "#38bdf8";
        return (
          <rect
            key={pt.hour}
            x={x}
            y={y}
            width={barW}
            height={barH}
            rx={1.5}
            fill={fill}
          >
            <title>
              {new Date(pt.hour).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}:{" "}
              {pt.share_pct}% share ({pt.hits} hits / {pt.pulses} clips)
            </title>
          </rect>
        );
      })}
    </svg>
  );
}

export function App() {
  const [status, setStatus] = useState<SystemStatus | null>(null);
  const [wsConnected, setWsConnected] = useState(false);

  // Regime-shift alerts & infill notices
  const [alerts, setAlerts] = useState<SignalAlertItem[]>([]);
  const [infillToast, setInfillToast] = useState<string | null>(null);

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
  const [newMissionCountries, setNewMissionCountries] = useState("");
  const [newMissionLanguages, setNewMissionLanguages] = useState("");
  const [creatingMission, setCreatingMission] = useState(false);
  const [synthesizingId, setSynthesizingId] = useState<string | null>(null);
  const [exportingId, setExportingId] = useState<string | null>(null);

  // Firehose state
  const [pulses, setPulses] = useState<TranscriptPulse[]>([]);
  const [firehoseQuery, setFirehoseQuery] = useState("");
  const [firehoseCountry, setFirehoseCountry] = useState("");
  const [firehoseChannel, setFirehoseChannel] = useState<{ id: string; name: string } | null>(null);
  const [searchingFirehose, setSearchingFirehose] = useState(false);

  // Drawers & Modals
  const [streamsOpen, setStreamsOpen] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [bannerError, setBannerError] = useState<string | null>(null);

  const refreshAll = useCallback(async () => {
    try {
      const [st, ms, chHist, pls, al] = await Promise.all([
        api.getStatus(),
        api.getMissions(),
        api.getChatHistory(),
        api.getPulses(undefined, undefined, 40),
        api.getAlerts(true, 10),
      ]);
      setStatus(st);
      setMissions(ms.items);
      setMessages(chHist.items);
      setPulses(pls.items);
      setAlerts(al.items);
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
            const incoming = data as TranscriptPulse;
            setPulses((prev) => {
              if (firehoseQuery.trim()) return prev;
              if (firehoseCountry && incoming.country.toUpperCase() !== firehoseCountry.toUpperCase()) {
                return prev;
              }
              if (firehoseChannel && incoming.channel_id !== firehoseChannel.id) {
                return prev;
              }
              const filtered = prev.filter((p) => p.id !== incoming.id);
              return [incoming, ...filtered].slice(0, 80);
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
          } else if (type === "stream_health" && data?.channel_id) {
            setStatus((prev) => {
              if (!prev) return prev;
              return {
                ...prev,
                stream_states: {
                  ...prev.stream_states,
                  [data.channel_id]: data,
                },
              };
            });
          } else if (type === "stream_infill" && data?.promoted_channel) {
            setInfillToast(
              `Auto-Infill replaced dead '${data.benched_channel_name}' with '${data.promoted_channel.name}' (${data.scope_label})`
            );
            api.getStatus().then(setStatus).catch(() => {});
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
          } else if (type === "baseline_movement" && data?.mission_id && data?.baseline) {
            setMissions((prev) =>
              prev.map((m) =>
                m.id === data.mission_id
                  ? { ...m, baseline: data.baseline as BaselineMovement }
                  : m
              )
            );
          } else if (type === "signal_alert" && data) {
            const incomingAlert = data as SignalAlertItem;
            setAlerts((prev) => [incomingAlert, ...prev.filter((a) => a.id !== incomingAlert.id)].slice(0, 10));
          } else if (type === "cluster_update" && data) {
            const cl = data as SignalCluster;
            setMissions((prev) =>
              prev.map((m) => {
                if (m.id !== cl.mission_id) return m;
                const prevClusters = m.clusters || [];
                const existed = prevClusters.some((x) => x.id === cl.id);
                const merged = [cl, ...prevClusters.filter((x) => x.id !== cl.id)]
                  .sort((a, b) => b.velocity_score - a.velocity_score)
                  .slice(0, 10);
                return {
                  ...m,
                  cluster_count: existed ? m.cluster_count : (m.cluster_count || 0) + 1,
                  clusters: merged,
                };
              })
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
  }, [firehoseQuery, firehoseCountry, firehoseChannel]);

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
      const countries = newMissionCountries
        .split(",")
        .map((s) => s.trim().toUpperCase())
        .filter(Boolean);
      const languages = newMissionLanguages
        .split(",")
        .map((s) => s.trim().toLowerCase())
        .filter(Boolean);
      const created = await api.createMission(
        newMissionPrompt.trim(),
        undefined,
        countries.length > 0 ? countries : undefined,
        languages.length > 0 ? languages : undefined
      );
      const full = await api.getMissionDetail(created.id);
      setMissions((prev) => [full, ...prev.filter((m) => m.id !== full.id)]);
      setExpandedMissionId(full.id);
      setNewMissionPrompt("");
      setNewMissionCountries("");
      setNewMissionLanguages("");
      setShowNewMission(false);
    } catch (err) {
      setBannerError(err instanceof Error ? err.message : "Failed to create mission");
    } finally {
      setCreatingMission(false);
    }
  };

  const handleClearMissionScopeKey = async (mission: MissionItem, key: "countries" | "languages") => {
    const nextScope = { ...(mission.channel_scope || {}) };
    delete nextScope[key];
    await api.updateMission(mission.id, { channel_scope: nextScope });
    const full = await api.getMissionDetail(mission.id);
    setMissions((prev) => prev.map((m) => (m.id === mission.id ? full : m)));
  };

  const handleSynthesizeMission = async (missionId: string) => {
    setSynthesizingId(missionId);
    try {
      const updated = await api.synthesizeMission(missionId, 60);
      setMissions((prev) => prev.map((m) => (m.id === missionId ? updated : m)));
    } catch (err) {
      setBannerError(err instanceof Error ? err.message : "Failed to refresh brief");
    } finally {
      setSynthesizingId(null);
    }
  };

  const handleExportMission = async (missionId: string) => {
    setExportingId(missionId);
    try {
      const { filename, markdown } = await api.exportMissionDossier(missionId);
      const blob = new Blob([markdown], { type: "text/markdown;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
    } catch (err) {
      setBannerError(err instanceof Error ? err.message : "Failed to export dossier");
    } finally {
      setExportingId(null);
    }
  };

  const handleAckAlert = async (alertId?: number) => {
    if (alertId !== undefined) {
      await api.acknowledgeAlerts({ alert_id: alertId });
      setAlerts((prev) => prev.filter((a) => a.id !== alertId));
    } else {
      await api.acknowledgeAlerts({ acknowledge_all: true });
      setAlerts([]);
    }
  };

  const runFirehoseFetch = useCallback(
    async (qText: string, cty: string, chObj: { id: string; name: string } | null) => {
      setSearchingFirehose(true);
      try {
        const res = await api.getPulses(
          qText.trim() || undefined,
          cty.trim() || undefined,
          50,
          chObj?.id
        );
        setPulses(res.items);
      } finally {
        setSearchingFirehose(false);
      }
    },
    []
  );

  const handleSearchFirehose = async (e?: React.FormEvent) => {
    e?.preventDefault();
    await runFirehoseFetch(firehoseQuery, firehoseCountry, firehoseChannel);
  };

  const streamingCount = status
    ? Object.values(status.stream_states || {}).filter((s) => s.state === "streaming").length
    : 0;
  const primaryAsr = status?.asr?.configured_order?.find(
    (p) => status.asr.providers[p]?.healthy !== false
  );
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
              Multi-Scale Contextual Intelligence • Normalized Baseline Movement & Custom Stream Baskets
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          {/* Live Telemetry Pills */}
          <div className="hidden md:flex items-center gap-3.5 rounded-xl border border-zinc-800/90 bg-zinc-900/60 px-3.5 py-1.5 text-xs">
            <div className="flex items-center gap-1.5" title="Streaming audio veins / armed channels">
              <span
                className={`h-2 w-2 rounded-full ${
                  wsConnected ? "bg-emerald-400" : "bg-rose-500"
                }`}
              />
              <span className="text-zinc-400">Veins:</span>
              <span className="font-mono font-semibold text-white">
                {status?.ingestion_running ? streamingCount : 0}/{status?.active_channels_count ?? 0}
              </span>
            </div>

            {status?.active_basket && (
              <>
                <div className="h-3.5 w-px bg-zinc-800" />
                <button
                  type="button"
                  onClick={() => setStreamsOpen(true)}
                  title="Active Stream Basket"
                  className="flex items-center gap-1 text-[11px] text-emerald-300 hover:underline"
                >
                  <Layers className="h-3 w-3" />
                  <span className="max-w-[130px] truncate">{status.active_basket.name}</span>
                </button>
              </>
            )}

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
            {primaryAsr && (
              <>
                <div className="h-3.5 w-px bg-zinc-800" />
                <div className="flex items-center gap-1 text-[11px] font-mono text-emerald-300">
                  <span>STT:</span>
                  <span>{primaryAsr}</span>
                </div>
              </>
            )}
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
            <span>Baskets & Streams ({status?.active_channels_count ?? 0})</span>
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
            <span>Settings</span>
          </button>
        </div>
      </header>

      {/* Regime-Shift Baseline Alert Strip (fires ONLY on meaningful movement from baseline) */}
      {alerts.length > 0 && (
        <div className="border-b border-amber-500/35 bg-amber-950/30 px-5 py-2 space-y-1">
          <div className="flex items-center justify-between gap-2 text-xs">
            <div className="flex items-center gap-2 min-w-0">
              <Bell className="h-3.5 w-3.5 shrink-0 text-amber-400" />
              <span className="rounded bg-amber-500/20 px-1.5 py-0.5 font-mono text-[10px] uppercase text-amber-300">
                {alerts[0].regime_state}
              </span>
              <strong className="truncate text-amber-100">{alerts[0].headline}:</strong>
              <span className="truncate text-amber-200/85">{alerts[0].detail}</span>
            </div>
            <div className="flex items-center gap-2 shrink-0">
              {alerts.length > 1 && (
                <span className="font-mono text-[10px] text-amber-300">+{alerts.length - 1} more</span>
              )}
              <button
                type="button"
                onClick={() => handleAckAlert(alerts[0].id)}
                className="rounded border border-amber-500/40 px-2 py-0.5 text-[11px] text-amber-200 hover:bg-amber-500/20"
              >
                Ack
              </button>
              {alerts.length > 1 && (
                <button
                  type="button"
                  onClick={() => handleAckAlert()}
                  className="text-[11px] text-amber-300/80 underline hover:text-white"
                >
                  Clear all
                </button>
              )}
            </div>
          </div>
        </div>
      )}

      {infillToast && (
        <div className="flex items-center justify-between border-b border-sky-500/30 bg-sky-950/35 px-5 py-1.5 text-xs text-sky-200">
          <span>{infillToast}</span>
          <button type="button" onClick={() => setInfillToast(null)} className="underline">
            Dismiss
          </button>
        </div>
      )}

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
                    Give a plain-English directive. The Chief Agent builds custom{" "}
                    <strong className="text-zinc-200">Stream Baskets</strong>, spawns cross-lingual{" "}
                    <strong className="text-zinc-200">Mission Sub-Agents</strong>, situates terms inside multi-scale
                    broadcast windows, and tracks <strong className="text-zinc-200">movement vs. baseline</strong>.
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
                placeholder="Direct the Chief Agent: 'Build a basket of US + Canada English & Arabic news, and monitor reactions to chip tariffs...'"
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
                  <div className="grid grid-cols-2 gap-2">
                    <input
                      value={newMissionCountries}
                      onChange={(e) => setNewMissionCountries(e.target.value)}
                      placeholder="Countries (leave blank for all)"
                      className="rounded-lg border border-zinc-800 bg-zinc-950 px-2.5 py-1.5 text-xs text-zinc-200 focus:border-emerald-500 focus:outline-none"
                    />
                    <input
                      value={newMissionLanguages}
                      onChange={(e) => setNewMissionLanguages(e.target.value)}
                      placeholder="Langs (blank = all + translated)"
                      className="rounded-lg border border-zinc-800 bg-zinc-950 px-2.5 py-1.5 text-xs text-zinc-200 focus:border-emerald-500 focus:outline-none"
                    />
                  </div>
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
                  const reg = regimePillMeta(m.baseline);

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
                          <div className="flex flex-wrap items-center gap-2">
                            <span
                              className={`h-2 w-2 shrink-0 rounded-full ${
                                m.status === "active"
                                  ? "bg-emerald-400 shadow-[0_0_6px_#34d399]"
                                  : "bg-zinc-600"
                              }`}
                            />
                            <h3 className="truncate text-sm font-semibold text-white">{m.title}</h3>
                            <span
                              className={`inline-flex items-center gap-1 rounded border px-1.5 py-0.5 font-mono text-[10px] font-medium ${reg.cls}`}
                            >
                              {reg.direction === "up" && <TrendingUp className="h-2.5 w-2.5" />}
                              {reg.direction === "down" && <TrendingDown className="h-2.5 w-2.5" />}
                              {reg.label}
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
                              {m.channel_scope?.countries && m.channel_scope.countries.length > 0 && (
                                <span className="inline-flex items-center gap-1 rounded border border-sky-500/30 bg-sky-500/10 px-1.5 py-0.5 font-mono text-[10px] text-sky-300">
                                  ISO: {m.channel_scope.countries.join(",")}
                                  <button
                                    type="button"
                                    title="Clear country restriction"
                                    onClick={() => handleClearMissionScopeKey(m, "countries")}
                                    className="hover:text-white"
                                  >
                                    <X className="h-2.5 w-2.5" />
                                  </button>
                                </span>
                              )}
                              {m.channel_scope?.languages && m.channel_scope.languages.length > 0 ? (
                                <span className="inline-flex items-center gap-1 rounded border border-amber-500/30 bg-amber-500/10 px-1.5 py-0.5 font-mono text-[10px] text-amber-300">
                                  Lang: {m.channel_scope.languages.join(",")}
                                  <button
                                    type="button"
                                    title="Unlock to monitor all languages (with translation)"
                                    onClick={() => handleClearMissionScopeKey(m, "languages")}
                                    className="hover:text-white"
                                  >
                                    <X className="h-2.5 w-2.5" />
                                  </button>
                                </span>
                              ) : (
                                <span className="rounded border border-emerald-500/25 bg-emerald-500/10 px-1.5 py-0.5 font-mono text-[10px] text-emerald-300">
                                  All Languages
                                </span>
                              )}
                              {m.bm25_keywords.slice(0, 6).map((kw, i) => (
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
                                disabled={synthesizingId === m.id}
                                onClick={() => handleSynthesizeMission(m.id)}
                                title="Rescan last 60m & refresh Living Intelligence Brief"
                                className="inline-flex items-center gap-1 rounded border border-zinc-700 bg-zinc-900 px-2 py-0.5 text-[11px] text-zinc-300 hover:border-emerald-500/40 hover:text-emerald-300 disabled:opacity-50"
                              >
                                <RefreshCw className={`h-3 w-3 ${synthesizingId === m.id ? "animate-spin" : ""}`} />
                                <span>Brief</span>
                              </button>
                              <button
                                type="button"
                                disabled={exportingId === m.id}
                                onClick={() => handleExportMission(m.id)}
                                title="Export Markdown Intelligence Dossier"
                                className="inline-flex items-center gap-1 rounded border border-zinc-700 bg-zinc-900 px-2 py-0.5 text-[11px] text-zinc-300 hover:border-sky-500/40 hover:text-sky-300 disabled:opacity-50"
                              >
                                <Download className="h-3 w-3" />
                                <span>.md</span>
                              </button>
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

                          {/* Quantitative Baseline Movement & Signal Trajectory Panel */}
                          {m.baseline && (
                            <div className="rounded-lg border border-zinc-800 bg-zinc-950/85 p-3 space-y-2.5">
                              <div className="flex flex-wrap items-center justify-between gap-2">
                                <div className="space-y-0.5">
                                  <div className="flex items-center gap-1.5">
                                    <span className="text-[10px] font-mono uppercase tracking-wider text-sky-400">
                                      Signal Movement vs. 24h Baseline
                                    </span>
                                    <span className="font-mono text-[10px] text-zinc-500">
                                      ({m.baseline.window_mode === "live_1h" ? "Live 1h" : "Last Active 1h"})
                                    </span>
                                  </div>
                                  <p className="text-[11px] text-zinc-300">{m.baseline.movement_summary}</p>
                                </div>
                                <BaselineSparkline baseline={m.baseline} />
                              </div>

                              <div className="grid grid-cols-2 gap-2 pt-1 border-t border-zinc-800/70 sm:grid-cols-4">
                                <div>
                                  <div className="text-[10px] text-zinc-500">Airtime Share</div>
                                  <div className="font-mono text-xs font-semibold text-white">
                                    {m.baseline.share_1h_pct}%{" "}
                                    <span className="text-[10px] font-normal text-zinc-400">
                                      (base {m.baseline.share_baseline_pct}%)
                                    </span>
                                  </div>
                                </div>
                                <div>
                                  <div className="text-[10px] text-zinc-500">Delta / Z-Score</div>
                                  <div
                                    className={`font-mono text-xs font-semibold ${
                                      m.baseline.z_score >= 1.5
                                        ? "text-emerald-400"
                                        : m.baseline.z_score <= -0.9
                                        ? "text-sky-400"
                                        : "text-zinc-200"
                                    }`}
                                  >
                                    {m.baseline.fold_change}x ({m.baseline.z_score >= 0 ? "+" : ""}
                                    {m.baseline.z_score}σ)
                                  </div>
                                </div>
                                <div>
                                  <div className="text-[10px] text-zinc-500">Network Spread (1h)</div>
                                  <div className="font-mono text-xs font-semibold text-zinc-200">
                                    {m.baseline.unique_channels_1h} stn • {m.baseline.unique_countries_1h || 0} cty
                                  </div>
                                </div>
                                <div>
                                  <div className="text-[10px] text-zinc-500">Tone Shift vs Base</div>
                                  <div
                                    className={`font-mono text-xs font-semibold ${
                                      Math.abs(m.baseline.critical_shift_pct) >= 20
                                        ? "text-amber-300"
                                        : "text-zinc-300"
                                    }`}
                                  >
                                    {m.baseline.hits_1h > 0
                                      ? `${m.baseline.critical_shift_pct >= 0 ? "+" : ""}${m.baseline.critical_shift_pct}% crit`
                                      : "—"}
                                  </div>
                                </div>
                              </div>
                            </div>
                          )}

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

                          {/* Story Clusters ("Who Said It First" + Velocity + Novelty) */}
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
                                    <div className="flex items-center gap-1.5 min-w-0">
                                      <span className="truncate font-medium text-zinc-100">
                                        {cl.cluster_title}
                                      </span>
                                      {cl.novelty_score !== undefined && cl.novelty_score >= 0.55 && (
                                        <span className="shrink-0 rounded border border-emerald-500/35 bg-emerald-500/10 px-1 py-0.5 font-mono text-[9px] text-emerald-300">
                                          NEW ANGLE
                                        </span>
                                      )}
                                    </div>
                                    <span className="inline-flex shrink-0 items-center gap-1 rounded bg-amber-500/15 px-1.5 py-0.5 font-mono text-[10px] text-amber-300">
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
                                  {cl.framing_notes && cl.framing_notes.length > 0 && (
                                    <div className="mt-2 flex flex-wrap gap-1">
                                      {cl.framing_notes.slice(-5).map((fn, idx) => (
                                        <span
                                          key={idx}
                                          className={`rounded border px-1.5 py-0.5 text-[10px] ${sentimentBadgeClass(
                                            fn.sentiment
                                          )}`}
                                        >
                                          {fn.channel} ({fn.country}): {fn.stance}
                                        </span>
                                      ))}
                                    </div>
                                  )}
                                </div>
                              ))}
                            </div>
                          )}

                          {/* Verified Broadcast Signal Hits */}
                          {m.recent_hits && m.recent_hits.length > 0 && (
                            <div className="space-y-2">
                              <div className="text-[10px] font-mono uppercase tracking-wider text-zinc-400">
                                Verified Broadcast Synapses (Cross-Seam Grounded Quotes)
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

                                  {hit.quote_src && hit.lang_src !== "en" && (
                                    <p className="pl-2.5 text-[11px] italic text-zinc-500">
                                      [{hit.lang_src}] {hit.quote_src}
                                    </p>
                                  )}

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
              <form onSubmit={handleSearchFirehose} className="border-b border-zinc-800 p-3 space-y-2">
                <div className="flex gap-2">
                  <div className="relative flex-1">
                    <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-zinc-500" />
                    <input
                      value={firehoseQuery}
                      onChange={(e) => setFirehoseQuery(e.target.value)}
                      placeholder="Hybrid semantic + proximity BM25 search across live transcripts..."
                      className="w-full rounded-lg border border-zinc-800 bg-zinc-900 py-1.5 pl-8 pr-3 text-xs text-white focus:border-sky-500 focus:outline-none"
                    />
                  </div>
                  <input
                    value={firehoseCountry}
                    onChange={(e) => setFirehoseCountry(e.target.value.toUpperCase())}
                    placeholder="ISO"
                    maxLength={3}
                    title="Filter by ISO country code (e.g. US, GB, QA)"
                    className="w-16 rounded-lg border border-zinc-800 bg-zinc-900 px-2 py-1.5 text-center font-mono text-xs text-white focus:border-sky-500 focus:outline-none"
                  />
                  <button
                    type="submit"
                    disabled={searchingFirehose}
                    className="rounded-lg bg-zinc-800 px-3 py-1.5 text-xs font-medium text-zinc-200 hover:bg-zinc-700"
                  >
                    {searchingFirehose ? "..." : "Search"}
                  </button>
                  {(firehoseQuery || firehoseCountry || firehoseChannel) && (
                    <button
                      type="button"
                      onClick={() => {
                        setFirehoseQuery("");
                        setFirehoseCountry("");
                        setFirehoseChannel(null);
                        runFirehoseFetch("", "", null);
                      }}
                      className="rounded-lg border border-zinc-800 px-2.5 py-1.5 text-xs text-zinc-400 hover:text-white"
                    >
                      Live
                    </button>
                  )}
                </div>

                {firehoseChannel && (
                  <div className="flex items-center gap-2 text-[11px] text-sky-300">
                    <span>Channel filter:</span>
                    <span className="inline-flex items-center gap-1 rounded-md border border-sky-500/40 bg-sky-500/15 px-2 py-0.5 font-medium">
                      {firehoseChannel.name}
                      <button
                        type="button"
                        onClick={() => {
                          setFirehoseChannel(null);
                          runFirehoseFetch(firehoseQuery, firehoseCountry, null);
                        }}
                        className="hover:text-white"
                      >
                        <X className="h-3 w-3" />
                      </button>
                    </span>
                  </div>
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
                          <button
                            type="button"
                            onClick={() => {
                              const nextCh = { id: p.channel_id, name: p.channel_name };
                              setFirehoseChannel(nextCh);
                              runFirehoseFetch(firehoseQuery, firehoseCountry, nextCh);
                            }}
                            title="Filter firehose to this channel"
                            className="text-xs font-semibold text-sky-300 hover:underline text-left"
                          >
                            {p.channel_name}
                          </button>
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
        onChanged={() => {
          api.getStatus().then(setStatus);
          api.getMissions().then((ms) => setMissions(ms.items));
        }}
      />

      <SettingsModal
        open={settingsOpen}
        onClose={() => setSettingsOpen(false)}
        onSaved={() => api.getStatus().then(setStatus)}
      />
    </div>
  );
}
