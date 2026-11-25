import { Bell, CheckCircle2, Database, KeyRound, ShieldCheck, Sparkles, X, Zap } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../api";
import type { KeysStatus } from "../types";

export function SettingsModal({
  open,
  onClose,
  onSaved,
}: {
  open: boolean;
  onClose: () => void;
  onSaved: () => void;
}) {
  const [status, setStatus] = useState<KeysStatus | null>(null);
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
    }
  }, [open]);

  if (!open) return null;

  const applyUltraLeanPreset = () => {
    setChiefModel("anthropic/claude-haiku-5.5");
    setSynthesisModel("anthropic/claude-haiku-5.5");
    setTriageModel("anthropic/claude-haiku-5.5");
    setDecisionModel("typesafe/jev-1.13");
    setEnableJev(true);
  };

  const applyFrontierPreset = () => {
    setChiefModel("openai/gpt-6.1-sol");
    setSynthesisModel("anthropic/claude-sonnet-5.5");
    setTriageModel("anthropic/claude-haiku-5.5");
    setDecisionModel("typesafe/jev-1.13");
    setEnableJev(true);
  };

  const handleCompactNow = async () => {
    setCompacting(true);
    try {
      const res = await api.compactStorage();
      setCompactNote(
        `Rolled up ${res.hourly_rollup_rows} hourly baseline buckets • Pruned ${res.pruned_pulses} aged pulses & ${res.pruned_audits} audits • DB ${res.db_size_mb} MB`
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
      onSaved();
      onClose();
    } finally {
      setSaving(false);
    }
  };

  const badge = (item?: { configured: boolean; hint: string }) =>
    item?.configured ? (
      <span className="inline-flex items-center gap-1 text-[11px] text-emerald-400">
        <CheckCircle2 className="h-3 w-3" /> Configured ({item.hint})
      </span>
    ) : (
      <span className="text-[11px] text-zinc-500">Not set</span>
    );

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-xs">
      <div className="w-full max-w-2xl rounded-xl border border-zinc-800 bg-zinc-950 shadow-2xl">
        <div className="flex items-center justify-between border-b border-zinc-800 px-5 py-4">
          <div className="flex items-center gap-2">
            <KeyRound className="h-5 w-5 text-emerald-400" />
            <h2 className="text-base font-semibold text-white">
              API Providers, Data Purity & 24/7 Guardrails
            </h2>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1 text-zinc-400 hover:bg-zinc-800 hover:text-white"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <form onSubmit={handleSave} className="space-y-4 p-5 max-h-[84vh] overflow-y-auto">
          {/* 1-Click Pareto Presets */}
          <div className="rounded-lg border border-zinc-800 bg-zinc-900/60 p-3 space-y-2">
            <div className="text-[11px] font-mono uppercase tracking-wider text-zinc-400">
              1-Click OpenRouter Model Tier Presets
            </div>
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
              <button
                type="button"
                onClick={applyUltraLeanPreset}
                className="flex items-start gap-2 rounded-lg border border-emerald-500/40 bg-emerald-500/10 p-2.5 text-left hover:bg-emerald-500/20"
              >
                <Zap className="mt-0.5 h-4 w-4 shrink-0 text-emerald-400" />
                <div>
                  <div className="text-xs font-semibold text-emerald-300">Ultra-Lean Stack (~$0.03/hr LLM)</div>
                  <div className="text-[11px] text-zinc-400">
                    Jev 1.13 Gate + Haiku 5.5 (low/med) + Qwen3-8B Embed
                  </div>
                </div>
              </button>

              <button
                type="button"
                onClick={applyFrontierPreset}
                className="flex items-start gap-2 rounded-lg border border-zinc-700 bg-zinc-900 p-2.5 text-left hover:border-sky-500/50 hover:bg-sky-500/10"
              >
                <Sparkles className="mt-0.5 h-4 w-4 shrink-0 text-sky-400" />
                <div>
                  <div className="text-xs font-semibold text-zinc-200">Frontier Sol + Sonnet 5.5</div>
                  <div className="text-[11px] text-zinc-400">
                    GPT-6.1 Sol Chief + Sonnet 5.5 Briefs + Jev/Haiku Triage
                  </div>
                </div>
              </button>
            </div>
          </div>

          <div className="space-y-3">
            <div>
              <div className="flex justify-between mb-1">
                <label className="text-xs font-medium text-zinc-200">
                  OpenRouter API Key (Chief + Jev Decision Gate + Triage + Qwen3-8B Embeddings)
                </label>
                {badge(status?.openrouter_api_key)}
              </div>
              <input
                type="password"
                value={openrouterKey}
                onChange={(e) => setOpenrouterKey(e.target.value)}
                placeholder="sk-or-v1-... (leave blank to keep existing)"
                className="w-full rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-2 text-xs text-white font-mono"
              />
            </div>

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div>
                <div className="flex justify-between mb-1">
                  <label className="text-xs font-medium text-zinc-200">ElevenLabs Key (Scribe v3 — 1.9% WER)</label>
                  {badge(status?.elevenlabs_api_key)}
                </div>
                <input
                  type="password"
                  value={elevenlabsKey}
                  onChange={(e) => setElevenlabsKey(e.target.value)}
                  placeholder="xi-api-key"
                  className="w-full rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-2 text-xs text-white font-mono"
                />
              </div>

              <div>
                <div className="flex justify-between mb-1">
                  <label className="text-xs font-medium text-zinc-200">Soniox Key (v6 — $0.10/hr, 60+ langs)</label>
                  {badge(status?.soniox_api_key)}
                </div>
                <input
                  type="password"
                  value={sonioxKey}
                  onChange={(e) => setSonioxKey(e.target.value)}
                  placeholder="SONIOX_API_KEY"
                  className="w-full rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-2 text-xs text-white font-mono"
                />
              </div>

              <div>
                <div className="flex justify-between mb-1">
                  <label className="text-xs font-medium text-zinc-200">Groq Key (Whisper Turbo — $0.04/hr)</label>
                  {badge(status?.groq_api_key)}
                </div>
                <input
                  type="password"
                  value={groqKey}
                  onChange={(e) => setGroqKey(e.target.value)}
                  placeholder="gsk_..."
                  className="w-full rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-2 text-xs text-white font-mono"
                />
              </div>

              <div>
                <div className="flex justify-between mb-1">
                  <label className="text-xs font-medium text-zinc-200">Deepgram Key (Nova-3 — $200 free)</label>
                  {badge(status?.deepgram_api_key)}
                </div>
                <input
                  type="password"
                  value={deepgramKey}
                  onChange={(e) => setDeepgramKey(e.target.value)}
                  placeholder="DEEPGRAM_API_KEY"
                  className="w-full rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-2 text-xs text-white font-mono"
                />
              </div>
            </div>

            {/* Stream Purity, Self-Healing, Retention & Regime-Shift Alerts */}
            <div className="rounded-lg border border-zinc-800 bg-zinc-900/50 p-3.5 space-y-3">
              <div className="flex items-center gap-1.5 text-[11px] font-mono uppercase tracking-wider text-emerald-400">
                <ShieldCheck className="h-3.5 w-3.5" />
                Stream Purity, Tiered 24/7 Retention & Baseline Movement Alerts
              </div>

              <label className="flex items-start gap-2.5 cursor-pointer">
                <input
                  type="checkbox"
                  checked={autoInfill}
                  onChange={(e) => setAutoInfill(e.target.checked)}
                  className="mt-0.5"
                />
                <div className="text-xs">
                  <span className="font-semibold text-zinc-100">
                    Auto-Infill Dead Stations (Strictly Scoped to Active Basket)
                  </span>
                  <p className="text-[11px] text-zinc-400">
                    Off by default so uninvited stations never pollute your stream pool. When enabled, a failing station
                    is only replaced by a standby channel matching your Basket's countries, languages, and OSINT themes
                    (blocking shopping, religious, music, and entertainment channels).
                  </p>
                </div>
              </label>

              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 pt-1">
                <div>
                  <div className="flex justify-between mb-1">
                    <label className="inline-flex items-center gap-1 text-xs font-medium text-zinc-200">
                      <Bell className="h-3 w-3 text-amber-400" />
                      Regime-Shift Webhook (Discord / Slack / JSON)
                    </label>
                    {badge(status?.alert_webhook_url)}
                  </div>
                  <input
                    value={webhookUrl}
                    onChange={(e) => setWebhookUrl(e.target.value)}
                    placeholder="https://discord.com/api/webhooks/... (or 'clear')"
                    className="w-full rounded-lg border border-zinc-800 bg-zinc-950 px-2.5 py-1.5 text-xs text-white font-mono"
                  />
                  <p className="mt-0.5 text-[10px] text-zinc-500">
                    Fires only on baseline surges, cross-network breakouts, or major framing shifts.
                  </p>
                </div>

                <div>
                  <label className="inline-flex items-center gap-1 text-xs font-medium text-zinc-200 mb-1">
                    <Database className="h-3 w-3 text-sky-400" />
                    Hot Firehose Retention (Hours)
                  </label>
                  <div className="flex items-center gap-2">
                    <input
                      type="number"
                      min={2}
                      max={720}
                      value={retentionHours}
                      onChange={(e) => setRetentionHours(Number(e.target.value))}
                      className="w-24 rounded-lg border border-zinc-800 bg-zinc-950 px-2.5 py-1.5 text-xs text-white font-mono"
                    />
                    <button
                      type="button"
                      disabled={compacting}
                      onClick={handleCompactNow}
                      className="rounded-lg border border-zinc-700 bg-zinc-800 px-2.5 py-1.5 text-xs text-zinc-200 hover:bg-zinc-700 disabled:opacity-50"
                    >
                      {compacting ? "Compacting..." : "Rollup & Compact Now"}
                    </button>
                  </div>
                  <p className="mt-0.5 text-[10px] text-zinc-500">
                    Hourly baseline rollups & verified Mission hits/clips are kept forever.
                  </p>
                </div>
              </div>

              {compactNote && (
                <div className="rounded border border-emerald-500/30 bg-emerald-950/30 px-2.5 py-1.5 text-[11px] text-emerald-300">
                  {compactNote}
                </div>
              )}
            </div>

            <div className="grid grid-cols-1 gap-3 pt-2 border-t border-zinc-800 sm:grid-cols-2">
              <div>
                <label className="block text-xs font-medium text-zinc-300 mb-1">Chief Agent Model</label>
                <input
                  value={chiefModel}
                  onChange={(e) => setChiefModel(e.target.value)}
                  className="w-full rounded-lg border border-zinc-800 bg-zinc-900 px-2.5 py-1.5 text-xs text-white font-mono"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-zinc-300 mb-1">Living Brief Synthesis Model</label>
                <input
                  value={synthesisModel}
                  onChange={(e) => setSynthesisModel(e.target.value)}
                  className="w-full rounded-lg border border-zinc-800 bg-zinc-900 px-2.5 py-1.5 text-xs text-white font-mono"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-zinc-300 mb-1">Gate 1.5 Decision Model (Jev)</label>
                <div className="flex items-center gap-2">
                  <input
                    value={decisionModel}
                    onChange={(e) => setDecisionModel(e.target.value)}
                    className="flex-1 rounded-lg border border-zinc-800 bg-zinc-900 px-2.5 py-1.5 text-xs text-white font-mono"
                  />
                  <label className="inline-flex items-center gap-1 text-xs text-zinc-300 shrink-0">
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
                <label className="block text-xs font-medium text-zinc-300 mb-1">Gate 2 Strict-Schema Triage</label>
                <input
                  value={triageModel}
                  onChange={(e) => setTriageModel(e.target.value)}
                  className="w-full rounded-lg border border-zinc-800 bg-zinc-900 px-2.5 py-1.5 text-xs text-white font-mono"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-zinc-300 mb-1">Max Active Streams</label>
                <input
                  type="number"
                  min={1}
                  max={100}
                  value={maxStreams}
                  onChange={(e) => setMaxStreams(Number(e.target.value))}
                  className="w-full rounded-lg border border-zinc-800 bg-zinc-900 px-2.5 py-1.5 text-xs text-white font-mono"
                />
              </div>
            </div>
          </div>

          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg border border-zinc-700 px-4 py-2 text-xs text-zinc-300 hover:bg-zinc-800"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={saving}
              className="rounded-lg bg-emerald-600 px-4 py-2 text-xs font-semibold text-white hover:bg-emerald-500 disabled:opacity-50"
            >
              {saving ? "Saving..." : "Save & Hot-Reload"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
