from __future__ import annotations

import os
from pathlib import Path
from pydantic import BaseModel, Field
from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT_DIR / "data"
CLIPS_DIR = DATA_DIR / "clips"
_LEGACY_DB_PATH = DATA_DIR / "tv_garden.db"
DB_PATH = _LEGACY_DB_PATH if _LEGACY_DB_PATH.exists() else DATA_DIR / "subcarrier.db"
NEWS_CATALOG_PATH = DATA_DIR / "news_category.json"
ALL_STREAMS_CATALOG_PATH = ROOT_DIR / "famelack_all_tv_streams.json"
TAXONOMY_PATH = DATA_DIR / "iptv_org_taxonomy.json"

load_dotenv(ROOT_DIR / ".env", override=False)


def _env_bool(key: str, default: bool = False) -> bool:
    val = os.getenv(key)
    if val is None:
        return default
    return val.strip().lower() in {"1", "true", "yes", "on"}


def _env_list(key: str, default: list[str]) -> list[str]:
    val = os.getenv(key)
    if not val:
        return list(default)
    return [item.strip().lower() for item in val.split(",") if item.strip()]


class Settings(BaseModel):
    # Directories & paths
    root_dir: Path = ROOT_DIR
    data_dir: Path = DATA_DIR
    clips_dir: Path = CLIPS_DIR
    db_path: Path = DB_PATH

    # OpenRouter (Ultra-Lean Nov 2026 Pareto Defaults)
    openrouter_api_key: str = Field(default_factory=lambda: os.getenv("OPENROUTER_API_KEY", "").strip())
    openrouter_base_url: str = Field(
        default_factory=lambda: os.getenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1").strip()
    )
    chief_model: str = Field(
        default_factory=lambda: os.getenv("CHIEF_MODEL", "anthropic/claude-haiku-5.5").strip()
    )
    synthesis_model: str = Field(
        default_factory=lambda: os.getenv("SYNTHESIS_MODEL", "anthropic/claude-haiku-5.5").strip()
    )
    decision_model: str = Field(
        default_factory=lambda: os.getenv("DECISION_MODEL", "typesafe/jev-1.13").strip()
    )
    enable_jev_gate: bool = Field(
        default_factory=lambda: _env_bool("ENABLE_JEV_GATE", True)
    )
    triage_model: str = Field(
        default_factory=lambda: os.getenv("TRIAGE_MODEL", "anthropic/claude-haiku-5.5").strip()
    )
    triage_fallback_model: str = Field(
        default_factory=lambda: os.getenv("TRIAGE_FALLBACK_MODEL", "meta/muse-ember").strip()
    )
    translation_model: str = Field(
        default_factory=lambda: os.getenv("TRANSLATION_MODEL", "meta/muse-ember").strip()
    )
    embedding_model: str = Field(
        default_factory=lambda: os.getenv("EMBEDDING_MODEL", "qwen/qwen3-embedding-8b").strip()
    )
    embedding_dimensions: int = Field(
        default_factory=lambda: int(os.getenv("EMBEDDING_DIMENSIONS", "1024"))
    )

    # STT Providers
    soniox_api_key: str = Field(default_factory=lambda: os.getenv("SONIOX_API_KEY", "").strip())
    soniox_async_model: str = Field(
        default_factory=lambda: os.getenv("SONIOX_ASYNC_MODEL", "stt-async-v6").strip()
    )
    soniox_rt_model: str = Field(
        default_factory=lambda: os.getenv("SONIOX_RT_MODEL", "stt-rt-v6").strip()
    )

    groq_api_key: str = Field(default_factory=lambda: os.getenv("GROQ_API_KEY", "").strip())
    groq_stt_model: str = Field(
        default_factory=lambda: os.getenv("GROQ_STT_MODEL", "whisper-large-v3-turbo").strip()
    )

    deepgram_api_key: str = Field(default_factory=lambda: os.getenv("DEEPGRAM_API_KEY", "").strip())
    deepgram_stt_model: str = Field(
        default_factory=lambda: os.getenv("DEEPGRAM_STT_MODEL", "nova-3").strip()
    )

    elevenlabs_api_key: str = Field(default_factory=lambda: os.getenv("ELEVENLABS_API_KEY", "").strip())
    elevenlabs_stt_model: str = Field(
        default_factory=lambda: os.getenv("ELEVENLABS_STT_MODEL", "scribe_v3").strip()
    )

    asr_provider_order: list[str] = Field(
        default_factory=lambda: _env_list(
            "ASR_PROVIDER_ORDER",
            ["elevenlabs", "soniox", "groq", "deepgram", "openrouter"],
        )
    )
    enable_local_asr_fallback: bool = Field(
        default_factory=lambda: _env_bool("ENABLE_LOCAL_ASR_FALLBACK", False)
    )

    # Stream & VAD settings
    auto_start_ingestion: bool = Field(
        default_factory=lambda: _env_bool("AUTO_START_INGESTION", False)
    )
    max_active_streams: int = Field(default_factory=lambda: int(os.getenv("MAX_ACTIVE_STREAMS", "25")))
    vad_speech_threshold: float = Field(
        default_factory=lambda: float(os.getenv("VAD_SPEECH_THRESHOLD", "0.35"))
    )
    chunk_min_sec: float = Field(default_factory=lambda: float(os.getenv("CHUNK_MIN_SEC", "8.0")))
    chunk_target_sec: float = Field(default_factory=lambda: float(os.getenv("CHUNK_TARGET_SEC", "13.0")))
    chunk_max_sec: float = Field(default_factory=lambda: float(os.getenv("CHUNK_MAX_SEC", "16.0")))
    chunk_overlap_sec: float = Field(default_factory=lambda: float(os.getenv("CHUNK_OVERLAP_SEC", "1.5")))
    stream_stall_timeout_sec: float = Field(
        default_factory=lambda: float(os.getenv("STREAM_STALL_TIMEOUT_SEC", "15.0"))
    )
    silent_stream_timeout_sec: float = Field(
        default_factory=lambda: float(os.getenv("SILENT_STREAM_TIMEOUT_SEC", "240.0"))
    )
    max_stored_clips: int = Field(default_factory=lambda: int(os.getenv("MAX_STORED_CLIPS", "500")))
    auto_infill_benched: bool = Field(
        default_factory=lambda: _env_bool("AUTO_INFILL_BENCHED", False)
    )
    active_basket_id: str = Field(
        default_factory=lambda: os.getenv("ACTIVE_BASKET_ID", "").strip()
    )

    # 24/7 Tiered Storage Retention & Compaction
    retention_interval_min: int = Field(
        default_factory=lambda: int(os.getenv("RETENTION_INTERVAL_MIN", "15"))
    )
    audit_retention_hours: int = Field(
        default_factory=lambda: int(os.getenv("AUDIT_RETENTION_HOURS", "12"))
    )
    pulse_retention_hours: int = Field(
        default_factory=lambda: int(os.getenv("PULSE_RETENTION_HOURS", "24"))
    )

    # Baseline Regime-Shift Alerts & Outbound Webhook (CloudEvents v1.0 + HMAC-SHA256)
    alert_webhook_url: str = Field(
        default_factory=lambda: os.getenv("ALERT_WEBHOOK_URL", "").strip()
    )
    alert_webhook_secret: str = Field(
        default_factory=lambda: os.getenv("ALERT_WEBHOOK_SECRET", "").strip()
    )
    alert_cooldown_min: int = Field(
        default_factory=lambda: int(os.getenv("ALERT_COOLDOWN_MIN", "30"))
    )

    # Server
    api_host: str = Field(default_factory=lambda: os.getenv("API_HOST", "0.0.0.0"))
    api_port: int = Field(default_factory=lambda: int(os.getenv("API_PORT", "8000")))

    def configured_asr_providers(self) -> list[str]:
        key_map = {
            "soniox": bool(self.soniox_api_key),
            "groq": bool(self.groq_api_key),
            "deepgram": bool(self.deepgram_api_key),
            "elevenlabs": bool(self.elevenlabs_api_key),
            "openrouter": bool(self.openrouter_api_key),
        }
        active = [p for p in self.asr_provider_order if key_map.get(p, False)]
        if self.enable_local_asr_fallback:
            active.append("local_whisper")
        return active


_SETTINGS: Settings | None = None


def get_settings(reload: bool = False) -> Settings:
    global _SETTINGS
    if _SETTINGS is None or reload:
        load_dotenv(ROOT_DIR / ".env", override=True)
        _SETTINGS = Settings()
        _SETTINGS.data_dir.mkdir(parents=True, exist_ok=True)
        _SETTINGS.clips_dir.mkdir(parents=True, exist_ok=True)
    return _SETTINGS
