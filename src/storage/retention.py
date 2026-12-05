from __future__ import annotations

import asyncio
import json
import logging
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Optional

from sqlalchemy import func, text as sql_text
from sqlalchemy.orm import Session

from ..config import Settings, get_settings
from ..core.invariants import classify_pole
from .models import Channel, HourlyChannelRollup, HourlyMissionRollup, PendingTriage, SignalHit, TranscriptPulse, as_utc, db_session, get_engine, run_db, utcnow
from .search import invalidate_vector_cache

logger = logging.getLogger(__name__)


def _to_utc_hour(dt: Optional[datetime]) -> datetime:
    return as_utc(dt).replace(minute=0, second=0, microsecond=0)


def record_mission_hit_rollup(
    session: Session, mission_id: str, channel_name: str, sentiment: str,
    stance: str, severity: str, relevance_score: float, created_at: Optional[datetime] = None,
) -> None:
    b_hr = _to_utc_hour(created_at)
    pole = classify_pole(sentiment, stance)
    row = session.query(HourlyMissionRollup).filter(HourlyMissionRollup.bucket_hour == b_hr, HourlyMissionRollup.mission_id == mission_id).first()
    if row is None:
        session.add(HourlyMissionRollup(
            bucket_hour=b_hr, mission_id=mission_id, hit_count=1,
            unique_channels_json=json.dumps([channel_name] if channel_name else []),
            sentiment_counts_json=json.dumps({sentiment: 1}), stance_counts_json=json.dumps({stance: 1}),
            severity_counts_json=json.dumps({severity: 1}), pole_counts_json=json.dumps({pole: 1}),
            avg_relevance=round(float(relevance_score), 4),
        ))
        return

    prev_n = int(row.hit_count or 0)
    row.hit_count = prev_n + 1
    row.avg_relevance = round(((float(row.avg_relevance or 0.0) * prev_n) + float(relevance_score)) / (prev_n + 1), 4)
    try:
        uniq = json.loads(row.unique_channels_json or "[]")
    except Exception:
        uniq = []
    if channel_name and channel_name not in uniq:
        uniq.append(channel_name)
    row.unique_channels_json = json.dumps(uniq)

    for attr, kv in (("sentiment_counts_json", sentiment), ("stance_counts_json", stance), ("severity_counts_json", severity), ("pole_counts_json", pole)):
        try:
            c = json.loads(getattr(row, attr) or "{}")
        except Exception:
            c = {}
        c[kv] = int(c.get(kv, 0)) + 1
        setattr(row, attr, json.dumps(c))


def backfill_hourly_rollups_sync(session: Session, extra_pulse_hours: Optional[set[datetime]] = None) -> dict[str, int]:
    max_ch = session.query(func.max(HourlyChannelRollup.bucket_hour)).scalar()
    ch_since = (_to_utc_hour(max_ch) - timedelta(hours=2)) if max_ch else None
    pq = session.query(TranscriptPulse.created_at, TranscriptPulse.channel_id, TranscriptPulse.country, TranscriptPulse.lang_src, TranscriptPulse.duration_sec)
    if ch_since and extra_pulse_hours:
        oldest_extra = min(extra_pulse_hours)
        scan_since = min(ch_since, oldest_extra)
        raw_pulses = pq.filter(TranscriptPulse.created_at >= scan_since).all()
        pulses = [r for r in raw_pulses if as_utc(r[0]) >= ch_since or _to_utc_hour(r[0]) in extra_pulse_hours]
    else:
        pulses = (pq.filter(TranscriptPulse.created_at >= ch_since) if ch_since else pq).all()

    added_ch = 0
    if pulses:
        ch_cats = {cid: cat for cid, cat in session.query(Channel.id, Channel.category).filter(Channel.id.in_({r[1] for r in pulses if r[1]})).all()}
        grouped_ch: dict[tuple[datetime, str, str], dict[str, Any]] = {}
        for cat_ts, cid, cty, lsrc, dur in pulses:
            ln = (lsrc or "en").strip().lower()[:16] or "en"
            rec = grouped_ch.setdefault((_to_utc_hour(cat_ts), cid, ln), {"country": cty or "", "category": ch_cats.get(cid, "news"), "n": 0, "dur": 0.0})
            rec["n"] += 1
            rec["dur"] += float(dur or 0.0)

        ch_hours = {bh for bh, _, _ in grouped_ch}
        ex_ch = {
            (_to_utc_hour(r.bucket_hour), r.channel_id, (r.lang_src or "en").lower()): r
            for r in session.query(HourlyChannelRollup).filter(HourlyChannelRollup.bucket_hour.in_(ch_hours)).all()
        }
        for (bh, cid, ln), rec in grouped_ch.items():
            cur = ex_ch.get((bh, cid, ln))
            if cur is None:
                session.add(HourlyChannelRollup(bucket_hour=bh, channel_id=cid, country=rec["country"], lang_src=ln, category=rec["category"], pulse_count=rec["n"], speech_duration_sec=round(rec["dur"], 2)))
                added_ch += 1
            elif int(cur.pulse_count or 0) < rec["n"]:
                cur.pulse_count, cur.speech_duration_sec = rec["n"], round(rec["dur"], 2)

    max_msn = session.query(func.max(HourlyMissionRollup.bucket_hour)).scalar()
    msn_since = (_to_utc_hour(max_msn) - timedelta(hours=2)) if max_msn else None
    hq = session.query(SignalHit)
    hits = (hq.filter((SignalHit.pulse_created_at >= msn_since) | (SignalHit.created_at >= msn_since)) if msn_since else hq).all()

    added_msn = 0
    if hits:
        grouped_msn: dict[tuple[datetime, str], list[SignalHit]] = defaultdict(list)
        for h in hits:
            grouped_msn[(_to_utc_hour(h.broadcast_at), h.mission_id)].append(h)
        msn_hours = {bh for bh, _ in grouped_msn}
        if msn_since is not None and min(msn_hours) < msn_since:
            # Reload complete hit sets for any older backdated bucket hours so counts remain exact
            min_bh = min(msn_hours)
            all_affected = session.query(SignalHit).filter(
                (SignalHit.pulse_created_at >= min_bh) | (SignalHit.created_at >= min_bh)
            ).all()
            grouped_msn = defaultdict(list)
            for h in all_affected:
                bh = _to_utc_hour(h.broadcast_at)
                if bh in msn_hours:
                    grouped_msn[(bh, h.mission_id)].append(h)
        ex_msn = {
            (_to_utc_hour(r.bucket_hour), r.mission_id): r
            for r in session.query(HourlyMissionRollup).filter(HourlyMissionRollup.bucket_hour.in_(msn_hours)).all()
        }
        for (bh, mid), h_list in grouped_msn.items():
            cur = ex_msn.get((bh, mid))
            if cur is not None and int(cur.hit_count or 0) >= len(h_list) and cur.pole_counts_json not in ("", "{}"):
                continue
            uniq_ch: list[str] = []
            sent_c, stance_c, sev_c, pole_c = {}, {}, {}, {}
            rel_sum = 0.0
            for h in h_list:
                if h.channel_name and h.channel_name not in uniq_ch:
                    uniq_ch.append(h.channel_name)
                s, st, sv = (h.sentiment or "neutral").lower(), (h.stance or "neutral_reporting").lower(), (h.severity or "medium").lower()
                pl = classify_pole(s, st)
                sent_c[s] = sent_c.get(s, 0) + 1
                stance_c[st] = stance_c.get(st, 0) + 1
                sev_c[sv] = sev_c.get(sv, 0) + 1
                pole_c[pl] = pole_c.get(pl, 0) + 1
                rel_sum += float(h.relevance_score or 0.8)
            if cur is None:
                cur = HourlyMissionRollup(bucket_hour=bh, mission_id=mid)
                session.add(cur)
                added_msn += 1
            cur.hit_count = len(h_list)
            cur.unique_channels_json = json.dumps(uniq_ch)
            cur.sentiment_counts_json = json.dumps(sent_c)
            cur.stance_counts_json = json.dumps(stance_c)
            cur.severity_counts_json = json.dumps(sev_c)
            cur.pole_counts_json = json.dumps(pole_c)
            cur.avg_relevance = round(rel_sum / max(1, len(h_list)), 4)

    if added_ch or added_msn or hits or pulses:
        session.commit()
    return {"added_channel_rollups": added_ch, "added_mission_rollups": added_msn}


def _disk_sizes_mb(db_path: Path) -> tuple[float, float]:
    wal = Path(f"{db_path}-wal")
    return (
        round(db_path.stat().st_size / 1048576, 2) if db_path.exists() else 0.0,
        round(wal.stat().st_size / 1048576, 2) if wal.exists() else 0.0,
    )


def run_retention_cycle_sync(db_path: Optional[Path] = None, audit_retention_hours: int = 12, pulse_retention_hours: int = 24, batch_size: int = 500) -> dict[str, Any]:
    _ = audit_retention_hours
    resolved_db = Path(db_path) if db_path else get_settings().db_path
    engine = get_engine(resolved_db)
    now = utcnow()
    cutoff = now - timedelta(hours=max(1, pulse_retention_hours))

    pruned = 0
    with db_session(engine) as session:
        protected = session.query(SignalHit.pulse_id).distinct()
        pending_protected = session.query(PendingTriage.pulse_id).filter(PendingTriage.status.in_(("pending", "processing"))).distinct()
        prunable_ts = [
            _to_utc_hour(r[0])
            for r in session.query(TranscriptPulse.created_at)
            .filter(TranscriptPulse.created_at < cutoff, ~TranscriptPulse.id.in_(protected), ~TranscriptPulse.id.in_(pending_protected))
            .all()
        ]
        rollup_res = backfill_hourly_rollups_sync(session, extra_pulse_hours=set(prunable_ts) or None)
        while True:
            old_ids = [
                int(r[0])
                for r in session.query(TranscriptPulse.id)
                .filter(TranscriptPulse.created_at < cutoff, ~TranscriptPulse.id.in_(protected), ~TranscriptPulse.id.in_(pending_protected))
                .limit(batch_size)
                .all()
            ]
            if not old_ids:
                break
            pruned += int(session.query(TranscriptPulse).filter(TranscriptPulse.id.in_(old_ids)).delete(synchronize_session=False) or 0)
            session.commit()
            if len(old_ids) < batch_size:
                break
        # Prune terminal failed triage inbox rows older than 24h so the inbox stays lean
        failed_cutoff = now - timedelta(hours=24)
        session.query(PendingTriage).filter(PendingTriage.status == "failed", PendingTriage.updated_at < failed_cutoff).delete(synchronize_session=False)
        session.commit()
        if pruned > 0:
            invalidate_vector_cache(str(engine.url))
        rem_p = int(session.query(func.count(TranscriptPulse.id)).scalar() or 0)
        rollups = int(session.query(func.count(HourlyChannelRollup.id)).scalar() or 0)

    with engine.connect() as conn:
        conn.execute(sql_text("PRAGMA wal_checkpoint(PASSIVE)"))
        conn.execute(sql_text("PRAGMA optimize"))

    db_mb, wal_mb = _disk_sizes_mb(resolved_db)
    return {"ran_at": now.isoformat(), "pruned_audits": 0, "pruned_pulses": pruned, "remaining_pulses": rem_p, "remaining_audits": 0, "hourly_rollup_rows": rollups, "db_size_mb": db_mb, "wal_size_mb": wal_mb, **rollup_res}


class RetentionWorker:
    def __init__(self, settings: Optional[Settings] = None):
        self.settings = settings or get_settings()
        self._running = False
        self._task: Optional[asyncio.Task] = None
        self._last_report: dict[str, Any] = {}
        self._total_pruned_pulses = 0

    def status_snapshot(self) -> dict[str, Any]:
        db_mb, wal_mb = _disk_sizes_mb(self.settings.db_path)
        return {
            "running": self._running, "interval_min": self.settings.retention_interval_min,
            "audit_retention_hours": self.settings.audit_retention_hours, "pulse_retention_hours": self.settings.pulse_retention_hours,
            "total_pruned_pulses": self._total_pruned_pulses, "total_pruned_audits": 0,
            "db_size_mb": db_mb, "wal_size_mb": wal_mb, "last_run": self._last_report or None,
        }

    async def run_once(self) -> dict[str, Any]:
        res = await run_db(run_retention_cycle_sync, self.settings.db_path, self.settings.audit_retention_hours, self.settings.pulse_retention_hours)
        self._last_report = res
        self._total_pruned_pulses += int(res.get("pruned_pulses", 0))
        return res

    async def start(self) -> None:
        if not self._running:
            self._running = True
            self._task = asyncio.create_task(self._loop(), name="sqlite-retention-worker")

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
                await self.run_once()
            except Exception:
                logger.exception("Error in SQLite retention worker cycle")
            await asyncio.sleep(max(60.0, float(self.settings.retention_interval_min) * 60.0))
