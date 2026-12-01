import { Tabs } from "@base-ui/react/tabs";
import {
  Activity,
  Check,
  Globe,
  Pin,
  Plus,
  Radio,
  Search,
  ShieldCheck,
  Trash2,
  X,
  Zap,
} from "lucide-react";
import { useEffect, useState } from "react";
import { toast } from "sonner";
import { api } from "../api";
import type {
  CatalogFacets,
  ChannelItem,
  ProbeChannelResult,
  ProbeSummary,
  StreamBasketItem,
} from "../types";

const QUICK_COUNTRIES = [
  "US",
  "CA",
  "GB",
  "FR",
  "DE",
  "QA",
  "SA",
  "AE",
  "IL",
  "IN",
  "JP",
  "KR",
  "AU",
  "ZA",
  "BR",
  "MX",
];

type DrawerTab = "baskets" | "catalog" | "studio";

export function StreamsDrawer({
  open,
  onClose,
  onChanged,
}: {
  open: boolean;
  onClose: () => void;
  onChanged: () => void;
}) {
  const [tab, setTab] = useState<DrawerTab>("baskets");

  const [activeChannels, setActiveChannels] = useState<ChannelItem[]>([]);
  const [catalogChannels, setCatalogChannels] = useState<ChannelItem[]>([]);
  const [catalogTotal, setCatalogTotal] = useState(0);

  const [search, setSearch] = useState("");
  const [country, setCountry] = useState("");
  const [language, setLanguage] = useState("");
  const [categoryFilter, setCategoryFilter] = useState("");
  const [hideNonOsint, setHideNonOsint] = useState(true);
  const [loadingCatalog, setLoadingCatalog] = useState(false);

  const [facets, setFacets] = useState<CatalogFacets | null>(null);
  const [baskets, setBaskets] = useState<StreamBasketItem[]>([]);
  const [applyingBasketId, setApplyingBasketId] = useState<string | null>(null);
  const [globalAutoInfill, setGlobalAutoInfill] = useState(false);
  const [togglingInfill, setTogglingInfill] = useState(false);

  // Custom Basket Studio state
  const [basketName, setBasketName] = useState("");
  const [selCountries, setSelCountries] = useState<string[]>([]);
  const [extraCountryInput, setExtraCountryInput] = useState("");
  const [selLanguages, setSelLanguages] = useState<string[]>([]);
  const [selCategories, setSelCategories] = useState<string[]>(["news", "business", "legislative"]);
  const [basketSearch, setBasketSearch] = useState("");
  const [manualIds, setManualIds] = useState<string[]>([]);
  const [basketCap, setBasketCap] = useState(25);
  const [basketAutoInfill, setBasketAutoInfill] = useState<"inherit" | "on" | "off">("inherit");
  const [previewCount, setPreviewCount] = useState<number | null>(null);
  const [previewNames, setPreviewNames] = useState<string[]>([]);
  const [savingBasket, setSavingBasket] = useState(false);

  // Stream health probing & Custom HLS
  const [probing, setProbing] = useState(false);
  const [autoBenchDead, setAutoBenchDead] = useState(true);
  const [probeSummary, setProbeSummary] = useState<ProbeSummary | null>(null);
  const [probeByChannel, setProbeByChannel] = useState<Record<string, ProbeChannelResult>>({});

  const [customName, setCustomName] = useState("");
  const [customUrl, setCustomUrl] = useState("");
  const [customCountry, setCustomCountry] = useState("US");
  const [customLang, setCustomLang] = useState("eng");

  const loadActive = async () => {
    const res = await api.getChannels({ active_only: true, limit: 100 });
    setActiveChannels(res.items);
  };

  const loadCatalog = async () => {
    setLoadingCatalog(true);
    try {
      const res = await api.getChannels({
        active_only: false,
        search: search || undefined,
        countries: country || undefined,
        languages: language || undefined,
        categories: categoryFilter || undefined,
        exclude_non_osint: hideNonOsint ? true : undefined,
        limit: 120,
      });
      setCatalogChannels(res.items);
      setCatalogTotal(res.total);
    } finally {
      setLoadingCatalog(false);
    }
  };

  const loadMeta = async () => {
    try {
      const [bsk, fct, ks] = await Promise.all([
        api.getBaskets(),
        api.getChannelFacets(),
        api.getKeysStatus(),
      ]);
      setBaskets(bsk.items);
      setFacets(fct);
      setGlobalAutoInfill(Boolean(ks.auto_infill_benched));
    } catch {
      // ignore transient error
    }
  };

  useEffect(() => {
    if (open) {
      loadActive();
      loadMeta();
    }
  }, [open]);

  useEffect(() => {
    if (open && tab === "catalog") {
      loadCatalog();
    }
  }, [open, tab, country, language, categoryFilter, hideNonOsint]);

  if (!open) return null;

  const toggleActive = async (ch: ChannelItem) => {
    await api.updateChannel(ch.id, { is_active: !ch.is_active });
    await Promise.all([loadActive(), tab === "catalog" ? loadCatalog() : Promise.resolve()]);
    onChanged();
  };

  const togglePin = async (ch: ChannelItem) => {
    await api.updateChannel(ch.id, { is_pinned_rt: !ch.is_pinned_rt });
    await Promise.all([loadActive(), tab === "catalog" ? loadCatalog() : Promise.resolve()]);
    onChanged();
  };

  const handleApplyBasket = async (basketId: string) => {
    setApplyingBasketId(basketId);
    setProbeSummary(null);
    try {
      const res = await api.applyBasket(basketId, true);
      toast.success(`Switched to ${res.label} (${res.activated_count} channels)`);
      await Promise.all([loadActive(), loadMeta()]);
      onChanged();
    } finally {
      setApplyingBasketId(null);
    }
  };

  const handleDeleteBasket = async (basketId: string, e: React.MouseEvent) => {
    e.stopPropagation();
    await api.deleteBasket(basketId);
    await loadMeta();
    onChanged();
  };

  const buildCombinedCountries = (): string[] => {
    const typed = extraCountryInput
      .split(",")
      .map((s) => s.trim().toUpperCase())
      .filter(Boolean);
    return Array.from(new Set([...selCountries, ...typed]));
  };

  const toggleItemInList = (arr: string[], val: string, setter: (v: string[]) => void) => {
    if (arr.includes(val)) {
      setter(arr.filter((x) => x !== val));
    } else {
      setter([...arr, val]);
    }
    setPreviewCount(null);
  };

  const handlePreviewBasket = async () => {
    const res = await api.previewBasket({
      countries: buildCombinedCountries(),
      languages: selLanguages,
      categories: selCategories,
      search_query: basketSearch,
      manual_channel_ids: manualIds,
      limit: basketCap,
    });
    setPreviewCount(res.count);
    setPreviewNames(res.channels.slice(0, 10).map((c) => `${c.name} (${c.country})`));
  };

  const handleSaveBasket = async (e: React.FormEvent) => {
    e.preventDefault();
    const finalName =
      basketName.trim() ||
      [
        buildCombinedCountries().join("+") || "Global",
        selLanguages.join("+") || "All-Lang",
        selCategories.slice(0, 2).join("+") || (manualIds.length ? "Manual" : "Mix"),
      ].join(" · ");

    setSavingBasket(true);
    try {
      const res = await api.saveBasket({
        name: finalName,
        countries: buildCombinedCountries(),
        languages: selLanguages,
        categories: selCategories,
        search_query: basketSearch,
        manual_channel_ids: manualIds,
        max_channels: basketCap,
        auto_infill:
          basketAutoInfill === "inherit" ? null : basketAutoInfill === "on" ? true : false,
        activate_now: true,
      });
      toast.success(`Saved & armed "${res.basket.name}"`);
      setBasketName("");
      setPreviewCount(null);
      setTab("baskets");
      await Promise.all([loadActive(), loadMeta()]);
      onChanged();
    } finally {
      setSavingBasket(false);
    }
  };

  const handleProbeActive = async () => {
    setProbing(true);
    try {
      const summary = await api.probeChannels(autoBenchDead);
      setProbeSummary(summary);
      const map: Record<string, ProbeChannelResult> = {};
      summary.results.forEach((r) => {
        map[r.id] = r;
      });
      setProbeByChannel(map);
      await loadActive();
      onChanged();
    } finally {
      setProbing(false);
    }
  };

  const handleToggleGlobalInfill = async () => {
    setTogglingInfill(true);
    try {
      const next = !globalAutoInfill;
      await api.saveKeys({ auto_infill_benched: next });
      setGlobalAutoInfill(next);
      onChanged();
    } finally {
      setTogglingInfill(false);
    }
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
    toast.success(`Added custom stream "${customName.trim()}"`);
    setCustomName("");
    setCustomUrl("");
    setTab("baskets");
    await loadActive();
    onChanged();
  };

  const renderChannelRow = (ch: ChannelItem, allowManualPick = false) => {
    const st = ch.runtime_state || "off";
    const dotColor =
      st === "streaming"
        ? "bg-emerald-400"
        : st === "connecting" || st === "reconnecting"
        ? "bg-amber-400"
        : ch.is_active
        ? "bg-sky-400"
        : "bg-zinc-600";
    const inManual = manualIds.includes(ch.id);
    const probe = probeByChannel[ch.id];

    return (
      <div key={ch.id} className="flex items-center justify-between gap-3 py-3">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <span className={`h-2 w-2 shrink-0 rounded-full ${dotColor}`} />
            <span className="truncate text-sm font-medium text-zinc-100">{ch.name}</span>
            <span className="text-xs text-zinc-500">
              {ch.country || "GL"} · {ch.category} · {ch.languages.slice(0, 2).join(", ")}
            </span>
          </div>

          <div className="mt-0.5 flex flex-wrap items-center gap-3 pl-4 text-[11px] text-zinc-500">
            <span>Health {Math.round(ch.health_score * 100)}%</span>
            {ch.total_pulses > 0 && <span>{ch.total_pulses} segments</span>}
            {probe && (
              <span className={probe.ok ? "text-emerald-400" : "text-rose-400"}>
                {probe.ok
                  ? `Live (${probe.elapsed_sec}s · speech ${Math.round(probe.speech_ratio * 100)}%)`
                  : `Offline (${probe.error || "failed"})`}
              </span>
            )}
          </div>
        </div>

        <div className="flex items-center gap-1.5 shrink-0">
          {allowManualPick && (
            <button
              type="button"
              onClick={() => toggleItemInList(manualIds, ch.id, setManualIds)}
              className={`inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 text-xs transition ${
                inManual
                  ? "border-sky-400/50 bg-sky-500/15 text-sky-200"
                  : "border-white/[0.08] bg-white/[0.03] text-zinc-400 hover:text-white"
              }`}
            >
              {inManual ? <Check className="h-3 w-3" /> : <Plus className="h-3 w-3" />}
              <span>Pick</span>
            </button>
          )}

          <button
            type="button"
            onClick={() => togglePin(ch)}
            title="Pin priority channel"
            className={`inline-flex items-center gap-1 rounded-lg border px-2 py-1 text-xs transition ${
              ch.is_pinned_rt
                ? "border-amber-400/40 bg-amber-500/15 text-amber-200"
                : "border-white/[0.08] bg-white/[0.03] text-zinc-400 hover:text-zinc-200"
            }`}
          >
            {ch.is_pinned_rt ? <Zap className="h-3 w-3" /> : <Pin className="h-3 w-3" />}
          </button>

          <button
            type="button"
            onClick={() => toggleActive(ch)}
            className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1 text-xs font-medium transition ${
              ch.is_active
                ? "border border-emerald-400/35 bg-emerald-500/15 text-emerald-200 hover:border-rose-400/40 hover:bg-rose-500/15 hover:text-rose-200"
                : "bg-white/[0.08] text-zinc-200 hover:bg-emerald-500 hover:text-zinc-950"
            }`}
          >
            <Radio className="h-3 w-3" />
            <span>{ch.is_active ? "Active" : "Add"}</span>
          </button>
        </div>
      </div>
    );
  };

  return (
    <div
      className="fixed inset-0 z-50 flex justify-end bg-black/70 backdrop-blur-sm"
      onClick={onClose}
    >
      <div
        className="flex h-full w-full max-w-3xl flex-col border-l border-white/[0.08] bg-[#121217] text-zinc-100 shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <Tabs.Root
          value={tab}
          onValueChange={(v) => setTab(v as DrawerTab)}
          className="flex h-full flex-col"
        >
          {/* Clean Header + Progressive Tabs */}
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-white/[0.07] px-6 py-4">
            <div className="flex items-center gap-2.5">
              <Globe className="h-4 w-4 text-emerald-400" />
              <h2 className="text-base font-semibold text-white">TV Channels & Baskets</h2>
            </div>

            <div className="flex items-center gap-3">
              <Tabs.List className="flex items-center gap-1 rounded-xl bg-white/[0.04] p-1">
                <Tabs.Tab
                  value="baskets"
                  className="rounded-lg px-3 py-1 text-xs font-medium text-zinc-400 transition data-[active]:bg-white/[0.11] data-[active]:text-white hover:text-zinc-200"
                >
                  Lineup ({activeChannels.length})
                </Tabs.Tab>
                <Tabs.Tab
                  value="catalog"
                  className="rounded-lg px-3 py-1 text-xs font-medium text-zinc-400 transition data-[active]:bg-white/[0.11] data-[active]:text-white hover:text-zinc-200"
                >
                  All Channels
                </Tabs.Tab>
                <Tabs.Tab
                  value="studio"
                  className="rounded-lg px-3 py-1 text-xs font-medium text-zinc-400 transition data-[active]:bg-white/[0.11] data-[active]:text-white hover:text-zinc-200"
                >
                  Custom Builder
                </Tabs.Tab>
              </Tabs.List>

              <button
                type="button"
                onClick={onClose}
                className="rounded-lg p-1.5 text-zinc-400 hover:bg-white/[0.06] hover:text-white"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
          </div>

          {/* TAB 1: LEVEL-1 ONE-CLICK BASKETS & ACTIVE LINEUP */}
          <Tabs.Panel value="baskets" className="flex-1 overflow-y-auto px-6 py-5 space-y-6 outline-none">
            <div className="space-y-2.5">
              <div className="flex items-center justify-between">
                <h3 className="text-xs font-medium text-zinc-400">One-click channel baskets</h3>
                <button
                  type="button"
                  onClick={() => setTab("studio")}
                  className="text-xs text-emerald-400 hover:text-emerald-300"
                >
                  + Build custom basket
                </button>
              </div>

              <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
                {baskets.map((bsk) => (
                  <div
                    key={bsk.id}
                    onClick={() => applyingBasketId === null && handleApplyBasket(bsk.id)}
                    className={`group flex cursor-pointer items-start justify-between gap-3 rounded-xl border p-3.5 transition ${
                      bsk.is_active_basket
                        ? "border-emerald-400/45 bg-emerald-500/10"
                        : "border-white/[0.07] bg-white/[0.02] hover:border-white/[0.16] hover:bg-white/[0.04]"
                    }`}
                  >
                    <div className="min-w-0 space-y-1">
                      <div className="flex items-center gap-2">
                        <span className="truncate text-sm font-medium text-white">
                          {applyingBasketId === bsk.id ? "Switching…" : bsk.name}
                        </span>
                        {bsk.is_active_basket && (
                          <span className="rounded-full bg-emerald-500/20 px-2 py-0.5 text-[10px] font-medium text-emerald-300">
                            Active
                          </span>
                        )}
                      </div>
                      <p className="line-clamp-2 text-xs text-zinc-400">
                        {bsk.description ||
                          [
                            bsk.countries.length ? bsk.countries.join(", ") : "Global",
                            bsk.languages.length ? bsk.languages.join(", ") : "All languages",
                          ].join(" · ")}
                      </p>
                    </div>

                    {!bsk.is_builtin && (
                      <button
                        type="button"
                        onClick={(e) => handleDeleteBasket(bsk.id, e)}
                        title="Delete custom basket"
                        className="shrink-0 rounded p-1 text-zinc-500 hover:bg-white/[0.06] hover:text-rose-400"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    )}
                  </div>
                ))}
              </div>
            </div>

            {/* Active Channels + Gentle Health Check */}
            <div className="space-y-3 border-t border-white/[0.07] pt-5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h3 className="text-sm font-semibold text-white">
                    Active Channels ({activeChannels.length})
                  </h3>
                  <p className="text-xs text-zinc-500">
                    Stations Subcarrier listens to when Live Listening is turned on
                  </p>
                </div>

                <div className="flex items-center gap-3">
                  <label className="inline-flex items-center gap-1.5 text-xs text-zinc-400 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={autoBenchDead}
                      onChange={(e) => setAutoBenchDead(e.target.checked)}
                    />
                    <span>Bench offline</span>
                  </label>
                  <button
                    type="button"
                    disabled={probing || activeChannels.length === 0}
                    onClick={handleProbeActive}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-white/[0.09] bg-white/[0.04] px-3 py-1.5 text-xs font-medium text-zinc-200 transition hover:bg-white/[0.08] disabled:opacity-50"
                  >
                    <Activity className={`h-3.5 w-3.5 ${probing ? "animate-spin text-emerald-400" : ""}`} />
                    <span>{probing ? "Testing streams…" : "Check Health"}</span>
                  </button>
                </div>
              </div>

              {probeSummary && (
                <div className="flex items-center justify-between rounded-xl border border-white/[0.08] bg-white/[0.03] px-3.5 py-2.5 text-xs text-zinc-200">
                  <span>
                    Stream check: <strong>{probeSummary.live_count}</strong> live of{" "}
                    <strong>{probeSummary.probed_count}</strong> tested
                    {probeSummary.benched_count > 0 &&
                      ` · removed ${probeSummary.benched_count} offline stream(s)`}
                  </span>
                  <button
                    type="button"
                    onClick={() => setProbeSummary(null)}
                    className="text-zinc-400 hover:text-white"
                  >
                    Dismiss
                  </button>
                </div>
              )}

              <div className="divide-y divide-white/[0.06]">
                {activeChannels.length === 0 ? (
                  <p className="py-10 text-center text-xs text-zinc-500">
                    No active channels selected. Pick a Basket above or browse All Channels.
                  </p>
                ) : (
                  activeChannels.map((ch) => renderChannelRow(ch, false))
                )}
              </div>
            </div>
          </Tabs.Panel>

          {/* TAB 2: BROWSE FULL 6,300+ CHANNEL CATALOG */}
          <Tabs.Panel value="catalog" className="flex flex-1 flex-col overflow-hidden outline-none">
            <div className="border-b border-white/[0.07] px-6 py-3.5 space-y-2.5">
              <div className="flex flex-wrap items-center gap-2">
                <div className="relative flex-1 min-w-[180px]">
                  <Search className="pointer-events-none absolute left-3 top-2 h-3.5 w-3.5 text-zinc-500" />
                  <input
                    value={search}
                    onChange={(e) => setSearch(e.target.value)}
                    onKeyDown={(e) => e.key === "Enter" && loadCatalog()}
                    placeholder="Search 6,300+ stations, networks, regions…"
                    className="w-full rounded-lg border border-white/[0.09] bg-black/30 py-1.5 pl-8 pr-3 text-xs text-white placeholder-zinc-500 focus:border-emerald-400/50 focus:outline-none"
                  />
                </div>

                <select
                  value={categoryFilter}
                  onChange={(e) => setCategoryFilter(e.target.value)}
                  className="rounded-lg border border-white/[0.09] bg-[#16161c] px-2.5 py-1.5 text-xs text-zinc-200"
                >
                  <option value="">All Themes</option>
                  <option value="news">News</option>
                  <option value="business">Business</option>
                  <option value="legislative">Legislative</option>
                  <option value="weather">Weather</option>
                  <option value="documentary">Documentary</option>
                  <option value="general">General / Local</option>
                </select>

                <select
                  value={language}
                  onChange={(e) => setLanguage(e.target.value)}
                  className="rounded-lg border border-white/[0.09] bg-[#16161c] px-2.5 py-1.5 text-xs text-zinc-200"
                >
                  <option value="">All Languages</option>
                  <option value="eng">English</option>
                  <option value="ara">Arabic</option>
                  <option value="spa">Spanish</option>
                  <option value="fra">French</option>
                  <option value="rus">Russian</option>
                  <option value="zho">Chinese</option>
                  <option value="fas">Farsi</option>
                  <option value="deu">German</option>
                  <option value="jpn">Japanese</option>
                </select>

                <input
                  value={country}
                  onChange={(e) => setCountry(e.target.value.toUpperCase())}
                  placeholder="ISO (US,GB)"
                  maxLength={12}
                  className="w-24 rounded-lg border border-white/[0.09] bg-black/30 px-2.5 py-1.5 font-mono text-xs text-zinc-200"
                />

                <button
                  type="button"
                  onClick={loadCatalog}
                  className="rounded-lg bg-white/[0.09] px-3 py-1.5 text-xs font-medium text-white hover:bg-white/[0.15]"
                >
                  Filter
                </button>
              </div>

              <div className="flex items-center justify-between text-[11px] text-zinc-500">
                <span>{catalogTotal.toLocaleString()} matching channels</span>
                <label className="inline-flex items-center gap-1.5 cursor-pointer text-zinc-400">
                  <input
                    type="checkbox"
                    checked={hideNonOsint}
                    onChange={(e) => setHideNonOsint(e.target.checked)}
                  />
                  <span>Hide entertainment, music & shopping</span>
                </label>
              </div>
            </div>

            <div className="flex-1 overflow-y-auto divide-y divide-white/[0.06] px-6">
              {loadingCatalog ? (
                <div className="py-14 text-center text-xs text-zinc-500">Loading channels…</div>
              ) : catalogChannels.length === 0 ? (
                <div className="py-14 text-center text-xs text-zinc-500">
                  No channels match those filters.
                </div>
              ) : (
                catalogChannels.map((ch) => renderChannelRow(ch, true))
              )}
            </div>
          </Tabs.Panel>

          {/* TAB 3: LEVEL-3 CUSTOM BASKET BUILDER, SELF-HEALING & CUSTOM HLS */}
          <Tabs.Panel value="studio" className="flex-1 overflow-y-auto px-6 py-5 space-y-6 outline-none">
            <form onSubmit={handleSaveBasket} className="space-y-4">
              <div>
                <h3 className="text-sm font-semibold text-white">Custom Basket Studio</h3>
                <p className="text-xs text-zinc-400">
                  Combine countries, languages, and broadcast themes—plus any hand-picked stations ({manualIds.length} picked)—into a reusable preset.
                </p>
              </div>

              <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-3">
                <input
                  value={basketName}
                  onChange={(e) => setBasketName(e.target.value)}
                  placeholder="Basket Name (e.g. G7 + Gulf News)"
                  className="sm:col-span-2 rounded-lg border border-white/[0.09] bg-black/30 px-3 py-2 text-xs text-white focus:border-emerald-400/50 focus:outline-none"
                />
                <div className="flex items-center gap-2">
                  <span className="text-xs text-zinc-400">Max:</span>
                  <input
                    type="number"
                    min={1}
                    max={100}
                    value={basketCap}
                    onChange={(e) => setBasketCap(Number(e.target.value))}
                    className="w-16 rounded-lg border border-white/[0.09] bg-black/30 px-2.5 py-2 font-mono text-xs text-white"
                  />
                  <select
                    value={basketAutoInfill}
                    onChange={(e) => setBasketAutoInfill(e.target.value as "inherit" | "on" | "off")}
                    className="flex-1 rounded-lg border border-white/[0.09] bg-[#16161c] px-2 py-2 text-xs text-zinc-200"
                  >
                    <option value="inherit">Infill: Default</option>
                    <option value="off">Infill: Off</option>
                    <option value="on">Infill: On</option>
                  </select>
                </div>
              </div>

              <input
                value={basketSearch}
                onChange={(e) => {
                  setBasketSearch(e.target.value);
                  setPreviewCount(null);
                }}
                placeholder="Optional network or region keyword (e.g. BBC, Bloomberg, US-CA)…"
                className="w-full rounded-lg border border-white/[0.09] bg-black/30 px-3 py-2 text-xs text-white focus:border-emerald-400/50 focus:outline-none"
              />

              {/* Themes */}
              <div className="space-y-1.5">
                <div className="text-xs font-medium text-zinc-400">Themes</div>
                <div className="flex flex-wrap gap-1.5">
                  {(facets?.categories || []).slice(0, 14).map((cat) => {
                    const active = selCategories.includes(cat.id);
                    return (
                      <button
                        key={cat.id}
                        type="button"
                        onClick={() => toggleItemInList(selCategories, cat.id, setSelCategories)}
                        className={`inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 text-xs transition ${
                          active
                            ? "border-emerald-400/50 bg-emerald-500/15 text-emerald-200"
                            : "border-white/[0.07] bg-white/[0.02] text-zinc-400 hover:text-zinc-200"
                        }`}
                      >
                        {active && <Check className="h-3 w-3 text-emerald-400" />}
                        <span>{cat.id}</span>
                      </button>
                    );
                  })}
                </div>
              </div>

              {/* Languages */}
              <div className="space-y-1.5">
                <div className="text-xs font-medium text-zinc-400">Spoken Languages (blank = all)</div>
                <div className="flex flex-wrap gap-1.5">
                  {(facets?.languages || []).slice(0, 14).map((lg) => {
                    const active = selLanguages.includes(lg.code);
                    return (
                      <button
                        key={lg.code}
                        type="button"
                        onClick={() => toggleItemInList(selLanguages, lg.code, setSelLanguages)}
                        className={`inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 text-xs transition ${
                          active
                            ? "border-sky-400/50 bg-sky-500/15 text-sky-200"
                            : "border-white/[0.07] bg-white/[0.02] text-zinc-400 hover:text-zinc-200"
                        }`}
                      >
                        {active && <Check className="h-3 w-3 text-sky-400" />}
                        <span>{lg.label}</span>
                      </button>
                    );
                  })}
                </div>
              </div>

              {/* Countries */}
              <div className="space-y-1.5">
                <div className="text-xs font-medium text-zinc-400">Countries (blank = global)</div>
                <div className="flex flex-wrap items-center gap-1.5">
                  {QUICK_COUNTRIES.map((cCode) => {
                    const active = selCountries.includes(cCode);
                    return (
                      <button
                        key={cCode}
                        type="button"
                        onClick={() => toggleItemInList(selCountries, cCode, setSelCountries)}
                        className={`rounded-lg border px-2 py-1 font-mono text-xs transition ${
                          active
                            ? "border-emerald-400/50 bg-emerald-500/15 text-emerald-200"
                            : "border-white/[0.07] bg-white/[0.02] text-zinc-400 hover:text-zinc-200"
                        }`}
                      >
                        {cCode}
                      </button>
                    );
                  })}
                  <input
                    value={extraCountryInput}
                    onChange={(e) => {
                      setExtraCountryInput(e.target.value.toUpperCase());
                      setPreviewCount(null);
                    }}
                    placeholder="+ ISO (IT, UA…)"
                    className="w-32 rounded-lg border border-white/[0.09] bg-black/30 px-2.5 py-1 font-mono text-xs text-white"
                  />
                </div>
              </div>

              {previewCount !== null && (
                <div className="rounded-xl border border-white/[0.08] bg-white/[0.03] p-3 text-xs text-zinc-300">
                  <strong className="text-emerald-400">{previewCount}</strong> channels matched:{" "}
                  <span className="text-zinc-400">{previewNames.join(" · ")}</span>
                </div>
              )}

              <div className="flex justify-end gap-2">
                <button
                  type="button"
                  onClick={handlePreviewBasket}
                  className="rounded-lg border border-white/[0.09] bg-white/[0.04] px-3.5 py-1.5 text-xs font-medium text-zinc-200 hover:bg-white/[0.08]"
                >
                  Preview Match
                </button>
                <button
                  type="submit"
                  disabled={savingBasket}
                  className="rounded-lg bg-emerald-500 px-4 py-1.5 text-xs font-semibold text-zinc-950 hover:bg-emerald-400 disabled:opacity-50"
                >
                  {savingBasket ? "Saving…" : "Save & Activate Basket"}
                </button>
              </div>
            </form>

            {/* Add Custom HLS Stream */}
            <form
              onSubmit={handleAddCustom}
              className="space-y-3 border-t border-white/[0.07] pt-5"
            >
              <div>
                <h3 className="text-sm font-semibold text-white">Add Custom HLS (.m3u8) Stream</h3>
                <p className="text-xs text-zinc-400">
                  Add any direct public municipal, parliamentary, or broadcast HLS URL.
                </p>
              </div>
              <div className="grid grid-cols-1 gap-2 sm:grid-cols-4">
                <input
                  value={customName}
                  onChange={(e) => setCustomName(e.target.value)}
                  placeholder="Station Name"
                  className="sm:col-span-2 rounded-lg border border-white/[0.09] bg-black/30 px-3 py-1.5 text-xs text-white"
                />
                <input
                  value={customCountry}
                  onChange={(e) => setCustomCountry(e.target.value)}
                  placeholder="Country (US)"
                  className="rounded-lg border border-white/[0.09] bg-black/30 px-3 py-1.5 font-mono text-xs text-white"
                />
                <input
                  value={customLang}
                  onChange={(e) => setCustomLang(e.target.value)}
                  placeholder="Lang (eng)"
                  className="rounded-lg border border-white/[0.09] bg-black/30 px-3 py-1.5 font-mono text-xs text-white"
                />
              </div>
              <div className="flex gap-2">
                <input
                  value={customUrl}
                  onChange={(e) => setCustomUrl(e.target.value)}
                  placeholder="https://example.com/live/stream.m3u8"
                  className="flex-1 rounded-lg border border-white/[0.09] bg-black/30 px-3 py-1.5 font-mono text-xs text-white"
                />
                <button
                  type="submit"
                  className="rounded-lg bg-white/[0.1] px-4 py-1.5 text-xs font-medium text-white hover:bg-white/[0.16]"
                >
                  Add Stream
                </button>
              </div>
            </form>

            {/* Self-Healing Toggle */}
            <div className="flex items-center justify-between rounded-xl border border-white/[0.07] bg-white/[0.02] p-3.5 text-xs">
              <div className="space-y-0.5 pr-4">
                <div className="flex items-center gap-1.5 font-medium text-zinc-200">
                  <ShieldCheck className="h-3.5 w-3.5 text-emerald-400" />
                  <span>Scoped Auto-Infill for Offline Streams</span>
                </div>
                <p className="text-[11px] text-zinc-500">
                  Automatically swap dead streams only with channels matching your active Basket’s countries and themes.
                </p>
              </div>
              <button
                type="button"
                disabled={togglingInfill}
                onClick={handleToggleGlobalInfill}
                className={`shrink-0 rounded-lg border px-3 py-1.5 text-xs font-medium transition ${
                  globalAutoInfill
                    ? "border-emerald-400/45 bg-emerald-500/15 text-emerald-200"
                    : "border-white/[0.09] bg-white/[0.04] text-zinc-400 hover:text-white"
                }`}
              >
                {globalAutoInfill ? "Enabled" : "Off"}
              </button>
            </div>
          </Tabs.Panel>
        </Tabs.Root>
      </div>
    </div>
  );
}
