from __future__ import annotations

import asyncio
import functools
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional, TypeVar

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    create_engine,
    event,
    text as sql_text,
)
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from ..config import get_settings


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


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
    last_ok_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    last_error: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    @property
    def languages(self) -> list[str]:
        try:
            return json.loads(self.languages_json or "[]")
        except Exception:
            return []

    @property
    def categories(self) -> list[str]:
        try:
            parsed = json.loads(self.categories_json or "[]")
            if isinstance(parsed, list) and parsed:
                return [str(c) for c in parsed if c]
        except Exception:
            pass
        return [self.category] if self.category else ["general"]

    @property
    def stream_urls(self) -> list[str]:
        try:
            return json.loads(self.stream_urls_json or "[]")
        except Exception:
            return []

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "country": self.country,
            "region": self.region,
            "languages": self.languages,
            "category": self.category,
            "categories": self.categories,
            "network": self.network,
            "source_tier": self.source_tier or "general",
            "stream_urls": self.stream_urls,
            "is_geo_blocked": self.is_geo_blocked,
            "is_active": self.is_active,
            "is_pinned_rt": self.is_pinned_rt,
            "health_score": round(self.health_score, 3),
            "consecutive_failures": self.consecutive_failures,
            "total_pulses": self.total_pulses,
            "verified_lang": self.verified_lang,
            "last_ok_at": self.last_ok_at.isoformat() if self.last_ok_at else None,
            "last_error": self.last_error,
        }


class TranscriptPulse(Base):
    __tablename__ = "transcript_pulses"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    channel_id: Mapped[str] = mapped_column(String(64), index=True)
    channel_name: Mapped[str] = mapped_column(String(255))
    country: Mapped[str] = mapped_column(String(8), index=True, default="")
    t_start: Mapped[datetime] = mapped_column(DateTime, index=True)
    t_end: Mapped[datetime] = mapped_column(DateTime)
    duration_sec: Mapped[float] = mapped_column(Float, default=0.0)
    lang_src: Mapped[str] = mapped_column(String(16), index=True, default="en")
    lang_conf: Mapped[float] = mapped_column(Float, default=1.0)
    asr_provider: Mapped[str] = mapped_column(String(32), default="unknown")
    text_src: Mapped[str] = mapped_column(Text)
    text_en: Mapped[str] = mapped_column(Text)
    audio_clip_relpath: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    embedding_blob: Mapped[Optional[bytes]] = mapped_column(LargeBinary, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, index=True, default=utcnow)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "channel_id": self.channel_id,
            "channel_name": self.channel_name,
            "country": self.country,
            "t_start": self.t_start.isoformat() if self.t_start else None,
            "t_end": self.t_end.isoformat() if self.t_end else None,
            "duration_sec": round(self.duration_sec, 2),
            "lang_src": self.lang_src,
            "lang_conf": round(self.lang_conf, 3),
            "asr_provider": self.asr_provider,
            "text_src": self.text_src,
            "text_en": self.text_en,
            "audio_url": f"/clips/{self.audio_clip_relpath}" if self.audio_clip_relpath else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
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
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    @property
    def channel_scope(self) -> dict[str, Any]:
        try:
            return json.loads(self.channel_scope_json or "{}")
        except Exception:
            return {}

    @property
    def bm25_keywords(self) -> list[str]:
        try:
            return json.loads(self.bm25_keywords_json or "[]")
        except Exception:
            return []

    @property
    def exemplar_phrases(self) -> list[str]:
        try:
            return json.loads(self.exemplar_phrases_json or "[]")
        except Exception:
            return []

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "objective_prompt": self.objective_prompt,
            "status": self.status,
            "channel_scope": self.channel_scope,
            "bm25_keywords": self.bm25_keywords,
            "exemplar_phrases": self.exemplar_phrases,
            "living_brief_md": self.living_brief_md,
            "hit_count": self.hit_count,
            "cluster_count": self.cluster_count,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


class SignalCluster(Base):
    __tablename__ = "signal_clusters"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    mission_id: Mapped[str] = mapped_column(String(64), index=True)
    cluster_title: Mapped[str] = mapped_column(String(255))
    cluster_summary: Mapped[str] = mapped_column(Text, default="")
    first_seen_channel_id: Mapped[str] = mapped_column(String(64))
    first_seen_channel_name: Mapped[str] = mapped_column(String(255))
    first_seen_at: Mapped[datetime] = mapped_column(DateTime)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    hit_count: Mapped[int] = mapped_column(Integer, default=1)
    unique_channels_json: Mapped[str] = mapped_column(Text, default="[]")
    velocity_score: Mapped[float] = mapped_column(Float, default=1.0)
    dominant_sentiment: Mapped[str] = mapped_column(String(32), default="neutral")
    framing_notes_json: Mapped[str] = mapped_column(Text, default="[]")
    novelty_score: Mapped[float] = mapped_column(Float, default=1.0)
    centroid_embedding_blob: Mapped[Optional[bytes]] = mapped_column(LargeBinary, nullable=True)

    def to_dict(self) -> dict[str, Any]:
        try:
            unique_channels = json.loads(self.unique_channels_json or "[]")
        except Exception:
            unique_channels = []
        try:
            framing_notes = json.loads(self.framing_notes_json or "[]")
        except Exception:
            framing_notes = []
        return {
            "id": self.id,
            "mission_id": self.mission_id,
            "cluster_title": self.cluster_title,
            "cluster_summary": self.cluster_summary,
            "first_seen_channel_id": self.first_seen_channel_id,
            "first_seen_channel_name": self.first_seen_channel_name,
            "first_seen_at": self.first_seen_at.isoformat() if self.first_seen_at else None,
            "last_seen_at": self.last_seen_at.isoformat() if self.last_seen_at else None,
            "hit_count": self.hit_count,
            "unique_channels": unique_channels,
            "channel_diversity": len(unique_channels),
            "velocity_score": round(self.velocity_score, 2),
            "dominant_sentiment": self.dominant_sentiment,
            "framing_notes": framing_notes,
            "novelty_score": round(float(self.novelty_score if self.novelty_score is not None else 1.0), 3),
        }


class SignalHit(Base):
    __tablename__ = "signal_hits"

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
    created_at: Mapped[datetime] = mapped_column(DateTime, index=True, default=utcnow)

    def to_dict(self) -> dict[str, Any]:
        try:
            entities = json.loads(self.entities_json or "[]")
        except Exception:
            entities = []
        return {
            "id": self.id,
            "mission_id": self.mission_id,
            "cluster_id": self.cluster_id,
            "pulse_id": self.pulse_id,
            "channel_id": self.channel_id,
            "channel_name": self.channel_name,
            "country": self.country,
            "lang_src": self.lang_src,
            "relevance_score": round(self.relevance_score, 3),
            "severity": self.severity,
            "sentiment": self.sentiment,
            "stance": self.stance,
            "entities": entities,
            "verified_quote": self.verified_quote,
            "quote_src": self.quote_src,
            "why_relevant": self.why_relevant,
            "audio_url": f"/clips/{self.audio_clip_relpath}" if self.audio_clip_relpath else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class ChatMessage(Base):
    __tablename__ = "chat_messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[str] = mapped_column(String(64), index=True, default="default")
    role: Mapped[str] = mapped_column(String(32))
    content: Mapped[str] = mapped_column(Text)
    metadata_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, index=True, default=utcnow)

    def to_dict(self) -> dict[str, Any]:
        meta = None
        if self.metadata_json:
            try:
                meta = json.loads(self.metadata_json)
            except Exception:
                meta = None
        return {
            "id": self.id,
            "session_id": self.session_id,
            "role": self.role,
            "content": self.content,
            "metadata": meta,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class PrefilterAudit(Base):
    __tablename__ = "prefilter_audits"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    pulse_id: Mapped[int] = mapped_column(Integer, index=True)
    mission_id: Mapped[str] = mapped_column(String(64), index=True)
    bm25_matched: Mapped[bool] = mapped_column(Boolean, default=False)
    cosine_max: Mapped[float] = mapped_column(Float, default=0.0)
    passed: Mapped[bool] = mapped_column(Boolean, index=True, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, index=True, default=utcnow)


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
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    @staticmethod
    def _load_list(raw: str) -> list[str]:
        try:
            val = json.loads(raw or "[]")
            return [str(x) for x in val if x] if isinstance(val, list) else []
        except Exception:
            return []

    @property
    def countries(self) -> list[str]:
        return self._load_list(self.countries_json)

    @property
    def languages(self) -> list[str]:
        return self._load_list(self.languages_json)

    @property
    def categories(self) -> list[str]:
        return self._load_list(self.categories_json)

    @property
    def excluded_categories(self) -> list[str]:
        return self._load_list(self.excluded_categories_json)

    @property
    def manual_channel_ids(self) -> list[str]:
        return self._load_list(self.manual_channel_ids_json)

    @property
    def excluded_channel_ids(self) -> list[str]:
        return self._load_list(self.excluded_channel_ids_json)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "is_builtin": self.is_builtin,
            "is_active_basket": self.is_active_basket,
            "countries": self.countries,
            "languages": self.languages,
            "categories": self.categories,
            "excluded_categories": self.excluded_categories,
            "search_query": self.search_query or "",
            "manual_channel_ids": self.manual_channel_ids,
            "excluded_channel_ids": self.excluded_channel_ids,
            "max_channels": self.max_channels,
            "auto_infill": self.auto_infill,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


class HourlyChannelRollup(Base):
    __tablename__ = "hourly_channel_rollups"
    __table_args__ = (UniqueConstraint("bucket_hour", "channel_id", name="uq_hourly_ch_rollup"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    bucket_hour: Mapped[datetime] = mapped_column(DateTime, index=True)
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
    bucket_hour: Mapped[datetime] = mapped_column(DateTime, index=True)
    mission_id: Mapped[str] = mapped_column(String(64), index=True)
    hit_count: Mapped[int] = mapped_column(Integer, default=0)
    unique_channels_json: Mapped[str] = mapped_column(Text, default="[]")
    sentiment_counts_json: Mapped[str] = mapped_column(Text, default="{}")
    stance_counts_json: Mapped[str] = mapped_column(Text, default="{}")
    severity_counts_json: Mapped[str] = mapped_column(Text, default="{}")
    avg_relevance: Mapped[float] = mapped_column(Float, default=0.0)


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
    created_at: Mapped[datetime] = mapped_column(DateTime, index=True, default=utcnow)

    def to_dict(self) -> dict[str, Any]:
        try:
            metrics = json.loads(self.metrics_json or "{}")
        except Exception:
            metrics = {}
        return {
            "id": self.id,
            "mission_id": self.mission_id,
            "mission_title": self.mission_title,
            "alert_type": self.alert_type,
            "regime_state": self.regime_state,
            "severity": self.severity,
            "headline": self.headline,
            "detail": self.detail,
            "metrics": metrics,
            "acknowledged": self.acknowledged,
            "webhook_sent": self.webhook_sent,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


_ENGINE_CACHE: dict[str, Engine] = {}


def _ensure_schema_migrations(engine: Engine) -> None:
    with engine.begin() as conn:
        ch_cols = {row[1] for row in conn.execute(sql_text("PRAGMA table_info(channels)")).fetchall()}
        if "categories_json" not in ch_cols:
            conn.execute(sql_text("ALTER TABLE channels ADD COLUMN categories_json TEXT DEFAULT '[]'"))
        if "network" not in ch_cols:
            conn.execute(sql_text("ALTER TABLE channels ADD COLUMN network VARCHAR(128)"))
        if "source_tier" not in ch_cols:
            conn.execute(sql_text("ALTER TABLE channels ADD COLUMN source_tier VARCHAR(32) DEFAULT 'general'"))

        cl_cols = {row[1] for row in conn.execute(sql_text("PRAGMA table_info(signal_clusters)")).fetchall()}
        if "novelty_score" not in cl_cols:
            conn.execute(sql_text("ALTER TABLE signal_clusters ADD COLUMN novelty_score FLOAT DEFAULT 1.0"))

        conn.execute(
            sql_text(
                "CREATE INDEX IF NOT EXISTS ix_prefilter_audits_created_at ON prefilter_audits (created_at)"
            )
        )


def _ensure_fts5(engine: Engine) -> None:
    with engine.begin() as conn:
        conn.execute(
            sql_text(
                """
                CREATE VIRTUAL TABLE IF NOT EXISTS pulses_fts USING fts5(
                    text_en,
                    text_src,
                    channel_name,
                    content='transcript_pulses',
                    content_rowid='id',
                    tokenize='unicode61'
                );
                """
            )
        )
        conn.execute(
            sql_text(
                """
                CREATE TRIGGER IF NOT EXISTS pulses_ai AFTER INSERT ON transcript_pulses BEGIN
                    INSERT INTO pulses_fts(rowid, text_en, text_src, channel_name)
                    VALUES (new.id, new.text_en, new.text_src, new.channel_name);
                END;
                """
            )
        )
        conn.execute(
            sql_text(
                """
                CREATE TRIGGER IF NOT EXISTS pulses_ad AFTER DELETE ON transcript_pulses BEGIN
                    INSERT INTO pulses_fts(pulses_fts, rowid, text_en, text_src, channel_name)
                    VALUES ('delete', old.id, old.text_en, old.text_src, old.channel_name);
                END;
                """
            )
        )
        conn.execute(
            sql_text(
                """
                CREATE TRIGGER IF NOT EXISTS pulses_au AFTER UPDATE ON transcript_pulses BEGIN
                    INSERT INTO pulses_fts(pulses_fts, rowid, text_en, text_src, channel_name)
                    VALUES ('delete', old.id, old.text_en, old.text_src, old.channel_name);
                    INSERT INTO pulses_fts(rowid, text_en, text_src, channel_name)
                    VALUES (new.id, new.text_en, new.text_src, new.channel_name);
                END;
                """
            )
        )


def get_engine(db_path: Optional[Path] = None) -> Engine:
    resolved = Path(db_path) if db_path else get_settings().db_path
    resolved.parent.mkdir(parents=True, exist_ok=True)
    key = str(resolved.resolve())
    if key in _ENGINE_CACHE:
        return _ENGINE_CACHE[key]

    sqlite_url = f"sqlite:///{key.replace(chr(92), '/')}"
    engine = create_engine(
        sqlite_url,
        echo=False,
        connect_args={"check_same_thread": False, "timeout": 15},
    )

    @event.listens_for(engine, "connect")
    def _set_sqlite_pragma(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA synchronous=NORMAL")
        cursor.execute("PRAGMA busy_timeout=15000")
        cursor.close()

    Base.metadata.create_all(engine)
    _ensure_schema_migrations(engine)
    _ensure_fts5(engine)
    _ENGINE_CACHE[key] = engine
    return engine


def get_session(engine: Optional[Engine] = None) -> Session:
    if engine is None:
        engine = get_engine()
    return sessionmaker(bind=engine, expire_on_commit=False)()


_T = TypeVar("_T")
_DB_EXECUTOR = ThreadPoolExecutor(max_workers=4, thread_name_prefix="sqlite-db")


async def run_db(fn: Callable[..., _T], *args: Any, **kwargs: Any) -> _T:
    """Execute synchronous SQLite work on a bounded background thread pool off the main event loop."""
    loop = asyncio.get_running_loop()
    if kwargs:
        return await loop.run_in_executor(_DB_EXECUTOR, functools.partial(fn, *args, **kwargs))
    return await loop.run_in_executor(_DB_EXECUTOR, fn, *args)
