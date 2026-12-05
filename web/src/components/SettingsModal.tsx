import { Tabs } from "@base-ui/react/tabs";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Bell, Check, CheckCircle2, Copy, Database, KeyRound, Sparkles, X, Zap } from "lucide-react";
import { useEffect, useState } from "react";
import { toast } from "sonner";
import { api } from "../api";
import type { KeysStatus } from "../types";
import { Button } from "./ui";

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
  const [models, setModels] = useState({
    chief_model: "",
    synthesis_model: "",
    triage_model: "",
    decision_model: "",
    enable_jev_gate: true,
    max_active_streams: 25,
    auto_infill_benched: false,
    pulse_retention_hours: 24,
  });
  const [webhookUrl, setWebhookUrl] = useState("");
  const [compacting, setCompacting] = useState(false);
  const [compactNote, setCompactNote] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    if (open && status) {
      setCompactNote(null);
      setModels({
        chief_model: status.chief_model,
        synthesis_model: status.synthesis_model,
        triage_model: status.triage_model,
        decision_model: status.decision_model,
        enable_jev_gate: status.enable_jev_gate,
        max_active_streams: status.max_active_streams,
        auto_infill_benched: Boolean(status.auto_infill_benched),
        pulse_retention_hours: status.pulse_retention_hours || 24,
      });
    }
  }, [open, status]);

  if (!open) return null;

  const badge = (it?: { configured: boolean; hint: string }) =>
    it?.configured ? (
      <span className="inline-flex items-center gap-1 type-mono text-[#0b7c76]">
        <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" /> {it.hint}
      </span>
    ) : (
      <span className="type-meta text-[#59636a]">Not set</span>
    );

  const inputCls = "h-10 w-full rounded-lg border border-[#c5ced4] bg-white px-3 type-mono text-[#1b2024] placeholder-[#59636a]";

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-[#1b2024]/30 p-4" onClick={onClose}>
      <div
        style={{ boxShadow: "var(--shadow-overlay)" }}
        className="w-full max-w-xl rounded-xl border border-[#e3e8ec] bg-white text-[#1b2024]"
        onClick={(e) => e.stopPropagation()}
      >
        <Tabs.Root value={tab} onValueChange={(v) => setTab(v as "keys" | "engine" | "mcp")}>
          <div className="flex items-center justify-between border-b border-[#e3e8ec] px-6 py-4">
            <div className="flex items-center gap-2">
              <KeyRound className="h-4 w-4 text-[#0b7c76]" aria-hidden="true" />
              <h2 className="type-title">Settings</h2>
            </div>
            <div className="flex items-center gap-3">
              <Tabs.List className="flex items-center gap-1 rounded-lg border border-[#e3e8ec] bg-[#f6f8f9] p-1">
                {([
                  ["keys", "Providers"],
                  ["engine", "Engine & Storage"],
                  ["mcp", "MCP Server"],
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
              <Button variant="ghost" size="icon" onClick={onClose} aria-label="Close settings">
                <X className="h-4 w-4" />
              </Button>
            </div>
          </div>

          <form
            onSubmit={async (e) => {
              e.preventDefault();
              setSaving(true);
              try {
                const payload: Record<string, unknown> = { ...models, alert_webhook_url: webhookUrl || undefined };
                for (const [k, v] of Object.entries(keys)) if (v) payload[k] = v;
                queryClient.setQueryData(["keysStatus"], await api.saveKeys(payload));
                setKeys({});
                setWebhookUrl("");
                toast.success("Settings saved");
                onSaved();
                onClose();
              } finally {
                setSaving(false);
              }
            }}
            className="max-h-[78vh] overflow-y-auto p-6 space-y-6"
          >
            <Tabs.Panel value="keys" className="space-y-6 outline-none">
              <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                <button
                  type="button"
                  onClick={() => {
                    setModels((m) => ({
                      ...m,
                      chief_model: "anthropic/claude-haiku-5.5",
                      synthesis_model: "anthropic/claude-haiku-5.5",
                      triage_model: "anthropic/claude-haiku-5.5",
                      decision_model: "typesafe/jev-1.14",
                      enable_jev_gate: true,
                    }));
                    toast.success("Selected Balanced Haiku 5.5 + JEV 1.14 preset");
                  }}
                  className="pressable flex items-start gap-3 rounded-lg border border-[#e3e8ec] bg-[#f6f8f9] p-4 text-left hover:border-[#0b7c76] hover:bg-[#e8f8f7] cursor-pointer"
                >
                  <Zap className="mt-0.5 h-4 w-4 shrink-0 text-[#0b7c76]" aria-hidden="true" />
                  <div className="space-y-1">
                    <div className="type-meta font-semibold text-[#1b2024]">Balanced & Fast</div>
                    <div className="type-meta text-[#59636a]">Claude Haiku 5.5 + JEV 1.14 (~$0.03/hr)</div>
                  </div>
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setModels((m) => ({
                      ...m,
                      chief_model: "openai/gpt-6.1-sol",
                      synthesis_model: "anthropic/claude-sonnet-5.5",
                      triage_model: "anthropic/claude-haiku-5.5",
                      decision_model: "typesafe/jev-1.14",
                      enable_jev_gate: true,
                    }));
                    toast.success("Selected Frontier GPT-6.1 Sol + Sonnet 5.5 preset");
                  }}
                  className="pressable flex items-start gap-3 rounded-lg border border-[#e3e8ec] bg-[#f6f8f9] p-4 text-left hover:border-[#0b7c76] hover:bg-[#e8f8f7] cursor-pointer"
                >
                  <Sparkles className="mt-0.5 h-4 w-4 shrink-0 text-[#1b2024]" aria-hidden="true" />
                  <div className="space-y-1">
                    <div className="type-meta font-semibold text-[#1b2024]">Frontier Synthesis</div>
                    <div className="type-meta text-[#59636a]">GPT-6.1 Sol + Claude Sonnet 5.5 Briefs</div>
                  </div>
                </button>
              </div>

              <div className="space-y-2">
                <div className="flex justify-between gap-2">
                  <label className="type-meta font-semibold text-[#1b2024]">OpenRouter API Key</label>
                  {badge(status?.openrouter_api_key)}
                </div>
                <input
                  type="password"
                  value={keys.openrouter_api_key || ""}
                  onChange={(e) => setKeys((p) => ({ ...p, openrouter_api_key: e.target.value }))}
                  placeholder="sk-or-v1-… (leave blank to keep existing)"
                  className={inputCls}
                />
              </div>

              <div className="space-y-4 border-t border-[#e3e8ec] pt-6">
                <div className="type-meta font-semibold text-[#59636a]">Speech-to-Text Providers (auto-failover enabled)</div>
                <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                  {STT_FIELDS.map((f) => (
                    <div key={f.key} className="space-y-2">
                      <div className="flex justify-between gap-2">
                        <label className="type-meta text-[#1b2024]">{f.label}</label>
                        {badge(status?.[f.key] as { configured: boolean; hint: string } | undefined)}
                      </div>
                      <input
                        type="password"
                        value={keys[f.key] || ""}
                        onChange={(e) => setKeys((p) => ({ ...p, [f.key]: e.target.value }))}
                        placeholder={f.placeholder}
                        className={inputCls}
                      />
                    </div>
                  ))}
                </div>
              </div>
            </Tabs.Panel>

            <Tabs.Panel value="engine" className="space-y-6 outline-none">
              <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                {([
                  ["chief_model", "Chief Analyst Model"],
                  ["synthesis_model", "Living Brief Model"],
                ] as const).map(([k, lbl]) => (
                  <div key={k} className="space-y-2">
                    <label className="block type-meta font-semibold text-[#1b2024]">{lbl}</label>
                    <input value={models[k]} onChange={(e) => setModels((m) => ({ ...m, [k]: e.target.value }))} className={inputCls} />
                  </div>
                ))}
                <div className="space-y-2">
                  <label className="block type-meta font-semibold text-[#1b2024]">Gate 1.5 Decision Model</label>
                  <div className="flex items-center gap-2">
                    <input
                      value={models.decision_model}
                      onChange={(e) => setModels((m) => ({ ...m, decision_model: e.target.value }))}
                      className={`${inputCls} flex-1`}
                    />
                    <label className="inline-flex items-center gap-1.5 type-meta text-[#1b2024] cursor-pointer">
                      <input
                        type="checkbox"
                        checked={models.enable_jev_gate}
                        onChange={(e) => setModels((m) => ({ ...m, enable_jev_gate: e.target.checked }))}
                      />
                      <span>On</span>
                    </label>
                  </div>
                </div>
                <div className="space-y-2">
                  <label className="block type-meta font-semibold text-[#1b2024]">Gate 2 Triage Model</label>
                  <input value={models.triage_model} onChange={(e) => setModels((m) => ({ ...m, triage_model: e.target.value }))} className={inputCls} />
                </div>
              </div>

              <div className="grid grid-cols-1 gap-4 border-t border-[#e3e8ec] pt-6 sm:grid-cols-2">
                <div className="space-y-2">
                  <label className="block type-meta font-semibold text-[#1b2024]">Max Concurrent Streams</label>
                  <input
                    type="number"
                    min={1}
                    max={100}
                    value={models.max_active_streams}
                    onChange={(e) => setModels((m) => ({ ...m, max_active_streams: Number(e.target.value) }))}
                    className={inputCls}
                  />
                </div>
                <div className="space-y-2">
                  <label className="inline-flex items-center gap-1.5 type-meta font-semibold text-[#1b2024]">
                    <Database className="h-4 w-4 text-[#0b7c76]" aria-hidden="true" />
                    <span>Hot Transcript Retention (Hours)</span>
                  </label>
                  <div className="flex items-center gap-2">
                    <input
                      type="number"
                      min={2}
                      max={720}
                      value={models.pulse_retention_hours}
                      onChange={(e) => setModels((m) => ({ ...m, pulse_retention_hours: Number(e.target.value) }))}
                      className={`${inputCls} w-24`}
                    />
                    <Button
                      variant="secondary"
                      disabled={compacting}
                      onClick={async () => {
                        setCompacting(true);
                        try {
                          const r = await api.compactStorage();
                          setCompactNote(`Compacted ${r.hourly_rollup_rows} hourly buckets · Pruned ${r.pruned_pulses} segments · DB ${r.db_size_mb} MB`);
                          onSaved();
                        } finally {
                          setCompacting(false);
                        }
                      }}
                    >
                      {compacting ? "Compacting…" : "Compact DB"}
                    </Button>
                  </div>
                </div>
              </div>

              {compactNote && (
                <div className="rounded-lg border border-[#0b7c76] bg-[#e8f8f7] px-4 py-3 type-meta text-[#086560]">{compactNote}</div>
              )}

              <div className="space-y-2">
                <div className="flex justify-between gap-2">
                  <label className="inline-flex items-center gap-1.5 type-meta font-semibold text-[#1b2024]">
                    <Bell className="h-4 w-4 text-[#b45309]" aria-hidden="true" />
                    <span>Outbound Surge Webhook (Slack / Discord / CloudEvents)</span>
                  </label>
                  {badge(status?.alert_webhook_url)}
                </div>
                <input
                  value={webhookUrl}
                  onChange={(e) => setWebhookUrl(e.target.value)}
                  placeholder="https://discord.com/api/webhooks/… (or 'clear')"
                  className={inputCls}
                />
              </div>

              <label className="flex items-center gap-2 type-meta text-[#1b2024] cursor-pointer">
                <input
                  type="checkbox"
                  checked={models.auto_infill_benched}
                  onChange={(e) => setModels((m) => ({ ...m, auto_infill_benched: e.target.checked }))}
                />
                <span>Auto-replace offline streams strictly within active Bucket rules</span>
              </label>
            </Tabs.Panel>

            <Tabs.Panel value="mcp" className="space-y-4 outline-none">
              <p className="type-meta text-[#40494f]">
                Subcarrier serves a built-in <strong className="text-[#1b2024]">MCP v2 Server</strong> at{" "}
                <code className="rounded bg-[#f6f8f9] px-2 py-0.5 type-mono text-[#0b7c76]">
                  {mcpInfo?.http_url || "http://localhost:8000/mcp/"}
                </code>{" "}
                for OpenCode, Claude Desktop, and custom agents.
              </p>
              {mcpInfo && (
                <div className="space-y-2">
                  <div className="flex items-center justify-between type-meta">
                    <span className="font-semibold text-[#1b2024]">Streamable HTTP (`mcp.json`)</span>
                    <button
                      type="button"
                      onClick={() => {
                        navigator.clipboard.writeText(JSON.stringify(mcpInfo.client_configs.streamable_http, null, 2));
                        setCopied(true);
                        setTimeout(() => setCopied(false), 1500);
                      }}
                      className="pressable inline-flex items-center gap-1 font-semibold text-[#0b7c76] hover:text-[#086560] cursor-pointer"
                    >
                      {copied ? <Check className="h-4 w-4" /> : <Copy className="h-4 w-4" />}
                      <span>{copied ? "Copied" : "Copy"}</span>
                    </button>
                  </div>
                  <pre className="overflow-x-auto rounded-lg border border-[#e3e8ec] bg-[#f6f8f9] p-4 type-mono text-[#1b2024]">
                    {JSON.stringify(mcpInfo.client_configs.streamable_http, null, 2)}
                  </pre>
                </div>
              )}
            </Tabs.Panel>

            <div className="flex justify-end gap-2 border-t border-[#e3e8ec] pt-6">
              <Button variant="secondary" onClick={onClose}>
                Cancel
              </Button>
              <Button type="submit" variant="primary" disabled={saving}>
                {saving ? "Saving…" : "Save Settings"}
              </Button>
            </div>
          </form>
        </Tabs.Root>
      </div>
    </div>
  );
}
