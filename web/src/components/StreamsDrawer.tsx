import { Tabs } from "@base-ui/react/tabs";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Activity, Check, Globe, Pin, Plus, Radio, Search, Trash2, X, Zap } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { api } from "../api";
import type { ChannelItem, ProbeChannelResult, ProbeSummary } from "../types";

const QUICK_COUNTRIES = ["US", "CA", "GB", "FR", "DE", "QA", "SA", "AE", "IL", "IN", "JP", "KR", "AU", "ZA", "BR", "MX"];

export function StreamsDrawer({ open, onClose, onChanged }: { open: boolean; onClose: () => void; onChanged: () => void }) {
  const queryClient = useQueryClient();
  const [tab, setTab] = useState<"baskets" | "catalog" | "studio">("baskets");
  const [search, setSearch] = useState("");
  const [appliedSearch, setAppliedSearch] = useState("");
  const [country, setCountry] = useState("");
  const [language, setLanguage] = useState("");
  const [categoryFilter, setCategoryFilter] = useState("");
  const [hideNonOsint, setHideNonOsint] = useState(true);
  const [applyingBasketId, setApplyingBasketId] = useState<string | null>(null);
  const [togglingInfill, setTogglingInfill] = useState(false);

  const [basketName, setBasketName] = useState("");
  const [selCountries, setSelCountries] = useState<string[]>([]);
  const [extraCountryInput, setExtraCountryInput] = useState("");
  const [selLanguages, setSelLanguages] = useState<string[]>([]);
  const [selCategories, setSelCategories] = useState<string[]>(["news", "business", "legislative"]);
  const [basketSearch, setBasketSearch] = useState("");
  const [manualIds, setManualIds] = useState<string[]>([]);
  const [basketCap, setBasketCap] = useState(25);
  const [basketAutoInfill, setBasketAutoInfill] = useState<"inherit" | "on" | "off">("inherit");
  const [preview, setPreview] = useState<{ count: number; names: string[] } | null>(null);
  const [savingBasket, setSavingBasket] = useState(false);

  const [probing, setProbing] = useState(false);
  const [autoBenchDead, setAutoBenchDead] = useState(true);
  const [probeSummary, setProbeSummary] = useState<ProbeSummary | null>(null);
  const [probeByChannel, setProbeByChannel] = useState<Record<string, ProbeChannelResult>>({});
  const [customForm, setCustomForm] = useState({ name: "", url: "", country: "US", lang: "eng" });

  const { data: activeRes } = useQuery({ queryKey: ["channels", "active"], queryFn: () => api.getChannels({ active_only: true, limit: 100 }), enabled: open });
  const { data: basketsRes } = useQuery({ queryKey: ["baskets"], queryFn: api.getBaskets, enabled: open });
  const { data: facets } = useQuery({ queryKey: ["channelFacets"], queryFn: api.getChannelFacets, enabled: open, staleTime: 120_000 });
  const { data: keysStatus } = useQuery({ queryKey: ["keysStatus"], queryFn: api.getKeysStatus, enabled: open });
  const { data: catalogRes, isFetching: loadingCatalog } = useQuery({
    queryKey: ["channels", "catalog", appliedSearch, country, language, categoryFilter, hideNonOsint],
    queryFn: () => api.getChannels({ active_only: false, search: appliedSearch || undefined, countries: country || undefined, languages: language || undefined, categories: categoryFilter || undefined, exclude_non_osint: hideNonOsint || undefined, limit: 120 }),
    enabled: open && tab === "catalog",
  });

  if (!open) return null;
  const activeChannels = activeRes?.items ?? [];
  const catalogChannels = catalogRes?.items ?? [];
  const baskets = basketsRes?.items ?? [];
  const globalAutoInfill = Boolean(keysStatus?.auto_infill_benched);

  const invalidateDrawer = async () => {
    await Promise.all((["channels", "baskets", "keysStatus"] as const).map((k) => queryClient.invalidateQueries({ queryKey: [k] })));
    onChanged();
  };
  const toggleItem = (arr: string[], val: string, setter: (v: string[]) => void) => { setter(arr.includes(val) ? arr.filter((x) => x !== val) : [...arr, val]); setPreview(null); };
  const combinedCountries = () => Array.from(new Set([...selCountries, ...extraCountryInput.split(",").map((s) => s.trim().toUpperCase()).filter(Boolean)]));

  const renderChannelRow = (ch: ChannelItem, allowManualPick = false) => {
    const st = ch.runtime_state || "off";
    const dot = st === "streaming" ? "bg-emerald-400" : st === "connecting" || st === "reconnecting" ? "bg-amber-400" : ch.is_active ? "bg-sky-400" : "bg-zinc-600";
    const inManual = manualIds.includes(ch.id);
    const probe = probeByChannel[ch.id];

    return (
      <div key={ch.id} className="flex items-center justify-between gap-3 py-3">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <span className={`h-2 w-2 shrink-0 rounded-full ${dot}`} />
            <span className="truncate text-sm font-medium text-zinc-100">{ch.name}</span>
            <span className="text-xs text-zinc-500">{ch.country || "GL"} · {ch.category} · {ch.languages.slice(0, 2).join(", ")}</span>
          </div>
          <div className="mt-0.5 flex flex-wrap items-center gap-3 pl-4 text-[11px] text-zinc-500">
            <span>Health {Math.round(ch.health_score * 100)}%</span>
            {ch.total_pulses > 0 && <span>{ch.total_pulses} segments</span>}
            {probe && <span className={probe.ok ? "text-emerald-400" : "text-rose-400"}>{probe.ok ? `Live (${probe.elapsed_sec}s · speech ${Math.round(probe.speech_ratio * 100)}%)` : `Offline (${probe.error || "failed"})`}</span>}
          </div>
        </div>
        <div className="flex items-center gap-1.5 shrink-0">
          {allowManualPick && (
            <button type="button" onClick={() => toggleItem(manualIds, ch.id, setManualIds)} className={`inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 text-xs transition ${inManual ? "border-sky-400/50 bg-sky-500/15 text-sky-200" : "border-white/[0.08] bg-white/[0.03] text-zinc-400 hover:text-white"}`}>
              {inManual ? <Check className="h-3 w-3" /> : <Plus className="h-3 w-3" />}<span>Pick</span>
            </button>
          )}
          <button type="button" onClick={async () => { await api.updateChannel(ch.id, { is_pinned_rt: !ch.is_pinned_rt }); await invalidateDrawer(); }} title="Pin priority channel" className={`inline-flex items-center gap-1 rounded-lg border px-2 py-1 text-xs transition ${ch.is_pinned_rt ? "border-amber-400/40 bg-amber-500/15 text-amber-200" : "border-white/[0.08] bg-white/[0.03] text-zinc-400 hover:text-zinc-200"}`}>
            {ch.is_pinned_rt ? <Zap className="h-3 w-3" /> : <Pin className="h-3 w-3" />}
          </button>
          <button type="button" onClick={async () => { await api.updateChannel(ch.id, { is_active: !ch.is_active }); await invalidateDrawer(); }} className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1 text-xs font-medium transition ${ch.is_active ? "border border-emerald-400/35 bg-emerald-500/15 text-emerald-200 hover:border-rose-400/40 hover:bg-rose-500/15 hover:text-rose-200" : "bg-white/[0.08] text-zinc-200 hover:bg-emerald-500 hover:text-zinc-950"}`}>
            <Radio className="h-3 w-3" /><span>{ch.is_active ? "Active" : "Add"}</span>
          </button>
        </div>
      </div>
    );
  };

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-black/70 backdrop-blur-sm" onClick={onClose}>
      <div className="flex h-full w-full max-w-3xl flex-col border-l border-white/[0.08] bg-[#121217] text-zinc-100 shadow-2xl" onClick={(e) => e.stopPropagation()}>
        <Tabs.Root value={tab} onValueChange={(v) => setTab(v as "baskets" | "catalog" | "studio")} className="flex h-full flex-col">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-white/[0.07] px-6 py-4">
            <div className="flex items-center gap-2.5"><Globe className="h-4 w-4 text-emerald-400" /><h2 className="text-base font-semibold text-white">TV Channels & Baskets</h2></div>
            <div className="flex items-center gap-3">
              <Tabs.List className="flex items-center gap-1 rounded-xl bg-white/[0.04] p-1">
                {([["baskets", `Lineup (${activeChannels.length})`], ["catalog", "All Channels"], ["studio", "Custom Builder"]] as const).map(([id, lbl]) => (
                  <Tabs.Tab key={id} value={id} className="rounded-lg px-3 py-1 text-xs font-medium text-zinc-400 transition data-[active]:bg-white/[0.11] data-[active]:text-white hover:text-zinc-200">{lbl}</Tabs.Tab>
                ))}
              </Tabs.List>
              <button type="button" onClick={onClose} className="rounded-lg p-1.5 text-zinc-400 hover:bg-white/[0.06] hover:text-white"><X className="h-4 w-4" /></button>
            </div>
          </div>

          <Tabs.Panel value="baskets" className="flex-1 overflow-y-auto px-6 py-5 space-y-6 outline-none">
            <div className="space-y-2.5">
              <div className="flex items-center justify-between">
                <h3 className="text-xs font-medium text-zinc-400">One-click channel baskets</h3>
                <button type="button" onClick={() => setTab("studio")} className="text-xs text-emerald-400 hover:text-emerald-300">+ Build custom basket</button>
              </div>
              <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
                {baskets.map((bsk) => (
                  <div key={bsk.id} onClick={async () => {
                    if (applyingBasketId) return;
                    setApplyingBasketId(bsk.id); setProbeSummary(null);
                    try { const res = await api.applyBasket(bsk.id, true); toast.success(`Switched to ${res.label} (${res.activated_count} channels)`); await invalidateDrawer(); }
                    finally { setApplyingBasketId(null); }
                  }} className={`group flex cursor-pointer items-start justify-between gap-3 rounded-xl border p-3.5 transition ${bsk.is_active_basket ? "border-emerald-400/45 bg-emerald-500/10" : "border-white/[0.07] bg-white/[0.02] hover:border-white/[0.16] hover:bg-white/[0.04]"}`}>
                    <div className="min-w-0 space-y-1">
                      <div className="flex items-center gap-2">
                        <span className="truncate text-sm font-medium text-white">{applyingBasketId === bsk.id ? "Switching…" : bsk.name}</span>
                        {bsk.is_active_basket && <span className="rounded-full bg-emerald-500/20 px-2 py-0.5 text-[10px] font-medium text-emerald-300">Active</span>}
                      </div>
                      <p className="line-clamp-2 text-xs text-zinc-400">{bsk.description || [bsk.countries.join(", ") || "Global", bsk.languages.join(", ") || "All languages"].join(" · ")}</p>
                    </div>
                    {!bsk.is_builtin && (
                      <button type="button" onClick={async (e) => { e.stopPropagation(); await api.deleteBasket(bsk.id); await invalidateDrawer(); }} title="Delete custom basket" className="shrink-0 rounded p-1 text-zinc-500 hover:bg-white/[0.06] hover:text-rose-400">
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    )}
                  </div>
                ))}
              </div>
            </div>

            <div className="space-y-3 border-t border-white/[0.07] pt-5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h3 className="text-sm font-semibold text-white">Active Channels ({activeChannels.length})</h3>
                  <p className="text-xs text-zinc-500">Stations Subcarrier listens to when Live Listening is turned on</p>
                </div>
                <div className="flex items-center gap-3">
                  <label className="inline-flex items-center gap-1.5 text-xs text-zinc-400 cursor-pointer"><input type="checkbox" checked={autoBenchDead} onChange={(e) => setAutoBenchDead(e.target.checked)} /><span>Bench offline</span></label>
                  <button type="button" disabled={probing || activeChannels.length === 0} onClick={async () => {
                    setProbing(true);
                    try { const s = await api.probeChannels(autoBenchDead); setProbeSummary(s); setProbeByChannel(Object.fromEntries(s.results.map((r) => [r.id, r]))); await invalidateDrawer(); }
                    finally { setProbing(false); }
                  }} className="inline-flex items-center gap-1.5 rounded-lg border border-white/[0.09] bg-white/[0.04] px-3 py-1.5 text-xs font-medium text-zinc-200 transition hover:bg-white/[0.08] disabled:opacity-50">
                    <Activity className={`h-3.5 w-3.5 ${probing ? "animate-spin text-emerald-400" : ""}`} /><span>{probing ? "Testing streams…" : "Check Health"}</span>
                  </button>
                </div>
              </div>
              {probeSummary && (
                <div className="flex items-center justify-between rounded-xl border border-white/[0.08] bg-white/[0.03] px-3.5 py-2.5 text-xs text-zinc-200">
                  <span>Stream check: <strong>{probeSummary.live_count}</strong> live of <strong>{probeSummary.probed_count}</strong> tested{probeSummary.benched_count > 0 && ` · removed ${probeSummary.benched_count} offline stream(s)`}</span>
                  <button type="button" onClick={() => setProbeSummary(null)} className="text-zinc-400 hover:text-white">Dismiss</button>
                </div>
              )}
              <div className="divide-y divide-white/[0.06]">
                {activeChannels.length === 0 ? <p className="py-10 text-center text-xs text-zinc-500">No active channels selected. Pick a Basket above or browse All Channels.</p> : activeChannels.map((ch) => renderChannelRow(ch, false))}
              </div>
            </div>
          </Tabs.Panel>

          <Tabs.Panel value="catalog" className="flex flex-1 flex-col overflow-hidden outline-none">
            <div className="border-b border-white/[0.07] px-6 py-3.5 space-y-2.5">
              <div className="flex flex-wrap items-center gap-2">
                <div className="relative flex-1 min-w-[180px]">
                  <Search className="pointer-events-none absolute left-3 top-2 h-3.5 w-3.5 text-zinc-500" />
                  <input value={search} onChange={(e) => setSearch(e.target.value)} onKeyDown={(e) => e.key === "Enter" && setAppliedSearch(search)} placeholder="Search 6,300+ stations, networks, regions…" className="w-full rounded-lg border border-white/[0.09] bg-black/30 py-1.5 pl-8 pr-3 text-xs text-white placeholder-zinc-500 focus:border-emerald-400/50 focus:outline-none" />
                </div>
                <select value={categoryFilter} onChange={(e) => setCategoryFilter(e.target.value)} className="rounded-lg border border-white/[0.09] bg-[#16161c] px-2.5 py-1.5 text-xs text-zinc-200">
                  <option value="">All Themes</option>
                  {["news", "business", "legislative", "weather", "documentary", "general"].map((c) => <option key={c} value={c}>{c[0].toUpperCase() + c.slice(1)}</option>)}
                </select>
                <select value={language} onChange={(e) => setLanguage(e.target.value)} className="rounded-lg border border-white/[0.09] bg-[#16161c] px-2.5 py-1.5 text-xs text-zinc-200">
                  <option value="">All Languages</option>
                  {[["eng", "English"], ["ara", "Arabic"], ["spa", "Spanish"], ["fra", "French"], ["rus", "Russian"], ["zho", "Chinese"], ["fas", "Farsi"], ["deu", "German"], ["jpn", "Japanese"]].map(([c, l]) => <option key={c} value={c}>{l}</option>)}
                </select>
                <input value={country} onChange={(e) => setCountry(e.target.value.toUpperCase())} placeholder="ISO (US,GB)" maxLength={12} className="w-24 rounded-lg border border-white/[0.09] bg-black/30 px-2.5 py-1.5 font-mono text-xs text-zinc-200" />
                <button type="button" onClick={() => setAppliedSearch(search)} className="rounded-lg bg-white/[0.09] px-3 py-1.5 text-xs font-medium text-white hover:bg-white/[0.15]">Filter</button>
              </div>
              <div className="flex items-center justify-between text-[11px] text-zinc-500">
                <span>{(catalogRes?.total ?? 0).toLocaleString()} matching channels</span>
                <label className="inline-flex items-center gap-1.5 cursor-pointer text-zinc-400"><input type="checkbox" checked={hideNonOsint} onChange={(e) => setHideNonOsint(e.target.checked)} /><span>Hide entertainment, music & shopping</span></label>
              </div>
            </div>
            <div className="flex-1 overflow-y-auto divide-y divide-white/[0.06] px-6">
              {loadingCatalog ? <div className="py-14 text-center text-xs text-zinc-500">Loading channels…</div> : catalogChannels.length === 0 ? <div className="py-14 text-center text-xs text-zinc-500">No channels match those filters.</div> : catalogChannels.map((ch) => renderChannelRow(ch, true))}
            </div>
          </Tabs.Panel>

          <Tabs.Panel value="studio" className="flex-1 overflow-y-auto px-6 py-5 space-y-6 outline-none">
            <form onSubmit={async (e) => {
              e.preventDefault();
              const cList = combinedCountries();
              const finalName = basketName.trim() || [cList.join("+") || "Global", selLanguages.join("+") || "All-Lang", selCategories.slice(0, 2).join("+") || (manualIds.length ? "Manual" : "Mix")].join(" · ");
              setSavingBasket(true);
              try {
                const res = await api.saveBasket({ name: finalName, countries: cList, languages: selLanguages, categories: selCategories, search_query: basketSearch, manual_channel_ids: manualIds, max_channels: basketCap, auto_infill: basketAutoInfill === "inherit" ? null : basketAutoInfill === "on", activate_now: true });
                toast.success(`Saved & armed "${res.basket.name}"`); setBasketName(""); setPreview(null); setTab("baskets"); await invalidateDrawer();
              } finally { setSavingBasket(false); }
            }} className="space-y-4">
              <div>
                <h3 className="text-sm font-semibold text-white">Custom Basket Studio</h3>
                <p className="text-xs text-zinc-400">Combine countries, languages, and broadcast themes—plus hand-picked stations ({manualIds.length} picked)—into a reusable preset.</p>
              </div>
              <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-3">
                <input value={basketName} onChange={(e) => setBasketName(e.target.value)} placeholder="Basket Name (e.g. G7 + Gulf News)" className="sm:col-span-2 rounded-lg border border-white/[0.09] bg-black/30 px-3 py-2 text-xs text-white focus:border-emerald-400/50 focus:outline-none" />
                <div className="flex items-center gap-2">
                  <span className="text-xs text-zinc-400">Max:</span>
                  <input type="number" min={1} max={100} value={basketCap} onChange={(e) => setBasketCap(Number(e.target.value))} className="w-16 rounded-lg border border-white/[0.09] bg-black/30 px-2.5 py-2 font-mono text-xs text-white" />
                  <select value={basketAutoInfill} onChange={(e) => setBasketAutoInfill(e.target.value as "inherit" | "on" | "off")} className="flex-1 rounded-lg border border-white/[0.09] bg-[#16161c] px-2 py-2 text-xs text-zinc-200">
                    <option value="inherit">Infill: Default</option><option value="off">Infill: Off</option><option value="on">Infill: On</option>
                  </select>
                </div>
              </div>
              <input value={basketSearch} onChange={(e) => { setBasketSearch(e.target.value); setPreview(null); }} placeholder="Optional network or region keyword (e.g. BBC, Bloomberg, US-CA)…" className="w-full rounded-lg border border-white/[0.09] bg-black/30 px-3 py-2 text-xs text-white focus:border-emerald-400/50 focus:outline-none" />

              <div className="space-y-1.5">
                <div className="text-xs font-medium text-zinc-400">Themes</div>
                <div className="flex flex-wrap gap-1.5">
                  {(facets?.categories || []).slice(0, 14).map((cat) => {
                    const act = selCategories.includes(cat.id);
                    return <button key={cat.id} type="button" onClick={() => toggleItem(selCategories, cat.id, setSelCategories)} className={`inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 text-xs transition ${act ? "border-emerald-400/50 bg-emerald-500/15 text-emerald-200" : "border-white/[0.07] bg-white/[0.02] text-zinc-400 hover:text-zinc-200"}`}>{act && <Check className="h-3 w-3 text-emerald-400" />}<span>{cat.id}</span></button>;
                  })}
                </div>
              </div>
              <div className="space-y-1.5">
                <div className="text-xs font-medium text-zinc-400">Spoken Languages (blank = all)</div>
                <div className="flex flex-wrap gap-1.5">
                  {(facets?.languages || []).slice(0, 14).map((lg) => {
                    const act = selLanguages.includes(lg.code);
                    return <button key={lg.code} type="button" onClick={() => toggleItem(selLanguages, lg.code, setSelLanguages)} className={`inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 text-xs transition ${act ? "border-sky-400/50 bg-sky-500/15 text-sky-200" : "border-white/[0.07] bg-white/[0.02] text-zinc-400 hover:text-zinc-200"}`}>{act && <Check className="h-3 w-3 text-sky-400" />}<span>{lg.label}</span></button>;
                  })}
                </div>
              </div>
              <div className="space-y-1.5">
                <div className="text-xs font-medium text-zinc-400">Countries (blank = global)</div>
                <div className="flex flex-wrap items-center gap-1.5">
                  {QUICK_COUNTRIES.map((cc) => <button key={cc} type="button" onClick={() => toggleItem(selCountries, cc, setSelCountries)} className={`rounded-lg border px-2 py-1 font-mono text-xs transition ${selCountries.includes(cc) ? "border-emerald-400/50 bg-emerald-500/15 text-emerald-200" : "border-white/[0.07] bg-white/[0.02] text-zinc-400 hover:text-zinc-200"}`}>{cc}</button>)}
                  <input value={extraCountryInput} onChange={(e) => { setExtraCountryInput(e.target.value.toUpperCase()); setPreview(null); }} placeholder="+ ISO (IT, UA…)" className="w-32 rounded-lg border border-white/[0.09] bg-black/30 px-2.5 py-1 font-mono text-xs text-white" />
                </div>
              </div>

              {preview && <div className="rounded-xl border border-white/[0.08] bg-white/[0.03] p-3 text-xs text-zinc-300"><strong className="text-emerald-400">{preview.count}</strong> channels matched: <span className="text-zinc-400">{preview.names.join(" · ")}</span></div>}
              <div className="flex justify-end gap-2">
                <button type="button" onClick={async () => { const res = await api.previewBasket({ countries: combinedCountries(), languages: selLanguages, categories: selCategories, search_query: basketSearch, manual_channel_ids: manualIds, limit: basketCap }); setPreview({ count: res.count, names: res.channels.slice(0, 10).map((c) => `${c.name} (${c.country})`) }); }} className="rounded-lg border border-white/[0.09] bg-white/[0.04] px-3.5 py-1.5 text-xs font-medium text-zinc-200 hover:bg-white/[0.08]">Preview Match</button>
                <button type="submit" disabled={savingBasket} className="rounded-lg bg-emerald-500 px-4 py-1.5 text-xs font-semibold text-zinc-950 hover:bg-emerald-400 disabled:opacity-50">{savingBasket ? "Saving…" : "Save & Activate Basket"}</button>
              </div>
            </form>

            <form onSubmit={async (e) => {
              e.preventDefault();
              if (!customForm.name.trim() || !customForm.url.trim()) return;
              await api.addCustomChannel({ name: customForm.name.trim(), stream_url: customForm.url.trim(), country: customForm.country.trim() || "US", language: customForm.lang.trim() || "eng" });
              toast.success(`Added custom stream "${customForm.name.trim()}"`); setCustomForm({ name: "", url: "", country: "US", lang: "eng" }); setTab("baskets"); await invalidateDrawer();
            }} className="space-y-3 border-t border-white/[0.07] pt-5">
              <div><h3 className="text-sm font-semibold text-white">Add Custom HLS (.m3u8) Stream</h3><p className="text-xs text-zinc-400">Add any direct public municipal, parliamentary, or broadcast HLS URL.</p></div>
              <div className="grid grid-cols-1 gap-2 sm:grid-cols-4">
                <input value={customForm.name} onChange={(e) => setCustomForm((f) => ({ ...f, name: e.target.value }))} placeholder="Station Name" className="sm:col-span-2 rounded-lg border border-white/[0.09] bg-black/30 px-3 py-1.5 text-xs text-white" />
                <input value={customForm.country} onChange={(e) => setCustomForm((f) => ({ ...f, country: e.target.value }))} placeholder="Country (US)" className="rounded-lg border border-white/[0.09] bg-black/30 px-3 py-1.5 font-mono text-xs text-white" />
                <input value={customForm.lang} onChange={(e) => setCustomForm((f) => ({ ...f, lang: e.target.value }))} placeholder="Lang (eng)" className="rounded-lg border border-white/[0.09] bg-black/30 px-3 py-1.5 font-mono text-xs text-white" />
              </div>
              <div className="flex gap-2">
                <input value={customForm.url} onChange={(e) => setCustomForm((f) => ({ ...f, url: e.target.value }))} placeholder="https://example.com/live/stream.m3u8" className="flex-1 rounded-lg border border-white/[0.09] bg-black/30 px-3 py-1.5 font-mono text-xs text-white" />
                <button type="submit" className="rounded-lg bg-white/[0.1] px-4 py-1.5 text-xs font-medium text-white hover:bg-white/[0.16]">Add Stream</button>
              </div>
            </form>

            <div className="flex items-center justify-between rounded-xl border border-white/[0.07] bg-white/[0.02] p-3.5 text-xs">
              <div><div className="font-medium text-zinc-200">Opt-In Scoped Self-Healing</div><div className="text-zinc-500">Automatically replace benched streams strictly within your active Basket rules</div></div>
              <button type="button" disabled={togglingInfill} onClick={async () => { setTogglingInfill(true); try { await api.saveKeys({ auto_infill_benched: !globalAutoInfill }); await invalidateDrawer(); } finally { setTogglingInfill(false); } }} className={`rounded-full px-3 py-1 font-medium transition ${globalAutoInfill ? "bg-emerald-500/20 text-emerald-300" : "bg-white/[0.06] text-zinc-400"}`}>{globalAutoInfill ? "Enabled" : "Disabled"}</button>
            </div>
          </Tabs.Panel>
        </Tabs.Root>
      </div>
    </div>
  );
}
