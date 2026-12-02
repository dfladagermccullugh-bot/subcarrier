from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv
from pydantic import BaseModel, Field

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT_DIR / "data"
CLIPS_DIR = DATA_DIR / "clips"
_LEGACY_DB_PATH = DATA_DIR / "tv_garden.db"
DB_PATH = _LEGACY_DB_PATH if _LEGACY_DB_PATH.exists() else DATA_DIR / "subcarrier.db"
NEWS_CATALOG_PATH = DATA_DIR / "news_category.json"
ALL_STREAMS_CATALOG_PATH = ROOT_DIR / "famelack_all_tv_streams.json"
TAXONOMY_PATH = DATA_DIR / "iptv_org_taxonomy.json"

load_dotenv(ROOT_DIR / ".env", override=False)


def _s(key: str, default: str = "") -> str:
    return Field(default_factory=lambda: os.getenv(key, default).strip())


def _b(key: str, default: bool = False) -> bool:
    return Field(default_factory=lambda: (os.getenv(key) or str(default)).strip().lower() in {"1", "true", "yes", "on"})


def _i(key: str, default: int) -> int:
    return Field(default_factory=lambda: int(os.getenv(key, str(default))))


def _f(key: str, default: float) -> float:
    return Field(default_factory=lambda: float(os.getenv(key, str(default))))


class Settings(BaseModel):
    root_dir: Path = ROOT_DIR
    data_dir: Path = DATA_DIR
    clips_dir: Path = CLIPS_DIR
    db_path: Path = DB_PATH

    openrouter_api_key: str = _s("OPENROUTER_API_KEY")
    openrouter_base_url: str = _s("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1")
    chief_model: str = _s("CHIEF_MODEL", "anthropic/claude-haiku-5.5")
    synthesis_model: str = _s("SYNTHESIS_MODEL", "anthropic/claude-haiku-5.5")
    decision_model: str = _s("DECISION_MODEL", "typesafe/jev-1.13")
    enable_jev_gate: bool = _b("ENABLE_JEV_GATE", True)
    triage_model: str = _s("TRIAGE_MODEL", "anthropic/claude-haiku-5.5")
    triage_fallback_model: str = _s("TRIAGE_FALLBACK_MODEL", "meta/muse-ember")
    translation_model: str = _s("TRANSLATION_MODEL", "meta/muse-ember")
    embedding_model: str = _s("EMBEDDING_MODEL", "qwen/qwen3-embedding-8b")
    embedding_dimensions: int = _i("EMBEDDING_DIMENSIONS", 1024)

    soniox_api_key: str = _s("SONIOX_API_KEY")
    soniox_async_model: str = _s("SONIOX_ASYNC_MODEL", "stt-async-v6")
    soniox_rt_model: str = _s("SONIOX_RT_MODEL", "stt-rt-v6")
    groq_api_key: str = _s("GROQ_API_KEY")
    groq_stt_model: str = _s("GROQ_STT_MODEL", "whisper-large-v3-turbo")
    deepgram_api_key: str = _s("DEEPGRAM_API_KEY")
    deepgram_stt_model: str = _s("DEEPGRAM_STT_MODEL", "nova-3")
    elevenlabs_api_key: str = _s("ELEVENLABS_API_KEY")
    elevenlabs_stt_model: str = _s("ELEVENLABS_STT_MODEL", "scribe_v3")

    asr_provider_order: list[str] = Field(
        default_factory=lambda: [x.strip().lower() for x in os.getenv("ASR_PROVIDER_ORDER", "elevenlabs,soniox,groq,deepgram,openrouter").split(",") if x.strip()]
    )
    enable_local_asr_fallback: bool = _b("ENABLE_LOCAL_ASR_FALLBACK", False)

    auto_start_ingestion: bool = _b("AUTO_START_INGESTION", False)
    max_active_streams: int = _i("MAX_ACTIVE_STREAMS", 25)
    vad_speech_threshold: float = _f("VAD_SPEECH_THRESHOLD", 0.35)
    chunk_min_sec: float = _f("CHUNK_MIN_SEC", 8.0)
    chunk_target_sec: float = _f("CHUNK_TARGET_SEC", 13.0)
    chunk_max_sec: float = _f("CHUNK_MAX_SEC", 16.0)
    chunk_overlap_sec: float = _f("CHUNK_OVERLAP_SEC", 1.5)
    stream_stall_timeout_sec: float = _f("STREAM_STALL_TIMEOUT_SEC", 15.0)
    silent_stream_timeout_sec: float = _f("SILENT_STREAM_TIMEOUT_SEC", 240.0)
    max_stored_clips: int = _i("MAX_STORED_CLIPS", 500)
    auto_infill_benched: bool = _b("AUTO_INFILL_BENCHED", False)
    active_basket_id: str = _s("ACTIVE_BASKET_ID")

    retention_interval_min: int = _i("RETENTION_INTERVAL_MIN", 15)
    audit_retention_hours: int = _i("AUDIT_RETENTION_HOURS", 12)
    pulse_retention_hours: int = _i("PULSE_RETENTION_HOURS", 24)

    alert_webhook_url: str = _s("ALERT_WEBHOOK_URL")
    alert_webhook_secret: str = _s("ALERT_WEBHOOK_SECRET")
    alert_cooldown_min: int = _i("ALERT_COOLDOWN_MIN", 30)

    api_host: str = _s("API_HOST", "127.0.0.1")
    api_port: int = _i("API_PORT", 8000)

    def configured_asr_providers(self) -> list[str]:
        keys = {"soniox": bool(self.soniox_api_key), "groq": bool(self.groq_api_key), "deepgram": bool(self.deepgram_api_key), "elevenlabs": bool(self.elevenlabs_api_key), "openrouter": bool(self.openrouter_api_key)}
        active = [p for p in self.asr_provider_order if keys.get(p, False)]
        return active + (["local_whisper"] if self.enable_local_asr_fallback else [])


_SETTINGS: Settings | None = None


def get_settings(reload: bool = False) -> Settings:
    global _SETTINGS
    if _SETTINGS is None or reload:
        load_dotenv(ROOT_DIR / ".env", override=True)
        _SETTINGS = Settings()
        _SETTINGS.data_dir.mkdir(parents=True, exist_ok=True)
        _SETTINGS.clips_dir.mkdir(parents=True, exist_ok=True)
    return _SETTINGS
