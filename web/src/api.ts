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
  StreamBasketItem,
  SystemStatus,
  ToolEvent,
} from "./types";

async function reqJson<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, { headers: { "Content-Type": "application/json" }, ...init });
  if (!res.ok) {
    const errBody = await res.json().catch(() => ({}));
    throw new Error(errBody.detail || `HTTP ${res.status}`);
  }
  return res.json() as Promise<T>;
}

const postJson = <T>(url: string, body?: unknown) =>
  reqJson<T>(url, { method: "POST", ...(body !== undefined ? { body: JSON.stringify(body) } : {}) });

function toQs(entries: Record<string, string | number | boolean | undefined>): string {
  const qs = new URLSearchParams();
  for (const [k, v] of Object.entries(entries)) {
    if (v !== undefined && v !== "") qs.set(k, String(v));
  }
  return qs.toString();
}

export function buildPanelExportUrl(params: {
  queries?: string[];
  hoursBack?: number;
  basketId?: string;
  countries?: string;
  languages?: string;
  format: "parquet" | "csv" | "ndjson";
}): string {
  const qs = toQs({
    format: params.format,
    hours_back: params.hoursBack ?? 24,
    q: params.queries?.length ? params.queries.join(",") : undefined,
    basket_id: params.basketId && params.basketId !== "all" ? params.basketId : undefined,
    countries: params.countries,
    languages: params.languages,
  });
  return `${window.location.origin}/api/exports/panel?${qs}`;
}

export function buildUtterancesExportUrl(params: {
  missionIds?: string[];
  hoursBack?: number;
  format: "parquet" | "csv" | "ndjson";
}): string {
  const qs = toQs({
    format: params.format,
    hours_back: params.hoursBack ?? 168,
    mission_ids: params.missionIds?.length ? params.missionIds.join(",") : undefined,
  });
  return `${window.location.origin}/api/exports/utterances?${qs}`;
}

export const api = {
  getStatus: () => reqJson<SystemStatus>("/api/status"),
  getDiscovery: () => reqJson<GlobalDiscoveryResponse>("/api/discovery"),
  getMcpInfo: () => reqJson<McpInfoResponse>("/api/mcp/info"),
  startIngestion: (pinAmbient = true) => postJson<{ status: string; ambient_pinned: boolean }>(`/api/ingestion/start?pin_ambient=${pinAmbient}`),
  stopIngestion: () => postJson<{ status: string }>("/api/ingestion/stop"),

  exploreSignals: (params: { queries: string[]; hoursBack?: number; basketId?: string; countries?: string; languages?: string }) =>
    reqJson<ExploreComparisonResponse>(`/api/explore?${toQs({
      hours_back: params.hoursBack ?? 24,
      q: params.queries.length ? params.queries.join(",") : undefined,
      basket_id: params.basketId && params.basketId !== "all" ? params.basketId : undefined,
      countries: params.countries,
      languages: params.languages,
    })}`),

  getCodebook: (queries?: string[]) =>
    reqJson<CodebookResponse>(`/api/exports/codebook?${toQs({ q: queries?.length ? queries.join(",") : undefined })}`),

  getChannels: (params: Record<string, string | number | boolean | undefined> = {}) =>
    reqJson<{ total: number; items: ChannelItem[] }>(`/api/channels?${toQs(params)}`),
  getChannelFacets: () => reqJson<CatalogFacets>("/api/channels/facets"),
  getBaskets: () => reqJson<{ items: StreamBasketItem[] }>("/api/channels/baskets"),
  previewBasket: (body: Record<string, unknown>) =>
    postJson<{ count: number; limit: number; channels: ChannelItem[] }>("/api/channels/baskets/preview", body),
  saveBasket: (body: Record<string, unknown>) =>
    postJson<{ basket: StreamBasketItem; applied?: { activated_count: number } | null }>("/api/channels/baskets", body),
  applyBasket: (basketId: string, replaceExisting = true) =>
    postJson<{ basket_id: string; label: string; activated_count: number }>(`/api/channels/baskets/${encodeURIComponent(basketId)}/apply`, { replace_existing: replaceExisting }),
  deleteBasket: (basketId: string) =>
    reqJson<{ status: string; id: string }>(`/api/channels/baskets/${encodeURIComponent(basketId)}`, { method: "DELETE" }),
  updateChannel: (id: string, body: { is_active?: boolean; is_pinned_rt?: boolean }) =>
    reqJson<ChannelItem>(`/api/channels/${encodeURIComponent(id)}`, { method: "PATCH", body: JSON.stringify(body) }),
  addCustomChannel: (body: { name: string; stream_url: string; country: string; language: string; region?: string }) =>
    postJson<ChannelItem>("/api/channels/custom", body),
  probeChannels: (autoBenchDead = false) =>
    postJson<ProbeSummary>("/api/channels/probe", { auto_bench_dead: autoBenchDead, probe_sec: 5.0, timeout_sec: 10.0 }),

  getMissions: () => reqJson<{ total: number; items: MissionItem[] }>("/api/missions"),
  getMissionDetail: (id: string) => reqJson<MissionItem>(`/api/missions/${encodeURIComponent(id)}`),
  createMission: (objective_prompt: string, title?: string, options?: { basket_id?: string; countries?: string[]; languages?: string[]; categories?: string[]; auto_start_streams?: boolean }) =>
    postJson<MissionItem>("/api/missions", { objective_prompt, title, ...options, auto_start_streams: options?.auto_start_streams ?? false }),
  toggleWatch: (id: string, enabled: boolean, autoManageStreams = true) =>
    postJson<{ watch: MissionItem; streams: { active_watch_count: number; armed_channel_count: number; ingestion_running: boolean } }>(
      `/api/missions/${encodeURIComponent(id)}/toggle`,
      { enabled, auto_manage_streams: autoManageStreams }
    ),
  updateMission: (id: string, body: Record<string, unknown> | string) =>
    reqJson<MissionItem>(`/api/missions/${encodeURIComponent(id)}`, { method: "PATCH", body: JSON.stringify(typeof body === "string" ? { status: body } : body) }),
  recompileMission: (id: string, objective_prompt?: string, rescan_minutes = 90) =>
    postJson<MissionItem>(`/api/missions/${encodeURIComponent(id)}/recompile`, { objective_prompt, rescan_minutes }),
  deleteMission: (id: string) =>
    reqJson<{ status: string }>(`/api/missions/${encodeURIComponent(id)}`, { method: "DELETE" }),
  synthesizeMission: (id: string, rescanMinutes = 0) =>
    postJson<MissionItem>(`/api/missions/${encodeURIComponent(id)}/synthesize`, { rescan_minutes: rescanMinutes }),
  exportMissionDossier: (id: string) =>
    reqJson<{ filename: string; markdown: string }>(`/api/missions/${encodeURIComponent(id)}/export`),

  getAlerts: (unacknowledgedOnly = false, limit = 25) =>
    reqJson<{ total: number; items: SignalAlertItem[] }>(`/api/alerts?unacknowledged_only=${unacknowledgedOnly}&limit=${limit}`),
  acknowledgeAlerts: (body: { alert_id?: number; mission_id?: string; acknowledge_all?: boolean }) =>
    postJson<{ status: string; acknowledged_count: number }>("/api/alerts/ack", body),
  compactStorage: () =>
    postJson<{ pruned_audits: number; pruned_pulses: number; db_size_mb: number; wal_size_mb: number; hourly_rollup_rows: number }>("/api/storage/compact"),

  getChatHistory: () => reqJson<{ items: ChatMessage[] }>("/api/chat/history"),
  clearChatHistory: () => reqJson<{ status: string }>("/api/chat/history", { method: "DELETE" }),
  sendChat: (message: string) =>
    postJson<{ reply: string; message: ChatMessage; tool_events: ToolEvent[] }>("/api/chat", { message, session_id: "default" }),

  getKeysStatus: () => reqJson<KeysStatus>("/api/settings/keys"),
  saveKeys: (body: Record<string, unknown>) => postJson<KeysStatus>("/api/settings/keys", body),
};
