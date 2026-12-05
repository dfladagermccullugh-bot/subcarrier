import { Tabs } from "@base-ui/react/tabs";
import { Check, Copy, Plus, RefreshCw, Send, Sparkles, Trash2, X } from "lucide-react";
import { useEffect, useState } from "react";
import { Streamdown } from "streamdown";
import { api } from "../api";
import type { ChatMessage, McpInfoResponse, MissionItem, SystemStatus, ToolEvent } from "../types";
import { formatTimeAgo } from "../utils/format";
import { AgentTrace, StanceBalanceBar } from "./SignalWidgets";
import { BaselineSparkline } from "./SmoothTrendCurve";
import { Button, EmptyState } from "./ui";

export type InspectorTabId = "signal" | "harness" | "thread" | "mcp";

export function TechnicalInspector({
  activeTab,
  onTabChange,
  mission,
  status,
  messages,
  mcpInfo,
  agentBusy,
  liveToolSteps = [],
  onMissionUpdated,
  onMissionDeleted,
  onSendChat,
  onClearChat,
  onClose,
}: {
  activeTab: InspectorTabId;
  onTabChange: (tab: InspectorTabId) => void;
  mission: MissionItem | null;
  status: SystemStatus | null;
  messages: ChatMessage[];
  mcpInfo: McpInfoResponse | null;
  agentBusy: boolean;
  liveToolSteps?: ToolEvent[];
  onMissionUpdated: (updated: MissionItem) => void;
  onMissionDeleted: (id: string) => void;
  onSendChat: (text: string) => void;
  onClearChat: () => void;
  onClose: () => void;
}) {
  const [draft, setDraft] = useState({ title: "", objective: "", keywords: [] as string[], exemplars: "", countries: "", languages: "" });
  const [newKeyword, setNewKeyword] = useState("");
  const [savingHarness, setSavingHarness] = useState(false);
  const [recompiling, setRecompiling] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [threadInput, setThreadInput] = useState("");
  const [copiedKey, setCopiedKey] = useState<string | null>(null);

  useEffect(() => {
    setConfirmDelete(false);
    if (mission) {
      setDraft({
        title: mission.title,
        objective: mission.objective_prompt,
        keywords: mission.bm25_keywords || [],
        exemplars: (mission.exemplar_phrases || []).join("\n\n"),
        countries: (mission.channel_scope?.countries || []).join(", "),
        languages: (mission.channel_scope?.languages || []).join(", "),
      });
    }
  }, [mission?.id, mission?.updated_at]);

  const addKw = () => {
    const c = newKeyword.trim();
    if (c && !draft.keywords.includes(c)) setDraft((d) => ({ ...d, keywords: [...d.keywords, c] }));
    setNewKeyword("");
  };
  const copySnippet = (k: string, t: string) => {
    navigator.clipboard.writeText(t);
    setCopiedKey(k);
    setTimeout(() => setCopiedKey(null), 1800);
  };

  const b = mission?.baseline;
  const inputCls =
    "w-full rounded-lg border border-[#c5ced4] bg-white px-3 py-2 type-meta text-[#1b2024] placeholder-[#59636a]";

  return (
    <aside className="flex h-full flex-col border-l border-[#e3e8ec] bg-[#f6f8f9] text-[#1b2024]">
      <Tabs.Root value={activeTab} onValueChange={(v) => onTabChange(v as InspectorTabId)} className="flex h-full flex-col">
        <div className="flex h-16 shrink-0 items-center justify-between border-b border-[#e3e8ec] bg-white px-4">
          <Tabs.List className="flex items-center gap-1 rounded-lg border border-[#e3e8ec] bg-[#f6f8f9] p-1">
            {([
              ["signal", "Signal"],
              ["harness", "Harness"],
              ["thread", "Thread"],
              ["mcp", "MCP"],
            ] as const).map(([id, lbl]) => (
              <Tabs.Tab
                key={id}
                value={id}
                className="pressable h-8 rounded-md px-3 type-meta text-[#59636a] data-[active]:border data-[active]:border-[#e3e8ec] data-[active]:bg-white data-[active]:font-semibold data-[active]:text-[#1b2024] hover:text-[#1b2024] cursor-pointer"
              >
                {lbl}
              </Tabs.Tab>
            ))}
          </Tabs.List>
          <Button variant="ghost" size="icon" onClick={onClose} title="Close Inspector (⌘I)" aria-label="Close Inspector">
            <X className="h-4 w-4" />
          </Button>
        </div>

        {/* Signal Tab */}
        <Tabs.Panel value="signal" className="flex-1 overflow-y-auto p-6 space-y-8 outline-none">
          {!mission ? (
            <EmptyState
              title="No Watch selected"
              description="Open any Watch to inspect its 24-hour EWMA baseline, story velocity, and live STT telemetry."
            />
          ) : (
            <>
              <div className="space-y-4">
                <div className="flex items-center justify-between type-meta">
                  <span className="font-semibold text-[#1b2024]">12h Airtime vs. 24h EWMA</span>
                  <span className="type-mono text-[#59636a]">{b?.window_mode === "live_1h" ? "Live 1h" : "Last Active 1h"}</span>
                </div>
                <div className="rounded-lg border border-[#e3e8ec] bg-white p-4">
                  <BaselineSparkline baseline={b} size="lg" />
                </div>
              </div>

              {b && (
                <>
                  <div className="grid grid-cols-2 gap-4 border-y border-[#e3e8ec] py-6">
                    {[
                      ["Airtime (1h)", `${b.share_1h_pct}%`, `24h base: ${b.share_baseline_pct}%`],
                      ["Fold / Z-Score", `${b.fold_change}× (${b.z_score >= 0 ? "+" : ""}${b.z_score}σ)`, `Δ ${b.share_delta_pct >= 0 ? "+" : ""}${b.share_delta_pct} pts`],
                      ["Tone Shift", `JS ${b.tone_js_divergence}`, `${b.critical_shift_pct >= 0 ? "+" : ""}${b.critical_shift_pct}% critical`],
                      ["Network Spread", `${b.unique_channels_1h} ch · ${b.unique_countries_1h} cty`, `${b.hits_1h} / ${b.pulses_1h} clips`],
                    ].map(([lbl, main, sub]) => (
                      <div key={lbl} className="space-y-1">
                        <div className="type-meta text-[#59636a]">{lbl}</div>
                        <div className="type-mono font-semibold text-[#1b2024]">{main}</div>
                        <div className="type-mono text-[#59636a]">{sub}</div>
                      </div>
                    ))}
                  </div>
                  <StanceBalanceBar
                    supportive={b.poles_1h.supportive}
                    neutral={b.poles_1h.neutral}
                    critical={b.poles_1h.critical}
                    netScore={mission.surface?.net_stance_score ?? 0}
                  />
                </>
              )}

              {!!mission.clusters?.length && (
                <div className="space-y-4 border-t border-[#e3e8ec] pt-6">
                  <div className="type-meta font-semibold text-[#1b2024]">Cluster Velocity & Novelty</div>
                  <div className="divide-y divide-[#e3e8ec] border-y border-[#e3e8ec]">
                    {mission.clusters.map((cl) => (
                      <div key={cl.id} className="py-3 space-y-1">
                        <div className="flex items-center justify-between gap-2">
                          <span className="truncate type-meta font-semibold text-[#1b2024]">{cl.cluster_title}</span>
                          <span className="shrink-0 type-mono text-[#b45309]">v={cl.velocity_score}</span>
                        </div>
                        <div className="flex items-center justify-between type-mono text-[#59636a]">
                          <span className="truncate">1st: {cl.first_seen_channel_name}</span>
                          <span>nov={cl.novelty_score ?? 1.0}</span>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {status && (
                <div className="border-t border-[#e3e8ec] pt-6 space-y-2 type-meta text-[#59636a]">
                  <div className="font-semibold text-[#1b2024]">Engine & STT Telemetry</div>
                  <div>
                    Chief: <span className="type-mono text-[#1b2024]">{status.chief_model}</span>
                  </div>
                  <div>
                    Triage: <span className="type-mono text-[#1b2024]">{status.triage_model}</span>
                  </div>
                  <div>
                    STT Order: <span className="type-mono text-[#1b2024]">{status.asr.configured_order.join(" → ") || "none"}</span>
                  </div>
                  {!!status.asr.scoreboard?.length && (
                    <div className="pt-2 space-y-2 border-t border-[#e3e8ec]">
                      <div className="font-semibold text-[#1b2024]">Live STT Scoreboard</div>
                      {status.asr.scoreboard.slice(0, 4).map((row) => (
                        <div key={row.provider} className="flex items-center justify-between type-mono">
                          <span className={row.healthy ? "text-[#1b2024] font-semibold" : "text-[#b45309] font-semibold"}>{row.provider}</span>
                          <span className="text-[#59636a]">
                            Q={row.quality_score} · {row.ok}/{row.calls}
                            {row.p95_ms !== null ? ` · ${Math.round(row.p95_ms)}ms` : ""}
                          </span>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </>
          )}
        </Tabs.Panel>

        {/* Harness Tab */}
        <Tabs.Panel value="harness" className="flex-1 overflow-y-auto p-6 space-y-6 outline-none">
          {!mission ? (
            <EmptyState
              title="No Watch selected"
              description="Select a Watch to tune its Gate-2 directive, Gate-1 lexical anchors, semantic exemplars, or channel scope."
            />
          ) : (
            <>
              <div className="space-y-2">
                <label className="block type-meta font-semibold text-[#1b2024]">Watch Title</label>
                <input value={draft.title} onChange={(e) => setDraft((d) => ({ ...d, title: e.target.value }))} className={inputCls} />
              </div>

              <div className="space-y-2">
                <div className="flex items-center justify-between gap-2">
                  <label className="type-meta font-semibold text-[#1b2024]">Standing Directive</label>
                  <button
                    type="button"
                    disabled={recompiling}
                    onClick={async () => {
                      setRecompiling(true);
                      try {
                        onMissionUpdated(await api.recompileMission(mission.id, draft.objective.trim() || mission.objective_prompt, 90));
                      } finally {
                        setRecompiling(false);
                      }
                    }}
                    className="pressable inline-flex items-center gap-1 type-meta font-semibold text-[#0b7c76] hover:text-[#086560] disabled:opacity-50 cursor-pointer"
                  >
                    <RefreshCw className={`h-3.5 w-3.5 ${recompiling ? "animate-spin" : ""}`} aria-hidden="true" />
                    <span>Recompile</span>
                  </button>
                </div>
                <textarea rows={4} value={draft.objective} onChange={(e) => setDraft((d) => ({ ...d, objective: e.target.value }))} className={inputCls} />
              </div>

              <div className="grid grid-cols-2 gap-4">
                <div className="space-y-2">
                  <label className="block type-meta text-[#59636a]">Countries</label>
                  <input value={draft.countries} onChange={(e) => setDraft((d) => ({ ...d, countries: e.target.value }))} placeholder="All (e.g. US, GB)" className={`${inputCls} type-mono`} />
                </div>
                <div className="space-y-2">
                  <label className="block type-meta text-[#59636a]">Languages</label>
                  <input value={draft.languages} onChange={(e) => setDraft((d) => ({ ...d, languages: e.target.value }))} placeholder="All + translated" className={`${inputCls} type-mono`} />
                </div>
              </div>

              <div className="space-y-2">
                <label className="block type-meta font-semibold text-[#1b2024]">Gate-1 Lexical Anchors ({draft.keywords.length})</label>
                <div className="flex gap-2">
                  <input
                    value={newKeyword}
                    onChange={(e) => setNewKeyword(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter") {
                        e.preventDefault();
                        addKw();
                      }
                    }}
                    placeholder="Add keyword or phrase…"
                    className={inputCls}
                  />
                  <Button variant="secondary" onClick={addKw} aria-label="Add anchor">
                    <Plus className="h-4 w-4" />
                  </Button>
                </div>
                <div className="flex flex-wrap gap-2 max-h-40 overflow-y-auto pt-2">
                  {draft.keywords.map((kw) => (
                    <span key={kw} className="inline-flex items-center gap-1.5 rounded-md border border-[#e3e8ec] bg-white px-2 py-1 type-mono text-[#1b2024]">
                      <span>{kw}</span>
                      <button
                        type="button"
                        aria-label={`Remove ${kw}`}
                        onClick={() => setDraft((d) => ({ ...d, keywords: d.keywords.filter((x) => x !== kw) }))}
                        className="text-[#59636a] hover:text-[#1b2024] cursor-pointer"
                      >
                        <X className="h-3 w-3" />
                      </button>
                    </span>
                  ))}
                </div>
              </div>

              <div className="space-y-2">
                <label className="block type-meta font-semibold text-[#1b2024]">Semantic Exemplars (one per line)</label>
                <textarea rows={4} value={draft.exemplars} onChange={(e) => setDraft((d) => ({ ...d, exemplars: e.target.value }))} className={inputCls} />
              </div>

              <Button
                variant="primary"
                className="w-full"
                disabled={savingHarness}
                onClick={async () => {
                  setSavingHarness(true);
                  try {
                    const countries = draft.countries.split(",").map((s) => s.trim().toUpperCase()).filter(Boolean);
                    const languages = draft.languages.split(",").map((s) => s.trim().toLowerCase()).filter(Boolean);
                    const sc: Record<string, unknown> = { ...(mission.channel_scope || {}) };
                    if (countries.length) sc.countries = countries;
                    else delete sc.countries;
                    if (languages.length) sc.languages = languages;
                    else delete sc.languages;
                    onMissionUpdated(
                      await api.updateMission(mission.id, {
                        title: draft.title.trim() || mission.title,
                        objective_prompt: draft.objective.trim() || mission.objective_prompt,
                        channel_scope: sc,
                        bm25_keywords: draft.keywords,
                        exemplar_phrases: draft.exemplars.split(/\n{2,}|\r?\n/).map((s) => s.trim()).filter(Boolean),
                        rescan_minutes: 60,
                      })
                    );
                  } finally {
                    setSavingHarness(false);
                  }
                }}
              >
                {savingHarness ? "Saving & Re-Embedding…" : "Save Harness & Rescan 60m"}
              </Button>

              <div className="border-t border-[#e3e8ec] pt-4">
                {!confirmDelete ? (
                  <button
                    type="button"
                    onClick={() => setConfirmDelete(true)}
                    className="pressable inline-flex items-center gap-2 type-meta font-medium text-[#b91c1c] hover:underline cursor-pointer"
                  >
                    <Trash2 className="h-4 w-4" aria-hidden="true" />
                    <span>Delete this Watch</span>
                  </button>
                ) : (
                  <div className="flex items-center justify-between rounded-lg border border-[#b91c1c] bg-white p-3 type-meta">
                    <span className="font-semibold text-[#b91c1c]">Delete permanently?</span>
                    <div className="flex items-center gap-2">
                      <Button variant="ghost" size="sm" onClick={() => setConfirmDelete(false)}>
                        Cancel
                      </Button>
                      <Button
                        variant="danger"
                        size="sm"
                        onClick={async () => {
                          await api.deleteMission(mission.id);
                          onMissionDeleted(mission.id);
                        }}
                      >
                        Delete
                      </Button>
                    </div>
                  </div>
                )}
              </div>
            </>
          )}
        </Tabs.Panel>

        {/* Thread Tab */}
        <Tabs.Panel value="thread" className="flex flex-1 flex-col overflow-hidden outline-none">
          <div className="flex items-center justify-between border-b border-[#e3e8ec] px-6 py-3 type-meta text-[#59636a]">
            <span>Chief Analyst History</span>
            {messages.length > 0 && (
              <button type="button" onClick={onClearChat} className="pressable hover:text-[#1b2024] cursor-pointer">
                Clear
              </button>
            )}
          </div>
          <div className="flex-1 overflow-y-auto p-6 space-y-4">
            {messages.length === 0 ? (
              <div className="py-12 text-center space-y-2">
                <Sparkles className="mx-auto h-5 w-5 text-[#0b7c76]" aria-hidden="true" />
                <p className="type-meta text-[#59636a]">Questions asked to the Chief Analyst appear here with full tool traces.</p>
              </div>
            ) : (
              messages.map((m) => (
                <div
                  key={m.id}
                  className={`rounded-lg p-4 space-y-2 ${
                    m.role === "user"
                      ? "bg-[#e8f8f7] text-[#1b2024] ml-6"
                      : "border border-[#e3e8ec] bg-white text-[#40494f] mr-4"
                  }`}
                >
                  {!!m.metadata?.tool_events?.length && <AgentTrace events={m.metadata.tool_events} />}
                  <div className="editorial-prose">
                    <Streamdown mode="static" controls={false}>
                      {m.content}
                    </Streamdown>
                  </div>
                  <div className="type-mono text-[#59636a]">
                    {m.role === "user" ? "You" : "Chief Analyst"} · {formatTimeAgo(m.created_at)}
                  </div>
                </div>
              ))
            )}
            {agentBusy && liveToolSteps.length > 0 && <AgentTrace liveSteps={liveToolSteps} />}
          </div>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              if (!threadInput.trim() || agentBusy) return;
              const t = threadInput.trim();
              setThreadInput("");
              onSendChat(t);
            }}
            className="border-t border-[#e3e8ec] bg-white p-4"
          >
            <div className="flex items-center gap-2 rounded-lg border border-[#c5ced4] bg-white px-3 py-2">
              <input
                value={threadInput}
                onChange={(e) => setThreadInput(e.target.value)}
                placeholder="Ask Chief Analyst…"
                className="w-full bg-transparent type-meta text-[#1b2024] placeholder-[#59636a] focus:outline-none"
              />
              <Button type="submit" variant="primary" size="icon" disabled={agentBusy || !threadInput.trim()} aria-label="Send message">
                <Send className="h-4 w-4" />
              </Button>
            </div>
          </form>
        </Tabs.Panel>

        {/* MCP Tab */}
        <Tabs.Panel value="mcp" className="flex-1 overflow-y-auto p-6 space-y-6 outline-none">
          <div className="space-y-2">
            <h3 className="type-body font-semibold text-[#1b2024]">Model Context Protocol (MCP v2)</h3>
            <p className="type-meta text-[#59636a]">
              Connect Subcarrier’s live Watches, transcripts, ASR scoreboard, and Channel Buckets directly to OpenCode, Claude Desktop, or Cursor.
            </p>
          </div>
          {mcpInfo && (
            <>
              {([
                ["http", "Streamable HTTP Config", mcpInfo.client_configs.streamable_http],
                ["stdio", "Local stdio Config", mcpInfo.client_configs.stdio],
              ] as const).map(([key, label, cfg]) => (
                <div key={key} className="space-y-2">
                  <div className="flex items-center justify-between type-meta">
                    <span className="font-semibold text-[#1b2024]">{label}</span>
                    <button
                      type="button"
                      onClick={() => copySnippet(key, JSON.stringify(cfg, null, 2))}
                      className="pressable inline-flex items-center gap-1 font-semibold text-[#0b7c76] hover:text-[#086560] cursor-pointer"
                    >
                      {copiedKey === key ? (
                        <>
                          <Check className="h-3.5 w-3.5" />
                          <span>Copied</span>
                        </>
                      ) : (
                        <>
                          <Copy className="h-3.5 w-3.5" />
                          <span>Copy JSON</span>
                        </>
                      )}
                    </button>
                  </div>
                  <pre className="overflow-x-auto rounded-lg border border-[#e3e8ec] bg-white p-4 type-mono text-[#1b2024]">
                    {JSON.stringify(cfg, null, 2)}
                  </pre>
                </div>
              ))}
              <div className="space-y-3 border-t border-[#e3e8ec] pt-6">
                <div className="type-meta font-semibold text-[#1b2024]">Exposed MCP Tools ({mcpInfo.tools.length})</div>
                <div className="divide-y divide-[#e3e8ec] border-y border-[#e3e8ec]">
                  {mcpInfo.tools.map((t) => (
                    <div key={t.name} className="py-3 space-y-1">
                      <div className="type-mono font-semibold text-[#0b7c76]">{t.name}</div>
                      <div className="type-meta text-[#59636a]">{t.summary}</div>
                    </div>
                  ))}
                </div>
              </div>
            </>
          )}
        </Tabs.Panel>
      </Tabs.Root>
    </aside>
  );
}
