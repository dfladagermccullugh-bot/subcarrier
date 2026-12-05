from __future__ import annotations

import asyncio
import functools
import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterator, Optional, TypeVar

from sqlalchemy import (
    Boolean, DateTime, Float, Integer, LargeBinary, String, Text,
    TypeDecorator, UniqueConstraint, create_engine, event, text as sql_text,
)
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from ..config import get_settings


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def as_utc(dt: Optional[datetime]) -> datetime:
    if dt is None:
        return datetime.now(timezone.utc)
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def sql_utc_param(dt: datetime) -> str:
    return as_utc(dt).replace(tzinfo=None).strftime("%Y-%m-%d %H:%M:%S.%f")


class UTCDateTime(TypeDecorator):
    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value: Optional[datetime], dialect: Any) -> Optional[datetime]:
        return None if value is None else as_utc(value).replace(tzinfo=None)

    def process_result_value(self, value: Optional[datetime], dialect: Any) -> Optional[datetime]:
        return None if value is None else (value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc))


def _load_json(raw: Optional[str], fallback: Any) -> Any:
    if not raw:
        return fallback()
    try:
        val = json.loads(raw)
        return val if isinstance(val, type(fallback())) else fallback()
    except Exception:
        return fallback()


def _json_list_prop(attr: str, clean_str: bool = False) -> property:
    def _get(self: Any) -> list[Any]:
        items = _load_json(getattr(self, attr, None), list)
        return [str(x) for x in items if x] if clean_str else items
    return property(_get)


def _json_dict_prop(attr: str) -> property:
    return property(lambda self: _load_json(getattr(self, attr, None), dict))


def _iso(dt: Optional[datetime]) -> Optional[str]:
    return as_utc(dt).isoformat() if dt else None


class Base(DeclarativeBase):
    pass


class Channel(Base):
    __tablename__ = "channels"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(255), index=True)
    country: Mapped[str] = mapped_column(String(8), index=True, default="")
    region: Mapped[Optional[str]] = mapped_column(String(64), index=True, nullable=True)
    languages_json: Mapped[str] = mapped_column(Text, default="[]")
    category: Mapped[str] = mapped_column(String(64), index=True, default="news")
    categories_json: Mapped[str] = mapped_column(Text, default="[]")
    network: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    source_tier: Mapped[str] = mapped_column(String(32), default="general")
    stream_urls_json: Mapped[str] = mapped_column(Text, default="[]")
    is_geo_blocked: Mapped[bool] = mapped_column(Boolean, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, index=True, default=False)
    is_pinned_rt: Mapped[bool] = mapped_column(Boolean, default=False)
    health_score: Mapped[float] = mapped_column(Float, default=0.5)
    consecutive_failures: Mapped[int] = mapped_column(Integer, default=0)
    total_pulses: Mapped[int] = mapped_column(Integer, default=0)
    verified_lang: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    last_ok_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime, nullable=True)
    last_error: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    languages = _json_list_prop("languages_json")
    stream_urls = _json_list_prop("stream_urls_json")

    @property
    def categories(self) -> list[str]:
        cleaned = [str(c) for c in _load_json(self.categories_json, list) if c]
        return cleaned or ([self.category] if self.category else ["general"])

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id, "name": self.name, "country": self.country, "region": self.region,
            "languages": self.languages, "category": self.category, "categories": self.categories,
            "network": self.network, "source_tier": self.source_tier or "general",
            "stream_urls": self.stream_urls, "is_geo_blocked": self.is_geo_blocked,
            "is_active": self.is_active, "is_pinned_rt": self.is_pinned_rt,
            "health_score": round(self.health_score, 3), "consecutive_failures": self.consecutive_failures,
            "total_pulses": self.total_pulses, "verified_lang": self.verified_lang,
            "last_ok_at": _iso(self.last_ok_at), "last_error": self.last_error,
        }


class TranscriptPulse(Base):
    __tablename__ = "transcript_pulses"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    channel_id: Mapped[str] = mapped_column(String(64), index=True)
    channel_name: Mapped[str] = mapped_column(String(255))
    country: Mapped[str] = mapped_column(String(8), index=True, default="")
    t_start: Mapped[datetime] = mapped_column(UTCDateTime, index=True)
    t_end: Mapped[datetime] = mapped_column(UTCDateTime)
    duration_sec: Mapped[float] = mapped_column(Float, default=0.0)
    lang_src: Mapped[str] = mapped_column(String(16), index=True, default="en")
    lang_conf: Mapped[float] = mapped_column(Float, default=1.0)
    asr_provider: Mapped[str] = mapped_column(String(32), default="unknown")
    asr_latency_ms: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    text_src: Mapped[str] = mapped_column(Text)
    text_en: Mapped[str] = mapped_column(Text)
    audio_clip_relpath: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    embedding_blob: Mapped[Optional[bytes]] = mapped_column(LargeBinary, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, index=True, default=utcnow)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id, "channel_id": self.channel_id, "channel_name": self.channel_name, "country": self.country,
            "t_start": _iso(self.t_start), "t_end": _iso(self.t_end), "duration_sec": round(self.duration_sec, 2),
            "lang_src": self.lang_src, "lang_conf": round(self.lang_conf, 3), "asr_provider": self.asr_provider,
            "asr_latency_ms": round(self.asr_latency_ms, 1) if self.asr_latency_ms is not None else None,
            "text_src": self.text_src, "text_en": self.text_en,
            "audio_url": f"/clips/{self.audio_clip_relpath}" if self.audio_clip_relpath else None,
            "created_at": _iso(self.created_at),
        }


class Mission(Base):
    __tablename__ = "missions"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    title: Mapped[str] = mapped_column(String(255))
    objective_prompt: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(32), index=True, default="active")
    channel_scope_json: Mapped[str] = mapped_column(Text, default="{}")
    bm25_keywords_json: Mapped[str] = mapped_column(Text, default="[]")
    exemplar_phrases_json: Mapped[str] = mapped_column(Text, default="[]")
    exemplar_embeddings_blob: Mapped[Optional[bytes]] = mapped_column(LargeBinary, nullable=True)
    living_brief_md: Mapped[str] = mapped_column(Text, default="")
    hit_count: Mapped[int] = mapped_column(Integer, default=0)
    cluster_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    channel_scope = _json_dict_prop("channel_scope_json")
    bm25_keywords = _json_list_prop("bm25_keywords_json")
    exemplar_phrases = _json_list_prop("exemplar_phrases_json")

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id, "title": self.title, "objective_prompt": self.objective_prompt, "status": self.status,
            "channel_scope": self.channel_scope, "bm25_keywords": self.bm25_keywords,
            "exemplar_phrases": self.exemplar_phrases, "living_brief_md": self.living_brief_md,
            "hit_count": self.hit_count, "cluster_count": self.cluster_count,
            "created_at": _iso(self.created_at), "updated_at": _iso(self.updated_at),
        }


class SignalCluster(Base):
    __tablename__ = "signal_clusters"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    mission_id: Mapped[str] = mapped_column(String(64), index=True)
    cluster_title: Mapped[str] = mapped_column(String(255))
    cluster_summary: Mapped[str] = mapped_column(Text, default="")
    first_seen_channel_id: Mapped[str] = mapped_column(String(64))
    first_seen_channel_name: Mapped[str] = mapped_column(String(255))
    first_seen_at: Mapped[datetime] = mapped_column(UTCDateTime)
    last_seen_at: Mapped[datetime] = mapped_column(UTCDateTime, index=True)
    hit_count: Mapped[int] = mapped_column(Integer, default=1)
    unique_channels_json: Mapped[str] = mapped_column(Text, default="[]")
    velocity_score: Mapped[float] = mapped_column(Float, default=1.0)
    dominant_sentiment: Mapped[str] = mapped_column(String(32), default="neutral")
    framing_notes_json: Mapped[str] = mapped_column(Text, default="[]")
    novelty_score: Mapped[float] = mapped_column(Float, default=1.0)
    centroid_embedding_blob: Mapped[Optional[bytes]] = mapped_column(LargeBinary, nullable=True)

    unique_channels = _json_list_prop("unique_channels_json")
    framing_notes = _json_list_prop("framing_notes_json")

    def to_dict(self) -> dict[str, Any]:
        uch = self.unique_channels
        return {
            "id": self.id, "mission_id": self.mission_id, "cluster_title": self.cluster_title,
            "cluster_summary": self.cluster_summary, "first_seen_channel_id": self.first_seen_channel_id,
            "first_seen_channel_name": self.first_seen_channel_name,
            "first_seen_at": _iso(self.first_seen_at), "last_seen_at": _iso(self.last_seen_at),
            "hit_count": self.hit_count, "unique_channels": uch, "channel_diversity": len(uch),
            "velocity_score": round(self.velocity_score, 2), "dominant_sentiment": self.dominant_sentiment,
            "framing_notes": self.framing_notes,
            "novelty_score": round(float(self.novelty_score if self.novelty_score is not None else 1.0), 3),
        }


class SignalHit(Base):
    __tablename__ = "signal_hits"
    __table_args__ = (UniqueConstraint("pulse_id", "mission_id", name="uq_signal_hit_pulse_mission"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    mission_id: Mapped[str] = mapped_column(String(64), index=True)
    cluster_id: Mapped[Optional[str]] = mapped_column(String(64), index=True, nullable=True)
    pulse_id: Mapped[int] = mapped_column(Integer, index=True)
    channel_id: Mapped[str] = mapped_column(String(64), index=True)
    channel_name: Mapped[str] = mapped_column(String(255))
    country: Mapped[str] = mapped_column(String(8), default="")
    lang_src: Mapped[str] = mapped_column(String(16), default="en")
    relevance_score: Mapped[float] = mapped_column(Float, default=0.8)
    severity: Mapped[str] = mapped_column(String(32), default="medium")
    sentiment: Mapped[str] = mapped_column(String(32), default="neutral")
    stance: Mapped[str] = mapped_column(String(64), default="neutral_reporting")
    entities_json: Mapped[str] = mapped_column(Text, default="[]")
    verified_quote: Mapped[str] = mapped_column(Text)
    quote_src: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    why_relevant: Mapped[str] = mapped_column(Text, default="")
    audio_clip_relpath: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    pulse_created_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime, index=True, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, index=True, default=utcnow)

    entities = _json_list_prop("entities_json")

    @property
    def broadcast_at(self) -> datetime:
        return as_utc(self.pulse_created_at or self.created_at)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id, "mission_id": self.mission_id, "cluster_id": self.cluster_id, "pulse_id": self.pulse_id,
            "channel_id": self.channel_id, "channel_name": self.channel_name, "country": self.country,
            "lang_src": self.lang_src, "relevance_score": round(self.relevance_score, 3),
            "severity": self.severity, "sentiment": self.sentiment, "stance": self.stance,
            "entities": self.entities, "verified_quote": self.verified_quote, "quote_src": self.quote_src,
            "why_relevant": self.why_relevant,
            "audio_url": f"/clips/{self.audio_clip_relpath}" if self.audio_clip_relpath else None,
            "created_at": _iso(self.created_at),
        }


class ChatMessage(Base):
    __tablename__ = "chat_messages"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[str] = mapped_column(String(64), index=True, default="default")
    role: Mapped[str] = mapped_column(String(32))
    content: Mapped[str] = mapped_column(Text)
    metadata_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, index=True, default=utcnow)

    def to_dict(self) -> dict[str, Any]:
        meta = None
        if self.metadata_json:
            try:
                meta = json.loads(self.metadata_json)
            except Exception:
                meta = None
        return {"id": self.id, "session_id": self.session_id, "role": self.role, "content": self.content, "metadata": meta, "created_at": _iso(self.created_at)}


class StreamBasket(Base):
    __tablename__ = "stream_baskets"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(255), index=True)
    description: Mapped[str] = mapped_column(Text, default="")
    is_builtin: Mapped[bool] = mapped_column(Boolean, default=False)
    is_active_basket: Mapped[bool] = mapped_column(Boolean, index=True, default=False)
    countries_json: Mapped[str] = mapped_column(Text, default="[]")
    languages_json: Mapped[str] = mapped_column(Text, default="[]")
    categories_json: Mapped[str] = mapped_column(Text, default="[]")
    excluded_categories_json: Mapped[str] = mapped_column(Text, default="[]")
    search_query: Mapped[str] = mapped_column(String(255), default="")
    manual_channel_ids_json: Mapped[str] = mapped_column(Text, default="[]")
    excluded_channel_ids_json: Mapped[str] = mapped_column(Text, default="[]")
    max_channels: Mapped[int] = mapped_column(Integer, default=25)
    auto_infill: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True, default=None)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    countries = _json_list_prop("countries_json", clean_str=True)
    languages = _json_list_prop("languages_json", clean_str=True)
    categories = _json_list_prop("categories_json", clean_str=True)
    excluded_categories = _json_list_prop("excluded_categories_json", clean_str=True)
    manual_channel_ids = _json_list_prop("manual_channel_ids_json", clean_str=True)
    excluded_channel_ids = _json_list_prop("excluded_channel_ids_json", clean_str=True)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id, "name": self.name, "description": self.description,
            "is_builtin": self.is_builtin, "is_active_basket": self.is_active_basket,
            "countries": self.countries, "languages": self.languages, "categories": self.categories,
            "excluded_categories": self.excluded_categories, "search_query": self.search_query or "",
            "manual_channel_ids": self.manual_channel_ids, "excluded_channel_ids": self.excluded_channel_ids,
            "max_channels": self.max_channels, "auto_infill": self.auto_infill,
            "created_at": _iso(self.created_at), "updated_at": _iso(self.updated_at),
        }


class HourlyChannelRollup(Base):
    __tablename__ = "hourly_channel_rollups"
    __table_args__ = (UniqueConstraint("bucket_hour", "channel_id", "lang_src", name="uq_hourly_ch_lang_rollup"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    bucket_hour: Mapped[datetime] = mapped_column(UTCDateTime, index=True)
    channel_id: Mapped[str] = mapped_column(String(64), index=True)
    country: Mapped[str] = mapped_column(String(8), index=True, default="")
    lang_src: Mapped[str] = mapped_column(String(16), index=True, default="en")
    category: Mapped[str] = mapped_column(String(64), default="news")
    pulse_count: Mapped[int] = mapped_column(Integer, default=0)
    speech_duration_sec: Mapped[float] = mapped_column(Float, default=0.0)


class HourlyMissionRollup(Base):
    __tablename__ = "hourly_mission_rollups"
    __table_args__ = (UniqueConstraint("bucket_hour", "mission_id", name="uq_hourly_msn_rollup"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    bucket_hour: Mapped[datetime] = mapped_column(UTCDateTime, index=True)
    mission_id: Mapped[str] = mapped_column(String(64), index=True)
    hit_count: Mapped[int] = mapped_column(Integer, default=0)
    unique_channels_json: Mapped[str] = mapped_column(Text, default="[]")
    sentiment_counts_json: Mapped[str] = mapped_column(Text, default="{}")
    stance_counts_json: Mapped[str] = mapped_column(Text, default="{}")
    severity_counts_json: Mapped[str] = mapped_column(Text, default="{}")
    pole_counts_json: Mapped[str] = mapped_column(Text, default="{}")
    avg_relevance: Mapped[float] = mapped_column(Float, default=0.0)


class PendingTriage(Base):
    __tablename__ = "pending_triage"
    __table_args__ = (UniqueConstraint("pulse_id", "mission_id", name="uq_pending_triage_pulse_mission"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    pulse_id: Mapped[int] = mapped_column(Integer, index=True)
    mission_id: Mapped[str] = mapped_column(String(64), index=True)
    status: Mapped[str] = mapped_column(String(16), index=True, default="pending")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, index=True, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class SignalAlert(Base):
    __tablename__ = "signal_alerts"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    mission_id: Mapped[str] = mapped_column(String(64), index=True)
    mission_title: Mapped[str] = mapped_column(String(255))
    alert_type: Mapped[str] = mapped_column(String(48), index=True)
    regime_state: Mapped[str] = mapped_column(String(32), default="steady")
    severity: Mapped[str] = mapped_column(String(32), default="high")
    headline: Mapped[str] = mapped_column(String(255))
    detail: Mapped[str] = mapped_column(Text, default="")
    metrics_json: Mapped[str] = mapped_column(Text, default="{}")
    acknowledged: Mapped[bool] = mapped_column(Boolean, default=False)
    webhook_sent: Mapped[bool] = mapped_column(Boolean, default=False)
    webhook_attempts: Mapped[int] = mapped_column(Integer, default=0)
    webhook_last_error: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, index=True, default=utcnow)

    metrics = _json_dict_prop("metrics_json")

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id, "mission_id": self.mission_id, "mission_title": self.mission_title,
            "alert_type": self.alert_type, "regime_state": self.regime_state, "severity": self.severity,
            "headline": self.headline, "detail": self.detail, "metrics": self.metrics,
            "acknowledged": self.acknowledged, "webhook_sent": self.webhook_sent,
            "webhook_attempts": int(self.webhook_attempts or 0), "webhook_last_error": self.webhook_last_error,
            "created_at": _iso(self.created_at),
        }


_ENGINE_CACHE: dict[str, Engine] = {}
_SESSION_FACTORY_CACHE: dict[int, sessionmaker[Session]] = {}

_COLUMN_MIGRATIONS = (
    ("channels", "categories_json", "TEXT DEFAULT '[]'"),
    ("channels", "network", "VARCHAR(128)"),
    ("channels", "source_tier", "VARCHAR(32) DEFAULT 'general'"),
    ("signal_clusters", "novelty_score", "FLOAT DEFAULT 1.0"),
    ("signal_hits", "pulse_created_at", "DATETIME"),
    ("hourly_mission_rollups", "pole_counts_json", "TEXT DEFAULT '{}'"),
    ("transcript_pulses", "asr_latency_ms", "FLOAT"),
    ("signal_alerts", "webhook_attempts", "INTEGER DEFAULT 0"),
    ("signal_alerts", "webhook_last_error", "VARCHAR(512)"),
)


def _ensure_schema_migrations(engine: Engine) -> None:
    with engine.begin() as conn:
        cols_cache: dict[str, set[str]] = {}
        for tbl, col, ddl in _COLUMN_MIGRATIONS:
            cols = cols_cache.setdefault(tbl, {r[1] for r in conn.execute(sql_text(f"PRAGMA table_info({tbl})")).fetchall()})
            if col not in cols:
                conn.execute(sql_text(f"ALTER TABLE {tbl} ADD COLUMN {col} {ddl}"))
                if tbl == "signal_hits" and col == "pulse_created_at":
                    conn.execute(sql_text(
                        "UPDATE signal_hits SET pulse_created_at = COALESCE("
                        "(SELECT p.created_at FROM transcript_pulses p WHERE p.id = signal_hits.pulse_id), created_at)"
                    ))

        for idx_r in conn.execute(sql_text("PRAGMA index_list(hourly_channel_rollups)")).fetchall():
            if [c[2] for c in conn.execute(sql_text(f"PRAGMA index_info({idx_r[1]})")).fetchall()] == ["bucket_hour", "channel_id"]:
                conn.execute(sql_text(
                    "CREATE TABLE hourly_channel_rollups_v2 ("
                    "id INTEGER PRIMARY KEY AUTOINCREMENT, bucket_hour DATETIME NOT NULL, channel_id VARCHAR(64) NOT NULL, "
                    "country VARCHAR(8) NOT NULL DEFAULT '', lang_src VARCHAR(16) NOT NULL DEFAULT 'en', "
                    "category VARCHAR(64) NOT NULL DEFAULT 'news', pulse_count INTEGER NOT NULL DEFAULT 0, "
                    "speech_duration_sec FLOAT NOT NULL DEFAULT 0.0, "
                    "CONSTRAINT uq_hourly_ch_lang_rollup UNIQUE (bucket_hour, channel_id, lang_src))"
                ))
                conn.execute(sql_text(
                    "INSERT INTO hourly_channel_rollups_v2 (bucket_hour, channel_id, country, lang_src, category, pulse_count, speech_duration_sec) "
                    "SELECT bucket_hour, channel_id, country, lang_src, category, SUM(pulse_count), SUM(speech_duration_sec) "
                    "FROM hourly_channel_rollups GROUP BY bucket_hour, channel_id, lang_src"
                ))
                conn.execute(sql_text("DROP TABLE hourly_channel_rollups"))
                conn.execute(sql_text("ALTER TABLE hourly_channel_rollups_v2 RENAME TO hourly_channel_rollups"))
                conn.execute(sql_text("CREATE INDEX IF NOT EXISTS ix_hcr_bucket ON hourly_channel_rollups(bucket_hour)"))
                break

        conn.execute(sql_text("CREATE UNIQUE INDEX IF NOT EXISTS uq_signal_hit_pulse_mission ON signal_hits(pulse_id, mission_id)"))
        conn.execute(sql_text("DROP TABLE IF EXISTS prefilter_audits"))


def _ensure_fts5(engine: Engine) -> None:
    stmts = (
        "CREATE VIRTUAL TABLE IF NOT EXISTS pulses_fts USING fts5(text_en, text_src, channel_name, content='transcript_pulses', content_rowid='id', tokenize='unicode61');",
        "CREATE TRIGGER IF NOT EXISTS pulses_ai AFTER INSERT ON transcript_pulses BEGIN INSERT INTO pulses_fts(rowid, text_en, text_src, channel_name) VALUES (new.id, new.text_en, new.text_src, new.channel_name); END;",
        "CREATE TRIGGER IF NOT EXISTS pulses_ad AFTER DELETE ON transcript_pulses BEGIN INSERT INTO pulses_fts(pulses_fts, rowid, text_en, text_src, channel_name) VALUES ('delete', old.id, old.text_en, old.text_src, old.channel_name); END;",
        "CREATE TRIGGER IF NOT EXISTS pulses_au AFTER UPDATE ON transcript_pulses BEGIN INSERT INTO pulses_fts(pulses_fts, rowid, text_en, text_src, channel_name) VALUES ('delete', old.id, old.text_en, old.text_src, old.channel_name); INSERT INTO pulses_fts(rowid, text_en, text_src, channel_name) VALUES (new.id, new.text_en, new.text_src, new.channel_name); END;",
    )
    with engine.begin() as conn:
        for st in stmts:
            conn.execute(sql_text(st))


_DEFAULT_ENGINE_PAIR: Optional[tuple[Path, Engine]] = None


def get_engine(db_path: Optional[Path] = None) -> Engine:
    global _DEFAULT_ENGINE_PAIR
    if db_path is None:
        cur_p = get_settings().db_path
        if _DEFAULT_ENGINE_PAIR is not None and _DEFAULT_ENGINE_PAIR[0] == cur_p:
            return _DEFAULT_ENGINE_PAIR[1]
        resolved = Path(cur_p)
    else:
        resolved = Path(db_path)
    key = str(resolved.resolve())
    if key in _ENGINE_CACHE:
        eng = _ENGINE_CACHE[key]
        if db_path is None:
            _DEFAULT_ENGINE_PAIR = (resolved, eng)
        return eng
    resolved.parent.mkdir(parents=True, exist_ok=True)

    engine = create_engine(
        f"sqlite:///{key.replace(chr(92), '/')}",
        echo=False,
        connect_args={"check_same_thread": False, "timeout": 15},
    )

    @event.listens_for(engine, "connect")
    def _set_sqlite_pragma(dbapi_connection: Any, _connection_record: Any) -> None:
        cur = dbapi_connection.cursor()
        for p in ("journal_mode=WAL", "synchronous=NORMAL", "busy_timeout=15000", "temp_store=MEMORY", "mmap_size=268435456", "cache_size=-32000"):
            cur.execute(f"PRAGMA {p}")
        cur.close()

    Base.metadata.create_all(engine)
    _ensure_schema_migrations(engine)
    _ensure_fts5(engine)
    _ENGINE_CACHE[key] = engine
    if db_path is None:
        _DEFAULT_ENGINE_PAIR = (resolved, engine)
    return engine


def get_session(engine: Optional[Engine] = None) -> Session:
    eng = engine or get_engine()
    factory = _SESSION_FACTORY_CACHE.get(id(eng))
    if factory is None:
        factory = sessionmaker(bind=eng, expire_on_commit=False)
        _SESSION_FACTORY_CACHE[id(eng)] = factory
    return factory()


@contextmanager
def db_session(engine: Optional[Engine] = None) -> Iterator[Session]:
    session = get_session(engine)
    try:
        yield session
    finally:
        session.close()


_T = TypeVar("_T")
_DB_EXECUTOR = ThreadPoolExecutor(max_workers=8, thread_name_prefix="sqlite-db")


async def run_db(fn: Callable[..., _T], *args: Any, **kwargs: Any) -> _T:
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(_DB_EXECUTOR, functools.partial(fn, *args, **kwargs) if kwargs else fn, *(() if kwargs else args))


async def db_call(fn: Callable[[Session], _T]) -> _T:
    def _run() -> _T:
        with db_session(get_engine()) as s:
            return fn(s)
    return await run_db(_run)
