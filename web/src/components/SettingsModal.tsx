import { Tabs } from "@base-ui/react/tabs";
import {
  Bell,
  Check,
  CheckCircle2,
  Copy,
  Database,
  KeyRound,
  Sparkles,
  X,
  Zap,
} from "lucide-react";
import { useEffect, useState } from "react";
import { toast } from "sonner";
import { api } from "../api";
import type { KeysStatus, McpInfoResponse } from "../types";

export function SettingsModal({
  open,
  onClose,
  onSaved,
}: {
  open: boolean;
  onClose: () => void;
  onSaved: () => void;
}) {
  const [tab, setTab] = useState<"keys" | "engine" | "mcp">("keys");
  const [status, setStatus] = useState<KeysStatus | null>(null);
  const [mcpInfo, setMcpInfo] = useState<McpInfoResponse | null>(null);

  const [openrouterKey, setOpenrouterKey] = useState("");
  const [sonioxKey, setSonioxKey] = useState("");
  const [groqKey, setGroqKey] = useState("");
  const [deepgramKey, setDeepgramKey] = useState("");
  const [elevenlabsKey, setElevenlabsKey] = useState("");
  const [chiefModel, setChiefModel] = useState("");
  const [synthesisModel, setSynthesisModel] = useState("");
  const [triageModel, setTriageModel] = useState("");
  const [decisionModel, setDecisionModel] = useState("");
  const [enableJev, setEnableJev] = useState(true);
  const [maxStreams, setMaxStreams] = useState(25);
  const [autoInfill, setAutoInfill] = useState(false);
  const [webhookUrl, setWebhookUrl] = useState("");
  const [retentionHours, setRetentionHours] = useState(24);
  const [compacting, setCompacting] = useState(false);
  const [compactNote, setCompactNote] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [copied, setCopied] = useState<string | null>(null);

  useEffect(() => {
    if (open) {
      setCompactNote(null);
      api.getKeysStatus().then((s) => {
        setStatus(s);
        setChiefModel(s.chief_model);
        setSynthesisModel(s.synthesis_model);
        setTriageModel(s.triage_model);
        setDecisionModel(s.decision_model);
        setEnableJev(s.enable_jev_gate);
        setMaxStreams(s.max_active_streams);
        setAutoInfill(Boolean(s.auto_infill_benched));
        setRetentionHours(s.pulse_retention_hours || 24);
      });
      api.getMcpInfo().then(setMcpInfo).catch(() => {});
    }
  }, [open]);

  if (!open) return null;

  const applyUltraLeanPreset = () => {
    setChiefModel("anthropic/claude-haiku-5.5");
    setSynthesisModel("anthropic/claude-haiku-5.5");
    setTriageModel("anthropic/claude-haiku-5.5");
    setDecisionModel("typesafe/jev-1.13");
    setEnableJev(true);
    toast.success("Selected Balanced Haiku 5.5 + JEV 1.13 preset");
  };

  const applyFrontierPreset = () => {
    setChiefModel("openai/gpt-6.1-sol");
    setSynthesisModel("anthropic/claude-sonnet-5.5");
    setTriageModel("anthropic/claude-haiku-5.5");
    setDecisionModel("typesafe/jev-1.13");
    setEnableJev(true);
    toast.success("Selected Frontier GPT-6.1 Sol + Sonnet 5.5 preset");
  };

  const handleCompactNow = async () => {
    setCompacting(true);
    try {
      const res = await api.compactStorage();
      setCompactNote(
        `Compacted ${res.hourly_rollup_rows} hourly buckets · Pruned ${res.pruned_pulses} old segments · DB ${res.db_size_mb} MB`
      );
      onSaved();
    } finally {
      setCompacting(false);
    }
  };

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    try {
      const updated = await api.saveKeys({
        openrouter_api_key: openrouterKey || undefined,
        soniox_api_key: sonioxKey || undefined,
        groq_api_key: groqKey || undefined,
        deepgram_api_key: deepgramKey || undefined,
        elevenlabs_api_key: elevenlabsKey || undefined,
        chief_model: chiefModel || undefined,
        synthesis_model: synthesisModel || undefined,
        triage_model: triageModel || undefined,
        decision_model: decisionModel || undefined,
        enable_jev_gate: enableJev,
        max_active_streams: maxStreams,
        auto_infill_benched: autoInfill,
        alert_webhook_url: webhookUrl || undefined,
        pulse_retention_hours: retentionHours,
      });
      setStatus(updated);
      setOpenrouterKey("");
      setSonioxKey("");
      setGroqKey("");
      setDeepgramKey("");
      setElevenlabsKey("");
      setWebhookUrl("");
      toast.success("Settings saved");
      onSaved();
      onClose();
    } finally {
      setSaving(false);
    }
  };

  const statusBadge = (item?: { configured: boolean; hint: string }) =>
    item?.configured ? (
      <span className="inline-flex items-center gap-1 text-[11px] text-emerald-400">
        <CheckCircle2 className="h-3 w-3" /> {item.hint}
      </span>
    ) : (
      <span className="text-[11px] text-zinc-500">Not set</span>
    );

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm"
      onClick={onClose}
    >
      <div
        className="w-full max-w-xl rounded-2xl border border-white/[0.1] bg-[#14141a] text-zinc-100 shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <Tabs.Root value={tab} onValueChange={(v) => setTab(v as "keys" | "engine" | "mcp")}>
          <div className="flex items-center justify-between border-b border-white/[0.07] px-5 py-4">
            <div className="flex items-center gap-2.5">
              <KeyRound className="h-4 w-4 text-emerald-400" />
              <h2 className="text-base font-semibold text-white">Settings</h2>
            </div>

            <div className="flex items-center gap-2.5">
              <Tabs.List className="flex items-center gap-1 rounded-xl bg-white/[0.04] p-1">
                <Tabs.Tab
                  value="keys"
                  className="rounded-lg px-2.5 py-1 text-xs font-medium text-zinc-400 transition data-[active]:bg-white/[0.11] data-[active]:text-white hover:text-zinc-200"
                >
                  Providers
                </Tabs.Tab>
                <Tabs.Tab
                  value="engine"
                  className="rounded-lg px-2.5 py-1 text-xs font-medium text-zinc-400 transition data-[active]:bg-white/[0.11] data-[active]:text-white hover:text-zinc-200"
                >
                  Engine & Storage
                </Tabs.Tab>
                <Tabs.Tab
                  value="mcp"
                  className="rounded-lg px-2.5 py-1 text-xs font-medium text-zinc-400 transition data-[active]:bg-white/[0.11] data-[active]:text-white hover:text-zinc-200"
                >
                  MCP Server
                </Tabs.Tab>
              </Tabs.List>

              <button
                type="button"
                onClick={onClose}
                className="rounded-lg p-1 text-zinc-400 hover:bg-white/[0.06] hover:text-white"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
          </div>

          <form onSubmit={handleSave} className="max-h-[78vh] overflow-y-auto p-5">
            {/* TAB 1: CLEAN LEVEL-1 PROVIDER KEYS & PRESETS */}
            <Tabs.Panel value="keys" className="space-y-4 outline-none">
              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                <button
                  type="button"
                  onClick={applyUltraLeanPreset}
                  className="flex items-start gap-2.5 rounded-xl border border-white/[0.09] bg-white/[0.025] p-3 text-left transition hover:border-emerald-400/40 hover:bg-white/[0.05]"
                >
                  <Zap className="mt-0.5 h-4 w-4 shrink-0 text-emerald-400" />
                  <div>
                    <div className="text-xs font-semibold text-white">Balanced & Fast</div>
                    <div className="text-[11px] text-zinc-400">
                      Claude Haiku 5.5 + JEV 1.13 Gate (~$0.03/hr)
                    </div>
                  </div>
                </button>

                <button
                  type="button"
                  onClick={applyFrontierPreset}
                  className="flex items-start gap-2.5 rounded-xl border border-white/[0.09] bg-white/[0.025] p-3 text-left transition hover:border-sky-400/40 hover:bg-white/[0.05]"
                >
                  <Sparkles className="mt-0.5 h-4 w-4 shrink-0 text-sky-400" />
                  <div>
                    <div className="text-xs font-semibold text-white">Frontier Synthesis</div>
                    <div className="text-[11px] text-zinc-400">
                      GPT-6.1 Sol Analyst + Claude Sonnet 5.5 Briefs
                    </div>
                  </div>
                </button>
              </div>

              <div>
                <div className="mb-1 flex justify-between">
                  <label className="text-xs font-medium text-zinc-200">
                    OpenRouter API Key (AI Reasoning, Embeddings & Multilingual Fallback)
                  </label>
                  {statusBadge(status?.openrouter_api_key)}
                </div>
                <input
                  type="password"
                  value={openrouterKey}
                  onChange={(e) => setOpenrouterKey(e.target.value)}
                  placeholder="sk-or-v1-… (leave blank to keep existing)"
                  className="w-full rounded-xl border border-white/[0.09] bg-black/30 px-3 py-2 font-mono text-xs text-white focus:border-emerald-400/50 focus:outline-none"
                />
              </div>

              <div className="space-y-2 border-t border-white/[0.06] pt-3">
                <div className="text-xs font-medium text-zinc-400">
                  Speech-to-Text Providers (configure any one or more; auto-failover enabled)
                </div>

                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  <div>
                    <div className="mb-1 flex justify-between">
                      <label className="text-xs text-zinc-300">Deepgram (Nova-3)</label>
                      {statusBadge(status?.deepgram_api_key)}
                    </div>
                    <input
                      type="password"
                      value={deepgramKey}
                      onChange={(e) => setDeepgramKey(e.target.value)}
                      placeholder="DEEPGRAM_API_KEY"
                      className="w-full rounded-lg border border-white/[0.09] bg-black/30 px-3 py-1.5 font-mono text-xs text-white"
                    />
                  </div>

                  <div>
                    <div className="mb-1 flex justify-between">
                      <label className="text-xs text-zinc-300">Soniox (v6 · 60+ langs)</label>
                      {statusBadge(status?.soniox_api_key)}
                    </div>
                    <input
                      type="password"
                      value={sonioxKey}
                      onChange={(e) => setSonioxKey(e.target.value)}
                      placeholder="SONIOX_API_KEY"
                      className="w-full rounded-lg border border-white/[0.09] bg-black/30 px-3 py-1.5 font-mono text-xs text-white"
                    />
                  </div>

                  <div>
                    <div className="mb-1 flex justify-between">
                      <label className="text-xs text-zinc-300">ElevenLabs (Scribe v3)</label>
                      {statusBadge(status?.elevenlabs_api_key)}
                    </div>
                    <input
                      type="password"
                      value={elevenlabsKey}
                      onChange={(e) => setElevenlabsKey(e.target.value)}
                      placeholder="xi-api-key"
                      className="w-full rounded-lg border border-white/[0.09] bg-black/30 px-3 py-1.5 font-mono text-xs text-white"
                    />
                  </div>

                  <div>
                    <div className="mb-1 flex justify-between">
                      <label className="text-xs text-zinc-300">Groq (Whisper Turbo)</label>
                      {statusBadge(status?.groq_api_key)}
                    </div>
                    <input
                      type="password"
                      value={groqKey}
                      onChange={(e) => setGroqKey(e.target.value)}
                      placeholder="gsk_…"
                      className="w-full rounded-lg border border-white/[0.09] bg-black/30 px-3 py-1.5 font-mono text-xs text-white"
                    />
                  </div>
                </div>
              </div>
            </Tabs.Panel>

            {/* TAB 2: ADVANCED ENGINE MODELS, WEBHOOKS & STORAGE */}
            <Tabs.Panel value="engine" className="space-y-4 outline-none">
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <div>
                  <label className="mb-1 block text-xs text-zinc-300">Chief Analyst Model</label>
                  <input
                    value={chiefModel}
                    onChange={(e) => setChiefModel(e.target.value)}
                    className="w-full rounded-lg border border-white/[0.09] bg-black/30 px-2.5 py-1.5 font-mono text-xs text-white"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-xs text-zinc-300">Living Brief Synthesis Model</label>
                  <input
                    value={synthesisModel}
                    onChange={(e) => setSynthesisModel(e.target.value)}
                    className="w-full rounded-lg border border-white/[0.09] bg-black/30 px-2.5 py-1.5 font-mono text-xs text-white"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-xs text-zinc-300">Gate 1.5 Decision Model</label>
                  <div className="flex items-center gap-2">
                    <input
                      value={decisionModel}
                      onChange={(e) => setDecisionModel(e.target.value)}
                      className="flex-1 rounded-lg border border-white/[0.09] bg-black/30 px-2.5 py-1.5 font-mono text-xs text-white"
                    />
                    <label className="inline-flex items-center gap-1 text-xs text-zinc-300">
                      <input
                        type="checkbox"
                        checked={enableJev}
                        onChange={(e) => setEnableJev(e.target.checked)}
                      />
                      On
                    </label>
                  </div>
                </div>
                <div>
                  <label className="mb-1 block text-xs text-zinc-300">Gate 2 Triage Model</label>
                  <input
                    value={triageModel}
                    onChange={(e) => setTriageModel(e.target.value)}
                    className="w-full rounded-lg border border-white/[0.09] bg-black/30 px-2.5 py-1.5 font-mono text-xs text-white"
                  />
                </div>
              </div>

              <div className="grid grid-cols-1 gap-3 border-t border-white/[0.06] pt-3 sm:grid-cols-2">
                <div>
                  <label className="mb-1 block text-xs text-zinc-300">Max Concurrent Streams</label>
                  <input
                    type="number"
                    min={1}
                    max={100}
                    value={maxStreams}
                    onChange={(e) => setMaxStreams(Number(e.target.value))}
                    className="w-full rounded-lg border border-white/[0.09] bg-black/30 px-2.5 py-1.5 font-mono text-xs text-white"
                  />
                </div>

                <div>
                  <label className="mb-1 inline-flex items-center gap-1 text-xs text-zinc-300">
                    <Database className="h-3 w-3 text-sky-400" />
                    Hot Transcript Retention (Hours)
                  </label>
                  <div className="flex items-center gap-2">
                    <input
                      type="number"
                      min={2}
                      max={720}
                      value={retentionHours}
                      onChange={(e) => setRetentionHours(Number(e.target.value))}
                      className="w-24 rounded-lg border border-white/[0.09] bg-black/30 px-2.5 py-1.5 font-mono text-xs text-white"
                    />
                    <button
                      type="button"
                      disabled={compacting}
                      onClick={handleCompactNow}
                      className="rounded-lg border border-white/[0.09] bg-white/[0.05] px-2.5 py-1.5 text-xs text-zinc-200 hover:bg-white/[0.1] disabled:opacity-50"
                    >
                      {compacting ? "Compacting…" : "Compact DB"}
                    </button>
                  </div>
                </div>
              </div>

              {compactNote && (
                <div className="rounded-lg border border-emerald-400/30 bg-emerald-500/10 px-3 py-2 text-xs text-emerald-200">
                  {compactNote}
                </div>
              )}

              <div>
                <div className="mb-1 flex justify-between">
                  <label className="inline-flex items-center gap-1 text-xs text-zinc-300">
                    <Bell className="h-3 w-3 text-amber-400" />
                    Outbound Surge Webhook (Slack / Discord / JSON)
                  </label>
                  {statusBadge(status?.alert_webhook_url)}
                </div>
                <input
                  value={webhookUrl}
                  onChange={(e) => setWebhookUrl(e.target.value)}
                  placeholder="https://discord.com/api/webhooks/… (or 'clear')"
                  className="w-full rounded-lg border border-white/[0.09] bg-black/30 px-3 py-1.5 font-mono text-xs text-white"
                />
              </div>

              <label className="flex items-center gap-2.5 text-xs text-zinc-300 cursor-pointer">
                <input
                  type="checkbox"
                  checked={autoInfill}
                  onChange={(e) => setAutoInfill(e.target.checked)}
                />
                <span>Auto-replace offline streams within active Basket rules</span>
              </label>
            </Tabs.Panel>

            {/* TAB 3: MODEL CONTEXT PROTOCOL (MCP) CONNECTION */}
            <Tabs.Panel value="mcp" className="space-y-4 outline-none">
              <p className="text-xs leading-relaxed text-zinc-400">
                Subcarrier runs a built-in <strong className="text-zinc-200">MCP Server</strong> at{" "}
                <code className="rounded bg-white/[0.07] px-1.5 py-0.5 font-mono text-emerald-300">
                  {mcpInfo?.http_url || "http://localhost:8000/mcp/"}
                </code>{" "}
                so external AI editors and agents can read your Watches, search live TV transcripts, or launch new Watches.
              </p>

              {mcpInfo && (
                <div className="space-y-3">
                  <div className="space-y-1.5">
                    <div className="flex items-center justify-between text-xs">
                      <span className="text-zinc-300">Streamable HTTP (`mcp.json`)</span>
                      <button
                        type="button"
                        onClick={() => {
                          navigator.clipboard.writeText(
                            JSON.stringify(mcpInfo.client_configs.streamable_http, null, 2)
                          );
                          setCopied("http");
                          setTimeout(() => setCopied(null), 1500);
                        }}
                        className="inline-flex items-center gap-1 text-emerald-400 hover:text-emerald-300"
                      >
                        {copied === "http" ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
                        <span>{copied === "http" ? "Copied" : "Copy"}</span>
                      </button>
                    </div>
                    <pre className="overflow-x-auto rounded-xl border border-white/[0.08] bg-black/40 p-3 font-mono text-[11px] text-zinc-300">
                      {JSON.stringify(mcpInfo.client_configs.streamable_http, null, 2)}
                    </pre>
                  </div>
                </div>
              )}
            </Tabs.Panel>

            <div className="mt-5 flex justify-end gap-2 border-t border-white/[0.07] pt-4">
              <button
                type="button"
                onClick={onClose}
                className="rounded-xl border border-white/[0.09] px-4 py-2 text-xs text-zinc-300 hover:bg-white/[0.05]"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={saving}
                className="rounded-xl bg-emerald-500 px-4 py-2 text-xs font-semibold text-zinc-950 hover:bg-emerald-400 disabled:opacity-50"
              >
                {saving ? "Saving…" : "Save Settings"}
              </button>
            </div>
          </form>
        </Tabs.Root>
      </div>
    </div>
  );
}
