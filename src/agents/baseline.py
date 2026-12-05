from __future__ import annotations

import hashlib
import hmac
import json
import logging
import math
import uuid
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any, Optional

import httpx
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..config import Settings, get_settings
from ..core.invariants import bounded_airtime_share_pct, classify_kleinberg_regime, classify_pole, jensen_shannon_divergence_3pole
from ..storage.catalog import ScopeMatcher, compile_scope_matcher
from ..storage.models import HourlyChannelRollup, HourlyMissionRollup, Mission, SignalAlert, SignalHit, TranscriptPulse, as_utc, db_session, get_engine, run_db

logger = logging.getLogger(__name__)


def _floor_hour(dt: datetime) -> datetime:
    return as_utc(dt).replace(minute=0, second=0, microsecond=0)


def _extract_rollup_poles(mr: HourlyMissionRollup) -> dict[str, int]:
    try:
        pc = json.loads(mr.pole_counts_json or "{}")
        if pc:
            return {"supportive": int(pc.get("supportive", 0)), "neutral": int(pc.get("neutral", 0)), "critical": int(pc.get("critical", 0))}
    except Exception:
        pass
    try:
        sc, stc = json.loads(mr.sentiment_counts_json or "{}"), json.loads(mr.stance_counts_json or "{}")
    except Exception:
        sc, stc = {}, {}
    tot = int(mr.hit_count or 0)
    sup = min(tot, max(int(stc.get("supportive", 0)), int(sc.get("positive", 0))))
    crit = min(max(0, tot - sup), max(int(stc.get("critical", 0)) + int(stc.get("skeptical", 0)), int(sc.get("negative", 0)) + int(sc.get("alarmed", 0))))
    return {"supportive": sup, "neutral": max(0, tot - sup - crit), "critical": crit}


def _compute_single_baseline(
    mission: Mission, matcher: ScopeMatcher, window_mode: str, anchor_now: datetime,
    ch_rollups: list[HourlyChannelRollup], raw_pulses_1h: list[tuple],
    msn_rollups: list[HourlyMissionRollup], hits_24h: list[SignalHit], timeline_hours: int = 12,
) -> dict[str, Any]:
    win_1h_start, anchor_hour = anchor_now - timedelta(minutes=60), _floor_hour(anchor_now)
    prev_hour = _floor_hour(win_1h_start)
    pulses_by_hour: dict[datetime, int] = {}
    for cr in ch_rollups:
        if matcher.matches(cr.channel_id, cr.country, cr.lang_src, cr.category):
            bh = _floor_hour(cr.bucket_hour)
            pulses_by_hour[bh] = pulses_by_hour.get(bh, 0) + int(cr.pulse_count or 0)

    hits_by_hour: dict[datetime, int] = {}
    live_hit_hours: set[datetime] = set()
    for h in hits_24h:
        bh = _floor_hour(h.broadcast_at)
        hits_by_hour[bh] = hits_by_hour.get(bh, 0) + 1
        live_hit_hours.add(bh)
    for mr in msn_rollups:
        bh = _floor_hour(mr.bucket_hour)
        if bh not in live_hit_hours:
            hits_by_hour[bh] = hits_by_hour.get(bh, 0) + int(mr.hit_count or 0)

    hits_1h_rows = [h for h in hits_24h if h.broadcast_at >= win_1h_start]
    hits_base_rows = [h for h in hits_24h if h.broadcast_at < win_1h_start]
    hits_1h = len(hits_1h_rows)

    raw_anchor = raw_prev = 0
    for row in raw_pulses_1h:
        cid, cty, lsrc = row[0], row[1], row[2]
        p_ts = row[3] if len(row) > 3 else anchor_now
        if matcher.matches(cid, cty or "", lsrc or "en"):
            if _floor_hour(p_ts) == anchor_hour:
                raw_anchor += 1
            else:
                raw_prev += 1

    anchor_pulses = max(raw_anchor, pulses_by_hour.get(anchor_hour, 0))
    if prev_hour < anchor_hour:
        prev_has_activity = raw_prev > 0 or any(_floor_hour(h.broadcast_at) == prev_hour for h in hits_1h_rows)
        if prev_has_activity:
            prev_overlap = max(0.0, min(1.0, (anchor_hour - win_1h_start).total_seconds() / 3600.0))
            prev_pulses = max(raw_prev, int(round(pulses_by_hour.get(prev_hour, 0) * prev_overlap)))
        else:
            prev_pulses = 0
    else:
        prev_pulses = 0
    pulses_1h = max(anchor_pulses + prev_pulses, hits_1h)
    uniq_ch_1h = len({h.channel_name for h in hits_1h_rows if h.channel_name})
    uniq_cty_1h = len({h.country for h in hits_1h_rows if h.country})

    timeline = [
        {
            "hour": (bh := anchor_hour - timedelta(hours=off)).isoformat(),
            "pulses": (pc := max(hc := hits_by_hour.get(bh, 0), pulses_by_hour.get(bh, 0))),
            "hits": hc,
            "share_pct": bounded_airtime_share_pct(hc, pc, ndigits=3),
        }
        for off in range(timeline_hours - 1, -1, -1)
    ]

    prior_hours = sorted(bh for bh in pulses_by_hour if bh < anchor_hour and pulses_by_hour[bh] > 0)
    share_1h = min(1.0, hits_1h / max(1, pulses_1h)) if pulses_1h > 0 else 0.0
    eps = 0.0025

    if prior_hours:
        ewm = min(1.0, hits_by_hour.get(prior_hours[0], 0) / max(1, pulses_by_hour[prior_hours[0]]))
        shares = [ewm]
        for bh in prior_hours[1:]:
            sb = min(1.0, hits_by_hour.get(bh, 0) / max(1, pulses_by_hour[bh]))
            shares.append(sb)
            ewm = 0.22 * sb + 0.78 * ewm
        share_base = ewm
        mean_s = sum(shares) / len(shares)
        sigma_hr = math.sqrt(sum((x - mean_s) ** 2 for x in shares) / len(shares)) if len(shares) >= 2 else 0.004
        base_hits_tot = sum(hits_by_hour.get(bh, 0) for bh in prior_hours)
    else:
        share_base, sigma_hr, base_hits_tot = 0.0035, 0.004, len(hits_base_rows)

    p0 = min(0.9975, max(share_base, eps))
    denom_sigma = math.sqrt((p0 * (1.0 - p0)) / max(12, pulses_1h) + sigma_hr**2 + 0.0015**2)
    z_score = (share_1h - share_base) / max(1e-4, denom_sigma) if pulses_1h > 0 else 0.0
    fold_change = (share_1h + eps) / (share_base + eps) if pulses_1h > 0 else 1.0

    poles_1h = {"critical": 0, "neutral": 0, "supportive": 0}
    for h in hits_1h_rows:
        poles_1h[classify_pole(h.sentiment, h.stance)] += 1
    poles_base = {"critical": 0, "neutral": 0, "supportive": 0} if hits_base_rows else {"critical": 1, "neutral": 3, "supportive": 1}
    for h in hits_base_rows:
        poles_base[classify_pole(h.sentiment, h.stance)] += 1

    tone_js = jensen_shannon_divergence_3pole(poles_1h, poles_base) if hits_1h > 0 else 0.0
    crit_pct_1h = (100.0 * poles_1h["critical"] / hits_1h) if hits_1h > 0 else 0.0
    crit_pct_base = 100.0 * poles_base["critical"] / max(1, sum(poles_base.values()))
    crit_shift = (crit_pct_1h - crit_pct_base) if hits_1h > 0 else 0.0

    regime = classify_kleinberg_regime(
        hits_1h=hits_1h, pulses_1h=pulses_1h, unique_channels_1h=uniq_ch_1h,
        baseline_hits_total=base_hits_tot, z_score=z_score, fold_change=fold_change,
    )
    s1_pct, sb_pct = round(100.0 * share_1h, 2), round(100.0 * share_base, 2)
    t_note = f" • Tone {crit_shift:+.0f}% {'more critical' if crit_shift > 0 else 'less critical'}" if (hits_1h >= 2 and abs(crit_shift) >= 20.0) else ""
    summaries = {
        "breakout": f"Breakout: {s1_pct:.2f}% of monitored airtime ({fold_change:.1f}x baseline, {z_score:+.1f}σ) across {uniq_ch_1h} networks{t_note}",
        "surging": f"Surging: {s1_pct:.2f}% airtime share ({fold_change:.1f}x baseline, {z_score:+.1f}σ) across {uniq_ch_1h} networks{t_note}",
        "elevated": f"Trending up: {s1_pct:.2f}% airtime share ({fold_change:.1f}x vs {sb_pct:.2f}% baseline){t_note}",
        "cooling": f"Cooling: {s1_pct:.2f}% airtime share ({fold_change:.2f}x vs {sb_pct:.2f}% baseline) — attention receding from earlier baseline",
        "steady": f"Baseline steady: {s1_pct:.2f}% airtime share ({hits_1h} mention(s) / {pulses_1h} clips, {uniq_ch_1h} network(s)){t_note}",
        "quiet": f"Quiet: 0 mentions across {pulses_1h} monitored clips in window",
    }

    return {
        "window_mode": window_mode, "anchor_at": anchor_now.isoformat(), "regime_state": regime,
        "movement_summary": summaries[regime], "hits_1h": hits_1h, "pulses_1h": pulses_1h,
        "share_1h_pct": s1_pct, "share_baseline_pct": sb_pct, "share_delta_pct": round(s1_pct - sb_pct, 2),
        "fold_change": round(fold_change, 2), "z_score": round(z_score, 2),
        "unique_channels_1h": uniq_ch_1h, "unique_countries_1h": uniq_cty_1h,
        "baseline_hits_24h": base_hits_tot, "tone_js_divergence": round(tone_js, 3),
        "critical_pct_1h": round(crit_pct_1h, 1), "critical_shift_pct": round(crit_shift, 1),
        "poles_1h": poles_1h, "timeline": timeline,
    }


def compute_baseline_movements_batch(
    session: Session, missions: list[Mission], now: Optional[datetime] = None,
    timeline_hours: int = 12, preloaded_hits_by_id: Optional[dict[str, list[SignalHit]]] = None,
) -> dict[str, dict[str, Any]]:
    if not missions:
        return {}
    real_now = as_utc(now)
    if session.query(TranscriptPulse.id).filter(TranscriptPulse.created_at >= real_now - timedelta(minutes=60)).first() is not None:
        anchor_now, window_mode = real_now, "live_1h"
    else:
        lp = session.query(func.max(TranscriptPulse.created_at)).scalar()
        lr = session.query(func.max(HourlyChannelRollup.bucket_hour)).scalar()
        cand = lp or lr
        anchor_now = (as_utc(cand) + (timedelta(minutes=59) if (lp is None and lr is not None) else timedelta(0))) if cand else real_now
        window_mode = "last_active_1h" if cand else "live_1h"

    win_1h_start, base_24h_start, anchor_hour = anchor_now - timedelta(minutes=60), _floor_hour(anchor_now - timedelta(hours=24)), _floor_hour(anchor_now)
    ch_rollups = session.query(HourlyChannelRollup).filter(HourlyChannelRollup.bucket_hour >= base_24h_start, HourlyChannelRollup.bucket_hour <= anchor_hour).all()
    raw_pulses_1h = session.query(TranscriptPulse.channel_id, TranscriptPulse.country, TranscriptPulse.lang_src, TranscriptPulse.created_at).filter(TranscriptPulse.created_at >= win_1h_start, TranscriptPulse.created_at <= anchor_now).all()

    m_ids = [m.id for m in missions]
    msn_rollups: dict[str, list[HourlyMissionRollup]] = defaultdict(list)
    for mr in session.query(HourlyMissionRollup).filter(HourlyMissionRollup.mission_id.in_(m_ids), HourlyMissionRollup.bucket_hour >= base_24h_start, HourlyMissionRollup.bucket_hour <= anchor_hour).all():
        msn_rollups[mr.mission_id].append(mr)

    hits_by_id: dict[str, list[SignalHit]] = defaultdict(list)
    if preloaded_hits_by_id is not None:
        for mid, hl in preloaded_hits_by_id.items():
            hits_by_id[mid] = [h for h in hl if base_24h_start <= h.broadcast_at <= anchor_now]
    else:
        for h in session.query(SignalHit).filter(SignalHit.mission_id.in_(m_ids), (SignalHit.pulse_created_at >= base_24h_start) | (SignalHit.created_at >= base_24h_start)).all():
            if base_24h_start <= h.broadcast_at <= anchor_now:
                hits_by_id[h.mission_id].append(h)

    return {
        m.id: _compute_single_baseline(m, compile_scope_matcher(session, m.channel_scope), window_mode, anchor_now, ch_rollups, raw_pulses_1h, msn_rollups[m.id], hits_by_id[m.id], timeline_hours)
        for m in missions
    }


def compute_mission_baseline_movement(session: Session, mission: Mission, now: Optional[datetime] = None, timeline_hours: int = 12) -> dict[str, Any]:
    return compute_baseline_movements_batch(session, [mission], now=now, timeline_hours=timeline_hours)[mission.id]


def detect_regime_alerts_sync(
    session: Session, mission: Mission, latest_hit: Optional[dict[str, Any]] = None,
    cooldown_minutes: int = 30, now: Optional[datetime] = None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    ts_now = as_utc(now)
    mv = compute_mission_baseline_movement(session, mission, now=ts_now)
    if mv["window_mode"] != "live_1h":
        return mv, []

    recent_types = {
        r[0] for r in session.query(SignalAlert.alert_type)
        .filter(SignalAlert.mission_id == mission.id, SignalAlert.created_at >= ts_now - timedelta(minutes=max(1, cooldown_minutes))).all()
    }
    cands: list[tuple[str, str, str, str]] = []
    regime = mv["regime_state"]

    if regime == "breakout" and "regime_breakout" not in recent_types:
        cands.append(("regime_breakout", "critical", f"Cross-Network Breakout: {mission.title}", f"Airtime share jumped to {mv['share_1h_pct']:.2f}% ({mv['fold_change']}x vs 24h baseline, {mv['z_score']:+.1f}σ) across {mv['unique_channels_1h']} independent networks."))
    elif regime == "surging" and not ({"regime_surge", "regime_breakout"} & recent_types):
        cands.append(("regime_surge", "high", f"Baseline Surge ({mv['fold_change']}x): {mission.title}", f"Coverage rose to {mv['share_1h_pct']:.2f}% of monitored airtime ({mv['z_score']:+.1f}σ above baseline) across {mv['unique_channels_1h']} networks."))
    if mv["hits_1h"] >= 3 and mv["tone_js_divergence"] >= 0.20 and abs(mv["critical_shift_pct"]) >= 25.0 and "framing_shift" not in recent_types:
        dl = "more critical/alarmed" if mv["critical_shift_pct"] > 0 else "more supportive/positive"
        cands.append(("framing_shift", "high", f"Editorial Framing Shift: {mission.title}", f"Broadcast tone shifted {mv['critical_shift_pct']:+.0f}% {dl} vs 24h baseline (JS divergence={mv['tone_js_divergence']:.2f})."))
    if regime == "cooling" and mv["baseline_hits_24h"] >= 6 and "cooling_dropoff" not in recent_types:
        cands.append(("cooling_dropoff", "medium", f"Coverage Receding Below Baseline: {mission.title}", f"Airtime share dropped to {mv['share_1h_pct']:.2f}% ({mv['fold_change']}x vs {mv['share_baseline_pct']:.2f}% baseline)."))
    if latest_hit and str(latest_hit.get("severity", "")).lower() == "critical" and float(latest_hit.get("relevance_score", 0.0)) >= 0.85 and "critical_flash" not in recent_types:
        cands.append(("critical_flash", "critical", f"Critical Broadcast Flash on {latest_hit.get('channel_name', 'Live Broadcast')}: {mission.title}", f"\"{str(latest_hit.get('verified_quote', ''))[:180]}\""))

    created: list[dict[str, Any]] = []
    compact_m = json.dumps({k: v for k, v in mv.items() if k != "timeline"})
    for a_type, sev, head, det in cands:
        row = SignalAlert(mission_id=mission.id, mission_title=mission.title, alert_type=a_type, regime_state=regime, severity=sev, headline=head[:250], detail=det, metrics_json=compact_m, acknowledged=False, webhook_sent=False, created_at=ts_now)
        session.add(row); session.flush()
        created.append(row.to_dict())
    if created:
        session.commit()
    return mv, created


async def dispatch_outbound_alert_webhook_detailed(
    alert_dict: dict[str, Any], settings: Optional[Settings] = None, client: Optional[httpx.AsyncClient] = None
) -> tuple[bool, Optional[str]]:
    cfg = settings or get_settings()
    url = (cfg.alert_webhook_url or "").strip()
    if not url:
        return False, "ALERT_WEBHOOK_URL not configured"
    head, det = alert_dict.get("headline", "Subcarrier Signal Movement Alert"), alert_dict.get("detail", "")
    reg, sev = str(alert_dict.get("regime_state", "steady")).upper(), str(alert_dict.get("severity", "high")).upper()
    headers = {"Content-Type": "application/json"}

    if "discord.com/api/webhooks" in url.lower():
        payload: dict[str, Any] = {"content": f"**[{sev} • {reg}] {head}**\n{det}"}
    elif "hooks.slack.com" in url.lower():
        payload = {"text": f"*[{sev} • {reg}] {head}*\n{det}"}
    else:
        mid = alert_dict.get("mission_id") or "global"
        payload = {
            "specversion": "1.0", "id": f"evt-{alert_dict.get('id') or uuid.uuid4().hex[:12]}",
            "source": f"urn:subcarrier:watch:{mid}", "type": f"io.subcarrier.signal.{str(alert_dict.get('alert_type') or 'regime_shift')}",
            "time": alert_dict.get("created_at") or as_utc(None).isoformat(), "datacontenttype": "application/json",
            "subject": str(mid), "data": alert_dict,
        }
        headers["Content-Type"] = "application/cloudevents+json"

    secret = (getattr(cfg, "alert_webhook_secret", "") or "").strip()
    owns = client is None
    http = client or httpx.AsyncClient(timeout=10.0)
    try:
        if secret:
            raw = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
            headers["X-Subcarrier-Signature-256"] = f"sha256={hmac.new(secret.encode('utf-8'), raw, hashlib.sha256).hexdigest()}"
            resp = await http.post(url, content=raw, headers=headers)
        else:
            resp = await http.post(url, json=payload, headers=headers)
        resp.raise_for_status()
        return True, None
    except Exception as exc:
        err_msg = str(exc)[:480]
        logger.warning("Outbound alert webhook failed: %s", err_msg)
        return False, err_msg
    finally:
        if owns:
            await http.aclose()


async def dispatch_outbound_alert_webhook(alert_dict: dict[str, Any], settings: Optional[Settings] = None, client: Optional[httpx.AsyncClient] = None) -> bool:
    ok, _ = await dispatch_outbound_alert_webhook_detailed(alert_dict, settings=settings, client=client)
    return ok


async def deliver_alert_outbox_item(
    alert_id: int,
    alert_dict: dict[str, Any],
    settings: Optional[Settings] = None,
    client: Optional[httpx.AsyncClient] = None,
    db_engine: Optional[Any] = None,
) -> bool:
    cfg = settings or get_settings()
    if not (cfg.alert_webhook_url or "").strip():
        return False
    ok, err = await dispatch_outbound_alert_webhook_detailed(alert_dict, settings=cfg, client=client)

    def _record() -> None:
        eng = db_engine or get_engine()
        with db_session(eng) as s:
            row = s.get(SignalAlert, alert_id)
            if not row:
                return
            row.webhook_attempts = int(row.webhook_attempts or 0) + 1
            if ok:
                row.webhook_sent = True
                row.webhook_last_error = None
            else:
                row.webhook_last_error = (err or "Webhook delivery failed")[:500]
            s.commit()

    await run_db(_record)
    return ok


async def flush_pending_alert_webhooks(
    settings: Optional[Settings] = None,
    client: Optional[httpx.AsyncClient] = None,
    max_attempts: int = 5,
    batch_limit: int = 20,
    db_engine: Optional[Any] = None,
) -> dict[str, int]:
    cfg = settings or get_settings()
    if not (cfg.alert_webhook_url or "").strip():
        return {"sent": 0, "failed": 0}

    def _load() -> list[tuple[int, dict[str, Any]]]:
        eng = db_engine or get_engine()
        with db_session(eng) as s:
            rows = (
                s.query(SignalAlert)
                .filter(SignalAlert.webhook_sent.is_(False), SignalAlert.webhook_attempts < max_attempts)
                .order_by(SignalAlert.created_at.asc())
                .limit(batch_limit)
                .all()
            )
            return [(int(r.id), r.to_dict()) for r in rows]

    pending = await run_db(_load)
    sent = failed = 0
    for aid, adict in pending:
        if await deliver_alert_outbox_item(aid, adict, settings=cfg, client=client, db_engine=db_engine):
            sent += 1
        else:
            failed += 1
    return {"sent": sent, "failed": failed}
