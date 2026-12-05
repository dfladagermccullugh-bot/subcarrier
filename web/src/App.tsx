import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Bell, Layers, Pause, Play, Search, Settings, SlidersHorizontal, X } from "lucide-react";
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
  LivePulseEvent,
  MissionItem,
  SignalAlertItem,
  SignalCluster,
  SignalHit,
  SystemStatus,
  ToolEvent,
} from "./types";

export function App() {
  const queryClient = useQueryClient();
  const [wsConnected, setWsConnected] = useState(false);
  const [routeTab, setRouteTab] = useState<"home" | "watches" | "explore">("home");
  const [exploreQueries, setExploreQueries] = useState<string[]>([]);
  const [inspectorOpen, setInspectorOpen] = useState(false);
  const [inspectorTab, setInspectorTab] = useState<InspectorTabId>("harness");
  const [inspectorMissionId, setInspectorMissionId] = useState<string | null>(null);
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [streamsOpen, setStreamsOpen] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [agentBusy, setAgentBusy] = useState(false);
  const [liveToolSteps, setLiveToolSteps] = useState<ToolEvent[]>([]);
  const [latestReply, setLatestReply] = useState<{ prompt: string; reply: string; toolEvents: ToolEvent[] } | null>(null);
  const [lastLivePulse, setLastLivePulse] = useState<LivePulseEvent | null>(null);
  const [togglingIds, setTogglingIds] = useState<Record<string, boolean>>({});
  const [synthesizingId, setSynthesizingId] = useState<string | null>(null);

  const { data: status = null } = useQuery({ queryKey: ["status"], queryFn: api.getStatus, refetchInterval: 12_000 });
  const { data: missionsData, isLoading: missionsLoading } = useQuery({ queryKey: ["missions"], queryFn: api.getMissions });
  const { data: discovery = null } = useQuery({ queryKey: ["discovery"], queryFn: api.getDiscovery, refetchInterval: 30_000 });
  const { data: basketsData } = useQuery({ queryKey: ["baskets"], queryFn: api.getBaskets });
  const { data: mcpInfo = null } = useQuery({ queryKey: ["mcpInfo"], queryFn: api.getMcpInfo, staleTime: 60_000 });
  const { data: chatData } = useQuery({ queryKey: ["chatHistory"], queryFn: api.getChatHistory });
  const { data: alertsData } = useQuery({ queryKey: ["alerts"], queryFn: () => api.getAlerts(true, 10) });

  const missions = missionsData?.items ?? [];
  const baskets = basketsData?.items ?? [];
  const messages = chatData?.items ?? [];
  const alerts = alertsData?.items ?? [];

  const upsertMission = useCallback(
    (u: MissionItem) => {
      queryClient.setQueryData<{ total: number; items: MissionItem[] }>(["missions"], (prev) => {
        const list = prev?.items ?? [];
        const items = list.some((m) => m.id === u.id) ? list.map((m) => (m.id === u.id ? u : m)) : [u, ...list];
        return { total: items.length, items };
      });
    },
    [queryClient]
  );

  const inspectorMission = useMemo(() => missions.find((m) => m.id === inspectorMissionId) ?? missions[0] ?? null, [missions, inspectorMissionId]);
  const needsSetup = Boolean(status && (!status.llm_configured || !status.asr.has_any_provider));
  const activeWatchCount = missions.filter((m) => m.status === "active").length;

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (!(e.metaKey || e.ctrlKey)) return;
      if (e.key.toLowerCase() === "k") {
        e.preventDefault();
        setPaletteOpen((v) => !v);
      } else if (e.key.toLowerCase() === "i") {
        e.preventDefault();
        setInspectorOpen((v) => !v);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  useEffect(() => {
    let ws: WebSocket | null = null;
    let timer: ReturnType<typeof setTimeout> | null = null;
    let stop = false;
    const mapMissions = (fn: (m: MissionItem) => MissionItem) =>
      queryClient.setQueryData<{ total: number; items: MissionItem[] }>(["missions"], (p) => (p ? { ...p, items: p.items.map(fn) } : p));

    const connect = () => {
      if (stop) return;
      ws = new WebSocket(`${window.location.protocol === "https:" ? "wss:" : "ws:"}//${window.location.host}/ws/live`);
      ws.onopen = () => setWsConnected(true);
      ws.onclose = () => {
        setWsConnected(false);
        if (!stop) timer = setTimeout(connect, 3000);
      };
      ws.onmessage = (ev) => {
        try {
          const { type, data } = JSON.parse(ev.data);
          if (type === "connected" && data) queryClient.setQueryData(["status"], data as SystemStatus);
          else if (type === "pulse") {
            queryClient.setQueryData<SystemStatus | null>(["status"], (p) =>
              p ? { ...p, pulses_total: p.pulses_total + 1, pulses_last_60m: p.pulses_last_60m + 1 } : p
            );
            if (data?.text_en) {
              setLastLivePulse({
                channel_name: data.channel_name || "Live TV",
                country: data.country || "GL",
                lang_src: data.lang_src || "en",
                text_en: data.text_en,
                audio_url: data.audio_url || null,
                created_at: data.created_at || null,
              });
            }
          } else if (type === "stream_health" && data?.channel_id)
            queryClient.setQueryData<SystemStatus | null>(["status"], (p) =>
              p ? { ...p, stream_states: { ...p.stream_states, [data.channel_id]: data } } : p
            );
          else if (type === "stream_infill" && data?.promoted_channel) {
            toast.info(`Replaced offline "${data.benched_channel_name}" with "${data.promoted_channel.name}"`);
            queryClient.invalidateQueries({ queryKey: ["status"] });
          } else if (type === "signal_hit" && data) {
            const hit = data as SignalHit;
            mapMissions((m) =>
              m.id === hit.mission_id
                ? { ...m, hit_count: (m.hit_count || 0) + 1, recent_hits: [hit, ...(m.recent_hits || []).filter((h) => h.id !== hit.id)].slice(0, 25) }
                : m
            );
            queryClient.invalidateQueries({ queryKey: ["explore"] });
          } else if (type === "baseline_movement" && data?.mission_id)
            mapMissions((m) => (m.id === data.mission_id ? { ...m, baseline: data.baseline as BaselineMovement } : m));
          else if (type === "signal_alert" && data) {
            const inc = data as SignalAlertItem;
            queryClient.setQueryData<{ total: number; items: SignalAlertItem[] }>(["alerts"], (p) => ({
              total: (p?.items.length ?? 0) + 1,
              items: [inc, ...(p?.items ?? []).filter((a) => a.id !== inc.id)].slice(0, 10),
            }));
            toast.warning(inc.headline, { description: inc.detail });
          } else if (type === "cluster_update" && data) {
            const cl = data as SignalCluster;
            mapMissions((m) => {
              if (m.id !== cl.mission_id) return m;
              const prev = m.clusters || [];
              return {
                ...m,
                cluster_count: prev.some((x) => x.id === cl.id) ? m.cluster_count : (m.cluster_count || 0) + 1,
                clusters: [cl, ...prev.filter((x) => x.id !== cl.id)].sort((a, b) => b.velocity_score - a.velocity_score).slice(0, 15),
              };
            });
          } else if (type === "mission_updated" && data?.id)
            api.getMissionDetail(data.id).then((full) => {
              upsertMission(full);
              queryClient.invalidateQueries({ queryKey: ["explore"] });
            });
          else if (type === "mission_deleted" && data?.id)
            queryClient.setQueryData<{ total: number; items: MissionItem[] }>(["missions"], (p) =>
              p ? { total: p.items.length - 1, items: p.items.filter((m) => m.id !== data.id) } : p
            );
          else if (type === "agent_activity" && data) {
            const evItem = data as ToolEvent;
            setLiveToolSteps((prev) => {
              if (evItem.state === "running") return [...prev, evItem];
              let idx = -1;
              for (let i = prev.length - 1; i >= 0; i--) {
                if (prev[i].tool === evItem.tool && prev[i].state === "running") {
                  idx = i;
                  break;
                }
              }
              if (idx >= 0) return prev.map((x, i) => (i === idx ? { ...x, ...evItem, state: "done" } : x));
              return [...prev, { ...evItem, state: "done" }];
            });
          } else if (type === "system_status") queryClient.invalidateQueries({ queryKey: ["status"] });
        } catch {
          /* ignore */
        }
      };
    };
    connect();
    return () => {
      stop = true;
      if (timer) clearTimeout(timer);
      ws?.close();
    };
  }, [queryClient, upsertMission]);

  const refreshAll = useCallback(async () => {
    await Promise.all((["status", "missions", "discovery", "baskets", "explore"] as const).map((k) => queryClient.invalidateQueries({ queryKey: [k] })));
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

  const handleCreateWatch = async (prompt: string, basketId?: string) => {
    const clean = prompt.trim();
    if (!clean) return;
    setAgentBusy(true);
    try {
      const created = await api.createMission(clean, undefined, { basket_id: basketId, auto_start_streams: Boolean(status?.asr.has_any_provider) });
      upsertMission(created);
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
    setLiveToolSteps([]);
    const opt: ChatMessage = { id: Date.now(), session_id: "default", role: "user", content: clean, created_at: new Date().toISOString() };
    queryClient.setQueryData<{ items: ChatMessage[] }>(["chatHistory"], (p) => ({ items: [...(p?.items ?? []), opt] }));
    try {
      const res = await api.sendChat(clean);
      queryClient.setQueryData<{ items: ChatMessage[] }>(["chatHistory"], (p) => ({ items: [...(p?.items ?? []), res.message] }));
      await refreshAll();
      setLatestReply({ prompt: clean, reply: res.reply, toolEvents: res.tool_events || [] });
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Analyst request failed");
    } finally {
      setLiveToolSteps([]);
      setAgentBusy(false);
    }
  };

  const handleExportWatchDossier = async (missionId: string) => {
    try {
      const { filename, markdown } = await api.exportMissionDossier(missionId);
      const url = URL.createObjectURL(new Blob([markdown], { type: "text/markdown;charset=utf-8" }));
      const a = Object.assign(document.createElement("a"), { href: url, download: filename });
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
      toast.success(`Downloaded ${filename}`);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Export failed");
    }
  };

  const handleApplyBasket = async (basketId: string) => {
    const res = await api.applyBasket(basketId, true);
    toast.success(`Switched to ${res.label}`);
    await refreshAll();
  };

  const handleRunSuggestion = async (mission: MissionItem, sug: DiscoverySuggestion) => {
    if (sug.action_type === "prompt") {
      setInspectorMissionId(mission.id);
      setInspectorTab("thread");
      setInspectorOpen(true);
      await handleAskChief(String(sug.payload.prompt || sug.label));
    } else if (sug.action_type === "spawn_watch") await handleCreateWatch(String(sug.payload.objective_prompt || sug.label));
    else if (sug.action_type === "rescan") {
      setSynthesizingId(mission.id);
      try {
        upsertMission(await api.synthesizeMission(mission.id, Number(sug.payload.minutes || 240)));
        toast.success("Scanned past broadcasts & refreshed brief");
      } finally {
        setSynthesizingId(null);
      }
    } else if (sug.action_type === "start_ingestion") await handleToggleAmbientStreams();
    else if (sug.action_type === "open_streams") setStreamsOpen(true);
    else if (sug.action_type === "apply_basket" && sug.payload.basket_id) await handleApplyBasket(String(sug.payload.basket_id));
  };

  const streamingCount = status ? Object.values(status.stream_states || {}).filter((s) => s.state === "streaming").length : 0;
  const topAlert = alerts[0] || null;
  const navBtn =
    "pressable inline-flex h-8 items-center gap-2 rounded-lg px-3 type-meta text-[#40494f] hover:bg-[#edf1f3] hover:text-[#1b2024] cursor-pointer";

  return (
    <div className="flex h-screen w-screen flex-col overflow-hidden bg-white text-[#1b2024]">
      {/* Flat 64px Gallery Top Bar — Zero Backdrop Blur, Clear 2px Active Underline */}
      <header className="flex h-16 shrink-0 items-center justify-between gap-4 border-b border-[#e3e8ec] bg-white px-8">
        <div className="flex items-center gap-8">
          <button type="button" onClick={() => setRouteTab("home")} className="pressable flex items-center gap-3 text-left cursor-pointer">
            <svg viewBox="0 0 64 64" aria-hidden="true" className="h-8 w-8 shrink-0" fill="none">
              <rect x="2" y="2" width="60" height="60" rx="14" fill="#ffffff" stroke="#e3e8ec" strokeWidth="2" />
              <path
                d="M12 41 H19 C23 41, 25 23, 29 23 C33 23, 35 41, 39 41 H43 C46 41, 47.5 18, 50.5 18 C53.5 18, 54 41, 56 41"
                stroke="#12b3aa"
                strokeWidth="4"
                strokeLinecap="round"
                strokeLinejoin="round"
              />
              <line x1="12" y1="46" x2="22" y2="46" stroke="#1b2024" strokeWidth="3.5" strokeLinecap="round" />
              <line x1="26" y1="46" x2="36" y2="46" stroke="#1b2024" strokeWidth="3.5" strokeLinecap="round" />
              <line x1="45" y1="46" x2="54" y2="46" stroke="#1b2024" strokeWidth="3.5" strokeLinecap="round" />
            </svg>
            <span className="type-body font-semibold tracking-tight text-[#1b2024]">Subcarrier</span>
          </button>

          <nav className="flex h-16 items-center gap-6" aria-label="Primary workspaces">
            {([
              ["home", "Home"],
              ["watches", missions.length > 0 ? `Watches (${activeWatchCount}/${missions.length})` : "Watches"],
              ["explore", "Explore"],
            ] as const).map(([id, label]) => (
              <button
                key={id}
                type="button"
                onClick={() => setRouteTab(id)}
                className={`pressable relative flex h-16 items-center type-meta cursor-pointer ${
                  routeTab === id ? "font-semibold text-[#1b2024]" : "text-[#59636a] hover:text-[#1b2024]"
                }`}
              >
                <span>{label}</span>
                {routeTab === id && <span className="absolute inset-x-0 bottom-0 h-[2px] bg-[#0b7c76]" />}
              </button>
            ))}
          </nav>
        </div>

        {/* Quiet Right Operational Rail */}
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={handleToggleAmbientStreams}
            className={`pressable inline-flex h-8 items-center gap-2 rounded-lg border px-3 type-meta cursor-pointer ${
              status?.ingestion_running
                ? "border-[#0b7c76] bg-[#e8f8f7] font-semibold text-[#086560]"
                : "border-[#c5ced4] bg-white text-[#1b2024] hover:bg-[#edf1f3]"
            }`}
          >
            <span
              className={`h-2 w-2 rounded-full ${
                status?.ingestion_running ? "bg-[#0b7c76]" : wsConnected ? "bg-[#8d98a0]" : "bg-[#b91c1c]"
              }`}
              aria-hidden="true"
            />
            <span className="hidden sm:inline type-mono">
              {status?.ingestion_running ? `Live · ${streamingCount || status.active_channels_count} ch` : `Standby · ${status?.active_channels_count ?? 0} ch`}
            </span>
            {status?.ingestion_running ? (
              <Pause className="h-3.5 w-3.5" aria-hidden="true" />
            ) : (
              <Play className="h-3.5 w-3.5 translate-x-[1px]" aria-hidden="true" />
            )}
          </button>

          <button type="button" onClick={() => setStreamsOpen(true)} className={navBtn}>
            <Layers className="h-4 w-4 text-[#59636a]" aria-hidden="true" />
            <span className="hidden md:inline">Buckets</span>
          </button>

          <button type="button" onClick={() => setPaletteOpen(true)} title="Search & Commands (⌘K)" className={navBtn}>
            <Search className="h-4 w-4 text-[#59636a]" aria-hidden="true" />
            <kbd className="hidden sm:inline type-mono text-[#59636a]">⌘K</kbd>
          </button>

          <button
            type="button"
            onClick={() => setInspectorOpen((v) => !v)}
            title="Technical Inspector (⌘I)"
            className={`pressable inline-flex h-8 items-center gap-2 rounded-lg px-3 type-meta cursor-pointer ${
              inspectorOpen ? "bg-[#e8f8f7] font-semibold text-[#086560]" : "text-[#40494f] hover:bg-[#edf1f3] hover:text-[#1b2024]"
            }`}
          >
            <SlidersHorizontal className="h-4 w-4" aria-hidden="true" />
            <kbd className="hidden sm:inline type-mono">⌘I</kbd>
          </button>

          <button
            type="button"
            onClick={() => setSettingsOpen(true)}
            title="Settings & API Providers"
            aria-label="Settings & API Providers"
            className="pressable relative inline-flex h-8 w-8 items-center justify-center rounded-lg text-[#40494f] hover:bg-[#edf1f3] hover:text-[#1b2024] cursor-pointer"
          >
            <Settings className="h-4 w-4" aria-hidden="true" />
            {needsSetup && <span className="absolute right-1.5 top-1.5 h-2 w-2 rounded-full bg-[#b45309]" />}
          </button>
        </div>
      </header>

      {/* Quiet Dismissible Alert Strip (Keeps Top Header Uncluttered) */}
      {topAlert && (
        <div className="flex items-center justify-between gap-4 border-b border-[#e3e8ec] bg-[#f6f8f9] px-8 py-2 type-meta">
          <div className="flex items-center gap-3 min-w-0">
            <Bell className="h-4 w-4 shrink-0 text-[#b45309]" aria-hidden="true" />
            <button
              type="button"
              onClick={() => {
                setExploreQueries([topAlert.mission_id]);
                setRouteTab("explore");
              }}
              className="truncate font-medium text-[#1b2024] hover:text-[#0b7c76] hover:underline cursor-pointer"
            >
              {topAlert.headline}
            </button>
          </div>
          <button
            type="button"
            aria-label="Dismiss alert"
            onClick={async () => {
              await api.acknowledgeAlerts({ alert_id: topAlert.id });
              queryClient.invalidateQueries({ queryKey: ["alerts"] });
            }}
            className="pressable inline-flex h-8 w-8 items-center justify-center rounded-lg text-[#59636a] hover:bg-[#edf1f3] hover:text-[#1b2024] cursor-pointer"
          >
            <X className="h-4 w-4" />
          </button>
        </div>
      )}

      <div className="flex flex-1 overflow-hidden">
        <main className="flex-1 overflow-y-auto bg-white">
          {routeTab === "home" && (
            <HomeView
              status={status}
              missions={missions}
              missionsLoading={missionsLoading}
              baskets={baskets}
              discovery={discovery}
              lastLivePulse={lastLivePulse}
              agentBusy={agentBusy}
              liveToolSteps={liveToolSteps}
              latestReply={latestReply}
              onExploreTopic={(q) => {
                setExploreQueries([q]);
                setRouteTab("explore");
              }}
              onCreateWatch={(p) => handleCreateWatch(p)}
              onAskQuestion={handleAskChief}
              onApplyBasket={handleApplyBasket}
              onOpenCustomBuckets={() => setStreamsOpen(true)}
              onDismissReply={() => setLatestReply(null)}
            />
          )}
          {routeTab === "watches" && (
            <WatchesView
              missions={missions}
              loading={missionsLoading}
              baskets={baskets}
              togglingIds={togglingIds}
              synthesizingId={synthesizingId}
              onToggleWatch={async (m, en) => {
                setTogglingIds((p) => ({ ...p, [m.id]: true }));
                try {
                  const res = await api.toggleWatch(m.id, en, true);
                  upsertMission(res.watch);
                  await queryClient.invalidateQueries({ queryKey: ["status"] });
                  toast(
                    en
                      ? `"${res.watch.title}" is now running (${res.streams.armed_channel_count} channels)`
                      : `Paused "${res.watch.title}"${!res.streams.ingestion_running ? " · Streams idle" : ""}`
                  );
                } catch (err) {
                  toast.error(err instanceof Error ? err.message : "Could not toggle Watch");
                } finally {
                  setTogglingIds((p) => ({ ...p, [m.id]: false }));
                }
              }}
              onBindWatchBucket={async (m, bid) => {
                try {
                  const u = await api.updateMission(m.id, { basket_id: bid, sync_streams: m.status === "active" });
                  upsertMission(u);
                  await queryClient.invalidateQueries({ queryKey: ["status"] });
                  toast.success(`Updated Channel Bucket for "${u.title}"`);
                } catch (err) {
                  toast.error(err instanceof Error ? err.message : "Could not bind Bucket");
                }
              }}
              onCreateNewWatch={handleCreateWatch}
              onOpenInExplore={(id) => {
                setExploreQueries([id]);
                setRouteTab("explore");
              }}
              onOpenHarnessInspector={(id) => {
                setInspectorMissionId(id);
                setInspectorTab("harness");
                setInspectorOpen(true);
              }}
              onRefreshWatch={async (id) => {
                setSynthesizingId(id);
                try {
                  upsertMission(await api.synthesizeMission(id, 60));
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
              onCreateWatchFromTerm={(t) => handleCreateWatch(t)}
              onOpenInspector={(id) => {
                if (id) setInspectorMissionId(id);
                setInspectorTab("harness");
                setInspectorOpen(true);
              }}
              onAskAnalystAboutComparison={(p) => {
                setInspectorTab("thread");
                setInspectorOpen(true);
                handleAskChief(p);
              }}
            />
          )}
        </main>

        {inspectorOpen && (
          <div className="w-full max-w-[400px] shrink-0">
            <TechnicalInspector
              activeTab={inspectorTab}
              onTabChange={setInspectorTab}
              mission={inspectorMission}
              status={status}
              messages={messages}
              mcpInfo={mcpInfo}
              agentBusy={agentBusy}
              liveToolSteps={liveToolSteps}
              onMissionUpdated={(u) => {
                upsertMission(u);
                queryClient.invalidateQueries({ queryKey: ["explore"] });
                toast.success("Updated Watch harness");
              }}
              onMissionDeleted={(id) => {
                queryClient.setQueryData<{ total: number; items: MissionItem[] }>(["missions"], (p) =>
                  p ? { total: p.items.length - 1, items: p.items.filter((m) => m.id !== id) } : p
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
        onSelectTranscriptsView={(q) => {
          if (q) setExploreQueries([q]);
          setRouteTab("explore");
        }}
        onAskChief={(p) => {
          setInspectorTab("thread");
          setInspectorOpen(true);
          handleAskChief(p);
        }}
        onCreateWatch={(p) => handleCreateWatch(p)}
        onApplyBasket={handleApplyBasket}
        onToggleIngestion={handleToggleAmbientStreams}
        onToggleInspector={() => setInspectorOpen((v) => !v)}
        onOpenStreams={() => setStreamsOpen(true)}
        onOpenSettings={() => setSettingsOpen(true)}
        onExportCurrentWatch={() => {
          if (inspectorMission) handleExportWatchDossier(inspectorMission.id);
        }}
      />
      <StreamsDrawer open={streamsOpen} onClose={() => setStreamsOpen(false)} onChanged={refreshAll} />
      <SettingsModal open={settingsOpen} onClose={() => setSettingsOpen(false)} onSaved={refreshAll} />
    </div>
  );
}
