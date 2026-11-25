export interface StreamBasketItem {
  id: string;
  name: string;
  description: string;
  is_builtin: boolean;
  is_active_basket: boolean;
  countries: string[];
  languages: string[];
  categories: string[];
  excluded_categories: string[];
  search_query: string;
  manual_channel_ids: string[];
  excluded_channel_ids: string[];
  max_channels: number;
  auto_infill: boolean | null;
  created_at: string | null;
  updated_at: string | null;
}

export interface RetentionSnapshot {
  running: boolean;
  interval_min: number;
  audit_retention_hours: number;
  pulse_retention_hours: number;
  total_pruned_pulses: number;
  total_pruned_audits: number;
  db_size_mb: number;
  wal_size_mb: number;
  last_run?: {
    ran_at: string;
    pruned_audits: number;
    pruned_pulses: number;
    remaining_pulses: number;
    hourly_rollup_rows: number;
  } | null;
}

export interface SystemStatus {
  ingestion_running: boolean;
  active_workers: number;
  max_active_streams: number;
  auto_infill_benched?: boolean;
  active_basket?: StreamBasketItem | null;
  active_channels_count: number;
  catalog_channels_count: number;
  pulses_total: number;
  pulses_last_60m: number;
  pulses_per_min: number;
  active_missions_count: number;
  total_hits_count: number;
  unacknowledged_alerts_count?: number;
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
  retention?: RetentionSnapshot;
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
  categories?: string[];
  network?: string | null;
  source_tier?: string;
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

export interface CatalogFacets {
  total_non_geoblocked: number;
  categories: { id: string; label: string; count: number; is_osint: boolean }[];
  languages: { code: string; label: string; count: number }[];
  countries: { code: string; count: number }[];
  regions: { code: string; count: number }[];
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

export interface SignalClusterFramingNote {
  channel: string;
  country: string;
  sentiment: string;
  stance: string;
  ts: string;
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
  framing_notes?: SignalClusterFramingNote[];
  novelty_score?: number;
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

export interface BaselineTimelinePoint {
  hour: string;
  pulses: number;
  hits: number;
  share_pct: number;
}

export interface BaselineMovement {
  window_mode: "live_1h" | "last_active_1h";
  anchor_at: string;
  regime_state: "breakout" | "surging" | "elevated" | "steady" | "cooling" | "quiet";
  movement_summary: string;
  hits_1h: number;
  pulses_1h: number;
  share_1h_pct: number;
  share_baseline_pct: number;
  share_delta_pct: number;
  fold_change: number;
  z_score: number;
  unique_channels_1h: number;
  unique_countries_1h: number;
  baseline_hits_24h: number;
  tone_js_divergence: number;
  critical_pct_1h: number;
  critical_shift_pct: number;
  poles_1h: { critical: number; neutral: number; supportive: number };
  timeline: BaselineTimelinePoint[];
}

export interface SignalAlertItem {
  id: number;
  mission_id: string;
  mission_title: string;
  alert_type: string;
  regime_state: string;
  severity: string;
  headline: string;
  detail: string;
  metrics?: Record<string, unknown>;
  acknowledged: boolean;
  webhook_sent: boolean;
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
    categories?: string[];
  };
  bm25_keywords: string[];
  exemplar_phrases: string[];
  living_brief_md: string;
  hit_count: number;
  cluster_count: number;
  created_at: string | null;
  updated_at: string | null;
  baseline?: BaselineMovement;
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
  auto_infill_benched?: boolean;
  alert_webhook_url?: { configured: boolean; hint: string };
  pulse_retention_hours?: number;
}

export interface StreamPackItem {
  id: string;
  label: string;
  description: string;
  languages: string[];
}

export interface ProbeChannelResult {
  id: string;
  name: string;
  country: string;
  ok: boolean;
  elapsed_sec: number;
  speech_ratio: number;
  error?: string | null;
}

export interface ProbeSummary {
  probed_count: number;
  live_count: number;
  dead_count: number;
  benched_count: number;
  results: ProbeChannelResult[];
}
