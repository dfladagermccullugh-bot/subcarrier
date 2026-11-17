import { Globe, Pin, Plus, Radio, Search, X, Zap } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../api";
import type { ChannelItem } from "../types";

export function StreamsDrawer({
  open,
  onClose,
  onChanged,
}: {
  open: boolean;
  onClose: () => void;
  onChanged: () => void;
}) {
  const [channels, setChannels] = useState<ChannelItem[]>([]);
  const [total, setTotal] = useState(0);
  const [activeOnly, setActiveOnly] = useState(true);
  const [search, setSearch] = useState("");
  const [country, setCountry] = useState("");
  const [language, setLanguage] = useState("");
  const [loading, setLoading] = useState(false);

  const [showCustom, setShowCustom] = useState(false);
  const [customName, setCustomName] = useState("");
  const [customUrl, setCustomUrl] = useState("");
  const [customCountry, setCustomCountry] = useState("US");
  const [customLang, setCustomLang] = useState("eng");

  const load = async () => {
    setLoading(true);
    try {
      const res = await api.getChannels({
        active_only: activeOnly,
        search: search || undefined,
        country: country || undefined,
        language: language || undefined,
        limit: 120,
      });
      setChannels(res.items);
      setTotal(res.total);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (open) {
      load();
    }
  }, [open, activeOnly, country, language]);

  if (!open) return null;

  const toggleActive = async (ch: ChannelItem) => {
    await api.updateChannel(ch.id, { is_active: !ch.is_active });
    await load();
    onChanged();
  };

  const togglePin = async (ch: ChannelItem) => {
    await api.updateChannel(ch.id, { is_pinned_rt: !ch.is_pinned_rt });
    await load();
    onChanged();
  };

  const handleAddCustom = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!customName.trim() || !customUrl.trim()) return;
    await api.addCustomChannel({
      name: customName.trim(),
      stream_url: customUrl.trim(),
      country: customCountry.trim() || "US",
      language: customLang.trim() || "eng",
    });
    setCustomName("");
    setCustomUrl("");
    setShowCustom(false);
    await load();
    onChanged();
  };

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-black/70 backdrop-blur-xs">
      <div className="flex h-full w-full max-w-3xl flex-col border-l border-zinc-800 bg-zinc-950 shadow-2xl">
        <div className="flex items-center justify-between border-b border-zinc-800 px-5 py-4">
          <div className="flex items-center gap-2.5">
            <Globe className="h-5 w-5 text-emerald-400" />
            <div>
              <h2 className="text-base font-semibold text-white">Global Vein Matrix & Stream Catalog</h2>
              <p className="text-xs text-zinc-400">
                {total.toLocaleString()} matching streams • Activate any country/language or pin to sub-second RT
              </p>
            </div>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => setShowCustom((v) => !v)}
              className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-500/40 bg-emerald-500/10 px-3 py-1.5 text-xs font-medium text-emerald-300 hover:bg-emerald-500/20"
            >
              <Plus className="h-3.5 w-3.5" />
              Add Custom HLS
            </button>
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg p-1.5 text-zinc-400 hover:bg-zinc-800 hover:text-white"
            >
              <X className="h-5 w-5" />
            </button>
          </div>
        </div>

        {showCustom && (
          <form onSubmit={handleAddCustom} className="border-b border-zinc-800 bg-zinc-900/60 p-4 space-y-3">
            <div className="text-xs font-medium text-emerald-300">Add Custom Live HLS (.m3u8) Stream</div>
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-4">
              <input
                value={customName}
                onChange={(e) => setCustomName(e.target.value)}
                placeholder="Channel Name (e.g. TVW Washington)"
                className="sm:col-span-2 rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-1.5 text-xs text-white"
              />
              <input
                value={customCountry}
                onChange={(e) => setCustomCountry(e.target.value)}
                placeholder="Country (US)"
                className="rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-1.5 text-xs text-white"
              />
              <input
                value={customLang}
                onChange={(e) => setCustomLang(e.target.value)}
                placeholder="Lang (eng)"
                className="rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-1.5 text-xs text-white"
              />
            </div>
            <div className="flex gap-2">
              <input
                value={customUrl}
                onChange={(e) => setCustomUrl(e.target.value)}
                placeholder="https://example.com/live/stream.m3u8"
                className="flex-1 rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-1.5 text-xs text-white font-mono"
              />
              <button
                type="submit"
                className="rounded-lg bg-emerald-600 px-4 py-1.5 text-xs font-semibold text-white hover:bg-emerald-500"
              >
                Activate Stream
              </button>
            </div>
          </form>
        )}

        <div className="flex flex-wrap items-center gap-2 border-b border-zinc-800 px-5 py-3 bg-zinc-900/30">
          <button
            type="button"
            onClick={() => setActiveOnly(true)}
            className={`rounded-md px-3 py-1 text-xs font-medium ${
              activeOnly ? "bg-emerald-500/20 text-emerald-300 border border-emerald-500/40" : "text-zinc-400 hover:text-white"
            }`}
          >
            Armed Veins Only
          </button>
          <button
            type="button"
            onClick={() => setActiveOnly(false)}
            className={`rounded-md px-3 py-1 text-xs font-medium ${
              !activeOnly ? "bg-emerald-500/20 text-emerald-300 border border-emerald-500/40" : "text-zinc-400 hover:text-white"
            }`}
          >
            All Global Catalog
          </button>

          <div className="relative flex-1 min-w-[180px]">
            <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-zinc-500" />
            <input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && load()}
              placeholder="Search name, city, US-WA..."
              className="w-full rounded-lg border border-zinc-800 bg-zinc-950 py-1.5 pl-8 pr-3 text-xs text-white focus:border-emerald-500 focus:outline-none"
            />
          </div>

          <select
            value={language}
            onChange={(e) => setLanguage(e.target.value)}
            className="rounded-lg border border-zinc-800 bg-zinc-950 px-2.5 py-1.5 text-xs text-zinc-200"
          >
            <option value="">All Languages</option>
            <option value="eng">English (eng)</option>
            <option value="spa">Spanish (spa)</option>
            <option value="ara">Arabic (ara)</option>
            <option value="fra">French (fra)</option>
            <option value="rus">Russian (rus)</option>
            <option value="zho">Chinese (zho)</option>
            <option value="fas">Farsi (fas)</option>
          </select>

          <input
            value={country}
            onChange={(e) => setCountry(e.target.value.toUpperCase())}
            placeholder="ISO (US, GB...)"
            maxLength={3}
            className="w-24 rounded-lg border border-zinc-800 bg-zinc-950 px-2.5 py-1.5 text-xs text-zinc-200"
          />

          <button
            type="button"
            onClick={load}
            className="rounded-lg border border-zinc-700 bg-zinc-800 px-3 py-1.5 text-xs font-medium text-white hover:bg-zinc-700"
          >
            Filter
          </button>
        </div>

        <div className="flex-1 overflow-y-auto divide-y divide-zinc-800/70 px-5">
          {loading ? (
            <div className="py-12 text-center text-xs text-zinc-500">Loading channel catalog...</div>
          ) : channels.length === 0 ? (
            <div className="py-12 text-center text-xs text-zinc-500">No channels match current filter.</div>
          ) : (
            channels.map((ch) => {
              const st = ch.runtime_state || "off";
              const dotColor =
                st === "streaming"
                  ? "bg-emerald-400 shadow-[0_0_8px_#34d399]"
                  : st === "connecting" || st === "reconnecting"
                  ? "bg-amber-400"
                  : ch.is_active
                  ? "bg-sky-400"
                  : "bg-zinc-700";

              return (
                <div key={ch.id} className="flex items-center justify-between py-3 gap-3">
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-2">
                      <span className={`h-2 w-2 shrink-0 rounded-full ${dotColor}`} />
                      <span className="truncate text-sm font-medium text-zinc-100">{ch.name}</span>
                      <span className="rounded bg-zinc-800 px-1.5 py-0.5 text-[10px] font-mono text-zinc-300">
                        {ch.country || "GL"}
                      </span>
                      {ch.region && (
                        <span className="rounded bg-sky-500/15 px-1.5 py-0.5 text-[10px] font-mono text-sky-300">
                          {ch.region}
                        </span>
                      )}
                      <span className="text-[11px] text-zinc-500">{ch.languages.join(", ")}</span>
                    </div>
                    <div className="mt-1 flex items-center gap-3 text-[11px] text-zinc-500">
                      <span>Health: {Math.round(ch.health_score * 100)}%</span>
                      <span>Pulses: {ch.total_pulses}</span>
                      <span>State: {st}</span>
                      {ch.verified_lang && <span className="text-emerald-400/90">Verified: {ch.verified_lang}</span>}
                    </div>
                  </div>

                  <div className="flex items-center gap-2 shrink-0">
                    <button
                      type="button"
                      onClick={() => togglePin(ch)}
                      title="Pin to sub-second Soniox Realtime WebSocket"
                      className={`inline-flex items-center gap-1 rounded-md border px-2 py-1 text-xs transition ${
                        ch.is_pinned_rt
                          ? "border-amber-500/50 bg-amber-500/20 text-amber-300"
                          : "border-zinc-800 bg-zinc-900 text-zinc-400 hover:text-zinc-200"
                      }`}
                    >
                      {ch.is_pinned_rt ? <Zap className="h-3 w-3" /> : <Pin className="h-3 w-3" />}
                      <span>RT</span>
                    </button>

                    <button
                      type="button"
                      onClick={() => toggleActive(ch)}
                      className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1 text-xs font-medium transition ${
                        ch.is_active
                          ? "bg-emerald-500/20 text-emerald-300 border border-emerald-500/40 hover:bg-red-500/20 hover:text-red-300 hover:border-red-500/40"
                          : "bg-zinc-800 text-zinc-300 hover:bg-emerald-600 hover:text-white"
                      }`}
                    >
                      <Radio className="h-3 w-3" />
                      <span>{ch.is_active ? "Armed" : "Activate"}</span>
                    </button>
                  </div>
                </div>
              );
            })
          )}
        </div>
      </div>
    </div>
  );
}
