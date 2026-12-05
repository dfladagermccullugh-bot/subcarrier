import { Tabs } from "@base-ui/react/tabs";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Activity, Check, Globe, Pin, Plus, Radio, Search, Trash2, X, Zap } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { api } from "../api";
import type { ChannelItem, ProbeChannelResult, ProbeSummary } from "../types";
import { Button, ChannelRowsSkeleton, EmptyState, SelectField } from "./ui";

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
    queryFn: () =>
      api.getChannels({
        active_only: false,
        search: appliedSearch || undefined,
        countries: country || undefined,
        languages: language || undefined,
        categories: categoryFilter || undefined,
        exclude_non_osint: hideNonOsint || undefined,
        limit: 120,
      }),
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
  const toggleItem = (arr: string[], val: string, setter: (v: string[]) => void) => {
    setter(arr.includes(val) ? arr.filter((x) => x !== val) : [...arr, val]);
    setPreview(null);
  };
  const combinedCountries = () =>
    Array.from(new Set([...selCountries, ...extraCountryInput.split(",").map((s) => s.trim().toUpperCase()).filter(Boolean)]));

  const inputCls = "h-10 rounded-lg border border-[#c5ced4] bg-white px-4 type-meta text-[#1b2024] placeholder-[#59636a]";

  const renderChannelRow = (ch: ChannelItem, allowManualPick = false) => {
    const st = ch.runtime_state || "off";
    const dot =
      st === "streaming" ? "bg-[#0b7c76]" : st === "connecting" || st === "reconnecting" ? "bg-[#b45309]" : ch.is_active ? "bg-[#637381]" : "bg-[#c5ced4]";
    const inManual = manualIds.includes(ch.id);
    const probe = probeByChannel[ch.id];

    return (
      <div key={ch.id} className="flex items-center justify-between gap-4 py-4">
        <div className="min-w-0 flex-1 space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <span className={`h-2 w-2 shrink-0 rounded-full ${dot}`} aria-hidden="true" />
            <span className="truncate type-body font-semibold text-[#1b2024]">{ch.name}</span>
            <span className="type-mono text-[#59636a]">
              {ch.country || "GL"} · {ch.category} · {ch.languages.slice(0, 2).join(", ")}
            </span>
          </div>
          <div className="flex flex-wrap items-center gap-4 pl-4 type-mono text-[#59636a]">
            <span>Health {Math.round(ch.health_score * 100)}%</span>
            {ch.total_pulses > 0 && <span>{ch.total_pulses} segments</span>}
            {probe && (
              <span className={probe.ok ? "text-[#0b7c76]" : "text-[#b91c1c]"}>
                {probe.ok ? `Live (${probe.elapsed_sec}s · speech ${Math.round(probe.speech_ratio * 100)}%)` : `Offline (${probe.error || "failed"})`}
              </span>
            )}
          </div>
        </div>
        <div className="flex items-center gap-2 shrink-0">
          {allowManualPick && (
            <Button
              variant={inManual ? "primary" : "secondary"}
              size="sm"
              onClick={() => toggleItem(manualIds, ch.id, setManualIds)}
            >
              {inManual ? <Check className="h-3.5 w-3.5" /> : <Plus className="h-3.5 w-3.5" />}
              <span>Pick</span>
            </Button>
          )}
          <Button
            variant={ch.is_pinned_rt ? "primary" : "secondary"}
            size="icon"
            onClick={async () => {
              await api.updateChannel(ch.id, { is_pinned_rt: !ch.is_pinned_rt });
              await invalidateDrawer();
            }}
            title="Pin priority channel"
            aria-label={`Pin ${ch.name}`}
          >
            {ch.is_pinned_rt ? <Zap className="h-4 w-4" /> : <Pin className="h-4 w-4" />}
          </Button>
          <Button
            variant={ch.is_active ? "secondary" : "ghost"}
            size="sm"
            onClick={async () => {
              await api.updateChannel(ch.id, { is_active: !ch.is_active });
              await invalidateDrawer();
            }}
            className={ch.is_active ? "border-[#0b7c76] bg-[#e8f8f7] text-[#086560]" : ""}
          >
            <Radio className="h-3.5 w-3.5" aria-hidden="true" />
            <span>{ch.is_active ? "Active" : "Add"}</span>
          </Button>
        </div>
      </div>
    );
  };

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-[#1b2024]/30" onClick={onClose}>
      <div
        style={{ boxShadow: "var(--shadow-overlay)" }}
        className="flex h-full w-full max-w-3xl flex-col border-l border-[#e3e8ec] bg-white text-[#1b2024]"
        onClick={(e) => e.stopPropagation()}
      >
        <Tabs.Root value={tab} onValueChange={(v) => setTab(v as "baskets" | "catalog" | "studio")} className="flex h-full flex-col">
          <div className="flex flex-wrap items-center justify-between gap-4 border-b border-[#e3e8ec] px-8 py-4">
            <div className="flex items-center gap-3">
              <Globe className="h-5 w-5 text-[#0b7c76]" aria-hidden="true" />
              <h2 className="type-title">TV Channels & Buckets</h2>
            </div>
            <div className="flex items-center gap-4">
              <Tabs.List className="flex items-center gap-1 rounded-lg border border-[#e3e8ec] bg-[#f6f8f9] p-1">
                {([
                  ["baskets", `Lineup (${activeChannels.length})`],
                  ["catalog", "All Channels"],
                  ["studio", "Custom Builder"],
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
              <Button variant="ghost" size="icon" onClick={onClose} aria-label="Close drawer">
                <X className="h-4 w-4" />
              </Button>
            </div>
          </div>

          {/* Lineup & Presets Tab */}
          <Tabs.Panel value="baskets" className="flex-1 overflow-y-auto px-8 py-8 space-y-12 outline-none">
            <section className="space-y-4">
              <div className="flex items-center justify-between gap-4">
                <h3 className="type-meta font-semibold text-[#59636a]">Channel Buckets</h3>
                <button
                  type="button"
                  onClick={() => setTab("studio")}
                  className="pressable type-meta font-semibold text-[#0b7c76] hover:text-[#086560] cursor-pointer"
                >
                  + Build custom bucket
                </button>
              </div>
              <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                {baskets.map((bsk) => (
                  <div
                    key={bsk.id}
                    role="button"
                    tabIndex={0}
                    onClick={async () => {
                      if (applyingBasketId) return;
                      setApplyingBasketId(bsk.id);
                      setProbeSummary(null);
                      try {
                        const res = await api.applyBasket(bsk.id, true);
                        toast.success(`Switched to ${res.label} (${res.activated_count} channels)`);
                        await invalidateDrawer();
                      } finally {
                        setApplyingBasketId(null);
                      }
                    }}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" || e.key === " ") {
                        e.preventDefault();
                        (e.currentTarget as HTMLDivElement).click();
                      }
                    }}
                    className={`pressable flex cursor-pointer items-start justify-between gap-4 rounded-xl border p-4 ${
                      bsk.is_active_basket
                        ? "border-[#0b7c76] bg-[#e8f8f7]"
                        : "border-[#e3e8ec] bg-white hover:border-[#c5ced4] hover:bg-[#f6f8f9]"
                    }`}
                  >
                    <div className="min-w-0 space-y-1">
                      <div className="flex items-center gap-2">
                        <span className="truncate type-body font-semibold text-[#1b2024]">
                          {applyingBasketId === bsk.id ? "Switching…" : bsk.name}
                        </span>
                        {bsk.is_active_basket && <span className="type-meta font-semibold text-[#086560]">Active</span>}
                      </div>
                      <p className="line-clamp-2 type-meta text-[#59636a]">
                        {bsk.description || [bsk.countries.join(", ") || "Global", bsk.languages.join(", ") || "All languages"].join(" · ")}
                      </p>
                    </div>
                    {!bsk.is_builtin && (
                      <Button
                        variant="ghost"
                        size="icon"
                        onClick={async (e) => {
                          e.stopPropagation();
                          await api.deleteBasket(bsk.id);
                          await invalidateDrawer();
                        }}
                        title="Delete custom bucket"
                        aria-label={`Delete ${bsk.name}`}
                      >
                        <Trash2 className="h-4 w-4 text-[#b91c1c]" />
                      </Button>
                    )}
                  </div>
                ))}
              </div>
            </section>

            <section className="space-y-4 border-t border-[#e3e8ec] pt-8">
              <div className="flex flex-wrap items-center justify-between gap-4">
                <div className="space-y-1">
                  <h3 className="type-body font-semibold text-[#1b2024]">Active Channels ({activeChannels.length})</h3>
                  <p className="type-meta text-[#59636a]">Stations Subcarrier listens to when Live Listening is active.</p>
                </div>
                <div className="flex items-center gap-4">
                  <label className="inline-flex items-center gap-2 type-meta text-[#40494f] cursor-pointer">
                    <input type="checkbox" checked={autoBenchDead} onChange={(e) => setAutoBenchDead(e.target.checked)} />
                    <span>Bench offline</span>
                  </label>
                  <Button
                    variant="secondary"
                    disabled={probing || activeChannels.length === 0}
                    onClick={async () => {
                      setProbing(true);
                      try {
                        const s = await api.probeChannels(autoBenchDead);
                        setProbeSummary(s);
                        setProbeByChannel(Object.fromEntries(s.results.map((r) => [r.id, r])));
                        await invalidateDrawer();
                      } finally {
                        setProbing(false);
                      }
                    }}
                  >
                    <Activity className={`h-4 w-4 ${probing ? "animate-spin text-[#0b7c76]" : ""}`} aria-hidden="true" />
                    <span>{probing ? "Testing streams…" : "Check Health"}</span>
                  </Button>
                </div>
              </div>

              {probeSummary && (
                <div className="flex items-center justify-between rounded-lg border border-[#e3e8ec] bg-[#f6f8f9] px-4 py-3 type-meta text-[#1b2024]">
                  <span>
                    Stream check: <strong>{probeSummary.live_count}</strong> live of <strong>{probeSummary.probed_count}</strong> tested
                    {probeSummary.benched_count > 0 && ` · removed ${probeSummary.benched_count} offline stream(s)`}
                  </span>
                  <button type="button" onClick={() => setProbeSummary(null)} className="font-semibold text-[#0b7c76] cursor-pointer">
                    Dismiss
                  </button>
                </div>
              )}

              <div className="divide-y divide-[#e3e8ec] border-y border-[#e3e8ec]">
                {activeChannels.length === 0 ? (
                  <EmptyState
                    title="No active channels armed"
                    description="Pick a built-in Channel Bucket above or browse the full 6,300+ channel catalog."
                    actionLabel="Browse All Channels"
                    onAction={() => setTab("catalog")}
                  />
                ) : (
                  activeChannels.map((ch) => renderChannelRow(ch, false))
                )}
              </div>
            </section>
          </Tabs.Panel>

          {/* All Channels Catalog Tab */}
          <Tabs.Panel value="catalog" className="flex flex-1 flex-col overflow-hidden outline-none">
            <div className="border-b border-[#e3e8ec] bg-[#f6f8f9] px-8 py-4 space-y-4">
              <div className="flex flex-wrap items-center gap-2">
                <div className="relative flex-1 min-w-[200px]">
                  <Search className="pointer-events-none absolute left-3 top-3 h-4 w-4 text-[#59636a]" aria-hidden="true" />
                  <input
                    value={search}
                    onChange={(e) => setSearch(e.target.value)}
                    onKeyDown={(e) => e.key === "Enter" && setAppliedSearch(search)}
                    placeholder="Search 6,300+ stations, networks, regions…"
                    className={`${inputCls} w-full pl-10`}
                  />
                </div>
                <SelectField value={categoryFilter} onChange={(e) => setCategoryFilter(e.target.value)} aria-label="Theme">
                  <option value="">All Themes</option>
                  {["news", "business", "legislative", "weather", "documentary", "general"].map((c) => (
                    <option key={c} value={c}>
                      {c[0].toUpperCase() + c.slice(1)}
                    </option>
                  ))}
                </SelectField>
                <SelectField value={language} onChange={(e) => setLanguage(e.target.value)} aria-label="Language">
                  <option value="">All Languages</option>
                  {[
                    ["eng", "English"],
                    ["ara", "Arabic"],
                    ["spa", "Spanish"],
                    ["fra", "French"],
                    ["rus", "Russian"],
                    ["zho", "Chinese"],
                    ["fas", "Farsi"],
                    ["deu", "German"],
                    ["jpn", "Japanese"],
                  ].map(([c, l]) => (
                    <option key={c} value={c}>
                      {l}
                    </option>
                  ))}
                </SelectField>
                <input
                  value={country}
                  onChange={(e) => setCountry(e.target.value.toUpperCase())}
                  placeholder="ISO (US,GB)"
                  maxLength={12}
                  className={`${inputCls} w-28 type-mono`}
                />
                <Button variant="primary" onClick={() => setAppliedSearch(search)}>
                  Filter
                </Button>
              </div>
              <div className="flex items-center justify-between type-meta text-[#59636a]">
                <span className="type-mono">{(catalogRes?.total ?? 0).toLocaleString()} matching channels</span>
                <label className="inline-flex items-center gap-2 cursor-pointer text-[#40494f]">
                  <input type="checkbox" checked={hideNonOsint} onChange={(e) => setHideNonOsint(e.target.checked)} />
                  <span>Hide entertainment, music & shopping</span>
                </label>
              </div>
            </div>
            <div className="flex-1 overflow-y-auto divide-y divide-[#e3e8ec] px-8">
              {loadingCatalog ? (
                <ChannelRowsSkeleton />
              ) : catalogChannels.length === 0 ? (
                <EmptyState
                  title="No channels match those filters"
                  description="Broaden your search term or clear country/language restrictions."
                  actionLabel="Clear catalog filters"
                  onAction={() => {
                    setSearch("");
                    setAppliedSearch("");
                    setCountry("");
                    setLanguage("");
                    setCategoryFilter("");
                  }}
                />
              ) : (
                catalogChannels.map((ch) => renderChannelRow(ch, true))
              )}
            </div>
          </Tabs.Panel>

          {/* Custom Builder Studio Tab */}
          <Tabs.Panel value="studio" className="flex-1 overflow-y-auto px-8 py-8 space-y-12 outline-none">
            <form
              onSubmit={async (e) => {
                e.preventDefault();
                const cList = combinedCountries();
                const finalName =
                  basketName.trim() ||
                  [cList.join("+") || "Global", selLanguages.join("+") || "All-Lang", selCategories.slice(0, 2).join("+") || (manualIds.length ? "Manual" : "Mix")].join(" · ");
                setSavingBasket(true);
                try {
                  const res = await api.saveBasket({
                    name: finalName,
                    countries: cList,
                    languages: selLanguages,
                    categories: selCategories,
                    search_query: basketSearch,
                    manual_channel_ids: manualIds,
                    max_channels: basketCap,
                    auto_infill: basketAutoInfill === "inherit" ? null : basketAutoInfill === "on",
                    activate_now: true,
                  });
                  toast.success(`Saved & armed "${res.basket.name}"`);
                  setBasketName("");
                  setPreview(null);
                  setTab("baskets");
                  await invalidateDrawer();
                } finally {
                  setSavingBasket(false);
                }
              }}
              className="space-y-6"
            >
              <div className="space-y-1">
                <h3 className="type-title">Custom Bucket Studio</h3>
                <p className="type-meta text-[#59636a]">
                  Combine countries, languages, broadcast themes, and hand-picked channels ({manualIds.length} picked).
                </p>
              </div>
              <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
                <input value={basketName} onChange={(e) => setBasketName(e.target.value)} placeholder="Bucket Name (e.g. G7 + Gulf News)" className={`sm:col-span-2 ${inputCls}`} />
                <div className="flex items-center gap-2">
                  <input type="number" min={1} max={100} value={basketCap} onChange={(e) => setBasketCap(Number(e.target.value))} aria-label="Max channels" className={`${inputCls} w-20 type-mono`} />
                  <SelectField value={basketAutoInfill} onChange={(e) => setBasketAutoInfill(e.target.value as "inherit" | "on" | "off")} className="flex-1">
                    <option value="inherit">Infill: Default</option>
                    <option value="off">Infill: Off</option>
                    <option value="on">Infill: On</option>
                  </SelectField>
                </div>
              </div>
              <input
                value={basketSearch}
                onChange={(e) => {
                  setBasketSearch(e.target.value);
                  setPreview(null);
                }}
                placeholder="Optional network or region keyword (e.g. BBC, Bloomberg, US-CA)…"
                className={`${inputCls} w-full`}
              />

              <div className="space-y-2">
                <div className="type-meta font-semibold text-[#1b2024]">Themes</div>
                <div className="flex flex-wrap gap-2">
                  {(facets?.categories || []).slice(0, 14).map((cat) => {
                    const act = selCategories.includes(cat.id);
                    return (
                      <button
                        key={cat.id}
                        type="button"
                        onClick={() => toggleItem(selCategories, cat.id, setSelCategories)}
                        className={`pressable inline-flex h-8 items-center gap-1.5 rounded-lg border px-3 type-meta cursor-pointer ${
                          act ? "border-[#0b7c76] bg-[#e8f8f7] font-semibold text-[#086560]" : "border-[#e3e8ec] bg-white text-[#40494f] hover:border-[#c5ced4]"
                        }`}
                      >
                        {act && <Check className="h-3.5 w-3.5" />}
                        <span>{cat.id}</span>
                      </button>
                    );
                  })}
                </div>
              </div>

              <div className="space-y-2">
                <div className="type-meta font-semibold text-[#1b2024]">Spoken Languages (blank = all)</div>
                <div className="flex flex-wrap gap-2">
                  {(facets?.languages || []).slice(0, 14).map((lg) => {
                    const act = selLanguages.includes(lg.code);
                    return (
                      <button
                        key={lg.code}
                        type="button"
                        onClick={() => toggleItem(selLanguages, lg.code, setSelLanguages)}
                        className={`pressable inline-flex h-8 items-center gap-1.5 rounded-lg border px-3 type-meta cursor-pointer ${
                          act ? "border-[#0b7c76] bg-[#e8f8f7] font-semibold text-[#086560]" : "border-[#e3e8ec] bg-white text-[#40494f] hover:border-[#c5ced4]"
                        }`}
                      >
                        {act && <Check className="h-3.5 w-3.5" />}
                        <span>{lg.label}</span>
                      </button>
                    );
                  })}
                </div>
              </div>

              <div className="space-y-2">
                <div className="type-meta font-semibold text-[#1b2024]">Countries (blank = global)</div>
                <div className="flex flex-wrap items-center gap-2">
                  {QUICK_COUNTRIES.map((cc) => {
                    const act = selCountries.includes(cc);
                    return (
                      <button
                        key={cc}
                        type="button"
                        onClick={() => toggleItem(selCountries, cc, setSelCountries)}
                        className={`pressable h-8 rounded-lg border px-3 type-mono cursor-pointer ${
                          act ? "border-[#0b7c76] bg-[#e8f8f7] font-semibold text-[#086560]" : "border-[#e3e8ec] bg-white text-[#40494f] hover:border-[#c5ced4]"
                        }`}
                      >
                        {cc}
                      </button>
                    );
                  })}
                  <input
                    value={extraCountryInput}
                    onChange={(e) => {
                      setExtraCountryInput(e.target.value.toUpperCase());
                      setPreview(null);
                    }}
                    placeholder="+ ISO (IT, UA…)"
                    className="h-8 w-36 rounded-lg border border-[#c5ced4] bg-white px-3 type-mono text-[#1b2024]"
                  />
                </div>
              </div>

              {preview && (
                <div className="rounded-lg border border-[#e3e8ec] bg-[#f6f8f9] p-4 type-meta text-[#1b2024]">
                  <strong className="text-[#0b7c76]">{preview.count}</strong> channels matched:{" "}
                  <span className="text-[#59636a]">{preview.names.join(" · ")}</span>
                </div>
              )}

              <div className="flex justify-end gap-2">
                <Button
                  variant="secondary"
                  onClick={async () => {
                    const res = await api.previewBasket({
                      countries: combinedCountries(),
                      languages: selLanguages,
                      categories: selCategories,
                      search_query: basketSearch,
                      manual_channel_ids: manualIds,
                      limit: basketCap,
                    });
                    setPreview({ count: res.count, names: res.channels.slice(0, 10).map((c) => `${c.name} (${c.country})`) });
                  }}
                >
                  Preview Match
                </Button>
                <Button type="submit" variant="primary" disabled={savingBasket}>
                  {savingBasket ? "Saving…" : "Save & Activate Bucket"}
                </Button>
              </div>
            </form>

            <form
              onSubmit={async (e) => {
                e.preventDefault();
                if (!customForm.name.trim() || !customForm.url.trim()) return;
                await api.addCustomChannel({
                  name: customForm.name.trim(),
                  stream_url: customForm.url.trim(),
                  country: customForm.country.trim() || "US",
                  language: customForm.lang.trim() || "eng",
                });
                toast.success(`Added custom stream "${customForm.name.trim()}"`);
                setCustomForm({ name: "", url: "", country: "US", lang: "eng" });
                setTab("baskets");
                await invalidateDrawer();
              }}
              className="space-y-4 border-t border-[#e3e8ec] pt-8"
            >
              <div className="space-y-1">
                <h3 className="type-body font-semibold text-[#1b2024]">Add Custom HLS (.m3u8) Stream</h3>
                <p className="type-meta text-[#59636a]">Add any direct public municipal, parliamentary, or broadcast HLS URL.</p>
              </div>
              <div className="grid grid-cols-1 gap-4 sm:grid-cols-4">
                <input value={customForm.name} onChange={(e) => setCustomForm((f) => ({ ...f, name: e.target.value }))} placeholder="Station Name" className={`sm:col-span-2 ${inputCls}`} />
                <input value={customForm.country} onChange={(e) => setCustomForm((f) => ({ ...f, country: e.target.value }))} placeholder="Country (US)" className={`${inputCls} type-mono`} />
                <input value={customForm.lang} onChange={(e) => setCustomForm((f) => ({ ...f, lang: e.target.value }))} placeholder="Lang (eng)" className={`${inputCls} type-mono`} />
              </div>
              <div className="flex gap-2">
                <input value={customForm.url} onChange={(e) => setCustomForm((f) => ({ ...f, url: e.target.value }))} placeholder="https://example.com/live/stream.m3u8" className={`${inputCls} flex-1 type-mono`} />
                <Button type="submit" variant="secondary">
                  Add Stream
                </Button>
              </div>
            </form>

            <div className="flex items-center justify-between gap-4 border-t border-[#e3e8ec] pt-8">
              <div className="space-y-1">
                <div className="type-meta font-semibold text-[#1b2024]">Opt-In Scoped Self-Healing</div>
                <div className="type-meta text-[#59636a]">Automatically replace benched streams strictly within active Bucket rules.</div>
              </div>
              <Button
                variant={globalAutoInfill ? "primary" : "secondary"}
                size="sm"
                disabled={togglingInfill}
                onClick={async () => {
                  setTogglingInfill(true);
                  try {
                    await api.saveKeys({ auto_infill_benched: !globalAutoInfill });
                    await invalidateDrawer();
                  } finally {
                    setTogglingInfill(false);
                  }
                }}
              >
                {globalAutoInfill ? "Enabled" : "Disabled"}
              </Button>
            </div>
          </Tabs.Panel>
        </Tabs.Root>
      </div>
    </div>
  );
}
