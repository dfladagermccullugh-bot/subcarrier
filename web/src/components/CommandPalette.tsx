import { Command } from "cmdk";
import { Download, Globe, Layers, Pause, Play, Plus, Radio, Search, Settings, SlidersHorizontal, Sparkles, Waves } from "lucide-react";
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
  selectedMission,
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
  const run = (fn: () => void) => () => {
    onOpenChange(false);
    fn();
  };
  const itemCls = "flex items-center justify-between gap-4 rounded-lg px-4 py-2.5 type-meta text-[#1b2024]";

  return (
    <div
      className="fixed inset-0 z-50 flex items-start justify-center bg-[#1b2024]/30 px-4 pt-[12vh]"
      onClick={() => onOpenChange(false)}
    >
      <div
        style={{ boxShadow: "var(--shadow-overlay)" }}
        className="w-full max-w-xl overflow-hidden rounded-xl border border-[#e3e8ec] bg-white"
        onClick={(e) => e.stopPropagation()}
      >
        <Command label="Command Palette" shouldFilter={true}>
          <div className="flex items-center gap-3 border-b border-[#e3e8ec] px-4 py-4">
            <Search className="h-4 w-4 shrink-0 text-[#59636a]" aria-hidden="true" />
            <Command.Input
              autoFocus
              value={search}
              onValueChange={setSearch}
              placeholder="Jump to a Watch, search live TV, or run a command…"
              className="w-full bg-transparent type-body text-[#1b2024] placeholder-[#59636a] focus:outline-none"
            />
            <kbd className="rounded-md border border-[#e3e8ec] bg-[#f6f8f9] px-2 py-0.5 type-mono text-[#59636a]">ESC</kbd>
          </div>

          <Command.List className="max-h-[400px] overflow-y-auto p-2">
            <Command.Empty className="px-4 py-8 text-center type-meta text-[#59636a]">
              Press Enter to search or start watching “{trimmed}”.
            </Command.Empty>

            {trimmed.length > 1 && (
              <Command.Group heading="Direct Intent">
                <Command.Item value={`ask ${trimmed}`} onSelect={run(() => onAskChief(trimmed))} className={itemCls}>
                  <span className="flex items-center gap-3 truncate">
                    <Sparkles className="h-4 w-4 shrink-0 text-[#0b7c76]" />
                    <span className="truncate font-medium">Ask Analyst: “{trimmed}”</span>
                  </span>
                  <span className="shrink-0 text-[#59636a]">Answer</span>
                </Command.Item>
                <Command.Item value={`watch ${trimmed}`} onSelect={run(() => onCreateWatch(trimmed))} className={itemCls}>
                  <span className="flex items-center gap-3 truncate">
                    <Plus className="h-4 w-4 shrink-0 text-[#0b7c76]" />
                    <span className="truncate font-medium">Start New Watch: “{trimmed}”</span>
                  </span>
                  <span className="shrink-0 text-[#59636a]">Standing</span>
                </Command.Item>
                <Command.Item value={`search transcripts ${trimmed}`} onSelect={run(() => onSelectTranscriptsView(trimmed))} className={itemCls}>
                  <span className="flex items-center gap-3 truncate">
                    <Waves className="h-4 w-4 shrink-0 text-[#59636a]" />
                    <span className="truncate font-medium">Explore Trends for “{trimmed}”</span>
                  </span>
                  <span className="shrink-0 text-[#59636a]">Explore</span>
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
                      onSelect={run(() => onSelectWatch(m.id))}
                      className={itemCls}
                    >
                      <span className="flex items-center gap-3 truncate">
                        <span className="h-2 w-2 shrink-0 rounded-full" style={{ backgroundColor: reg.dotColor }} />
                        <span className="truncate font-semibold">{m.title}</span>
                      </span>
                      <span className="shrink-0 type-mono text-[#59636a]">
                        {reg.shortLabel} · {m.hit_count}
                      </span>
                    </Command.Item>
                  );
                })}
              </Command.Group>
            )}

            {!!discovery?.spotted_on_air?.length && (
              <Command.Group heading="Spotted on Air Recently">
                {discovery.spotted_on_air.map((sp) => (
                  <Command.Item key={sp.topic} value={`spotted ${sp.topic} ${sp.channels.join(" ")}`} onSelect={run(() => onCreateWatch(sp.prompt))} className={itemCls}>
                    <span className="flex items-center gap-3 truncate">
                      <Radio className="h-4 w-4 shrink-0 text-[#0b7c76]" />
                      <span className="truncate font-medium">Watch “{sp.topic}”</span>
                    </span>
                    <span className="shrink-0 type-mono text-[#59636a]">
                      {sp.mentions} · {sp.channels[0]}
                    </span>
                  </Command.Item>
                ))}
              </Command.Group>
            )}

            <Command.Group heading="Workspace & Controls">
              <Command.Item value="toggle live streams listening start stop ingestion" onSelect={run(onToggleIngestion)} className={itemCls}>
                <span className="flex items-center gap-3">
                  {status?.ingestion_running ? (
                    <Pause className="h-4 w-4 text-[#b45309]" />
                  ) : (
                    <Play className="h-4 w-4 translate-x-[1px] text-[#0b7c76]" />
                  )}
                  <span>{status?.ingestion_running ? "Pause Live TV Listening" : "Start Live TV Listening"}</span>
                </span>
                <span className="type-mono text-[#59636a]">{status?.active_channels_count ?? 0} ch</span>
              </Command.Item>
              <Command.Item value="toggle technical inspector math rules anchors mcp" onSelect={run(onToggleInspector)} className={itemCls}>
                <span className="flex items-center gap-3">
                  <SlidersHorizontal className="h-4 w-4 text-[#59636a]" />
                  <span>{inspectorOpen ? "Hide Technical Inspector" : "Open Technical Inspector"}</span>
                </span>
                <kbd className="type-mono text-[#59636a]">⌘I</kbd>
              </Command.Item>
              <Command.Item value="browse all live transcripts search raw firehose" onSelect={run(() => onSelectTranscriptsView())} className={itemCls}>
                <span className="flex items-center gap-3">
                  <Waves className="h-4 w-4 text-[#59636a]" />
                  <span>Open Explore Signal Comparison</span>
                </span>
              </Command.Item>
              {selectedMission && (
                <Command.Item value={`export markdown dossier ${selectedMission.title}`} onSelect={run(onExportCurrentWatch)} className={itemCls}>
                  <span className="flex items-center gap-3">
                    <Download className="h-4 w-4 text-[#59636a]" />
                    <span>Export “{selectedMission.title}” Dossier</span>
                  </span>
                </Command.Item>
              )}
              <Command.Item value="channels baskets streams custom hls probe" onSelect={run(onOpenStreams)} className={itemCls}>
                <span className="flex items-center gap-3">
                  <Globe className="h-4 w-4 text-[#59636a]" />
                  <span>Manage TV Channels & Buckets</span>
                </span>
              </Command.Item>
              <Command.Item value="settings api keys models openrouter deepgram soniox mcp server" onSelect={run(onOpenSettings)} className={itemCls}>
                <span className="flex items-center gap-3">
                  <Settings className="h-4 w-4 text-[#59636a]" />
                  <span>Settings, Models & MCP Server</span>
                </span>
              </Command.Item>
            </Command.Group>

            {baskets.length > 0 && (
              <Command.Group heading="Switch Channel Bucket">
                {baskets.slice(0, 6).map((b) => (
                  <Command.Item key={b.id} value={`basket ${b.name} ${b.description}`} onSelect={run(() => onApplyBasket(b.id))} className={itemCls}>
                    <span className="flex items-center gap-3 truncate">
                      <Layers className="h-4 w-4 shrink-0 text-[#59636a]" />
                      <span className="truncate">{b.name}</span>
                    </span>
                    {b.is_active_basket && <span className="shrink-0 font-semibold text-[#0b7c76]">Active</span>}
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
