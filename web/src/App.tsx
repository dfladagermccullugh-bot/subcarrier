import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Bell,
  Layers,
  Pause,
  Play,
  Search,
  Settings,
  SlidersHorizontal,
  X,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { toast } from "sonner";
import { api } from "./api";
import { CommandPalette } from "./components/CommandPalette";
import { ExploreView } from "./components/ExploreView";
import { HomeView } from "./components/HomeView";
import { SettingsModal } from "./components/SettingsModal";
import { StreamsDrawer } from "./components/StreamsDrawer";
import { type InspectorTabId, TechnicalInspector } from "./components/TechnicalInspector";
import { WatchesView } from "./components/WatchesView";
import type {
  BaselineMovement,
  ChatMessage,
  DiscoverySuggestion,
  MissionItem,
  SignalAlertItem,
  SignalCluster,
  SignalHit,
  SystemStatus,
  ToolEvent,
} from "./types";

type TopRouteTab = "home" | "watches" | "explore";

export function App() {
  const queryClient = useQueryClient();

  const [wsConnected, setWsConnected] = useState(false);
  const [routeTab, setRouteTab] = useState<TopRouteTab>("home");

  // Explore comparison queries (Watch IDs or ad-hoc terms)
  const [exploreQueries, setExploreQueries] = useState<string[]>([]);

  // Technical Inspector Drawer (⌘I)
  const [inspectorOpen, setInspectorOpen] = useState(false);
  const [inspectorTab, setInspectorTab] = useState<InspectorTabId>("harness");
  const [inspectorMissionId, setInspectorMissionId] = useState<string | null>(null);

  // Modals & Command Palette (⌘K)
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [streamsOpen, setStreamsOpen] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);

  // Busy & Agent States
  const [agentBusy, setAgentBusy] = useState(false);
  const [liveToolStep, setLiveToolStep] = useState<ToolEvent | null>(null);
  const [latestReply, setLatestReply] = useState<{
    prompt: string;
    reply: string;
    toolEvents: ToolEvent[];
  } | null>(null);
  const [togglingIds, setTogglingIds] = useState<Record<string, boolean>>({});
  const [synthesizingId, setSynthesizingId] = useState<string | null>(null);

  // --- Queries ---
  const { data: status = null } = useQuery({
    queryKey: ["status"],
    queryFn: api.getStatus,
    refetchInterval: 12_000,
  });

  const { data: missionsData } = useQuery({
    queryKey: ["missions"],
    queryFn: api.getMissions,
  });
  const missions = missionsData?.items ?? [];

  const { data: discovery = null } = useQuery({
    queryKey: ["discovery"],
    queryFn: api.getDiscovery,
    refetchInterval: 30_000,
  });

  const { data: basketsData } = useQuery({
    queryKey: ["baskets"],
    queryFn: api.getBaskets,
  });
  const baskets = basketsData?.items ?? [];

  const { data: mcpInfo = null } = useQuery({
    queryKey: ["mcpInfo"],
    queryFn: api.getMcpInfo,
    staleTime: 60_000,
  });

  const { data: chatData } = useQuery({
    queryKey: ["chatHistory"],
    queryFn: api.getChatHistory,
  });
  const messages = chatData?.items ?? [];

  const { data: alertsData } = useQuery({
    queryKey: ["alerts"],
    queryFn: () => api.getAlerts(true, 10),
  });
  const alerts = alertsData?.items ?? [];

  const inspectorMission = useMemo(
    () =>
      missions.find((m) => m.id === inspectorMissionId) ??
      missions[0] ??
      null,
    [missions, inspectorMissionId]
  );

  const needsSetup = Boolean(
    status && (!status.llm_configured || !status.asr.has_any_provider)
  );
  const activeWatchCount = missions.filter((m) => m.status === "active").length;

  // --- Global Keyboard Shortcuts: ⌘K, ⌘I, 1/2/3 ---
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      const meta = e.metaKey || e.ctrlKey;
      if (!meta) return;
      const key = e.key.toLowerCase();
      if (key === "k") {
        e.preventDefault();
        setPaletteOpen((v) => !v);
      } else if (key === "i") {
        e.preventDefault();
        setInspectorOpen((v) => !v);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  // --- Real-Time WebSocket Sync ---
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
        if (!unmounted) retryTimer = setTimeout(connect, 3000);
      };

      ws.onmessage = (ev) => {
        try {
          const msg = JSON.parse(ev.data);
          const { type, data } = msg;

          if (type === "connected" && data) {
            queryClient.setQueryData(["status"], data as SystemStatus);
          } else if (type === "pulse") {
            queryClient.setQueryData<SystemStatus | null>(["status"], (prev) =>
              prev
                ? {
                    ...prev,
                    pulses_total: prev.pulses_total + 1,
                    pulses_last_60m: prev.pulses_last_60m + 1,
                  }
                : prev
            );
          } else if (type === "stream_health" && data?.channel_id) {
            queryClient.setQueryData<SystemStatus | null>(["status"], (prev) =>
              prev
                ? {
                    ...prev,
                    stream_states: {
                      ...prev.stream_states,
                      [data.channel_id]: data,
                    },
                  }
                : prev
            );
          } else if (type === "stream_infill" && data?.promoted_channel) {
            toast.info(
              `Replaced offline "${data.benched_channel_name}" with "${data.promoted_channel.name}"`
            );
            queryClient.invalidateQueries({ queryKey: ["status"] });
          } else if (type === "signal_hit" && data) {
            const hit = data as SignalHit;
            queryClient.setQueryData<{ total: number; items: MissionItem[] }>(
              ["missions"],
              (prev) =>
                prev
                  ? {
                      ...prev,
                      items: prev.items.map((m) =>
                        m.id === hit.mission_id
                          ? {
                              ...m,
                              hit_count: (m.hit_count || 0) + 1,
                              recent_hits: [
                                hit,
                                ...(m.recent_hits || []).filter((h) => h.id !== hit.id),
                              ].slice(0, 25),
                            }
                          : m
                      ),
                    }
                  : prev
            );
            queryClient.invalidateQueries({ queryKey: ["explore"] });
          } else if (type === "baseline_movement" && data?.mission_id && data?.baseline) {
            queryClient.setQueryData<{ total: number; items: MissionItem[] }>(
              ["missions"],
              (prev) =>
                prev
                  ? {
                      ...prev,
                      items: prev.items.map((m) =>
                        m.id === data.mission_id
                          ? { ...m, baseline: data.baseline as BaselineMovement }
                          : m
                      ),
                    }
                  : prev
            );
          } else if (type === "signal_alert" && data) {
            const incomingAlert = data as SignalAlertItem;
            queryClient.setQueryData<{ total: number; items: SignalAlertItem[] }>(
              ["alerts"],
              (prev) => {
                const list = prev?.items ?? [];
                return {
                  total: list.length + 1,
                  items: [incomingAlert, ...list.filter((a) => a.id !== incomingAlert.id)].slice(
                    0,
                    10
                  ),
                };
              }
            );
            toast.warning(incomingAlert.headline, { description: incomingAlert.detail });
          } else if (type === "cluster_update" && data) {
            const cl = data as SignalCluster;
            queryClient.setQueryData<{ total: number; items: MissionItem[] }>(
              ["missions"],
              (prev) =>
                prev
                  ? {
                      ...prev,
                      items: prev.items.map((m) => {
                        if (m.id !== cl.mission_id) return m;
                        const prevClusters = m.clusters || [];
                        const existed = prevClusters.some((x) => x.id === cl.id);
                        const merged = [cl, ...prevClusters.filter((x) => x.id !== cl.id)]
                          .sort((a, b) => b.velocity_score - a.velocity_score)
                          .slice(0, 15);
                        return {
                          ...m,
                          cluster_count: existed ? m.cluster_count : (m.cluster_count || 0) + 1,
                          clusters: merged,
                        };
                      }),
                    }
                  : prev
            );
          } else if (type === "mission_updated" && data?.id) {
            api.getMissionDetail(data.id).then((full) => {
              queryClient.setQueryData<{ total: number; items: MissionItem[] }>(
                ["missions"],
                (prev) => {
                  const list = prev?.items ?? [];
                  const exists = list.some((m) => m.id === full.id);
                  const nextItems = exists
                    ? list.map((m) => (m.id === full.id ? full : m))
                    : [full, ...list];
                  return { total: nextItems.length, items: nextItems };
                }
              );
              queryClient.invalidateQueries({ queryKey: ["explore"] });
            });
          } else if (type === "mission_deleted" && data?.id) {
            queryClient.setQueryData<{ total: number; items: MissionItem[] }>(
              ["missions"],
              (prev) => {
                if (!prev) return prev;
                const nextItems = prev.items.filter((m) => m.id !== data.id);
                return { total: nextItems.length, items: nextItems };
              }
            );
          } else if (type === "agent_activity" && data) {
            const evTool = data as ToolEvent;
            setLiveToolStep(evTool.state === "running" ? evTool : null);
          } else if (type === "system_status") {
            queryClient.invalidateQueries({ queryKey: ["status"] });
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
  }, [queryClient]);

  // --- Core Actions ---
  const refreshAll = useCallback(async () => {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ["status"] }),
      queryClient.invalidateQueries({ queryKey: ["missions"] }),
      queryClient.invalidateQueries({ queryKey: ["discovery"] }),
      queryClient.invalidateQueries({ queryKey: ["baskets"] }),
      queryClient.invalidateQueries({ queryKey: ["explore"] }),
    ]);
  }, [queryClient]);

  const handleToggleAmbientStreams = async () => {
    try {
      if (status?.ingestion_running) {
        await api.stopIngestion();
        toast("Paused live TV stream listening");
      } else {
        await api.startIngestion(true);
        toast.success("Live TV stream listening started");
      }
      await refreshAll();
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Could not toggle streams";
      toast.error(msg);
      if (msg.toLowerCase().includes("key")) setSettingsOpen(true);
    }
  };

  const handleToggleWatch = async (mission: MissionItem, nextEnabled: boolean) => {
    setTogglingIds((prev) => ({ ...prev, [mission.id]: true }));
    try {
      const res = await api.toggleWatch(mission.id, nextEnabled, true);
      queryClient.setQueryData<{ total: number; items: MissionItem[] }>(["missions"], (prev) =>
        prev
          ? { ...prev, items: prev.items.map((m) => (m.id === res.watch.id ? res.watch : m)) }
          : prev
      );
      await queryClient.invalidateQueries({ queryKey: ["status"] });
      toast(
        nextEnabled
          ? `"${res.watch.title}" is now running (${res.streams.armed_channel_count} channels)`
          : `Paused "${res.watch.title}"${
              !res.streams.ingestion_running ? " · Streams idle" : ""
            }`
      );
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Could not toggle Watch");
    } finally {
      setTogglingIds((prev) => ({ ...prev, [mission.id]: false }));
    }
  };

  const handleBindWatchBucket = async (mission: MissionItem, basketId: string) => {
    try {
      const updated = await api.updateMission(mission.id, {
        basket_id: basketId,
        sync_streams: mission.status === "active",
      });
      queryClient.setQueryData<{ total: number; items: MissionItem[] }>(["missions"], (prev) =>
        prev
          ? { ...prev, items: prev.items.map((m) => (m.id === updated.id ? updated : m)) }
          : prev
      );
      await queryClient.invalidateQueries({ queryKey: ["status"] });
      toast.success(`Updated Channel Bucket for "${updated.title}"`);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Could not bind Bucket");
    }
  };

  const handleCreateWatch = async (prompt: string, basketId?: string) => {
    const clean = prompt.trim();
    if (!clean) return;
    setAgentBusy(true);
    try {
      const created = await api.createMission(clean, undefined, {
        basket_id: basketId,
        auto_start_streams: Boolean(status?.asr.has_any_provider),
      });
      queryClient.setQueryData<{ total: number; items: MissionItem[] }>(["missions"], (prev) => {
        const list = prev?.items ?? [];
        return {
          total: list.length + 1,
          items: [created, ...list.filter((m) => m.id !== created.id)],
        };
      });
      await queryClient.invalidateQueries({ queryKey: ["status"] });
      setRouteTab("watches");
      toast.success(`Started Watch "${created.title}"`);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Could not create Watch");
    } finally {
      setAgentBusy(false);
    }
  };

  const handleAskChief = async (prompt: string) => {
    const clean = prompt.trim();
    if (!clean || agentBusy) return;
    setAgentBusy(true);

    const optimisticUser: ChatMessage = {
      id: Date.now(),
      session_id: "default",
      role: "user",
      content: clean,
      created_at: new Date().toISOString(),
    };
    queryClient.setQueryData<{ items: ChatMessage[] }>(["chatHistory"], (prev) => ({
      items: [...(prev?.items ?? []), optimisticUser],
    }));

    try {
      const res = await api.sendChat(clean);
      queryClient.setQueryData<{ items: ChatMessage[] }>(["chatHistory"], (prev) => ({
        items: [...(prev?.items ?? []), res.message],
      }));
      await refreshAll();
      setLatestReply({
        prompt: clean,
        reply: res.reply,
        toolEvents: res.tool_events || [],
      });
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Analyst request failed");
    } finally {
      setLiveToolStep(null);
      setAgentBusy(false);
    }
  };

  const handleExportWatchDossier = async (missionId: string) => {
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
      toast.success(`Downloaded ${filename}`);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Export failed");
    }
  };

  const handleRunSuggestion = async (mission: MissionItem, sug: DiscoverySuggestion) => {
    if (sug.action_type === "prompt") {
      setInspectorMissionId(mission.id);
      setInspectorTab("thread");
      setInspectorOpen(true);
      await handleAskChief(String(sug.payload.prompt || sug.label));
    } else if (sug.action_type === "spawn_watch") {
      await handleCreateWatch(String(sug.payload.objective_prompt || sug.label));
    } else if (sug.action_type === "rescan") {
      setSynthesizingId(mission.id);
      try {
        const updated = await api.synthesizeMission(
          mission.id,
          Number(sug.payload.minutes || 240)
        );
        queryClient.setQueryData<{ total: number; items: MissionItem[] }>(["missions"], (prev) =>
          prev
            ? { ...prev, items: prev.items.map((m) => (m.id === updated.id ? updated : m)) }
            : prev
        );
        toast.success("Scanned past broadcasts & refreshed brief");
      } finally {
        setSynthesizingId(null);
      }
    } else if (sug.action_type === "start_ingestion") {
      await handleToggleAmbientStreams();
    } else if (sug.action_type === "open_streams") {
      setStreamsOpen(true);
    } else if (sug.action_type === "apply_basket" && sug.payload.basket_id) {
      const res = await api.applyBasket(String(sug.payload.basket_id), true);
      toast.success(`Switched to ${res.label}`);
      await refreshAll();
    }
  };

  const streamingCount = status
    ? Object.values(status.stream_states || {}).filter((s) => s.state === "streaming").length
    : 0;
  const topAlert = alerts[0] || null;

  return (
    <div className="flex h-screen w-screen flex-col overflow-hidden bg-[#0d0d10] text-zinc-100">
      {/* Clean Google-Trends-Style Top Bar (3 Tabs Left · Quiet Controls Right) */}
      <header className="flex h-14 shrink-0 items-center justify-between gap-4 border-b border-white/[0.07] bg-[#0d0d10]/95 px-6 backdrop-blur-md">
        <div className="flex items-center gap-7">
          <button
            type="button"
            onClick={() => setRouteTab("home")}
            className="flex items-center gap-2.5 text-left"
          >
            <svg
              viewBox="0 0 64 64"
              aria-hidden="true"
              className="h-7 w-7 shrink-0 rounded-lg"
              fill="none"
            >
              <rect x="2" y="2" width="60" height="60" rx="14" fill="#14141a" stroke="#27272a" strokeWidth="2" />
              <path d="M9.5 20 C12 16, 14.5 24, 17 20 C19.5 16, 21 22, 23 20" stroke="#71717a" strokeOpacity="0.65" strokeWidth="2.2" strokeLinecap="round" />
              <path d="M8.5 32 C11.5 26.5, 14.5 37.5, 17.5 32 C19.5 28.5, 21.5 34, 23 32" stroke="#a1a1aa" strokeOpacity="0.85" strokeWidth="2.2" strokeLinecap="round" />
              <path d="M9.5 44 C12 48, 14.5 40, 17 44 C19.5 48, 21 42, 23 44" stroke="#71717a" strokeOpacity="0.65" strokeWidth="2.2" strokeLinecap="round" />
              <line x1="26.5" y1="14" x2="26.5" y2="50" stroke="#52525b" strokeWidth="2.5" strokeLinecap="round" />
              <line x1="31.5" y1="18" x2="31.5" y2="46" stroke="#10b981" strokeOpacity="0.55" strokeWidth="2.5" strokeLinecap="round" />
              <line x1="36.5" y1="20" x2="36.5" y2="26.5" stroke="#10b981" strokeOpacity="0.95" strokeWidth="2.6" strokeLinecap="round" />
              <line x1="36.5" y1="37.5" x2="36.5" y2="44" stroke="#10b981" strokeOpacity="0.95" strokeWidth="2.6" strokeLinecap="round" />
              <path d="M35.5 32 L39.5 32 L43 19 L47 45 L50.5 27.5 L53 32 L55.5 32" stroke="#34d399" strokeWidth="3.2" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
            <span className="text-[15px] font-semibold tracking-tight text-white">Subcarrier</span>
          </button>

          <nav className="flex h-14 items-center gap-1">
            {(
              [
                { id: "home", label: "Home" },
                {
                  id: "watches",
                  label:
                    missions.length > 0 ? `Watches (${activeWatchCount}/${missions.length})` : "Watches",
                },
                { id: "explore", label: "Explore" },
              ] as const
            ).map((item) => {
              const active = routeTab === item.id;
              return (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => setRouteTab(item.id)}
                  className={`relative flex h-full items-center px-3.5 text-xs font-medium transition ${
                    active ? "text-white" : "text-zinc-400 hover:text-zinc-200"
                  }`}
                >
                  <span>{item.label}</span>
                  {active && (
                    <span className="absolute inset-x-2 bottom-0 h-0.5 rounded-full bg-emerald-400" />
                  )}
                </button>
              );
            })}
          </nav>
        </div>

        <div className="flex items-center gap-2">
          {topAlert && (
            <div className="hidden lg:flex items-center gap-2 rounded-full border border-amber-400/30 bg-amber-500/10 px-3 py-1 text-xs text-amber-200">
              <Bell className="h-3 w-3 text-amber-300" />
              <button
                type="button"
                onClick={() => {
                  setExploreQueries([topAlert.mission_id]);
                  setRouteTab("explore");
                }}
                className="max-w-[200px] truncate hover:underline"
              >
                {topAlert.headline}
              </button>
              <button
                type="button"
                onClick={async () => {
                  await api.acknowledgeAlerts({ alert_id: topAlert.id });
                  queryClient.invalidateQueries({ queryKey: ["alerts"] });
                }}
                className="text-amber-300/80 hover:text-white"
              >
                <X className="h-3 w-3" />
              </button>
            </div>
          )}

          {/* Quiet Airwaves Status & Toggle */}
          <button
            type="button"
            onClick={handleToggleAmbientStreams}
            title={
              status?.ingestion_running
                ? "Live TV streams running — click to pause all streams"
                : "Streams on standby (auto-starts when a Watch is ON, or click to listen manually)"
            }
            className={`inline-flex items-center gap-2 rounded-full border px-3 py-1.5 text-xs font-medium transition ${
              status?.ingestion_running
                ? "border-emerald-400/40 bg-emerald-500/15 text-emerald-200 hover:bg-emerald-500/25"
                : "border-white/[0.09] bg-white/[0.03] text-zinc-300 hover:bg-white/[0.08]"
            }`}
          >
            <span
              className={`h-2 w-2 rounded-full ${
                status?.ingestion_running
                  ? "bg-emerald-400"
                  : wsConnected
                  ? "bg-zinc-500"
                  : "bg-rose-400"
              }`}
            />
            <span className="hidden sm:inline">
              {status?.ingestion_running
                ? `Live · ${streamingCount || status.active_channels_count} ch`
                : `Standby · ${status?.active_channels_count ?? 0} ch`}
            </span>
            {status?.ingestion_running ? (
              <Pause className="h-3 w-3" />
            ) : (
              <Play className="h-3 w-3" />
            )}
          </button>

          <button
            type="button"
            onClick={() => setStreamsOpen(true)}
            className="inline-flex items-center gap-1.5 rounded-full border border-white/[0.09] bg-white/[0.03] px-3 py-1.5 text-xs font-medium text-zinc-300 transition hover:bg-white/[0.08] hover:text-white"
          >
            <Layers className="h-3.5 w-3.5 text-zinc-400" />
            <span className="hidden md:inline">Buckets</span>
          </button>

          <button
            type="button"
            onClick={() => setPaletteOpen(true)}
            title="Search & Commands (⌘K)"
            className="inline-flex items-center gap-1.5 rounded-full border border-white/[0.09] bg-white/[0.03] px-2.5 py-1.5 text-xs text-zinc-400 transition hover:bg-white/[0.08] hover:text-white"
          >
            <Search className="h-3.5 w-3.5" />
            <kbd className="hidden sm:inline font-mono text-[11px]">⌘K</kbd>
          </button>

          <button
            type="button"
            onClick={() => setInspectorOpen((v) => !v)}
            title="Technical Inspector, Harness & MCP (⌘I)"
            className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1.5 text-xs font-medium transition ${
              inspectorOpen
                ? "border-white/[0.2] bg-white/[0.11] text-white"
                : "border-white/[0.09] bg-white/[0.03] text-zinc-400 hover:bg-white/[0.08] hover:text-white"
            }`}
          >
            <SlidersHorizontal className="h-3.5 w-3.5" />
            <kbd className="hidden sm:inline font-mono text-[11px]">⌘I</kbd>
          </button>

          <button
            type="button"
            onClick={() => setSettingsOpen(true)}
            title="Settings & API Providers"
            className="relative rounded-full border border-white/[0.09] bg-white/[0.03] p-2 text-zinc-400 transition hover:bg-white/[0.08] hover:text-white"
          >
            <Settings className="h-3.5 w-3.5" />
            {needsSetup && (
              <span className="absolute right-1 top-1 h-2 w-2 rounded-full bg-amber-400" />
            )}
          </button>
        </div>
      </header>

      {/* Main Content + Optional Right Technical Inspector */}
      <div className="flex flex-1 overflow-hidden">
        <main className="flex-1 overflow-y-auto">
          {routeTab === "home" && (
            <HomeView
              status={status}
              missions={missions}
              baskets={baskets}
              discovery={discovery}
              agentBusy={agentBusy}
              liveToolStep={liveToolStep}
              latestReply={latestReply}
              onExploreTopic={(q) => {
                setExploreQueries([q]);
                setRouteTab("explore");
              }}
              onCreateWatch={(prompt) => handleCreateWatch(prompt)}
              onAskQuestion={handleAskChief}
              onApplyBasket={async (basketId) => {
                const res = await api.applyBasket(basketId, true);
                toast.success(`Switched to ${res.label}`);
                await refreshAll();
              }}
              onOpenCustomBuckets={() => setStreamsOpen(true)}
              onDismissReply={() => setLatestReply(null)}
            />
          )}

          {routeTab === "watches" && (
            <WatchesView
              missions={missions}
              baskets={baskets}
              togglingIds={togglingIds}
              synthesizingId={synthesizingId}
              onToggleWatch={handleToggleWatch}
              onBindWatchBucket={handleBindWatchBucket}
              onCreateNewWatch={handleCreateWatch}
              onOpenInExplore={(missionId) => {
                setExploreQueries([missionId]);
                setRouteTab("explore");
              }}
              onOpenHarnessInspector={(missionId) => {
                setInspectorMissionId(missionId);
                setInspectorTab("harness");
                setInspectorOpen(true);
              }}
              onRefreshWatch={async (missionId) => {
                setSynthesizingId(missionId);
                try {
                  const updated = await api.synthesizeMission(missionId, 60);
                  queryClient.setQueryData<{ total: number; items: MissionItem[] }>(
                    ["missions"],
                    (prev) =>
                      prev
                        ? {
                            ...prev,
                            items: prev.items.map((m) => (m.id === updated.id ? updated : m)),
                          }
                        : prev
                  );
                  toast.success("Brief updated");
                } finally {
                  setSynthesizingId(null);
                }
              }}
              onExportWatchDossier={handleExportWatchDossier}
              onRunSuggestion={handleRunSuggestion}
            />
          )}

          {routeTab === "explore" && (
            <ExploreView
              queries={exploreQueries}
              missions={missions}
              baskets={baskets}
              onQueriesChange={setExploreQueries}
              onCreateWatchFromTerm={(term) => handleCreateWatch(term)}
              onOpenInspector={(missionId) => {
                if (missionId) setInspectorMissionId(missionId);
                setInspectorTab("harness");
                setInspectorOpen(true);
              }}
              onAskAnalystAboutComparison={(prompt) => {
                setInspectorTab("thread");
                setInspectorOpen(true);
                handleAskChief(prompt);
              }}
            />
          )}
        </main>

        {/* Collapsible Right Technical Inspector (⌘I) */}
        {inspectorOpen && (
          <div className="w-full max-w-[390px] shrink-0">
            <TechnicalInspector
              activeTab={inspectorTab}
              onTabChange={setInspectorTab}
              mission={inspectorMission}
              status={status}
              messages={messages}
              mcpInfo={mcpInfo}
              agentBusy={agentBusy}
              onMissionUpdated={(updated) => {
                queryClient.setQueryData<{ total: number; items: MissionItem[] }>(
                  ["missions"],
                  (prev) =>
                    prev
                      ? {
                          ...prev,
                          items: prev.items.map((m) => (m.id === updated.id ? updated : m)),
                        }
                      : prev
                );
                queryClient.invalidateQueries({ queryKey: ["explore"] });
                toast.success("Updated Watch harness");
              }}
              onMissionDeleted={(deletedId) => {
                queryClient.setQueryData<{ total: number; items: MissionItem[] }>(
                  ["missions"],
                  (prev) =>
                    prev
                      ? {
                          total: prev.items.length - 1,
                          items: prev.items.filter((m) => m.id !== deletedId),
                        }
                      : prev
                );
                toast("Watch deleted");
              }}
              onSendChat={handleAskChief}
              onClearChat={async () => {
                await api.clearChatHistory();
                queryClient.setQueryData(["chatHistory"], { items: [] });
                setLatestReply(null);
              }}
              onClose={() => setInspectorOpen(false)}
            />
          </div>
        )}
      </div>

      <CommandPalette
        open={paletteOpen}
        onOpenChange={setPaletteOpen}
        missions={missions}
        baskets={baskets}
        discovery={discovery}
        status={status}
        inspectorOpen={inspectorOpen}
        selectedMission={inspectorMission}
        onSelectWatch={(id) => {
          setExploreQueries([id]);
          setRouteTab("explore");
        }}
        onSelectTranscriptsView={(initialQuery) => {
          if (initialQuery) setExploreQueries([initialQuery]);
          setRouteTab("explore");
        }}
        onAskChief={(prompt) => {
          setInspectorTab("thread");
          setInspectorOpen(true);
          handleAskChief(prompt);
        }}
        onCreateWatch={(prompt) => handleCreateWatch(prompt)}
        onApplyBasket={async (basketId) => {
          const res = await api.applyBasket(basketId, true);
          toast.success(`Switched to ${res.label}`);
          await refreshAll();
        }}
        onToggleIngestion={handleToggleAmbientStreams}
        onToggleInspector={() => setInspectorOpen((v) => !v)}
        onOpenStreams={() => setStreamsOpen(true)}
        onOpenSettings={() => setSettingsOpen(true)}
        onExportCurrentWatch={() => {
          if (inspectorMission) handleExportWatchDossier(inspectorMission.id);
        }}
      />

      <StreamsDrawer
        open={streamsOpen}
        onClose={() => setStreamsOpen(false)}
        onChanged={refreshAll}
      />

      <SettingsModal
        open={settingsOpen}
        onClose={() => setSettingsOpen(false)}
        onSaved={refreshAll}
      />
    </div>
  );
}
