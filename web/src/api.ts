import type {
  ChannelItem,
  ChatMessage,
  KeysStatus,
  MissionItem,
  SignalHit,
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

export const api = {
  getStatus: () => reqJson<SystemStatus>("/api/status"),
  startIngestion: () => reqJson<{ status: string }>("/api/ingestion/start", { method: "POST" }),
  stopIngestion: () => reqJson<{ status: string }>("/api/ingestion/stop", { method: "POST" }),

  getChannels: (params: Record<string, string | number | boolean | undefined> = {}) => {
    const qs = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== "") qs.set(k, String(v));
    });
    return reqJson<{ total: number; items: ChannelItem[] }>(`/api/channels?${qs.toString()}`);
  },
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

  getPulses: (query?: string, country?: string, limit = 50) => {
    const qs = new URLSearchParams({ limit: String(limit) });
    if (query) qs.set("query", query);
    if (country) qs.set("country", country);
    return reqJson<{ total: number; items: TranscriptPulse[] }>(`/api/pulses?${qs.toString()}`);
  },

  getMissions: () => reqJson<{ total: number; items: MissionItem[] }>("/api/missions"),
  getMissionDetail: (id: string) => reqJson<MissionItem>(`/api/missions/${encodeURIComponent(id)}`),
  createMission: (objective_prompt: string, title?: string, countries?: string[]) =>
    reqJson<MissionItem>("/api/missions", {
      method: "POST",
      body: JSON.stringify({ objective_prompt, title, countries }),
    }),
  updateMission: (id: string, status: string) =>
    reqJson<MissionItem>(`/api/missions/${encodeURIComponent(id)}`, {
      method: "PATCH",
      body: JSON.stringify({ status }),
    }),
  deleteMission: (id: string) =>
    reqJson<{ status: string }>(`/api/missions/${encodeURIComponent(id)}`, {
      method: "DELETE",
    }),

  getHits: (limit = 30) => reqJson<{ total: number; items: SignalHit[] }>(`/api/hits?limit=${limit}`),

  getChatHistory: () => reqJson<{ items: ChatMessage[] }>("/api/chat/history"),
  clearChatHistory: () => reqJson<{ status: string }>("/api/chat/history", { method: "DELETE" }),
  sendChat: (message: string) =>
    reqJson<{ reply: string; message: ChatMessage; tool_events: ToolEvent[] }>("/api/chat", {
      method: "POST",
      body: JSON.stringify({ message }),
    }),

  getKeysStatus: () => reqJson<KeysStatus>("/api/settings/keys"),
  saveKeys: (body: Record<string, string | number | undefined>) =>
    reqJson<KeysStatus>("/api/settings/keys", {
      method: "POST",
      body: JSON.stringify(body),
    }),
};
