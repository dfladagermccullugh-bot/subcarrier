import type {
  CatalogFacets,
  ChannelItem,
  ChatMessage,
  CodebookResponse,
  ExploreComparisonResponse,
  GlobalDiscoveryResponse,
  KeysStatus,
  McpInfoResponse,
  MissionItem,
  ProbeSummary,
  SignalAlertItem,
  SignalHit,
  StreamBasketItem,
  StreamPackItem,
  SystemStatus,
  ToolEvent,
  TranscriptPulse,
} from "./types";

async function reqJson<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json" },
    ...init,
  });
  if (!res.ok) {
    const errBody = await res.json().catch(() => ({}));
    throw new Error(errBody.detail || `HTTP ${res.status}`);
  }
  return res.json() as Promise<T>;
}

export function buildPanelExportUrl(params: {
  queries?: string[];
  hoursBack?: number;
  basketId?: string;
  countries?: string;
  languages?: string;
  format: "parquet" | "csv" | "ndjson";
}): string {
  const qs = new URLSearchParams({
    format: params.format,
    hours_back: String(params.hoursBack ?? 24),
  });
  if (params.queries && params.queries.length > 0) qs.set("q", params.queries.join(","));
  if (params.basketId && params.basketId !== "all") qs.set("basket_id", params.basketId);
  if (params.countries) qs.set("countries", params.countries);
  if (params.languages) qs.set("languages", params.languages);
  return `${window.location.origin}/api/exports/panel?${qs.toString()}`;
}

export function buildUtterancesExportUrl(params: {
  missionIds?: string[];
  hoursBack?: number;
  format: "parquet" | "csv" | "ndjson";
}): string {
  const qs = new URLSearchParams({
    format: params.format,
    hours_back: String(params.hoursBack ?? 168),
  });
  if (params.missionIds && params.missionIds.length > 0) {
    qs.set("mission_ids", params.missionIds.join(","));
  }
  return `${window.location.origin}/api/exports/utterances?${qs.toString()}`;
}

export const api = {
  getStatus: () => reqJson<SystemStatus>("/api/status"),
  getDiscovery: () => reqJson<GlobalDiscoveryResponse>("/api/discovery"),
  getMcpInfo: () => reqJson<McpInfoResponse>("/api/mcp/info"),
  startIngestion: (pinAmbient = true) =>
    reqJson<{ status: string; ambient_pinned: boolean }>(
      `/api/ingestion/start?pin_ambient=${pinAmbient}`,
      { method: "POST" }
    ),
  stopIngestion: () => reqJson<{ status: string }>("/api/ingestion/stop", { method: "POST" }),

  exploreSignals: (params: {
    queries: string[];
    hoursBack?: number;
    basketId?: string;
    countries?: string;
    languages?: string;
  }) => {
    const qs = new URLSearchParams({
      hours_back: String(params.hoursBack ?? 24),
    });
    if (params.queries.length > 0) qs.set("q", params.queries.join(","));
    if (params.basketId && params.basketId !== "all") qs.set("basket_id", params.basketId);
    if (params.countries) qs.set("countries", params.countries);
    if (params.languages) qs.set("languages", params.languages);
    return reqJson<ExploreComparisonResponse>(`/api/explore?${qs.toString()}`);
  },

  getCodebook: (queries?: string[]) => {
    const qs = new URLSearchParams();
    if (queries && queries.length > 0) qs.set("q", queries.join(","));
    return reqJson<CodebookResponse>(`/api/exports/codebook?${qs.toString()}`);
  },

  getChannels: (params: Record<string, string | number | boolean | undefined> = {}) => {
    const qs = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== "") qs.set(k, String(v));
    });
    return reqJson<{ total: number; items: ChannelItem[] }>(`/api/channels?${qs.toString()}`);
  },
  getChannelFacets: () => reqJson<CatalogFacets>("/api/channels/facets"),
  getBaskets: () => reqJson<{ items: StreamBasketItem[] }>("/api/channels/baskets"),
  previewBasket: (body: {
    countries?: string[];
    languages?: string[];
    categories?: string[];
    excluded_categories?: string[];
    search_query?: string;
    manual_channel_ids?: string[];
    excluded_channel_ids?: string[];
    limit?: number;
  }) =>
    reqJson<{ count: number; limit: number; channels: ChannelItem[] }>(
      "/api/channels/baskets/preview",
      {
        method: "POST",
        body: JSON.stringify(body),
      }
    ),
  saveBasket: (body: {
    id?: string;
    name: string;
    description?: string;
    countries?: string[];
    languages?: string[];
    categories?: string[];
    excluded_categories?: string[];
    search_query?: string;
    manual_channel_ids?: string[];
    excluded_channel_ids?: string[];
    max_channels?: number;
    auto_infill?: boolean | null;
    activate_now?: boolean;
  }) =>
    reqJson<{ basket: StreamBasketItem; applied?: { activated_count: number } | null }>(
      "/api/channels/baskets",
      {
        method: "POST",
        body: JSON.stringify(body),
      }
    ),
  applyBasket: (basketId: string, replaceExisting = true) =>
    reqJson<{ basket_id: string; label: string; activated_count: number }>(
      `/api/channels/baskets/${encodeURIComponent(basketId)}/apply`,
      {
        method: "POST",
        body: JSON.stringify({ replace_existing: replaceExisting }),
      }
    ),
  deleteBasket: (basketId: string) =>
    reqJson<{ status: string; id: string }>(
      `/api/channels/baskets/${encodeURIComponent(basketId)}`,
      { method: "DELETE" }
    ),

  updateChannel: (id: string, body: { is_active?: boolean; is_pinned_rt?: boolean }) =>
    reqJson<ChannelItem>(`/api/channels/${encodeURIComponent(id)}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  addCustomChannel: (body: {
    name: string;
    stream_url: string;
    country: string;
    language: string;
    region?: string;
  }) =>
    reqJson<ChannelItem>("/api/channels/custom", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  getStreamPacks: () => reqJson<{ items: StreamPackItem[] }>("/api/channels/packs"),
  applyStreamPack: (packId: string, replaceExisting = true) =>
    reqJson<{ pack_id: string; label: string; activated_count: number }>(
      `/api/channels/packs/${encodeURIComponent(packId)}`,
      {
        method: "POST",
        body: JSON.stringify({ replace_existing: replaceExisting }),
      }
    ),
  probeChannels: (autoBenchDead = false) =>
    reqJson<ProbeSummary>("/api/channels/probe", {
      method: "POST",
      body: JSON.stringify({ auto_bench_dead: autoBenchDead, probe_sec: 5.0, timeout_sec: 10.0 }),
    }),

  getPulses: (query?: string, country?: string, limit = 50, channelId?: string, minutesBack = 240) => {
    const qs = new URLSearchParams({ limit: String(limit), minutes_back: String(minutesBack) });
    if (query) qs.set("query", query);
    if (country) qs.set("country", country);
    if (channelId) qs.set("channel_id", channelId);
    return reqJson<{ total: number; items: TranscriptPulse[] }>(`/api/pulses?${qs.toString()}`);
  },

  getMissions: () => reqJson<{ total: number; items: MissionItem[] }>("/api/missions"),
  getMissionDetail: (id: string) => reqJson<MissionItem>(`/api/missions/${encodeURIComponent(id)}`),
  createMission: (
    objective_prompt: string,
    title?: string,
    options?: {
      basket_id?: string;
      countries?: string[];
      languages?: string[];
      categories?: string[];
      auto_start_streams?: boolean;
    }
  ) =>
    reqJson<MissionItem>("/api/missions", {
      method: "POST",
      body: JSON.stringify({
        objective_prompt,
        title,
        basket_id: options?.basket_id,
        countries: options?.countries,
        languages: options?.languages,
        categories: options?.categories,
        auto_start_streams: options?.auto_start_streams ?? false,
      }),
    }),
  toggleWatch: (id: string, enabled: boolean, autoManageStreams = true) =>
    reqJson<{
      watch: MissionItem;
      streams: {
        active_watch_count: number;
        armed_channel_count: number;
        ingestion_running: boolean;
      };
    }>(`/api/missions/${encodeURIComponent(id)}/toggle`, {
      method: "POST",
      body: JSON.stringify({ enabled, auto_manage_streams: autoManageStreams }),
    }),
  updateMission: (
    id: string,
    body:
      | {
          status?: string;
          title?: string;
          objective_prompt?: string;
          channel_scope?: Record<string, unknown>;
          basket_id?: string;
          bm25_keywords?: string[];
          exemplar_phrases?: string[];
          rescan_minutes?: number;
          sync_streams?: boolean;
        }
      | string
  ) =>
    reqJson<MissionItem>(`/api/missions/${encodeURIComponent(id)}`, {
      method: "PATCH",
      body: JSON.stringify(typeof body === "string" ? { status: body } : body),
    }),
  recompileMission: (id: string, objective_prompt?: string, rescan_minutes = 90) =>
    reqJson<MissionItem>(`/api/missions/${encodeURIComponent(id)}/recompile`, {
      method: "POST",
      body: JSON.stringify({ objective_prompt, rescan_minutes }),
    }),
  deleteMission: (id: string) =>
    reqJson<{ status: string }>(`/api/missions/${encodeURIComponent(id)}`, {
      method: "DELETE",
    }),
  synthesizeMission: (id: string, rescanMinutes = 0) =>
    reqJson<MissionItem>(`/api/missions/${encodeURIComponent(id)}/synthesize`, {
      method: "POST",
      body: JSON.stringify({ rescan_minutes: rescanMinutes }),
    }),
  exportMissionDossier: (id: string) =>
    reqJson<{ filename: string; markdown: string }>(`/api/missions/${encodeURIComponent(id)}/export`),

  getAlerts: (unacknowledgedOnly = false, limit = 25) =>
    reqJson<{ total: number; items: SignalAlertItem[] }>(
      `/api/alerts?unacknowledged_only=${unacknowledgedOnly}&limit=${limit}`
    ),
  acknowledgeAlerts: (body: { alert_id?: number; mission_id?: string; acknowledge_all?: boolean }) =>
    reqJson<{ status: string; acknowledged_count: number }>("/api/alerts/ack", {
      method: "POST",
      body: JSON.stringify(body),
    }),

  compactStorage: () =>
    reqJson<{
      pruned_audits: number;
      pruned_pulses: number;
      db_size_mb: number;
      wal_size_mb: number;
      hourly_rollup_rows: number;
    }>("/api/storage/compact", { method: "POST" }),

  getHits: (limit = 30) => reqJson<{ total: number; items: SignalHit[] }>(`/api/hits?limit=${limit}`),

  getChatHistory: () => reqJson<{ items: ChatMessage[] }>("/api/chat/history"),
  clearChatHistory: () => reqJson<{ status: string }>("/api/chat/history", { method: "DELETE" }),
  sendChat: (message: string) =>
    reqJson<{ reply: string; message: ChatMessage; tool_events: ToolEvent[] }>("/api/chat", {
      method: "POST",
      body: JSON.stringify({ message }),
    }),

  getKeysStatus: () => reqJson<KeysStatus>("/api/settings/keys"),
  saveKeys: (body: Record<string, string | number | boolean | undefined>) =>
    reqJson<KeysStatus>("/api/settings/keys", {
      method: "POST",
      body: JSON.stringify(body),
    }),
};
