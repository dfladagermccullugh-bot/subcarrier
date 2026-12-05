import { Tabs } from "@base-ui/react/tabs";
import { Check, Copy, Flame, Plus, RefreshCw, Send, Sparkles, Trash2, X } from "lucide-react";
import { useEffect, useState } from "react";
import { Streamdown } from "streamdown";
import { api } from "../api";
import type { ChatMessage, McpInfoResponse, MissionItem, SystemStatus } from "../types";
import { formatTimeAgo } from "../utils/format";
import { AgentTrace } from "./SignalWidgets";
import { BaselineSparkline } from "./SmoothTrendCurve";

export type InspectorTabId = "signal" | "harness" | "thread" | "mcp";

export function TechnicalInspector({
  activeTab, onTabChange, mission, status, messages, mcpInfo, agentBusy,
  onMissionUpdated, onMissionDeleted, onSendChat, onClearChat, onClose,
}: {
  activeTab: InspectorTabId; onTabChange: (tab: InspectorTabId) => void;
  mission: MissionItem | null; status: SystemStatus | null; messages: ChatMessage[];
  mcpInfo: McpInfoResponse | null; agentBusy: boolean;
  onMissionUpdated: (updated: MissionItem) => void; onMissionDeleted: (id: string) => void;
  onSendChat: (text: string) => void; onClearChat: () => void; onClose: () => void;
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
        title: mission.title, objective: mission.objective_prompt, keywords: mission.bm25_keywords || [],
        exemplars: (mission.exemplar_phrases || []).join("\n\n"),
        countries: (mission.channel_scope?.countries || []).join(", "),
        languages: (mission.channel_scope?.languages || []).join(", "),
      });
    }
  }, [mission?.id, mission?.updated_at]);

  const addKw = () => { const c = newKeyword.trim(); if (c && !draft.keywords.includes(c)) setDraft((d) => ({ ...d, keywords: [...d.keywords, c] })); setNewKeyword(""); };
  const copySnippet = (k: string, t: string) => { navigator.clipboard.writeText(t); setCopiedKey(k); setTimeout(() => setCopiedKey(null), 1800); };
  const b = mission?.baseline;
  const totalPoles = b ? Math.max(1, b.poles_1h.critical + b.poles_1h.neutral + b.poles_1h.supportive) : 1;

  return (
    <aside className="flex h-full flex-col border-l border-white/[0.06] bg-[#121217] text-zinc-200">
      <Tabs.Root value={activeTab} onValueChange={(v) => onTabChange(v as InspectorTabId)} className="flex h-full flex-col">
        <div className="flex h-12 shrink-0 items-center justify-between border-b border-white/[0.06] px-3">
          <Tabs.List className="flex items-center gap-1 rounded-lg bg-white/[0.03] p-1">
            {([["signal", "Signal"], ["harness", "Harness"], ["thread", "Thread"], ["mcp", "MCP"]] as const).map(([id, lbl]) => (
              <Tabs.Tab key={id} value={id} className="rounded-md px-2.5 py-1 text-xs font-medium text-zinc-400 transition data-[active]:bg-white/[0.11] data-[active]:text-white hover:text-zinc-200">{lbl}</Tabs.Tab>
            ))}
          </Tabs.List>
          <button type="button" onClick={onClose} title="Close Inspector (⌘I)" className="rounded-md p-1.5 text-zinc-500 transition hover:bg-white/[0.06] hover:text-zinc-200"><X className="h-4 w-4" /></button>
        </div>

        <Tabs.Panel value="signal" className="flex-1 overflow-y-auto p-4 space-y-5 outline-none">
          {!mission ? <p className="py-8 text-center text-xs text-zinc-500">Select a Watch on the left to inspect its 24-hour baseline math and story velocity.</p> : (
            <>
              <div className="space-y-2">
                <div className="flex items-center justify-between text-xs"><span className="font-medium text-zinc-200">12-Hour Airtime Share vs. 24h EWM</span><span className="font-mono text-[11px] text-zinc-500">{b?.window_mode === "live_1h" ? "Live 1h" : "Last Active 1h"}</span></div>
                <div className="rounded-xl border border-white/[0.07] bg-black/25 p-3"><BaselineSparkline baseline={b} size="lg" /></div>
              </div>
              {b && (
                <>
                  <div className="grid grid-cols-2 gap-2.5">
                    {[
                      ["Airtime Share (1h)", `${b.share_1h_pct}%`, `24h base: ${b.share_baseline_pct}%`],
                      ["Fold / Z-Score", `${b.fold_change}× (${b.z_score >= 0 ? "+" : ""}${b.z_score}σ)`, `Δ ${b.share_delta_pct >= 0 ? "+" : ""}${b.share_delta_pct} pts`],
                      ["Tone Divergence", `JS ${b.tone_js_divergence}`, `${b.critical_shift_pct >= 0 ? "+" : ""}${b.critical_shift_pct}% critical shift`],
                      ["Outlet Spread (1h)", `${b.unique_channels_1h} ch · ${b.unique_countries_1h} cty`, `${b.hits_1h} / ${b.pulses_1h} clips`],
                    ].map(([lbl, main, sub]) => (
                      <div key={lbl} className="rounded-xl border border-white/[0.06] bg-white/[0.02] p-3">
                        <div className="text-[11px] text-zinc-500">{lbl}</div>
                        <div className="mt-1 font-mono text-sm font-semibold text-white">{main}</div>
                        <div className="mt-0.5 font-mono text-[11px] text-zinc-500">{sub}</div>
                      </div>
                    ))}
                  </div>
                  <div className="space-y-2">
                    <div className="flex items-center justify-between text-xs"><span className="font-medium text-zinc-300">1-Hour Stance Polarity</span><span className="text-[11px] text-zinc-500">{b.hits_1h} mentions</span></div>
                    <div className="flex h-2 overflow-hidden rounded-full bg-white/[0.06]">
                      <div style={{ width: `${(b.poles_1h.critical / totalPoles) * 100}%` }} className="bg-amber-400/85" />
                      <div style={{ width: `${(b.poles_1h.neutral / totalPoles) * 100}%` }} className="bg-zinc-500" />
                      <div style={{ width: `${(b.poles_1h.supportive / totalPoles) * 100}%` }} className="bg-emerald-400/85" />
                    </div>
                    <div className="flex justify-between text-[11px] text-zinc-500"><span>Critical ({b.poles_1h.critical})</span><span>Neutral ({b.poles_1h.neutral})</span><span>Supportive ({b.poles_1h.supportive})</span></div>
                  </div>
                </>
              )}
              {!!mission.clusters?.length && (
                <div className="space-y-2 border-t border-white/[0.06] pt-4">
                  <div className="text-xs font-medium text-zinc-300">Cluster Velocity & Novelty Scores</div>
                  <div className="space-y-2">
                    {mission.clusters.map((cl) => (
                      <div key={cl.id} className="rounded-xl border border-white/[0.06] bg-white/[0.02] p-2.5 text-xs space-y-1">
                        <div className="flex items-center justify-between gap-2"><span className="truncate font-medium text-zinc-200">{cl.cluster_title}</span><span className="inline-flex shrink-0 items-center gap-1 font-mono text-[11px] text-amber-300"><Flame className="h-3 w-3" />v={cl.velocity_score}</span></div>
                        <div className="flex items-center justify-between font-mono text-[11px] text-zinc-500"><span>1st: {cl.first_seen_channel_name}</span><span>nov={cl.novelty_score ?? 1.0}</span></div>
                      </div>
                    ))}
                  </div>
                </div>
              )}
              {status && (
                <div className="border-t border-white/[0.06] pt-3 space-y-1 text-[11px] text-zinc-500">
                  <div>Chief: <span className="font-mono text-zinc-400">{status.chief_model}</span></div>
                  <div>Triage: <span className="font-mono text-zinc-400">{status.triage_model}</span></div>
                  <div>STT Order: <span className="font-mono text-zinc-400">{status.asr.configured_order.join(" → ") || "none"}</span></div>
                  {!!status.asr.scoreboard?.length && (
                    <div className="pt-1.5 space-y-1">
                      <div className="text-[11px] font-medium text-zinc-400">Live STT Telemetry</div>
                      {status.asr.scoreboard.slice(0, 4).map((row) => (
                        <div key={row.provider} className="flex items-center justify-between font-mono text-[10px] text-zinc-400">
                          <span className={row.healthy ? "text-zinc-300" : "text-amber-300"}>{row.provider}</span>
                          <span>Q={row.quality_score} · {row.ok}/{row.calls}{row.p95_ms !== null ? ` · p95 ${Math.round(row.p95_ms)}ms` : ""}</span>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </>
          )}
        </Tabs.Panel>

        <Tabs.Panel value="harness" className="flex-1 overflow-y-auto p-4 space-y-4 outline-none">
          {!mission ? <p className="py-8 text-center text-xs text-zinc-500">Select a Watch to customize its prompt, lexical anchors, semantic exemplars, and channel scope.</p> : (
            <>
              <div className="space-y-1.5">
                <label className="block text-[11px] font-medium text-zinc-400">Watch Title</label>
                <input value={draft.title} onChange={(e) => setDraft((d) => ({ ...d, title: e.target.value }))} className="w-full rounded-lg border border-white/[0.09] bg-black/30 px-3 py-1.5 text-xs text-white focus:border-emerald-400/50 focus:outline-none" />
              </div>
              <div className="space-y-1.5">
                <div className="flex items-center justify-between">
                  <label className="text-[11px] font-medium text-zinc-400">Standing Directive (Gate-2 Triage Prompt)</label>
                  <button type="button" disabled={recompiling} onClick={async () => { setRecompiling(true); try { onMissionUpdated(await api.recompileMission(mission.id, draft.objective.trim() || mission.objective_prompt, 90)); } finally { setRecompiling(false); } }} className="inline-flex items-center gap-1 text-[11px] text-emerald-400 hover:text-emerald-300 disabled:opacity-50">
                    <RefreshCw className={`h-3 w-3 ${recompiling ? "animate-spin" : ""}`} /><span>Recompile with AI</span>
                  </button>
                </div>
                <textarea rows={4} value={draft.objective} onChange={(e) => setDraft((d) => ({ ...d, objective: e.target.value }))} className="w-full rounded-lg border border-white/[0.09] bg-black/30 p-2.5 text-xs leading-relaxed text-zinc-200 focus:border-emerald-400/50 focus:outline-none" />
              </div>
              <div className="grid grid-cols-2 gap-2">
                <div className="space-y-1"><label className="block text-[11px] text-zinc-400">Countries (blank = all)</label><input value={draft.countries} onChange={(e) => setDraft((d) => ({ ...d, countries: e.target.value }))} placeholder="e.g. US, GB, QA" className="w-full rounded-lg border border-white/[0.09] bg-black/30 px-2.5 py-1.5 font-mono text-xs text-zinc-200" /></div>
                <div className="space-y-1"><label className="block text-[11px] text-zinc-400">Languages (blank = all)</label><input value={draft.languages} onChange={(e) => setDraft((d) => ({ ...d, languages: e.target.value }))} placeholder="All + translated" className="w-full rounded-lg border border-white/[0.09] bg-black/30 px-2.5 py-1.5 font-mono text-xs text-zinc-200" /></div>
              </div>
              <div className="space-y-2">
                <label className="block text-[11px] font-medium text-zinc-400">Gate-1 Lexical Anchors ({draft.keywords.length})</label>
                <div className="flex gap-1.5">
                  <input value={newKeyword} onChange={(e) => setNewKeyword(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); addKw(); } }} placeholder="Add keyword or phrase…" className="flex-1 rounded-lg border border-white/[0.09] bg-black/30 px-2.5 py-1 text-xs text-white" />
                  <button type="button" onClick={addKw} className="rounded-lg border border-white/[0.09] bg-white/[0.05] px-2.5 py-1 text-xs text-zinc-200 hover:bg-white/[0.1]"><Plus className="h-3.5 w-3.5" /></button>
                </div>
                <div className="flex flex-wrap gap-1.5 max-h-36 overflow-y-auto pt-1">
                  {draft.keywords.map((kw) => (
                    <span key={kw} className="inline-flex items-center gap-1 rounded-md border border-white/[0.08] bg-white/[0.04] px-2 py-0.5 font-mono text-[11px] text-zinc-300">
                      {kw}<button type="button" onClick={() => setDraft((d) => ({ ...d, keywords: d.keywords.filter((x) => x !== kw) }))} className="text-zinc-500 hover:text-white"><X className="h-2.5 w-2.5" /></button>
                    </span>
                  ))}
                </div>
              </div>
              <div className="space-y-1.5">
                <label className="block text-[11px] font-medium text-zinc-400">Semantic Exemplars (one per line · re-embedded on save)</label>
                <textarea rows={4} value={draft.exemplars} onChange={(e) => setDraft((d) => ({ ...d, exemplars: e.target.value }))} className="w-full rounded-lg border border-white/[0.09] bg-black/30 p-2.5 text-[11px] leading-relaxed text-zinc-300" />
              </div>
              <button type="button" disabled={savingHarness} onClick={async () => {
                setSavingHarness(true);
                try {
                  const countries = draft.countries.split(",").map((s) => s.trim().toUpperCase()).filter(Boolean);
                  const languages = draft.languages.split(",").map((s) => s.trim().toLowerCase()).filter(Boolean);
                  const sc: Record<string, unknown> = { ...(mission.channel_scope || {}) };
                  if (countries.length) sc.countries = countries; else delete sc.countries;
                  if (languages.length) sc.languages = languages; else delete sc.languages;
                  onMissionUpdated(await api.updateMission(mission.id, { title: draft.title.trim() || mission.title, objective_prompt: draft.objective.trim() || mission.objective_prompt, channel_scope: sc, bm25_keywords: draft.keywords, exemplar_phrases: draft.exemplars.split(/\n{2,}|\r?\n/).map((s) => s.trim()).filter(Boolean), rescan_minutes: 60 }));
                } finally { setSavingHarness(false); }
              }} className="w-full rounded-lg bg-emerald-500 py-2 text-xs font-semibold text-zinc-950 transition hover:bg-emerald-400 disabled:opacity-50">
                {savingHarness ? "Saving & Re-Embedding…" : "Save Harness & Rescan 60m"}
              </button>
              <div className="border-t border-white/[0.06] pt-3">
                {!confirmDelete ? (
                  <button type="button" onClick={() => setConfirmDelete(true)} className="inline-flex items-center gap-1.5 text-xs text-rose-400/85 hover:text-rose-300"><Trash2 className="h-3.5 w-3.5" /><span>Delete this Watch</span></button>
                ) : (
                  <div className="flex items-center justify-between rounded-lg border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-xs">
                    <span className="text-rose-200">Delete permanently?</span>
                    <div className="flex items-center gap-2">
                      <button type="button" onClick={() => setConfirmDelete(false)} className="text-zinc-400 hover:text-white">Cancel</button>
                      <button type="button" onClick={async () => { await api.deleteMission(mission.id); onMissionDeleted(mission.id); }} className="rounded bg-rose-500 px-2.5 py-0.5 font-medium text-white hover:bg-rose-400">Delete</button>
                    </div>
                  </div>
                )}
              </div>
            </>
          )}
        </Tabs.Panel>

        <Tabs.Panel value="thread" className="flex flex-1 flex-col overflow-hidden outline-none">
          <div className="flex items-center justify-between border-b border-white/[0.06] px-4 py-2 text-[11px] text-zinc-500">
            <span>Analyst Session History</span>
            {messages.length > 0 && <button type="button" onClick={onClearChat} className="hover:text-zinc-200">Clear</button>}
          </div>
          <div className="flex-1 overflow-y-auto p-3.5 space-y-3">
            {messages.length === 0 ? (
              <div className="py-10 text-center space-y-1.5"><Sparkles className="mx-auto h-5 w-5 text-zinc-600" /><p className="text-xs text-zinc-500">Questions asked in the top bar are recorded here with full tool traces.</p></div>
            ) : messages.map((m) => (
              <div key={m.id} className={`rounded-xl p-3 text-xs space-y-2 ${m.role === "user" ? "bg-white/[0.06] text-zinc-100 ml-4" : "border border-white/[0.06] bg-white/[0.02] text-zinc-300 mr-2"}`}>
                {!!m.metadata?.tool_events?.length && <AgentTrace events={m.metadata.tool_events} />}
                <div className="leading-relaxed"><Streamdown mode="static" controls={false}>{m.content}</Streamdown></div>
                <div className="text-[10px] text-zinc-500">{m.role === "user" ? "You" : "Analyst"} · {formatTimeAgo(m.created_at)}</div>
              </div>
            ))}
          </div>
          <form onSubmit={(e) => { e.preventDefault(); if (!threadInput.trim() || agentBusy) return; const t = threadInput.trim(); setThreadInput(""); onSendChat(t); }} className="border-t border-white/[0.06] p-3">
            <div className="flex items-center gap-2 rounded-xl border border-white/[0.09] bg-black/30 px-3 py-2">
              <input value={threadInput} onChange={(e) => setThreadInput(e.target.value)} placeholder="Follow up with Chief Analyst…" className="w-full bg-transparent text-xs text-white placeholder-zinc-500 focus:outline-none" />
              <button type="submit" disabled={agentBusy || !threadInput.trim()} className="text-emerald-400 hover:text-emerald-300 disabled:opacity-30"><Send className="h-3.5 w-3.5" /></button>
            </div>
          </form>
        </Tabs.Panel>

        <Tabs.Panel value="mcp" className="flex-1 overflow-y-auto p-4 space-y-4 outline-none">
          <div className="space-y-1"><div className="text-xs font-semibold text-white">Model Context Protocol (MCP)</div><p className="text-[11px] leading-relaxed text-zinc-400">Plug Subcarrier’s live Watches, transcripts, and Stream Baskets directly into Claude Desktop, Cursor, OpenCode, or custom agents.</p></div>
          {mcpInfo && (
            <>
              {([["http", "Streamable HTTP Config", mcpInfo.client_configs.streamable_http], ["stdio", "Local stdio Config", mcpInfo.client_configs.stdio]] as const).map(([key, label, cfg]) => (
                <div key={key} className="space-y-1.5">
                  <div className="flex items-center justify-between text-[11px]">
                    <span className="text-zinc-400">{label}</span>
                    <button type="button" onClick={() => copySnippet(key, JSON.stringify(cfg, null, 2))} className="inline-flex items-center gap-1 text-emerald-400 hover:text-emerald-300">
                      {copiedKey === key ? <><Check className="h-3 w-3" /><span>Copied</span></> : <><Copy className="h-3 w-3" /><span>Copy JSON</span></>}
                    </button>
                  </div>
                  <pre className="overflow-x-auto rounded-xl border border-white/[0.07] bg-black/40 p-3 font-mono text-[11px] text-zinc-300">{JSON.stringify(cfg, null, 2)}</pre>
                </div>
              ))}
              <div className="space-y-2 border-t border-white/[0.06] pt-3">
                <div className="text-[11px] font-medium text-zinc-400">Exposed MCP Tools ({mcpInfo.tools.length})</div>
                <div className="space-y-1.5">
                  {mcpInfo.tools.map((t) => (
                    <div key={t.name} className="rounded-lg border border-white/[0.06] bg-white/[0.02] p-2 text-[11px]"><div className="font-mono font-medium text-emerald-300">{t.name}</div><div className="text-zinc-400">{t.summary}</div></div>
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
