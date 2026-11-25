import {
  Activity,
  Check,
  Filter,
  Globe,
  Layers,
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

function categoryBadgeStyle(cat: string): string {
  switch (cat.toLowerCase()) {
    case "news":
      return "border-emerald-500/35 bg-emerald-500/10 text-emerald-300";
    case "business":
      return "border-sky-500/35 bg-sky-500/10 text-sky-300";
    case "legislative":
    case "public":
      return "border-violet-500/35 bg-violet-500/10 text-violet-300";
    case "weather":
    case "documentary":
    case "science":
      return "border-cyan-500/35 bg-cyan-500/10 text-cyan-300";
    case "shop":
    case "religious":
    case "music":
    case "sports":
    case "kids":
    case "movies":
    case "entertainment":
      return "border-amber-500/30 bg-amber-500/10 text-amber-300/90";
    default:
      return "border-zinc-700 bg-zinc-800/80 text-zinc-300";
  }
}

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
  const [categoryFilter, setCategoryFilter] = useState("");
  const [hideNonOsint, setHideNonOsint] = useState(false);
  const [loading, setLoading] = useState(false);

  const [facets, setFacets] = useState<CatalogFacets | null>(null);
  const [baskets, setBaskets] = useState<StreamBasketItem[]>([]);
  const [applyingBasketId, setApplyingBasketId] = useState<string | null>(null);
  const [globalAutoInfill, setGlobalAutoInfill] = useState(false);
  const [togglingInfill, setTogglingInfill] = useState(false);

  // Custom Basket Builder state
  const [showBuilder, setShowBuilder] = useState(false);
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

  // Probing & Custom HLS state
  const [probing, setProbing] = useState(false);
  const [autoBenchDead, setAutoBenchDead] = useState(true);
  const [probeSummary, setProbeSummary] = useState<ProbeSummary | null>(null);
  const [probeByChannel, setProbeByChannel] = useState<Record<string, ProbeChannelResult>>({});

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
        countries: country || undefined,
        languages: language || undefined,
        categories: categoryFilter || undefined,
        exclude_non_osint: hideNonOsint ? true : undefined,
        limit: 140,
      });
      setChannels(res.items);
      setTotal(res.total);
    } finally {
      setLoading(false);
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
      // ignore transient load error
    }
  };

  useEffect(() => {
    if (open) {
      load();
    }
  }, [open, activeOnly, country, language, categoryFilter, hideNonOsint]);

  useEffect(() => {
    if (open) {
      loadMeta();
    }
  }, [open]);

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

  const handleApplyBasket = async (basketId: string) => {
    setApplyingBasketId(basketId);
    setProbeSummary(null);
    try {
      await api.applyBasket(basketId, true);
      setActiveOnly(true);
      setCountry("");
      setLanguage("");
      setCategoryFilter("");
      setSearch("");
      await Promise.all([load(), loadMeta()]);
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
      ].join(" • ");

    setSavingBasket(true);
    try {
      await api.saveBasket({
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
      setShowBuilder(false);
      setBasketName("");
      setPreviewCount(null);
      setActiveOnly(true);
      await Promise.all([load(), loadMeta()]);
      onChanged();
    } finally {
      setSavingBasket(false);
    }
  };

  const toggleItemInList = (arr: string[], val: string, setter: (v: string[]) => void) => {
    if (arr.includes(val)) {
      setter(arr.filter((x) => x !== val));
    } else {
      setter([...arr, val]);
    }
    setPreviewCount(null);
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
      await load();
      onChanged();
    } finally {
      setProbing(false);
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
    setCustomName("");
    setCustomUrl("");
    setShowCustom(false);
    await load();
    onChanged();
  };

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-black/75 backdrop-blur-xs">
      <div className="flex h-full w-full max-w-4xl flex-col border-l border-zinc-800 bg-zinc-950 shadow-2xl">
        {/* Header */}
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-zinc-800 px-5 py-3.5">
          <div className="flex items-center gap-2.5">
            <Globe className="h-5 w-5 text-emerald-400" />
            <div>
              <h2 className="text-base font-semibold text-white">
                Global Vein Matrix, Taxonomy & Stream Baskets
              </h2>
              <p className="text-xs text-zinc-400">
                {total.toLocaleString()} matching streams • Build custom multi-country/language/theme baskets or hand-pick stations
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              disabled={togglingInfill}
              onClick={handleToggleGlobalInfill}
              title="Opt-in self-healing: when OFF (default), dead stations are never auto-replaced. When ON, replacements come strictly from your active Basket's allowed themes/languages (never shopping/non-OSINT)."
              className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs font-medium transition ${
                globalAutoInfill
                  ? "border-emerald-500/45 bg-emerald-500/15 text-emerald-300"
                  : "border-zinc-800 bg-zinc-900 text-zinc-400 hover:text-zinc-200"
              }`}
            >
              <ShieldCheck className="h-3.5 w-3.5" />
              <span>Auto-Infill: {globalAutoInfill ? "ON (Scoped)" : "OFF"}</span>
            </button>

            <button
              type="button"
              disabled={probing}
              onClick={handleProbeActive}
              title="Probe armed HLS streams via FFmpeg + Silero VAD without spending STT credits"
              className="inline-flex items-center gap-1.5 rounded-lg border border-sky-500/40 bg-sky-500/10 px-3 py-1.5 text-xs font-medium text-sky-300 hover:bg-sky-500/20 disabled:opacity-50"
            >
              <Activity className={`h-3.5 w-3.5 ${probing ? "animate-spin" : ""}`} />
              <span>{probing ? "Probing VAD..." : "Probe Armed"}</span>
            </button>

            <button
              type="button"
              onClick={() => {
                setShowBuilder((v) => !v);
                setShowCustom(false);
              }}
              className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-medium transition ${
                showBuilder
                  ? "border-emerald-500 bg-emerald-600 text-white"
                  : "border-emerald-500/40 bg-emerald-500/10 text-emerald-300 hover:bg-emerald-500/20"
              }`}
            >
              <Filter className="h-3.5 w-3.5" />
              <span>Basket Studio</span>
            </button>

            <button
              type="button"
              onClick={() => {
                setShowCustom((v) => !v);
                setShowBuilder(false);
              }}
              className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-700 bg-zinc-900 px-2.5 py-1.5 text-xs font-medium text-zinc-200 hover:bg-zinc-800"
            >
              <Plus className="h-3.5 w-3.5" />
              <span>Custom HLS</span>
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

        {/* Saved Baskets & 1-Click Matrix Strip */}
        {baskets.length > 0 && (
          <div className="border-b border-zinc-800 bg-zinc-900/40 px-5 py-2.5 space-y-2">
            <div className="flex items-center justify-between">
              <span className="inline-flex items-center gap-1.5 text-[10px] font-mono uppercase tracking-wider text-zinc-400">
                <Layers className="h-3 w-3 text-emerald-400" />
                Saved Stream Baskets & Presets ({baskets.length})
              </span>
              <label className="inline-flex items-center gap-1.5 text-[11px] text-zinc-400 cursor-pointer">
                <input
                  type="checkbox"
                  checked={autoBenchDead}
                  onChange={(e) => setAutoBenchDead(e.target.checked)}
                />
                <span>Auto-bench dead on probe</span>
              </label>
            </div>

            <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
              {baskets.map((bsk) => (
                <div
                  key={bsk.id}
                  onClick={() => applyingBasketId === null && handleApplyBasket(bsk.id)}
                  title={bsk.description || bsk.name}
                  className={`group relative cursor-pointer rounded-lg border px-2.5 py-2 text-left transition ${
                    bsk.is_active_basket
                      ? "border-emerald-500/60 bg-emerald-500/15"
                      : "border-zinc-800 bg-zinc-950/90 hover:border-emerald-500/40 hover:bg-zinc-900"
                  }`}
                >
                  <div className="flex items-center justify-between gap-1">
                    <span className="truncate text-xs font-semibold text-zinc-100">
                      {applyingBasketId === bsk.id ? "Arming..." : bsk.name}
                    </span>
                    {!bsk.is_builtin && (
                      <button
                        type="button"
                        onClick={(e) => handleDeleteBasket(bsk.id, e)}
                        title="Delete custom basket"
                        className="opacity-60 hover:opacity-100 text-zinc-400 hover:text-rose-400"
                      >
                        <Trash2 className="h-3 w-3" />
                      </button>
                    )}
                  </div>
                  <div className="mt-0.5 truncate font-mono text-[10px] text-zinc-400">
                    {[
                      bsk.countries.length ? bsk.countries.join(",") : "Global",
                      bsk.languages.length ? bsk.languages.join("•") : "All-Lang",
                      bsk.manual_channel_ids.length ? `${bsk.manual_channel_ids.length} manual` : "",
                    ]
                      .filter(Boolean)
                      .join(" | ")}
                  </div>
                </div>
              ))}
            </div>
          </div>
        )}

        {/* Custom Basket Studio Builder */}
        {showBuilder && (
          <form
            onSubmit={handleSaveBasket}
            className="border-b border-emerald-500/35 bg-zinc-900/75 px-5 py-3.5 space-y-3 max-h-[46vh] overflow-y-auto"
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <div className="text-xs font-semibold text-emerald-300">
                  Custom Basket Builder (Combinatorial Filters + Hand-Picked Channels)
                </div>
                <p className="text-[11px] text-zinc-400">
                  Combine any countries, languages, and themes—or clear all filters and click{" "}
                  <strong className="text-zinc-200">+ Pick</strong> on specific stations below for a pure manual basket.
                </p>
              </div>
              <button
                type="button"
                onClick={() => {
                  setSelCountries([]);
                  setExtraCountryInput("");
                  setSelLanguages([]);
                  setSelCategories([]);
                  setBasketSearch("");
                  setPreviewCount(null);
                }}
                className="rounded border border-zinc-700 bg-zinc-900 px-2 py-1 text-[11px] text-zinc-300 hover:text-white"
              >
                Clear All Filters (Manual Mode)
              </button>
            </div>

            <div className="grid grid-cols-1 gap-2 sm:grid-cols-4">
              <input
                value={basketName}
                onChange={(e) => setBasketName(e.target.value)}
                placeholder="Basket Name (e.g. US+CA English & Arabic News)"
                className="sm:col-span-2 rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-1.5 text-xs text-white focus:border-emerald-500 focus:outline-none"
              />
              <input
                value={basketSearch}
                onChange={(e) => {
                  setBasketSearch(e.target.value);
                  setPreviewCount(null);
                }}
                placeholder="Optional city/region/network (e.g. US-WA)"
                className="rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-1.5 text-xs text-white focus:border-emerald-500 focus:outline-none"
              />
              <div className="flex items-center gap-1.5">
                <span className="text-[11px] text-zinc-400 shrink-0">Cap:</span>
                <input
                  type="number"
                  min={1}
                  max={100}
                  value={basketCap}
                  onChange={(e) => setBasketCap(Number(e.target.value))}
                  className="w-16 rounded-lg border border-zinc-700 bg-zinc-950 px-2 py-1.5 text-xs text-white font-mono"
                />
                <select
                  value={basketAutoInfill}
                  onChange={(e) => setBasketAutoInfill(e.target.value as "inherit" | "on" | "off")}
                  title="Per-basket Auto-Infill override"
                  className="flex-1 rounded-lg border border-zinc-700 bg-zinc-950 px-2 py-1.5 text-[11px] text-zinc-200"
                >
                  <option value="inherit">Infill: Global</option>
                  <option value="off">Infill: Off</option>
                  <option value="on">Infill: On</option>
                </select>
              </div>
            </div>

            {/* Theme / Category Multi-Select */}
            <div className="space-y-1">
              <div className="text-[10px] font-mono uppercase tracking-wider text-zinc-400">
                1. Channel Themes ({selCategories.length ? selCategories.join(", ") : "Any non-shopping"})
              </div>
              <div className="flex flex-wrap gap-1.5">
                {(facets?.categories || []).slice(0, 14).map((cat) => {
                  const active = selCategories.includes(cat.id);
                  return (
                    <button
                      key={cat.id}
                      type="button"
                      onClick={() => toggleItemInList(selCategories, cat.id, setSelCategories)}
                      className={`inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-[11px] transition ${
                        active
                          ? "border-emerald-500 bg-emerald-500/20 text-emerald-200 font-medium"
                          : cat.is_osint
                          ? "border-zinc-800 bg-zinc-950 text-zinc-300 hover:border-zinc-700"
                          : "border-zinc-800/70 bg-zinc-950/50 text-zinc-500 hover:text-zinc-300"
                      }`}
                    >
                      {active && <Check className="h-2.5 w-2.5 text-emerald-400" />}
                      <span>{cat.id}</span>
                      <span className="font-mono text-[10px] opacity-65">({cat.count})</span>
                    </button>
                  );
                })}
              </div>
            </div>

            {/* Languages Multi-Select */}
            <div className="space-y-1">
              <div className="text-[10px] font-mono uppercase tracking-wider text-zinc-400">
                2. Spoken Languages ({selLanguages.length ? selLanguages.join(", ") : "All Languages"})
              </div>
              <div className="flex flex-wrap gap-1.5">
                {(facets?.languages || []).slice(0, 14).map((lg) => {
                  const active = selLanguages.includes(lg.code);
                  return (
                    <button
                      key={lg.code}
                      type="button"
                      onClick={() => toggleItemInList(selLanguages, lg.code, setSelLanguages)}
                      className={`inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-[11px] transition ${
                        active
                          ? "border-sky-500 bg-sky-500/20 text-sky-200 font-medium"
                          : "border-zinc-800 bg-zinc-950 text-zinc-300 hover:border-zinc-700"
                      }`}
                    >
                      {active && <Check className="h-2.5 w-2.5 text-sky-400" />}
                      <span>{lg.label}</span>
                      <span className="font-mono text-[10px] opacity-65">({lg.count})</span>
                    </button>
                  );
                })}
              </div>
            </div>

            {/* Countries Multi-Select */}
            <div className="space-y-1">
              <div className="text-[10px] font-mono uppercase tracking-wider text-zinc-400">
                3. Countries ({buildCombinedCountries().length ? buildCombinedCountries().join(", ") : "All Countries"})
              </div>
              <div className="flex flex-wrap items-center gap-1.5">
                {QUICK_COUNTRIES.map((cCode) => {
                  const active = selCountries.includes(cCode);
                  return (
                    <button
                      key={cCode}
                      type="button"
                      onClick={() => toggleItemInList(selCountries, cCode, setSelCountries)}
                      className={`rounded border px-2 py-0.5 font-mono text-[11px] transition ${
                        active
                          ? "border-emerald-500 bg-emerald-500/20 text-emerald-200 font-semibold"
                          : "border-zinc-800 bg-zinc-950 text-zinc-400 hover:text-zinc-200"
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
                  placeholder="+ ISO codes (IT, ES, UA...)"
                  className="w-40 rounded border border-zinc-800 bg-zinc-950 px-2 py-0.5 font-mono text-[11px] text-white"
                />
              </div>
            </div>

            {manualIds.length > 0 && (
              <div className="flex items-center justify-between rounded-lg border border-sky-500/30 bg-sky-950/25 px-3 py-1.5 text-xs text-sky-200">
                <span>
                  <strong>{manualIds.length}</strong> station(s) manually pinned into this basket
                </span>
                <button
                  type="button"
                  onClick={() => setManualIds([])}
                  className="text-[11px] underline hover:text-white"
                >
                  Clear manual picks
                </button>
              </div>
            )}

            {previewCount !== null && (
              <div className="rounded-lg border border-zinc-800 bg-zinc-950/90 px-3 py-2 text-xs text-zinc-300">
                <span className="font-semibold text-emerald-400">{previewCount}</span> station(s) will be armed:{" "}
                <span className="text-zinc-400">{previewNames.join(" • ")}</span>
                {previewCount > previewNames.length && " ..."}
              </div>
            )}

            <div className="flex justify-end gap-2 pt-1">
              <button
                type="button"
                onClick={handlePreviewBasket}
                className="rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-1.5 text-xs font-medium text-zinc-200 hover:bg-zinc-800"
              >
                Preview Match
              </button>
              <button
                type="submit"
                disabled={savingBasket}
                className="rounded-lg bg-emerald-600 px-4 py-1.5 text-xs font-semibold text-white hover:bg-emerald-500 disabled:opacity-50"
              >
                {savingBasket ? "Arming Basket..." : "Save & Arm Basket"}
              </button>
            </div>
          </form>
        )}

        {probeSummary && (
          <div className="flex items-center justify-between border-b border-sky-500/30 bg-sky-950/30 px-5 py-2 text-xs text-sky-200">
            <span>
              FFmpeg + VAD Probe complete: <strong>{probeSummary.live_count}</strong> live /{" "}
              <strong>{probeSummary.probed_count}</strong> tested
              {probeSummary.benched_count > 0 &&
                ` • auto-benched ${probeSummary.benched_count} dead stream(s)`}
            </span>
            <button
              type="button"
              onClick={() => setProbeSummary(null)}
              className="text-[11px] text-sky-300 underline"
            >
              Dismiss
            </button>
          </div>
        )}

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

        {/* Catalog Filter Bar */}
        <div className="flex flex-wrap items-center gap-2 border-b border-zinc-800 px-5 py-2.5 bg-zinc-900/30">
          <button
            type="button"
            onClick={() => setActiveOnly(true)}
            className={`rounded-md px-2.5 py-1 text-xs font-medium ${
              activeOnly
                ? "bg-emerald-500/20 text-emerald-300 border border-emerald-500/40"
                : "text-zinc-400 hover:text-white"
            }`}
          >
            Armed Only
          </button>
          <button
            type="button"
            onClick={() => setActiveOnly(false)}
            className={`rounded-md px-2.5 py-1 text-xs font-medium ${
              !activeOnly
                ? "bg-emerald-500/20 text-emerald-300 border border-emerald-500/40"
                : "text-zinc-400 hover:text-white"
            }`}
          >
            All Catalog
          </button>

          <div className="relative flex-1 min-w-[160px]">
            <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-zinc-500" />
            <input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && load()}
              placeholder="Search station, network, US-WA..."
              className="w-full rounded-lg border border-zinc-800 bg-zinc-950 py-1.5 pl-8 pr-3 text-xs text-white focus:border-emerald-500 focus:outline-none"
            />
          </div>

          <select
            value={categoryFilter}
            onChange={(e) => setCategoryFilter(e.target.value)}
            className="rounded-lg border border-zinc-800 bg-zinc-950 px-2 py-1.5 text-xs text-zinc-200"
          >
            <option value="">All Themes</option>
            <option value="news">News</option>
            <option value="business">Business & Finance</option>
            <option value="legislative">Legislative & Civic</option>
            <option value="weather">Weather</option>
            <option value="documentary">Documentary</option>
            <option value="general">General / Local</option>
            <option value="entertainment">Entertainment</option>
            <option value="sports">Sports</option>
            <option value="music">Music</option>
            <option value="religious">Religious</option>
            <option value="shop">Shopping</option>
          </select>

          <select
            value={language}
            onChange={(e) => setLanguage(e.target.value)}
            className="rounded-lg border border-zinc-800 bg-zinc-950 px-2 py-1.5 text-xs text-zinc-200"
          >
            <option value="">All Languages</option>
            <option value="eng">English (eng)</option>
            <option value="ara">Arabic (ara)</option>
            <option value="spa">Spanish (spa)</option>
            <option value="fra">French (fra)</option>
            <option value="rus">Russian (rus)</option>
            <option value="zho">Chinese (zho)</option>
            <option value="fas">Farsi (fas)</option>
            <option value="deu">German (deu)</option>
            <option value="por">Portuguese (por)</option>
            <option value="jpn">Japanese (jpn)</option>
          </select>

          <input
            value={country}
            onChange={(e) => setCountry(e.target.value.toUpperCase())}
            placeholder="ISO (US,CA)"
            maxLength={12}
            className="w-24 rounded-lg border border-zinc-800 bg-zinc-950 px-2 py-1.5 text-xs text-zinc-200 font-mono"
          />

          <label
            title="Hide shopping, music, religious, kids, movies, and sports channels"
            className="inline-flex items-center gap-1 text-[11px] text-zinc-400 cursor-pointer"
          >
            <input
              type="checkbox"
              checked={hideNonOsint}
              onChange={(e) => setHideNonOsint(e.target.checked)}
            />
            <span>OSINT-only</span>
          </label>

          <button
            type="button"
            onClick={load}
            className="rounded-lg border border-zinc-700 bg-zinc-800 px-2.5 py-1.5 text-xs font-medium text-white hover:bg-zinc-700"
          >
            Go
          </button>
        </div>

        {/* Channel Rows */}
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

              const cats = ch.categories && ch.categories.length > 0 ? ch.categories : [ch.category];
              const inManual = manualIds.includes(ch.id);

              return (
                <div key={ch.id} className="flex items-center justify-between py-3 gap-3">
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-1.5">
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
                      {cats.slice(0, 2).map((cat) => (
                        <span
                          key={cat}
                          className={`rounded border px-1.5 py-0.5 text-[10px] font-mono ${categoryBadgeStyle(
                            cat
                          )}`}
                        >
                          {cat}
                        </span>
                      ))}
                      {ch.network && (
                        <span className="text-[10px] text-zinc-400">• {ch.network}</span>
                      )}
                      <span className="font-mono text-[11px] text-zinc-500">
                        {ch.languages.join(", ")}
                      </span>
                    </div>

                    <div className="mt-1 flex flex-wrap items-center gap-3 text-[11px] text-zinc-500">
                      <span>Health: {Math.round(ch.health_score * 100)}%</span>
                      <span>Pulses: {ch.total_pulses}</span>
                      <span>State: {st}</span>
                      {ch.verified_lang && (
                        <span className="text-emerald-400/90">Verified: {ch.verified_lang}</span>
                      )}
                      {probeByChannel[ch.id] && (
                        <span
                          className={
                            probeByChannel[ch.id].ok ? "font-mono text-sky-300" : "font-mono text-rose-400"
                          }
                        >
                          {probeByChannel[ch.id].ok
                            ? `probe ${probeByChannel[ch.id].elapsed_sec}s • vad ${Math.round(
                                probeByChannel[ch.id].speech_ratio * 100
                              )}%`
                            : `probe failed (${probeByChannel[ch.id].error || "offline"})`}
                        </span>
                      )}
                      {!probeByChannel[ch.id] && ch.last_error && (
                        <span className="truncate max-w-[240px] text-rose-400/80" title={ch.last_error}>
                          {ch.last_error}
                        </span>
                      )}
                    </div>
                  </div>

                  <div className="flex items-center gap-1.5 shrink-0">
                    {showBuilder && (
                      <button
                        type="button"
                        onClick={() => toggleItemInList(manualIds, ch.id, setManualIds)}
                        title="Include this specific station in your custom Basket"
                        className={`inline-flex items-center gap-1 rounded-md border px-2 py-1 text-xs transition ${
                          inManual
                            ? "border-sky-500/60 bg-sky-500/20 text-sky-200"
                            : "border-zinc-800 bg-zinc-900 text-zinc-400 hover:text-white"
                        }`}
                      >
                        {inManual ? <Check className="h-3 w-3" /> : <Plus className="h-3 w-3" />}
                        <span>Basket</span>
                      </button>
                    )}

                    <button
                      type="button"
                      onClick={() => togglePin(ch)}
                      title="Priority channel pin"
                      className={`inline-flex items-center gap-1 rounded-md border px-2 py-1 text-xs transition ${
                        ch.is_pinned_rt
                          ? "border-amber-500/50 bg-amber-500/20 text-amber-300"
                          : "border-zinc-800 bg-zinc-900 text-zinc-400 hover:text-zinc-200"
                      }`}
                    >
                      {ch.is_pinned_rt ? <Zap className="h-3 w-3" /> : <Pin className="h-3 w-3" />}
                      <span>Pin</span>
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
