from __future__ import annotations

import asyncio
import json
import logging
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

from sqlalchemy import func, text as sql_text
from sqlalchemy.orm import Session

from ..config import Settings, get_settings
from .models import (
    Channel,
    HourlyChannelRollup,
    HourlyMissionRollup,
    PrefilterAudit,
    SignalHit,
    TranscriptPulse,
    get_engine,
    get_session,
    run_db,
)

logger = logging.getLogger(__name__)


def _to_utc_hour(dt: Optional[datetime]) -> datetime:
    now = datetime.now(timezone.utc)
    if dt is None:
        base = now
    elif dt.tzinfo is None:
        base = dt.replace(tzinfo=timezone.utc)
    else:
        base = dt.astimezone(timezone.utc)
    return base.replace(minute=0, second=0, microsecond=0)


def record_mission_hit_rollup(
    session: Session,
    mission_id: str,
    channel_name: str,
    sentiment: str,
    stance: str,
    severity: str,
    relevance_score: float,
    created_at: Optional[datetime] = None,
) -> None:
    """Incrementally updates the durable `hourly_mission_rollups` bucket inside the hit transaction."""
    bucket_hr = _to_utc_hour(created_at)
    row = (
        session.query(HourlyMissionRollup)
        .filter(
            HourlyMissionRollup.bucket_hour == bucket_hr,
            HourlyMissionRollup.mission_id == mission_id,
        )
        .first()
    )
    if row is None:
        session.add(
            HourlyMissionRollup(
                bucket_hour=bucket_hr,
                mission_id=mission_id,
                hit_count=1,
                unique_channels_json=json.dumps([channel_name] if channel_name else []),
                sentiment_counts_json=json.dumps({sentiment: 1}),
                stance_counts_json=json.dumps({stance: 1}),
                severity_counts_json=json.dumps({severity: 1}),
                avg_relevance=round(float(relevance_score), 4),
            )
        )
    else:
        prev_n = int(row.hit_count or 0)
        new_n = prev_n + 1
        row.hit_count = new_n
        row.avg_relevance = round(
            ((float(row.avg_relevance or 0.0) * prev_n) + float(relevance_score)) / max(1, new_n),
            4,
        )
        try:
            uniq = json.loads(row.unique_channels_json or "[]")
        except Exception:
            uniq = []
        if channel_name and channel_name not in uniq:
            uniq.append(channel_name)
        row.unique_channels_json = json.dumps(uniq)

        for attr, key_val in (
            ("sentiment_counts_json", sentiment),
            ("stance_counts_json", stance),
            ("severity_counts_json", severity),
        ):
            try:
                counts = json.loads(getattr(row, attr) or "{}")
            except Exception:
                counts = {}
            counts[key_val] = int(counts.get(key_val, 0)) + 1
            setattr(row, attr, json.dumps(counts))


def backfill_hourly_rollups_sync(session: Session) -> dict[str, int]:
    """
    Ensures any historical `transcript_pulses` and `signal_hits` not yet reflected in
    `hourly_channel_rollups` / `hourly_mission_rollups` are aggregated before retention pruning.
    """
    ch_cat_map = {cid: cat for cid, cat in session.query(Channel.id, Channel.category).all()}
    existing_ch_keys = {
        (_to_utc_hour(bh), cid)
        for bh, cid in session.query(HourlyChannelRollup.bucket_hour, HourlyChannelRollup.channel_id).all()
    }

    pulses = session.query(
        TranscriptPulse.created_at,
        TranscriptPulse.channel_id,
        TranscriptPulse.country,
        TranscriptPulse.lang_src,
        TranscriptPulse.duration_sec,
    ).all()

    grouped_ch: dict[tuple[datetime, str], dict[str, Any]] = {}
    for created_at, ch_id, country, lang_src, dur in pulses:
        key = (_to_utc_hour(created_at), ch_id)
        if key in existing_ch_keys:
            continue
        rec = grouped_ch.get(key)
        if rec is None:
            rec = {
                "country": country or "",
                "lang_src": lang_src or "en",
                "category": ch_cat_map.get(ch_id, "news"),
                "pulse_count": 0,
                "speech_duration_sec": 0.0,
            }
            grouped_ch[key] = rec
        rec["pulse_count"] += 1
        rec["speech_duration_sec"] += float(dur or 0.0)

    added_ch = 0
    for (bh, ch_id), rec in grouped_ch.items():
        session.add(
            HourlyChannelRollup(
                bucket_hour=bh,
                channel_id=ch_id,
                country=rec["country"],
                lang_src=rec["lang_src"],
                category=rec["category"],
                pulse_count=rec["pulse_count"],
                speech_duration_sec=round(rec["speech_duration_sec"], 2),
            )
        )
        added_ch += 1

    existing_msn_keys = {
        (_to_utc_hour(bh), mid)
        for bh, mid in session.query(HourlyMissionRollup.bucket_hour, HourlyMissionRollup.mission_id).all()
    }
    hits = session.query(SignalHit).all()
    grouped_msn: dict[tuple[datetime, str], list[SignalHit]] = defaultdict(list)
    for h in hits:
        key = (_to_utc_hour(h.created_at), h.mission_id)
        if key not in existing_msn_keys:
            grouped_msn[key].append(h)

    added_msn = 0
    for (bh, m_id), h_list in grouped_msn.items():
        uniq_ch: list[str] = []
        sent_c: dict[str, int] = {}
        stance_c: dict[str, int] = {}
        sev_c: dict[str, int] = {}
        rel_sum = 0.0
        for h in h_list:
            if h.channel_name and h.channel_name not in uniq_ch:
                uniq_ch.append(h.channel_name)
            s = (h.sentiment or "neutral").lower()
            st = (h.stance or "neutral_reporting").lower()
            sv = (h.severity or "medium").lower()
            sent_c[s] = sent_c.get(s, 0) + 1
            stance_c[st] = stance_c.get(st, 0) + 1
            sev_c[sv] = sev_c.get(sv, 0) + 1
            rel_sum += float(h.relevance_score or 0.8)
        session.add(
            HourlyMissionRollup(
                bucket_hour=bh,
                mission_id=m_id,
                hit_count=len(h_list),
                unique_channels_json=json.dumps(uniq_ch),
                sentiment_counts_json=json.dumps(sent_c),
                stance_counts_json=json.dumps(stance_c),
                severity_counts_json=json.dumps(sev_c),
                avg_relevance=round(rel_sum / max(1, len(h_list)), 4),
            )
        )
        added_msn += 1

    if added_ch > 0 or added_msn > 0:
        session.commit()
    return {"added_channel_rollups": added_ch, "added_mission_rollups": added_msn}


def _disk_sizes_mb(db_path: Path) -> tuple[float, float]:
    db_mb = round(db_path.stat().st_size / (1024 * 1024), 2) if db_path.exists() else 0.0
    wal_path = Path(f"{db_path}-wal")
    wal_mb = round(wal_path.stat().st_size / (1024 * 1024), 2) if wal_path.exists() else 0.0
    return db_mb, wal_mb


def run_retention_cycle_sync(
    db_path: Optional[Path] = None,
    audit_retention_hours: int = 12,
    pulse_retention_hours: int = 24,
    batch_size: int = 500,
) -> dict[str, Any]:
    """
    Tiered 24/7 SQLite Compaction (Rollup-Before-Prune):
    1. Aggregates any un-rolled hourly channel & mission stats into compact permanent rollups.
    2. Deletes `prefilter_audits` older than `audit_retention_hours` in non-blocking batches.
    3. Deletes non-hit `transcript_pulses` older than `pulse_retention_hours` in batches
       (keeping all `SignalHit`-linked pulses, `SignalCluster`s, `Mission`s, and rollups forever,
       while `pulses_ad` trigger automatically cleans `pulses_fts`).
    4. Runs `PRAGMA wal_checkpoint(PASSIVE)` and `PRAGMA optimize`.
    """
    settings = get_settings()
    resolved_db = Path(db_path) if db_path else settings.db_path
    engine = get_engine(resolved_db)
    now = datetime.now(timezone.utc)
    audit_cutoff = now - timedelta(hours=max(1, audit_retention_hours))
    pulse_cutoff = now - timedelta(hours=max(1, pulse_retention_hours))

    session = get_session(engine)
    pruned_audits = 0
    pruned_pulses = 0
    try:
        rollup_res = backfill_hourly_rollups_sync(session)

        # 1. Batch-delete aged prefilter_audits
        while True:
            old_audit_ids = [
                int(r[0])
                for r in session.query(PrefilterAudit.id)
                .filter(PrefilterAudit.created_at < audit_cutoff)
                .limit(batch_size)
                .all()
            ]
            if not old_audit_ids:
                break
            deleted = (
                session.query(PrefilterAudit)
                .filter(PrefilterAudit.id.in_(old_audit_ids))
                .delete(synchronize_session=False)
            )
            session.commit()
            pruned_audits += int(deleted or 0)
            if len(old_audit_ids) < batch_size:
                break

        # 2. Batch-delete aged non-hit transcript_pulses (preserving all SignalHit-linked pulses forever)
        protected_subq = session.query(SignalHit.pulse_id).distinct()
        while True:
            old_pulse_ids = [
                int(r[0])
                for r in session.query(TranscriptPulse.id)
                .filter(
                    TranscriptPulse.created_at < pulse_cutoff,
                    ~TranscriptPulse.id.in_(protected_subq),
                )
                .limit(batch_size)
                .all()
            ]
            if not old_pulse_ids:
                break
            deleted_p = (
                session.query(TranscriptPulse)
                .filter(TranscriptPulse.id.in_(old_pulse_ids))
                .delete(synchronize_session=False)
            )
            session.commit()
            pruned_pulses += int(deleted_p or 0)
            if len(old_pulse_ids) < batch_size:
                break

        remaining_pulses = int(session.query(func.count(TranscriptPulse.id)).scalar() or 0)
        remaining_audits = int(session.query(func.count(PrefilterAudit.id)).scalar() or 0)
        rollup_buckets = int(session.query(func.count(HourlyChannelRollup.id)).scalar() or 0)
    finally:
        session.close()

    with engine.connect() as conn:
        conn.execute(sql_text("PRAGMA wal_checkpoint(PASSIVE)"))
        conn.execute(sql_text("PRAGMA optimize"))

    db_mb, wal_mb = _disk_sizes_mb(resolved_db)
    return {
        "ran_at": now.isoformat(),
        "pruned_audits": pruned_audits,
        "pruned_pulses": pruned_pulses,
        "remaining_pulses": remaining_pulses,
        "remaining_audits": remaining_audits,
        "hourly_rollup_rows": rollup_buckets,
        "db_size_mb": db_mb,
        "wal_size_mb": wal_mb,
        **rollup_res,
    }


class RetentionWorker:
    """Periodic 15-minute background tiered storage janitor & passive WAL checkpointer."""

    def __init__(self, settings: Optional[Settings] = None):
        self.settings = settings or get_settings()
        self._running = False
        self._task: Optional[asyncio.Task] = None
        self._last_report: dict[str, Any] = {}
        self._total_pruned_pulses = 0
        self._total_pruned_audits = 0

    def status_snapshot(self) -> dict[str, Any]:
        db_mb, wal_mb = _disk_sizes_mb(self.settings.db_path)
        return {
            "running": self._running,
            "interval_min": self.settings.retention_interval_min,
            "audit_retention_hours": self.settings.audit_retention_hours,
            "pulse_retention_hours": self.settings.pulse_retention_hours,
            "total_pruned_pulses": self._total_pruned_pulses,
            "total_pruned_audits": self._total_pruned_audits,
            "db_size_mb": db_mb,
            "wal_size_mb": wal_mb,
            "last_run": self._last_report or None,
        }

    async def run_once(self) -> dict[str, Any]:
        res = await run_db(
            run_retention_cycle_sync,
            self.settings.db_path,
            self.settings.audit_retention_hours,
            self.settings.pulse_retention_hours,
        )
        self._last_report = res
        self._total_pruned_pulses += int(res.get("pruned_pulses", 0))
        self._total_pruned_audits += int(res.get("pruned_audits", 0))
        return res

    async def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._task = asyncio.create_task(self._loop(), name="sqlite-retention-worker")
        logger.info(
            "RetentionWorker started (interval=%dm, audits=%dh, pulses=%dh)",
            self.settings.retention_interval_min,
            self.settings.audit_retention_hours,
            self.settings.pulse_retention_hours,
        )

    async def stop(self) -> None:
        self._running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    async def _loop(self) -> None:
        while self._running:
            try:
                res = await self.run_once()
                if res["pruned_pulses"] > 0 or res["pruned_audits"] > 0:
                    logger.info(
                        "SQLite retention pruned %d pulses & %d audits (DB=%.2fMB, WAL=%.2fMB)",
                        res["pruned_pulses"],
                        res["pruned_audits"],
                        res["db_size_mb"],
                        res["wal_size_mb"],
                    )
            except Exception:
                logger.exception("Error in SQLite retention worker cycle")
            sleep_sec = max(60.0, float(self.settings.retention_interval_min) * 60.0)
            await asyncio.sleep(sleep_sec)
