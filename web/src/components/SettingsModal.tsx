import { Tabs } from "@base-ui/react/tabs";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Bell, Check, CheckCircle2, Copy, Database, KeyRound, Sparkles, X, Zap } from "lucide-react";
import { useEffect, useState } from "react";
import { toast } from "sonner";
import { api } from "../api";
import type { KeysStatus } from "../types";

const STT_FIELDS: { key: keyof KeysStatus & string; label: string; placeholder: string }[] = [
  { key: "deepgram_api_key", label: "Deepgram (Nova-3)", placeholder: "DEEPGRAM_API_KEY" },
  { key: "soniox_api_key", label: "Soniox (v6 · 60+ langs)", placeholder: "SONIOX_API_KEY" },
  { key: "elevenlabs_api_key", label: "ElevenLabs (Scribe v3)", placeholder: "xi-api-key" },
  { key: "groq_api_key", label: "Groq (Whisper Turbo)", placeholder: "gsk_…" },
];

export function SettingsModal({ open, onClose, onSaved }: { open: boolean; onClose: () => void; onSaved: () => void }) {
  const queryClient = useQueryClient();
  const [tab, setTab] = useState<"keys" | "engine" | "mcp">("keys");
  const { data: status } = useQuery({ queryKey: ["keysStatus"], queryFn: api.getKeysStatus, enabled: open });
  const { data: mcpInfo } = useQuery({ queryKey: ["mcpInfo"], queryFn: api.getMcpInfo, enabled: open });

  const [keys, setKeys] = useState<Record<string, string>>({});
  const [models, setModels] = useState({ chief_model: "", synthesis_model: "", triage_model: "", decision_model: "", enable_jev_gate: true, max_active_streams: 25, auto_infill_benched: false, pulse_retention_hours: 24 });
  const [webhookUrl, setWebhookUrl] = useState("");
  const [compacting, setCompacting] = useState(false);
  const [compactNote, setCompactNote] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    if (open && status) {
      setCompactNote(null);
      setModels({ chief_model: status.chief_model, synthesis_model: status.synthesis_model, triage_model: status.triage_model, decision_model: status.decision_model, enable_jev_gate: status.enable_jev_gate, max_active_streams: status.max_active_streams, auto_infill_benched: Boolean(status.auto_infill_benched), pulse_retention_hours: status.pulse_retention_hours || 24 });
    }
  }, [open, status]);

  if (!open) return null;
  const badge = (it?: { configured: boolean; hint: string }) => it?.configured ? <span className="inline-flex items-center gap-1 text-[11px] text-emerald-400"><CheckCircle2 className="h-3 w-3" /> {it.hint}</span> : <span className="text-[11px] text-zinc-500">Not set</span>;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm" onClick={onClose}>
      <div className="w-full max-w-xl rounded-2xl border border-white/[0.1] bg-[#14141a] text-zinc-100 shadow-2xl" onClick={(e) => e.stopPropagation()}>
        <Tabs.Root value={tab} onValueChange={(v) => setTab(v as "keys" | "engine" | "mcp")}>
          <div className="flex items-center justify-between border-b border-white/[0.07] px-5 py-4">
            <div className="flex items-center gap-2.5"><KeyRound className="h-4 w-4 text-emerald-400" /><h2 className="text-base font-semibold text-white">Settings</h2></div>
            <div className="flex items-center gap-2.5">
              <Tabs.List className="flex items-center gap-1 rounded-xl bg-white/[0.04] p-1">
                {([["keys", "Providers"], ["engine", "Engine & Storage"], ["mcp", "MCP Server"]] as const).map(([id, lbl]) => (
                  <Tabs.Tab key={id} value={id} className="rounded-lg px-2.5 py-1 text-xs font-medium text-zinc-400 transition data-[active]:bg-white/[0.11] data-[active]:text-white hover:text-zinc-200">{lbl}</Tabs.Tab>
                ))}
              </Tabs.List>
              <button type="button" onClick={onClose} className="rounded-lg p-1 text-zinc-400 hover:bg-white/[0.06] hover:text-white"><X className="h-4 w-4" /></button>
            </div>
          </div>

          <form onSubmit={async (e) => {
            e.preventDefault(); setSaving(true);
            try {
              const payload: Record<string, unknown> = { ...models, alert_webhook_url: webhookUrl || undefined };
              for (const [k, v] of Object.entries(keys)) if (v) payload[k] = v;
              queryClient.setQueryData(["keysStatus"], await api.saveKeys(payload));
              setKeys({}); setWebhookUrl(""); toast.success("Settings saved"); onSaved(); onClose();
            } finally { setSaving(false); }
          }} className="max-h-[78vh] overflow-y-auto p-5">
            <Tabs.Panel value="keys" className="space-y-4 outline-none">
              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                <button type="button" onClick={() => { setModels((m) => ({ ...m, chief_model: "anthropic/claude-haiku-5.5", synthesis_model: "anthropic/claude-haiku-5.5", triage_model: "anthropic/claude-haiku-5.5", decision_model: "typesafe/jev-1.14", enable_jev_gate: true })); toast.success("Selected Balanced Haiku 5.5 + JEV 1.14 preset"); }} className="flex items-start gap-2.5 rounded-xl border border-white/[0.09] bg-white/[0.025] p-3 text-left transition hover:border-emerald-400/40 hover:bg-white/[0.05]">
                  <Zap className="mt-0.5 h-4 w-4 shrink-0 text-emerald-400" /><div><div className="text-xs font-semibold text-white">Balanced & Fast</div><div className="text-[11px] text-zinc-400">Claude Haiku 5.5 + JEV 1.14 Gate (~$0.03/hr)</div></div>
                </button>
                <button type="button" onClick={() => { setModels((m) => ({ ...m, chief_model: "openai/gpt-6.1-sol", synthesis_model: "anthropic/claude-sonnet-5.5", triage_model: "anthropic/claude-haiku-5.5", decision_model: "typesafe/jev-1.14", enable_jev_gate: true })); toast.success("Selected Frontier GPT-6.1 Sol + Sonnet 5.5 preset"); }} className="flex items-start gap-2.5 rounded-xl border border-white/[0.09] bg-white/[0.025] p-3 text-left transition hover:border-sky-400/40 hover:bg-white/[0.05]">
                  <Sparkles className="mt-0.5 h-4 w-4 shrink-0 text-sky-400" /><div><div className="text-xs font-semibold text-white">Frontier Synthesis</div><div className="text-[11px] text-zinc-400">GPT-6.1 Sol Analyst + Claude Sonnet 5.5 Briefs</div></div>
                </button>
              </div>
              <div>
                <div className="mb-1 flex justify-between"><label className="text-xs font-medium text-zinc-200">OpenRouter API Key (AI Reasoning, Embeddings & Multilingual Fallback)</label>{badge(status?.openrouter_api_key)}</div>
                <input type="password" value={keys.openrouter_api_key || ""} onChange={(e) => setKeys((p) => ({ ...p, openrouter_api_key: e.target.value }))} placeholder="sk-or-v1-… (leave blank to keep existing)" className="w-full rounded-xl border border-white/[0.09] bg-black/30 px-3 py-2 font-mono text-xs text-white focus:border-emerald-400/50 focus:outline-none" />
              </div>
              <div className="space-y-2 border-t border-white/[0.06] pt-3">
                <div className="text-xs font-medium text-zinc-400">Speech-to-Text Providers (configure any one or more; auto-failover enabled)</div>
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  {STT_FIELDS.map((f) => (
                    <div key={f.key}>
                      <div className="mb-1 flex justify-between"><label className="text-xs text-zinc-300">{f.label}</label>{badge(status?.[f.key] as { configured: boolean; hint: string } | undefined)}</div>
                      <input type="password" value={keys[f.key] || ""} onChange={(e) => setKeys((p) => ({ ...p, [f.key]: e.target.value }))} placeholder={f.placeholder} className="w-full rounded-lg border border-white/[0.09] bg-black/30 px-3 py-1.5 font-mono text-xs text-white" />
                    </div>
                  ))}
                </div>
              </div>
            </Tabs.Panel>

            <Tabs.Panel value="engine" className="space-y-4 outline-none">
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                {([["chief_model", "Chief Analyst Model"], ["synthesis_model", "Living Brief Synthesis Model"]] as const).map(([k, lbl]) => (
                  <div key={k}><label className="mb-1 block text-xs text-zinc-300">{lbl}</label><input value={models[k]} onChange={(e) => setModels((m) => ({ ...m, [k]: e.target.value }))} className="w-full rounded-lg border border-white/[0.09] bg-black/30 px-2.5 py-1.5 font-mono text-xs text-white" /></div>
                ))}
                <div>
                  <label className="mb-1 block text-xs text-zinc-300">Gate 1.5 Decision Model</label>
                  <div className="flex items-center gap-2">
                    <input value={models.decision_model} onChange={(e) => setModels((m) => ({ ...m, decision_model: e.target.value }))} className="flex-1 rounded-lg border border-white/[0.09] bg-black/30 px-2.5 py-1.5 font-mono text-xs text-white" />
                    <label className="inline-flex items-center gap-1 text-xs text-zinc-300"><input type="checkbox" checked={models.enable_jev_gate} onChange={(e) => setModels((m) => ({ ...m, enable_jev_gate: e.target.checked }))} /> On</label>
                  </div>
                </div>
                <div><label className="mb-1 block text-xs text-zinc-300">Gate 2 Triage Model</label><input value={models.triage_model} onChange={(e) => setModels((m) => ({ ...m, triage_model: e.target.value }))} className="w-full rounded-lg border border-white/[0.09] bg-black/30 px-2.5 py-1.5 font-mono text-xs text-white" /></div>
              </div>
              <div className="grid grid-cols-1 gap-3 border-t border-white/[0.06] pt-3 sm:grid-cols-2">
                <div><label className="mb-1 block text-xs text-zinc-300">Max Concurrent Streams</label><input type="number" min={1} max={100} value={models.max_active_streams} onChange={(e) => setModels((m) => ({ ...m, max_active_streams: Number(e.target.value) }))} className="w-full rounded-lg border border-white/[0.09] bg-black/30 px-2.5 py-1.5 font-mono text-xs text-white" /></div>
                <div>
                  <label className="mb-1 inline-flex items-center gap-1 text-xs text-zinc-300"><Database className="h-3 w-3 text-sky-400" /> Hot Transcript Retention (Hours)</label>
                  <div className="flex items-center gap-2">
                    <input type="number" min={2} max={720} value={models.pulse_retention_hours} onChange={(e) => setModels((m) => ({ ...m, pulse_retention_hours: Number(e.target.value) }))} className="w-24 rounded-lg border border-white/[0.09] bg-black/30 px-2.5 py-1.5 font-mono text-xs text-white" />
                    <button type="button" disabled={compacting} onClick={async () => { setCompacting(true); try { const r = await api.compactStorage(); setCompactNote(`Compacted ${r.hourly_rollup_rows} hourly buckets · Pruned ${r.pruned_pulses} old segments · DB ${r.db_size_mb} MB`); onSaved(); } finally { setCompacting(false); } }} className="rounded-lg border border-white/[0.09] bg-white/[0.05] px-2.5 py-1.5 text-xs text-zinc-200 hover:bg-white/[0.1] disabled:opacity-50">{compacting ? "Compacting…" : "Compact DB"}</button>
                  </div>
                </div>
              </div>
              {compactNote && <div className="rounded-lg border border-emerald-400/30 bg-emerald-500/10 px-3 py-2 text-xs text-emerald-200">{compactNote}</div>}
              <div>
                <div className="mb-1 flex justify-between"><label className="inline-flex items-center gap-1 text-xs text-zinc-300"><Bell className="h-3 w-3 text-amber-400" /> Outbound Surge Webhook (Slack / Discord / JSON)</label>{badge(status?.alert_webhook_url)}</div>
                <input value={webhookUrl} onChange={(e) => setWebhookUrl(e.target.value)} placeholder="https://discord.com/api/webhooks/… (or 'clear')" className="w-full rounded-lg border border-white/[0.09] bg-black/30 px-3 py-1.5 font-mono text-xs text-white" />
              </div>
              <label className="flex items-center gap-2.5 text-xs text-zinc-300 cursor-pointer"><input type="checkbox" checked={models.auto_infill_benched} onChange={(e) => setModels((m) => ({ ...m, auto_infill_benched: e.target.checked }))} /><span>Auto-replace offline streams within active Basket rules</span></label>
            </Tabs.Panel>

            <Tabs.Panel value="mcp" className="space-y-4 outline-none">
              <p className="text-xs leading-relaxed text-zinc-400">Subcarrier runs a built-in <strong className="text-zinc-200">MCP Server</strong> at <code className="rounded bg-white/[0.07] px-1.5 py-0.5 font-mono text-emerald-300">{mcpInfo?.http_url || "http://localhost:8000/mcp/"}</code> so external AI editors and agents can read your Watches, search live TV transcripts, or launch new Watches.</p>
              {mcpInfo && (
                <div className="space-y-1.5">
                  <div className="flex items-center justify-between text-xs">
                    <span className="text-zinc-300">Streamable HTTP (`mcp.json`)</span>
                    <button type="button" onClick={() => { navigator.clipboard.writeText(JSON.stringify(mcpInfo.client_configs.streamable_http, null, 2)); setCopied(true); setTimeout(() => setCopied(false), 1500); }} className="inline-flex items-center gap-1 text-emerald-400 hover:text-emerald-300">{copied ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}<span>{copied ? "Copied" : "Copy"}</span></button>
                  </div>
                  <pre className="overflow-x-auto rounded-xl border border-white/[0.08] bg-black/40 p-3 font-mono text-[11px] text-zinc-300">{JSON.stringify(mcpInfo.client_configs.streamable_http, null, 2)}</pre>
                </div>
              )}
            </Tabs.Panel>

            <div className="mt-5 flex justify-end gap-2 border-t border-white/[0.07] pt-4">
              <button type="button" onClick={onClose} className="rounded-xl border border-white/[0.09] px-4 py-2 text-xs text-zinc-300 hover:bg-white/[0.05]">Cancel</button>
              <button type="submit" disabled={saving} className="rounded-xl bg-emerald-500 px-4 py-2 text-xs font-semibold text-zinc-950 hover:bg-emerald-400 disabled:opacity-50">{saving ? "Saving…" : "Save Settings"}</button>
            </div>
          </form>
        </Tabs.Root>
      </div>
    </div>
  );
}
