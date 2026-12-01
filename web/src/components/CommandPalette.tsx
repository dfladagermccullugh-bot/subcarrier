import { Command } from "cmdk";
import {
  Download,
  Globe,
  Layers,
  Pause,
  Play,
  Plus,
  Radio,
  Search,
  Settings,
  SlidersHorizontal,
  Sparkles,
  Waves,
} from "lucide-react";
import { useEffect, useState } from "react";
import type { GlobalDiscoveryResponse, MissionItem, StreamBasketItem, SystemStatus } from "../types";
import { regimeMeta } from "../utils/format";

export function CommandPalette({
  open,
  onOpenChange,
  missions,
  baskets,
  discovery,
  status,
  inspectorOpen,
  onSelectWatch,
  onSelectTranscriptsView,
  onAskChief,
  onCreateWatch,
  onApplyBasket,
  onToggleIngestion,
  onToggleInspector,
  onOpenStreams,
  onOpenSettings,
  onExportCurrentWatch,
  selectedMission,
}: {
  open: boolean;
  onOpenChange: (next: boolean) => void;
  missions: MissionItem[];
  baskets: StreamBasketItem[];
  discovery?: GlobalDiscoveryResponse | null;
  status?: SystemStatus | null;
  inspectorOpen: boolean;
  selectedMission?: MissionItem | null;
  onSelectWatch: (id: string) => void;
  onSelectTranscriptsView: (initialQuery?: string) => void;
  onAskChief: (prompt: string) => void;
  onCreateWatch: (prompt: string) => void;
  onApplyBasket: (basketId: string) => void;
  onToggleIngestion: () => void;
  onToggleInspector: () => void;
  onOpenStreams: () => void;
  onOpenSettings: () => void;
  onExportCurrentWatch: () => void;
}) {
  const [search, setSearch] = useState("");

  useEffect(() => {
    if (!open) setSearch("");
  }, [open]);

  if (!open) return null;

  const trimmed = search.trim();

  return (
    <div
      className="fixed inset-0 z-50 flex items-start justify-center bg-black/65 px-4 pt-[13vh] backdrop-blur-sm"
      onClick={() => onOpenChange(false)}
    >
      <div
        className="w-full max-w-xl overflow-hidden rounded-2xl border border-white/[0.12] bg-[#16161b] shadow-2xl shadow-black/80"
        onClick={(e) => e.stopPropagation()}
      >
        <Command label="Command Palette" shouldFilter={true}>
          <div className="flex items-center gap-2.5 border-b border-white/[0.08] px-4 py-3">
            <Search className="h-4 w-4 shrink-0 text-zinc-400" />
            <Command.Input
              autoFocus
              value={search}
              onValueChange={setSearch}
              placeholder="Jump to a Watch, ask live TV anything, or run an action…"
              className="w-full bg-transparent text-sm text-white placeholder-zinc-500 focus:outline-none"
            />
            <kbd className="rounded border border-white/[0.1] bg-white/[0.04] px-1.5 py-0.5 font-mono text-[11px] text-zinc-400">
              ESC
            </kbd>
          </div>

          <Command.List className="max-h-[380px] overflow-y-auto p-2">
            <Command.Empty className="px-4 py-6 text-center text-xs text-zinc-400">
              Press Enter below to ask or start watching “{trimmed}”.
            </Command.Empty>

            {trimmed.length > 1 && (
              <Command.Group heading="Direct Intent">
                <Command.Item
                  value={`ask ${trimmed}`}
                  onSelect={() => {
                    onOpenChange(false);
                    onAskChief(trimmed);
                  }}
                  className="flex items-center justify-between gap-2 rounded-lg px-3 py-2 text-xs text-zinc-200"
                >
                  <span className="flex items-center gap-2.5 truncate">
                    <Sparkles className="h-3.5 w-3.5 shrink-0 text-emerald-400" />
                    <span className="truncate">Ask Analyst: “{trimmed}”</span>
                  </span>
                  <span className="shrink-0 text-[11px] text-zinc-500">Answer</span>
                </Command.Item>

                <Command.Item
                  value={`watch ${trimmed}`}
                  onSelect={() => {
                    onOpenChange(false);
                    onCreateWatch(trimmed);
                  }}
                  className="flex items-center justify-between gap-2 rounded-lg px-3 py-2 text-xs text-zinc-200"
                >
                  <span className="flex items-center gap-2.5 truncate">
                    <Plus className="h-3.5 w-3.5 shrink-0 text-sky-400" />
                    <span className="truncate">Start New Watch: “{trimmed}”</span>
                  </span>
                  <span className="shrink-0 text-[11px] text-zinc-500">Persistent</span>
                </Command.Item>

                <Command.Item
                  value={`search transcripts ${trimmed}`}
                  onSelect={() => {
                    onOpenChange(false);
                    onSelectTranscriptsView(trimmed);
                  }}
                  className="flex items-center justify-between gap-2 rounded-lg px-3 py-2 text-xs text-zinc-200"
                >
                  <span className="flex items-center gap-2.5 truncate">
                    <Waves className="h-3.5 w-3.5 shrink-0 text-zinc-400" />
                    <span className="truncate">Search Raw Transcripts for “{trimmed}”</span>
                  </span>
                  <span className="shrink-0 text-[11px] text-zinc-500">Hybrid</span>
                </Command.Item>
              </Command.Group>
            )}

            {missions.length > 0 && (
              <Command.Group heading="Watches">
                {missions.map((m) => {
                  const reg = regimeMeta(m.baseline);
                  return (
                    <Command.Item
                      key={m.id}
                      value={`watch topic ${m.title} ${m.objective_prompt}`}
                      onSelect={() => {
                        onOpenChange(false);
                        onSelectWatch(m.id);
                      }}
                      className="flex items-center justify-between gap-3 rounded-lg px-3 py-2 text-xs text-zinc-200"
                    >
                      <span className="flex items-center gap-2.5 truncate">
                        <span className={`h-2 w-2 shrink-0 rounded-full ${reg.dotClass}`} />
                        <span className="truncate font-medium">{m.title}</span>
                      </span>
                      <span className="shrink-0 text-[11px] text-zinc-500">
                        {reg.shortLabel} · {m.hit_count}
                      </span>
                    </Command.Item>
                  );
                })}
              </Command.Group>
            )}

            {discovery?.spotted_on_air && discovery.spotted_on_air.length > 0 && (
              <Command.Group heading="Spotted on Air Recently">
                {discovery.spotted_on_air.map((sp) => (
                  <Command.Item
                    key={sp.topic}
                    value={`spotted ${sp.topic} ${sp.channels.join(" ")}`}
                    onSelect={() => {
                      onOpenChange(false);
                      onCreateWatch(sp.prompt);
                    }}
                    className="flex items-center justify-between gap-3 rounded-lg px-3 py-2 text-xs text-zinc-200"
                  >
                    <span className="flex items-center gap-2.5 truncate">
                      <Radio className="h-3.5 w-3.5 shrink-0 text-emerald-400/80" />
                      <span className="truncate">Watch “{sp.topic}”</span>
                    </span>
                    <span className="shrink-0 text-[11px] text-zinc-500">
                      {sp.mentions} mentions · {sp.channels[0]}
                    </span>
                  </Command.Item>
                ))}
              </Command.Group>
            )}

            <Command.Group heading="Workspace & Power Tools">
              <Command.Item
                value="toggle live streams listening start stop ingestion"
                onSelect={() => {
                  onOpenChange(false);
                  onToggleIngestion();
                }}
                className="flex items-center justify-between gap-2 rounded-lg px-3 py-2 text-xs text-zinc-200"
              >
                <span className="flex items-center gap-2.5">
                  {status?.ingestion_running ? (
                    <Pause className="h-3.5 w-3.5 text-amber-300" />
                  ) : (
                    <Play className="h-3.5 w-3.5 text-emerald-400" />
                  )}
                  <span>
                    {status?.ingestion_running ? "Pause Live TV Listening" : "Start Live TV Listening"}
                  </span>
                </span>
                <span className="text-[11px] text-zinc-500">
                  {status?.active_channels_count ?? 0} channels
                </span>
              </Command.Item>

              <Command.Item
                value="toggle technical inspector math rules anchors mcp"
                onSelect={() => {
                  onOpenChange(false);
                  onToggleInspector();
                }}
                className="flex items-center justify-between gap-2 rounded-lg px-3 py-2 text-xs text-zinc-200"
              >
                <span className="flex items-center gap-2.5">
                  <SlidersHorizontal className="h-3.5 w-3.5 text-sky-400" />
                  <span>{inspectorOpen ? "Hide Technical Inspector" : "Open Technical Inspector"}</span>
                </span>
                <kbd className="font-mono text-[11px] text-zinc-500">⌘I</kbd>
              </Command.Item>

              <Command.Item
                value="browse all live transcripts search raw firehose"
                onSelect={() => {
                  onOpenChange(false);
                  onSelectTranscriptsView();
                }}
                className="flex items-center justify-between gap-2 rounded-lg px-3 py-2 text-xs text-zinc-200"
              >
                <span className="flex items-center gap-2.5">
                  <Waves className="h-3.5 w-3.5 text-zinc-400" />
                  <span>Browse All Live Transcripts</span>
                </span>
              </Command.Item>

              {selectedMission && (
                <Command.Item
                  value={`export markdown dossier ${selectedMission.title}`}
                  onSelect={() => {
                    onOpenChange(false);
                    onExportCurrentWatch();
                  }}
                  className="flex items-center justify-between gap-2 rounded-lg px-3 py-2 text-xs text-zinc-200"
                >
                  <span className="flex items-center gap-2.5">
                    <Download className="h-3.5 w-3.5 text-zinc-400" />
                    <span>Export “{selectedMission.title}” as Markdown</span>
                  </span>
                </Command.Item>
              )}

              <Command.Item
                value="channels baskets streams custom hls probe"
                onSelect={() => {
                  onOpenChange(false);
                  onOpenStreams();
                }}
                className="flex items-center justify-between gap-2 rounded-lg px-3 py-2 text-xs text-zinc-200"
              >
                <span className="flex items-center gap-2.5">
                  <Globe className="h-3.5 w-3.5 text-zinc-400" />
                  <span>Manage TV Channels & Baskets</span>
                </span>
              </Command.Item>

              <Command.Item
                value="settings api keys models openrouter deepgram soniox mcp server"
                onSelect={() => {
                  onOpenChange(false);
                  onOpenSettings();
                }}
                className="flex items-center justify-between gap-2 rounded-lg px-3 py-2 text-xs text-zinc-200"
              >
                <span className="flex items-center gap-2.5">
                  <Settings className="h-3.5 w-3.5 text-zinc-400" />
                  <span>Settings, Models & MCP Server</span>
                </span>
              </Command.Item>
            </Command.Group>

            {baskets.length > 0 && (
              <Command.Group heading="Switch Channel Basket">
                {baskets.slice(0, 6).map((b) => (
                  <Command.Item
                    key={b.id}
                    value={`basket ${b.name} ${b.description}`}
                    onSelect={() => {
                      onOpenChange(false);
                      onApplyBasket(b.id);
                    }}
                    className="flex items-center justify-between gap-2 rounded-lg px-3 py-2 text-xs text-zinc-200"
                  >
                    <span className="flex items-center gap-2.5 truncate">
                      <Layers className="h-3.5 w-3.5 shrink-0 text-zinc-400" />
                      <span className="truncate">{b.name}</span>
                    </span>
                    {b.is_active_basket && (
                      <span className="shrink-0 text-[11px] text-emerald-400">Active</span>
                    )}
                  </Command.Item>
                ))}
              </Command.Group>
            )}
          </Command.List>
        </Command>
      </div>
    </div>
  );
}
