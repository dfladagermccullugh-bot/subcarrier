from __future__ import annotations

import json
import logging
import math
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

import httpx
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..config import Settings, get_settings
from ..storage.catalog import expand_lang_variants
from ..storage.models import (
    HourlyChannelRollup,
    HourlyMissionRollup,
    Mission,
    SignalAlert,
    SignalHit,
    TranscriptPulse,
)

logger = logging.getLogger(__name__)


def _as_utc(dt: Optional[datetime]) -> datetime:
    if dt is None:
        return datetime.now(timezone.utc)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _floor_hour(dt: datetime) -> datetime:
    u = _as_utc(dt)
    return u.replace(minute=0, second=0, microsecond=0)


def _rollup_matches_scope(
    channel_id: str,
    country: str,
    lang_src: str,
    category: str,
    scope: dict[str, Any],
) -> bool:
    if not scope:
        return True
    ch_ids = scope.get("channel_ids")
    if ch_ids and channel_id not in ch_ids:
        return False
    countries = {str(c).upper() for c in (scope.get("countries") or []) if c}
    if countries and (country or "").upper() not in countries:
        return False
    cats = {str(c).lower() for c in (scope.get("categories") or []) if c}
    if cats and (category or "").lower() not in cats:
        return False
    langs = [str(l) for l in (scope.get("languages") or []) if l]
    if langs:
        allowed: set[str] = set()
        for lc in langs:
            allowed.update(expand_lang_variants(lc))
        src_variants = expand_lang_variants(lang_src or "en")
        if not (allowed & src_variants):
            return False
    return True


def _pole_counts_from_hit(sentiment: str, stance: str) -> str:
    s = (sentiment or "neutral").lower()
    st = (stance or "neutral_reporting").lower()
    if s in {"negative", "alarmed"} or st in {"critical", "skeptical"}:
        return "critical"
    if s == "positive" or st == "supportive":
        return "supportive"
    return "neutral"


def _jensen_shannon_divergence(counts_p: dict[str, int], counts_q: dict[str, int]) -> float:
    """
    Computes normalized Jensen-Shannon Divergence in [0.0, 1.0] between two 3-pole
    framing distributions (`critical`, `neutral`, `supportive`) with Laplace smoothing.
    """
    keys = ("critical", "neutral", "supportive")
    alpha = 0.25
    tot_p = sum(counts_p.get(k, 0) for k in keys) + alpha * len(keys)
    tot_q = sum(counts_q.get(k, 0) for k in keys) + alpha * len(keys)

    p = [(counts_p.get(k, 0) + alpha) / tot_p for k in keys]
    q = [(counts_q.get(k, 0) + alpha) / tot_q for k in keys]
    m = [0.5 * (pi + qi) for pi, qi in zip(p, q)]

    kl_pm = sum(pi * math.log(pi / mi) for pi, mi in zip(p, m) if pi > 0 and mi > 0)
    kl_qm = sum(qi * math.log(qi / mi) for qi, mi in zip(q, m) if qi > 0 and mi > 0)
    js_nats = 0.5 * (kl_pm + kl_qm)
    return min(1.0, max(0.0, js_nats / math.log(2.0)))


def compute_mission_baseline_movement(
    session: Session,
    mission: Mission,
    now: Optional[datetime] = None,
    timeline_hours: int = 12,
) -> dict[str, Any]:
    """
    Computes institutional media-intelligence Baseline Movement metrics for `mission`:
    - Normalized Share-of-Broadcast-Voice (`hits / monitored_pulses_in_scope`, GDELT DATANORM style)
    - Short-window (60m) vs Rolling 24h EWM Baseline (`fold_change`, overdispersion-calibrated `z_score`)
    - Independent Network Diversity de-looping (`unique_channels_1h`, `unique_countries_1h`)
    - Tone & Stance Regime Shift (`tone_js_divergence`, `critical_shift_pct`)
    - Kleinberg-style discrete `regime_state`:
      `breakout` | `surging` | `elevated` | `steady` | `cooling` | `quiet`
    """
    real_now = _as_utc(now)
    scope = mission.channel_scope

    # Check if streams were active in the last 60m; if system is in Standby after an earlier run,
    # anchor telemetry to the latest captured broadcast activity so Standby still shows run movement!
    live_cut = real_now - timedelta(minutes=60)
    live_pulses_count = (
        session.query(func.count(TranscriptPulse.id))
        .filter(TranscriptPulse.created_at >= live_cut)
        .scalar()
        or 0
    )

    if live_pulses_count > 0:
        anchor_now = real_now
        window_mode = "live_1h"
    else:
        latest_pulse_ts = session.query(func.max(TranscriptPulse.created_at)).scalar()
        latest_rollup_ts = session.query(func.max(HourlyChannelRollup.bucket_hour)).scalar()
        cand_ts = latest_pulse_ts or latest_rollup_ts
        if cand_ts is not None:
            anchor_now = _as_utc(cand_ts)
            if latest_pulse_ts is None and latest_rollup_ts is not None:
                anchor_now = anchor_now + timedelta(minutes=59)
            window_mode = "last_active_1h"
        else:
            anchor_now = real_now
            window_mode = "live_1h"

    win_1h_start = anchor_now - timedelta(minutes=60)
    base_24h_start = _floor_hour(anchor_now - timedelta(hours=24))
    anchor_hour = _floor_hour(anchor_now)

    # 1. Load hourly channel rollups across 24h for baseline denominator + sparkline
    ch_rollups = (
        session.query(HourlyChannelRollup)
        .filter(HourlyChannelRollup.bucket_hour >= base_24h_start, HourlyChannelRollup.bucket_hour <= anchor_hour)
        .all()
    )
    pulses_by_hour: dict[datetime, int] = {}
    for cr in ch_rollups:
        if _rollup_matches_scope(cr.channel_id, cr.country, cr.lang_src, cr.category, scope):
            bh = _floor_hour(cr.bucket_hour)
            pulses_by_hour[bh] = pulses_by_hour.get(bh, 0) + int(cr.pulse_count or 0)

    # Also compute exact 60-minute scoped pulse count from raw `transcript_pulses` if present in hot tier
    recent_raw_pulses = (
        session.query(
            TranscriptPulse.channel_id,
            TranscriptPulse.country,
            TranscriptPulse.lang_src,
            TranscriptPulse.created_at,
        )
        .filter(TranscriptPulse.created_at >= win_1h_start, TranscriptPulse.created_at <= anchor_now)
        .all()
    )
    pulses_1h = 0
    for ch_id, cty, lsrc, _cts in recent_raw_pulses:
        if _rollup_matches_scope(ch_id, cty or "", lsrc or "en", "news", scope):
            pulses_1h += 1
    pulses_1h = max(pulses_1h, pulses_by_hour.get(anchor_hour, 0))

    # 2. Load mission hourly rollups + 24h SignalHits
    msn_rollups = (
        session.query(HourlyMissionRollup)
        .filter(
            HourlyMissionRollup.mission_id == mission.id,
            HourlyMissionRollup.bucket_hour >= base_24h_start,
            HourlyMissionRollup.bucket_hour <= anchor_hour,
        )
        .all()
    )
    hits_by_hour: dict[datetime, int] = {}
    crit_by_hour: dict[datetime, int] = {}
    for mr in msn_rollups:
        bh = _floor_hour(mr.bucket_hour)
        hits_by_hour[bh] = hits_by_hour.get(bh, 0) + int(mr.hit_count or 0)
        try:
            sc = json.loads(mr.sentiment_counts_json or "{}")
            stc = json.loads(mr.stance_counts_json or "{}")
            crit_est = max(
                int(sc.get("negative", 0)) + int(sc.get("alarmed", 0)),
                int(stc.get("critical", 0)) + int(stc.get("skeptical", 0)),
            )
        except Exception:
            crit_est = 0
        crit_by_hour[bh] = crit_by_hour.get(bh, 0) + crit_est

    hits_24h = (
        session.query(SignalHit)
        .filter(
            SignalHit.mission_id == mission.id,
            SignalHit.created_at >= base_24h_start,
            SignalHit.created_at <= anchor_now,
        )
        .all()
    )

    hits_1h_rows = [h for h in hits_24h if _as_utc(h.created_at) >= win_1h_start]
    hits_base_rows = [h for h in hits_24h if _as_utc(h.created_at) < win_1h_start]

    hits_1h = len(hits_1h_rows)
    unique_channels_1h = len({h.channel_name for h in hits_1h_rows if h.channel_name})
    unique_countries_1h = len({h.country for h in hits_1h_rows if h.country})

    # If SignalHit rows fill hours missing from msn_rollups, reconcile in-memory map
    if hits_24h and not hits_by_hour:
        for h in hits_24h:
            bh = _floor_hour(h.created_at)
            hits_by_hour[bh] = hits_by_hour.get(bh, 0) + 1
            if _pole_counts_from_hit(h.sentiment, h.stance) == "critical":
                crit_by_hour[bh] = crit_by_hour.get(bh, 0) + 1

    # 3. Build hourly timeline sparkline (oldest -> newest)
    timeline: list[dict[str, Any]] = []
    for offset in range(timeline_hours - 1, -1, -1):
        bh = anchor_hour - timedelta(hours=offset)
        p_cnt = pulses_by_hour.get(bh, 0)
        h_cnt = hits_by_hour.get(bh, 0)
        sh_pct = round(100.0 * h_cnt / max(1, p_cnt), 3) if p_cnt > 0 else 0.0
        timeline.append(
            {
                "hour": bh.isoformat(),
                "pulses": p_cnt,
                "hits": h_cnt,
                "share_pct": sh_pct,
            }
        )

    # 4. Compute EWM Baseline Share & Overdispersion-Calibrated Z-Score
    prior_hours = sorted(bh for bh in pulses_by_hour.keys() if bh < anchor_hour and pulses_by_hour[bh] > 0)
    share_1h = hits_1h / max(1, pulses_1h) if pulses_1h > 0 else 0.0

    # Prior smoothing epsilon (~0.25% share floor) prevents 0/0 explosions on fresh missions
    eps = 0.0025

    if prior_hours:
        alpha = 0.22
        ewm_share = hits_by_hour.get(prior_hours[0], 0) / max(1, pulses_by_hour[prior_hours[0]])
        hourly_shares: list[float] = [ewm_share]
        for bh in prior_hours[1:]:
            s_b = hits_by_hour.get(bh, 0) / max(1, pulses_by_hour[bh])
            hourly_shares.append(s_b)
            ewm_share = alpha * s_b + (1.0 - alpha) * ewm_share
        share_base = ewm_share
        if len(hourly_shares) >= 2:
            mean_s = sum(hourly_shares) / len(hourly_shares)
            var_s = sum((x - mean_s) ** 2 for x in hourly_shares) / len(hourly_shares)
            sigma_hourly = math.sqrt(var_s)
        else:
            sigma_hourly = 0.004
        baseline_hits_total = sum(hits_by_hour.get(bh, 0) for bh in prior_hours)
    else:
        # Cold-start baseline prior (0.35% share of broadcast voice)
        share_base = 0.0035
        sigma_hourly = 0.004
        baseline_hits_total = len(hits_base_rows)

    p0 = max(share_base, eps)
    denom_sigma = math.sqrt((p0 * (1.0 - p0)) / max(12, pulses_1h) + sigma_hourly**2 + 0.0015**2)
    z_score = (share_1h - share_base) / max(1e-4, denom_sigma) if pulses_1h > 0 else 0.0
    fold_change = (share_1h + eps) / (share_base + eps) if pulses_1h > 0 else 1.0

    # 5. Tone / Framing Regime Shift (1h vs Baseline)
    poles_1h = {"critical": 0, "neutral": 0, "supportive": 0}
    for h in hits_1h_rows:
        poles_1h[_pole_counts_from_hit(h.sentiment, h.stance)] += 1

    poles_base = {"critical": 0, "neutral": 0, "supportive": 0}
    if hits_base_rows:
        for h in hits_base_rows:
            poles_base[_pole_counts_from_hit(h.sentiment, h.stance)] += 1
    else:
        # Neutral baseline prior when no prior mission hits exist yet
        poles_base = {"critical": 1, "neutral": 3, "supportive": 1}

    tone_js = _jensen_shannon_divergence(poles_1h, poles_base) if hits_1h > 0 else 0.0
    crit_pct_1h = (100.0 * poles_1h["critical"] / hits_1h) if hits_1h > 0 else 0.0
    tot_base_poles = max(1, sum(poles_base.values()))
    crit_pct_base = 100.0 * poles_base["critical"] / tot_base_poles
    critical_shift_pct = crit_pct_1h - crit_pct_base if hits_1h > 0 else 0.0

    # 6. Discrete Kleinberg-Style Regime State
    if hits_1h >= 3 and unique_channels_1h >= 3 and (z_score >= 2.0 or fold_change >= 2.5):
        regime_state = "breakout"
    elif hits_1h >= 2 and unique_channels_1h >= 2 and z_score >= 1.5 and fold_change >= 1.75:
        regime_state = "surging"
    elif hits_1h >= 2 and z_score >= 0.85 and fold_change >= 1.3:
        regime_state = "elevated"
    elif baseline_hits_total >= 4 and pulses_1h >= 15 and fold_change <= 0.45 and z_score <= -0.85:
        regime_state = "cooling"
    elif hits_1h >= 1 or baseline_hits_total >= 1:
        regime_state = "steady"
    else:
        regime_state = "quiet"

    share_1h_pct = round(100.0 * share_1h, 2)
    share_base_pct = round(100.0 * share_base, 2)
    share_delta_pct = round(share_1h_pct - share_base_pct, 2)

    tone_note = ""
    if hits_1h >= 2 and abs(critical_shift_pct) >= 20.0:
        direction_word = "more critical" if critical_shift_pct > 0 else "less critical"
        tone_note = f" • Tone {critical_shift_pct:+.0f}% {direction_word}"

    if regime_state == "breakout":
        summary = (
            f"Breakout: {share_1h_pct:.2f}% of monitored airtime ({fold_change:.1f}x baseline, "
            f"{z_score:+.1f}σ) across {unique_channels_1h} networks{tone_note}"
        )
    elif regime_state == "surging":
        summary = (
            f"Surging: {share_1h_pct:.2f}% airtime share ({fold_change:.1f}x baseline, "
            f"{z_score:+.1f}σ) across {unique_channels_1h} networks{tone_note}"
        )
    elif regime_state == "elevated":
        summary = (
            f"Trending up: {share_1h_pct:.2f}% airtime share ({fold_change:.1f}x vs {share_base_pct:.2f}% baseline)"
            f"{tone_note}"
        )
    elif regime_state == "cooling":
        summary = (
            f"Cooling: {share_1h_pct:.2f}% airtime share ({fold_change:.2f}x vs {share_base_pct:.2f}% baseline) — "
            "attention receding from earlier baseline"
        )
    elif regime_state == "steady":
        summary = (
            f"Baseline steady: {share_1h_pct:.2f}% airtime share ({hits_1h} mention(s) / {pulses_1h} clips, "
            f"{unique_channels_1h} network(s)){tone_note}"
        )
    else:
        summary = f"Quiet: 0 mentions across {pulses_1h} monitored clips in window"

    return {
        "window_mode": window_mode,
        "anchor_at": anchor_now.isoformat(),
        "regime_state": regime_state,
        "movement_summary": summary,
        "hits_1h": hits_1h,
        "pulses_1h": pulses_1h,
        "share_1h_pct": share_1h_pct,
        "share_baseline_pct": share_base_pct,
        "share_delta_pct": share_delta_pct,
        "fold_change": round(fold_change, 2),
        "z_score": round(z_score, 2),
        "unique_channels_1h": unique_channels_1h,
        "unique_countries_1h": unique_countries_1h,
        "baseline_hits_24h": baseline_hits_total,
        "tone_js_divergence": round(tone_js, 3),
        "critical_pct_1h": round(crit_pct_1h, 1),
        "critical_shift_pct": round(critical_shift_pct, 1),
        "poles_1h": poles_1h,
        "timeline": timeline,
    }


def detect_regime_alerts_sync(
    session: Session,
    mission: Mission,
    latest_hit: Optional[dict[str, Any]] = None,
    cooldown_minutes: int = 30,
    now: Optional[datetime] = None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """
    Evaluates Baseline Movement for `mission` and creates `SignalAlert` rows ONLY on genuine
    baseline shifts (never raw-mention spam), gated by per-(mission, alert_type) cooldown hysteresis.
    Returns `(baseline_movement_dict, list_of_new_alert_dicts)`.
    """
    ts_now = _as_utc(now)
    movement = compute_mission_baseline_movement(session, mission, now=ts_now)
    if movement["window_mode"] != "live_1h":
        return movement, []

    cooldown_since = ts_now - timedelta(minutes=max(1, cooldown_minutes))
    recent_alert_types = {
        r[0]
        for r in session.query(SignalAlert.alert_type)
        .filter(
            SignalAlert.mission_id == mission.id,
            SignalAlert.created_at >= cooldown_since,
        )
        .all()
    }

    candidates: list[tuple[str, str, str, str]] = []
    regime = movement["regime_state"]

    if regime == "breakout" and "regime_breakout" not in recent_alert_types:
        candidates.append(
            (
                "regime_breakout",
                "critical",
                f"Cross-Network Breakout: {mission.title}",
                (
                    f"Airtime share jumped to {movement['share_1h_pct']:.2f}% ({movement['fold_change']}x vs 24h baseline, "
                    f"{movement['z_score']:+.1f}σ) across {movement['unique_channels_1h']} independent networks."
                ),
            )
        )
    elif (
        regime == "surging"
        and "regime_surge" not in recent_alert_types
        and "regime_breakout" not in recent_alert_types
    ):
        candidates.append(
            (
                "regime_surge",
                "high",
                f"Baseline Surge ({movement['fold_change']}x): {mission.title}",
                (
                    f"Coverage rose to {movement['share_1h_pct']:.2f}% of monitored airtime "
                    f"({movement['z_score']:+.1f}σ above baseline) across {movement['unique_channels_1h']} networks."
                ),
            )
        )

    if (
        movement["hits_1h"] >= 3
        and movement["tone_js_divergence"] >= 0.20
        and abs(movement["critical_shift_pct"]) >= 25.0
        and "framing_shift" not in recent_alert_types
    ):
        dir_label = "more critical/alarmed" if movement["critical_shift_pct"] > 0 else "more supportive/positive"
        candidates.append(
            (
                "framing_shift",
                "high",
                f"Editorial Framing Shift: {mission.title}",
                (
                    f"Broadcast tone shifted {movement['critical_shift_pct']:+.0f}% {dir_label} vs 24h baseline "
                    f"(JS divergence={movement['tone_js_divergence']:.2f})."
                ),
            )
        )

    if (
        regime == "cooling"
        and movement["baseline_hits_24h"] >= 6
        and "cooling_dropoff" not in recent_alert_types
    ):
        candidates.append(
            (
                "cooling_dropoff",
                "medium",
                f"Coverage Receding Below Baseline: {mission.title}",
                (
                    f"Airtime share dropped to {movement['share_1h_pct']:.2f}% ({movement['fold_change']}x vs "
                    f"{movement['share_baseline_pct']:.2f}% baseline)."
                ),
            )
        )

    if (
        latest_hit
        and str(latest_hit.get("severity", "")).lower() == "critical"
        and float(latest_hit.get("relevance_score", 0.0)) >= 0.85
        and "critical_flash" not in recent_alert_types
    ):
        ch_lbl = latest_hit.get("channel_name", "Live Broadcast")
        quote_snip = str(latest_hit.get("verified_quote", ""))[:180]
        candidates.append(
            (
                "critical_flash",
                "critical",
                f"Critical Broadcast Flash on {ch_lbl}: {mission.title}",
                f"\"{quote_snip}\"",
            )
        )

    created_alerts: list[dict[str, Any]] = []
    compact_metrics = {k: v for k, v in movement.items() if k != "timeline"}
    for a_type, sev, headline, detail in candidates:
        row = SignalAlert(
            mission_id=mission.id,
            mission_title=mission.title,
            alert_type=a_type,
            regime_state=regime,
            severity=sev,
            headline=headline[:250],
            detail=detail,
            metrics_json=json.dumps(compact_metrics),
            acknowledged=False,
            webhook_sent=False,
            created_at=ts_now,
        )
        session.add(row)
        session.flush()
        created_alerts.append(row.to_dict())

    if created_alerts:
        session.commit()

    return movement, created_alerts


async def dispatch_outbound_alert_webhook(
    alert_dict: dict[str, Any],
    settings: Optional[Settings] = None,
    client: Optional[httpx.AsyncClient] = None,
) -> bool:
    """
    Posts a regime-shift alert to `settings.alert_webhook_url` if configured.
    Auto-detects Discord (`discord.com/api/webhooks`), Slack (`hooks.slack.com`),
    or dispatches a standards-compliant CloudEvents v1.0 (`application/cloudevents+json`)
    envelope with optional HMAC-SHA256 signing (`X-Subcarrier-Signature-256`).
    """
    import hashlib
    import hmac
    import uuid

    cfg = settings or get_settings()
    url = (cfg.alert_webhook_url or "").strip()
    if not url:
        return False

    headline = alert_dict.get("headline", "Subcarrier Signal Movement Alert")
    detail = alert_dict.get("detail", "")
    regime = str(alert_dict.get("regime_state", "steady")).upper()
    sev = str(alert_dict.get("severity", "high")).upper()
    headers: dict[str, str] = {}

    if "discord.com/api/webhooks" in url.lower():
        payload: dict[str, Any] = {
            "content": f"**[{sev} • {regime}] {headline}**\n{detail}",
        }
        headers["Content-Type"] = "application/json"
    elif "hooks.slack.com" in url.lower():
        payload = {
            "text": f"*[{sev} • {regime}] {headline}*\n{detail}",
        }
        headers["Content-Type"] = "application/json"
    else:
        mission_id = alert_dict.get("mission_id") or "global"
        payload = {
            "specversion": "1.0",
            "id": f"evt-{alert_dict.get('id') or uuid.uuid4().hex[:12]}",
            "source": f"urn:subcarrier:watch:{mission_id}",
            "type": f"io.subcarrier.signal.{str(alert_dict.get('alert_type') or 'regime_shift')}",
            "time": alert_dict.get("created_at") or datetime.now(timezone.utc).isoformat(),
            "datacontenttype": "application/json",
            "subject": str(mission_id),
            "data": alert_dict,
        }
        headers["Content-Type"] = "application/cloudevents+json"

    secret = getattr(cfg, "alert_webhook_secret", "") or ""
    owns_client = client is None
    http = client or httpx.AsyncClient(timeout=10.0)
    try:
        if secret.strip():
            raw_bytes = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
            digest = hmac.new(secret.strip().encode("utf-8"), raw_bytes, hashlib.sha256).hexdigest()
            headers["X-Subcarrier-Signature-256"] = f"sha256={digest}"
            resp = await http.post(url, content=raw_bytes, headers=headers)
        else:
            resp = await http.post(url, json=payload, headers=headers)
        resp.raise_for_status()
        return True
    except Exception as exc:
        logger.warning("Outbound alert webhook delivery failed: %s", exc)
        return False
    finally:
        if owns_client:
            await http.aclose()
