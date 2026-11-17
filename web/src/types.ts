export interface SystemStatus {
  ingestion_running: boolean;
  active_workers: number;
  max_active_streams: number;
  active_channels_count: number;
  catalog_channels_count: number;
  pulses_total: number;
  pulses_last_60m: number;
  pulses_per_min: number;
  active_missions_count: number;
  total_hits_count: number;
  llm_configured: boolean;
  chief_model: string;
  triage_model: string;
  asr: {
    configured_order: string[];
    has_any_provider: boolean;
    providers: Record<
      string,
      {
        healthy: boolean;
        cooldown_remaining_sec: number;
        ok: number;
        err: number;
      }
    >;
  };
  stream_states: Record<
    string,
    {
      channel_id: string;
      channel_name: string;
      country: string;
      state: string;
      pinned_rt?: boolean;
      error?: string;
      updated_at: string;
    }
  >;
}

export interface ChannelItem {
  id: string;
  name: string;
  country: string;
  region: string | null;
  languages: string[];
  category: string;
  stream_urls: string[];
  is_geo_blocked: boolean;
  is_active: boolean;
  is_pinned_rt: boolean;
  health_score: number;
  consecutive_failures: number;
  total_pulses: number;
  verified_lang: string | null;
  last_ok_at: string | null;
  last_error: string | null;
  runtime_state?: string;
}

export interface TranscriptPulse {
  id: number;
  channel_id: string;
  channel_name: string;
  country: string;
  t_start: string | null;
  t_end: string | null;
  duration_sec: number;
  lang_src: string;
  lang_conf: number;
  asr_provider: string;
  text_src: string;
  text_en: string;
  audio_url: string | null;
  created_at: string | null;
  search_score?: number;
}

export interface SignalCluster {
  id: string;
  mission_id: string;
  cluster_title: string;
  cluster_summary: string;
  first_seen_channel_id: string;
  first_seen_channel_name: string;
  first_seen_at: string | null;
  last_seen_at: string | null;
  hit_count: number;
  unique_channels: string[];
  channel_diversity: number;
  velocity_score: number;
  dominant_sentiment: string;
}

export interface SignalHit {
  id: number;
  mission_id: string;
  cluster_id: string | null;
  pulse_id: number;
  channel_id: string;
  channel_name: string;
  country: string;
  lang_src: string;
  relevance_score: number;
  severity: string;
  sentiment: string;
  stance: string;
  entities: string[];
  verified_quote: string;
  quote_src: string | null;
  why_relevant: string;
  audio_url: string | null;
  created_at: string | null;
}

export interface MissionItem {
  id: string;
  title: string;
  objective_prompt: string;
  status: "active" | "paused" | "archived";
  channel_scope: {
    countries?: string[];
    channel_ids?: string[];
    languages?: string[];
  };
  bm25_keywords: string[];
  exemplar_phrases: string[];
  living_brief_md: string;
  hit_count: number;
  cluster_count: number;
  created_at: string | null;
  updated_at: string | null;
  clusters?: SignalCluster[];
  recent_hits?: SignalHit[];
}

export interface ToolEvent {
  tool: string;
  args: Record<string, unknown>;
  result_preview?: string;
  state?: string;
}

export interface ChatMessage {
  id: number;
  session_id: string;
  role: "user" | "assistant";
  content: string;
  metadata?: {
    tool_events?: ToolEvent[];
  } | null;
  created_at: string | null;
}

export interface KeysStatus {
  openrouter_api_key: { configured: boolean; hint: string };
  soniox_api_key: { configured: boolean; hint: string };
  groq_api_key: { configured: boolean; hint: string };
  deepgram_api_key: { configured: boolean; hint: string };
  elevenlabs_api_key: { configured: boolean; hint: string };
  chief_model: string;
  synthesis_model: string;
  triage_model: string;
  decision_model: string;
  embedding_model: string;
  enable_jev_gate: boolean;
  max_active_streams: number;
}
