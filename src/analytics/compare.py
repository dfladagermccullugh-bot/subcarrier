from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
import json
import re
from typing import Any, Optional

from sqlalchemy.orm import Session

from ..storage.catalog import channel_matches_languages, resolve_channels_for_basket_id
from ..storage.models import (
    Channel,
    HourlyChannelRollup,
    HourlyMissionRollup,
    Mission,
    SignalCluster,
    SignalHit,
    TranscriptPulse,
)
from ..storage.search import hybrid_search_pulses

SERIES_PALETTE = [
    "#3b82f6",  # Google Trends Blue
    "#ef4444",  # Coral Red
    "#f59e0b",  # Warm Amber
    "#10b981",  # Emerald
    "#a855f7",  # Violet
]

_NEG_LEX = {
    "crisis", "threat", "retaliation", "violation", "guilty", "fraud", "ban", "warning",
    "inflation", "collapse", "attack", "oppose", "pushback", "concern", "fear", "sanctions",
    "lawsuit", "shortage", "blackout", "fail", "critical", "worse", "recession",
}
_POS_LEX = {
    "support", "growth", "agreement", "truce", "solution", "relief", "progress", "approve",
    "opportunity", "investment", "recovery", "boost", "success", "benefit", "reform",
}


def _naive_utc(dt: Optional[datetime]) -> datetime:
    if dt is None:
        return datetime.now(timezone.utc).replace(tzinfo=None)
    if dt.tzinfo is not None:
        return dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def _bucket_floor(dt_naive: datetime, bucket_min: int) -> datetime:
    if bucket_min >= 60:
        hr_step = max(1, bucket_min // 60)
        floored_hr = (dt_naive.hour // hr_step) * hr_step
        return dt_naive.replace(hour=floored_hr, minute=0, second=0, microsecond=0)
    floored_min = (dt_naive.minute // bucket_min) * bucket_min
    return dt_naive.replace(minute=floored_min, second=0, microsecond=0)


def _pole_from_hit(sentiment: str, stance: str) -> str:
    st = (stance or "").lower()
    se = (sentiment or "").lower()
    if st == "supportive" or se == "positive":
        return "supportive"
    if st in {"critical", "skeptical"} or se in {"negative", "alarmed"}:
        return "critical"
    return "neutral"


def _heuristic_pole_from_text(text: str) -> str:
    tokens = set(re.findall(r"[a-z]{3,}", (text or "").lower()))
    neg = len(tokens & _NEG_LEX)
    pos = len(tokens & _POS_LEX)
    if neg > pos:
        return "critical"
    if pos > neg:
        return "supportive"
    return "neutral"


def _choose_bucket_minutes(hours_back: int) -> int:
    if hours_back <= 1:
        return 5
    if hours_back <= 6:
        return 15
    if hours_back <= 36:
        return 60
    return 360


def explore_and_compare_signals_sync(
    session: Session,
    queries: list[str],
    *,
    hours_back: int = 24,
    basket_id: Optional[str] = None,
    countries: Optional[list[str]] = None,
    languages: Optional[list[str]] = None,
    query_vectors: Optional[dict[str, Optional[bytes]]] = None,
) -> dict[str, Any]:
    """
    Google-Trends-style quantitative broadcast signal comparison & exploration engine.
    Evaluates 1..5 series (each can be an active/paused Watch ID, Watch title, or ad-hoc search term)
    over a shared denominator-controlled time grid, computing both:
      - `airtime_share_pct` (econometric share-of-voice: matched_hits / total_segments * 100)
      - `index_0_100` (peak-normalized 0..100 index across all compared series)
      - `net_stance_score` (survey-style [-100..+100] net framing score)
      - Outlet & country breakdown + Rising angles with First-Mover propagation lag.
    """
    clean_queries = [q.strip() for q in queries if q and q.strip()][:5]
    hours_back = max(1, min(336, int(hours_back or 24)))
    bucket_min = _choose_bucket_minutes(hours_back)

    # Anchor to wall-clock UTC, or if ingestion has been idle longer than the window,
    # anchor to the latest captured pulse so historical explorations remain meaningful.
    now_utc = datetime.now(timezone.utc).replace(tzinfo=None)
    latest_pulse_ts = session.query(TranscriptPulse.created_at).order_by(TranscriptPulse.id.desc()).first()
    anchor_naive = now_utc
    window_mode = "live"
    if latest_pulse_ts and latest_pulse_ts[0]:
        lp = _naive_utc(latest_pulse_ts[0])
        if hours_back <= 6 and (now_utc - lp) > timedelta(minutes=45):
            anchor_naive = lp
            window_mode = "last_active"

    end_bucket = _bucket_floor(anchor_naive, bucket_min)
    num_buckets = max(4, int((hours_back * 60) // bucket_min))
    start_naive = end_bucket - timedelta(minutes=bucket_min * (num_buckets - 1))
    bucket_grid = [
        start_naive + timedelta(minutes=bucket_min * i) for i in range(num_buckets)
    ]

    # Resolve scope filter (Channel Bucket + Country + Language)
    norm_countries = {c.strip().upper() for c in (countries or []) if c and c.strip()}
    norm_langs = [l.strip().lower() for l in (languages or []) if l and l.strip()]
    allowed_channel_ids: Optional[set[str]] = None
    if basket_id and basket_id != "all":
        bsk_channels = resolve_channels_for_basket_id(session, basket_id, limit=80)
        if bsk_channels:
            allowed_channel_ids = {c.id for c in bsk_channels}

    if norm_langs:
        lang_matched_ids = {
            c.id
            for c in session.query(Channel).all()
            if channel_matches_languages(c.languages, norm_langs)
        }
        allowed_channel_ids = (
            (allowed_channel_ids & lang_matched_ids)
            if allowed_channel_ids is not None
            else lang_matched_ids
        )

    # Load denominator segments across the window (TranscriptPulse + HourlyChannelRollup fallback)
    pq = session.query(
        TranscriptPulse.id,
        TranscriptPulse.channel_id,
        TranscriptPulse.channel_name,
        TranscriptPulse.country,
        TranscriptPulse.lang_src,
        TranscriptPulse.created_at,
    ).filter(TranscriptPulse.created_at >= start_naive)
    if norm_countries:
        pq = pq.filter(TranscriptPulse.country.in_(list(norm_countries)))
    if allowed_channel_ids is not None:
        pq = pq.filter(TranscriptPulse.channel_id.in_(list(allowed_channel_ids) or ["__none__"]))
    pulse_rows = pq.all()

    denom_by_bucket: dict[datetime, int] = defaultdict(int)
    live_pulse_hours: set[datetime] = set()
    for pr in pulse_rows:
        ts = _naive_utc(pr.created_at)
        b = _bucket_floor(ts, bucket_min)
        if start_naive <= b <= end_bucket:
            denom_by_bucket[b] += 1
            live_pulse_hours.add(ts.replace(minute=0, second=0, microsecond=0))

    if bucket_min >= 60:
        rq = session.query(HourlyChannelRollup).filter(HourlyChannelRollup.bucket_hour >= start_naive)
        if norm_countries:
            rq = rq.filter(HourlyChannelRollup.country.in_(list(norm_countries)))
        if allowed_channel_ids is not None:
            rq = rq.filter(HourlyChannelRollup.channel_id.in_(list(allowed_channel_ids) or ["__none__"]))
        for rr in rq.all():
            hr_naive = _naive_utc(rr.bucket_hour)
            if hr_naive in live_pulse_hours:
                continue
            b = _bucket_floor(hr_naive, bucket_min)
            if start_naive <= b <= end_bucket:
                denom_by_bucket[b] += int(rr.pulse_count or 0)

    total_window_segments = sum(denom_by_bucket.values())

    # Map existing Watches by ID and lowercase title
    all_missions = session.query(Mission).all()
    mission_by_id = {m.id: m for m in all_missions}
    mission_by_title = {m.title.strip().lower(): m for m in all_missions}

    # If zero queries supplied, auto-populate up to 2 top active Watches so Explore immediately shines
    if not clean_queries and all_missions:
        sorted_m = sorted(
            all_missions,
            key=lambda x: (0 if x.status == "active" else 1, -(x.hit_count or 0)),
        )
        clean_queries = [m.id for m in sorted_m[:2]]

    series_raw_list: list[dict[str, Any]] = []
    global_peak_share = 0.0

    for idx, q_raw in enumerate(clean_queries):
        matched_mission = mission_by_id.get(q_raw) or mission_by_title.get(q_raw.lower())
        color = SERIES_PALETTE[idx % len(SERIES_PALETTE)]

        hits_by_bucket: dict[datetime, int] = defaultdict(int)
        poles_by_bucket: dict[datetime, dict[str, int]] = defaultdict(
            lambda: {"supportive": 0, "neutral": 0, "critical": 0}
        )
        poles_total = {"supportive": 0, "neutral": 0, "critical": 0}
        channel_stats: dict[str, dict[str, Any]] = {}
        country_counts: Counter[str] = Counter()
        sample_quotes: list[dict[str, Any]] = []
        rising_angles: list[dict[str, Any]] = []

        if matched_mission is not None:
            series_id = matched_mission.id
            series_label = matched_mission.title
            series_kind = "watch"
            watch_status = matched_mission.status

            hq = session.query(SignalHit).filter(
                SignalHit.mission_id == matched_mission.id,
                SignalHit.created_at >= start_naive,
            )
            if norm_countries:
                hq = hq.filter(SignalHit.country.in_(list(norm_countries)))
            if allowed_channel_ids is not None:
                hq = hq.filter(SignalHit.channel_id.in_(list(allowed_channel_ids) or ["__none__"]))
            hit_rows = hq.order_by(SignalHit.created_at.desc()).all()

            live_hit_hours: set[datetime] = set()
            for h in hit_rows:
                ts = _naive_utc(h.created_at)
                b = _bucket_floor(ts, bucket_min)
                if start_naive <= b <= end_bucket:
                    hits_by_bucket[b] += 1
                    live_hit_hours.add(ts.replace(minute=0, second=0, microsecond=0))
                    pole = _pole_from_hit(h.sentiment, h.stance)
                    poles_by_bucket[b][pole] += 1
                    poles_total[pole] += 1

                ch_entry = channel_stats.setdefault(
                    h.channel_name,
                    {
                        "channel_id": h.channel_id,
                        "channel_name": h.channel_name,
                        "country": h.country or "GL",
                        "hits": 0,
                        "supportive": 0,
                        "neutral": 0,
                        "critical": 0,
                    },
                )
                ch_entry["hits"] += 1
                ch_entry[_pole_from_hit(h.sentiment, h.stance)] += 1
                if h.country:
                    country_counts[h.country] += 1

            if bucket_min >= 60:
                mr_rows = (
                    session.query(HourlyMissionRollup)
                    .filter(
                        HourlyMissionRollup.mission_id == matched_mission.id,
                        HourlyMissionRollup.bucket_hour >= start_naive,
                    )
                    .all()
                )
                for mr in mr_rows:
                    hr_naive = _naive_utc(mr.bucket_hour)
                    if hr_naive in live_hit_hours:
                        continue
                    b = _bucket_floor(hr_naive, bucket_min)
                    if start_naive <= b <= end_bucket:
                        hits_by_bucket[b] += int(mr.hit_count or 0)
                        try:
                            st_counts = json.loads(mr.stance_counts_json or "{}")
                        except Exception:
                            st_counts = {}
                        sup_c = int(st_counts.get("supportive") or 0)
                        crit_c = int(st_counts.get("critical") or 0) + int(st_counts.get("skeptical") or 0)
                        neu_c = max(0, int(mr.hit_count or 0) - sup_c - crit_c)
                        poles_by_bucket[b]["supportive"] += sup_c
                        poles_by_bucket[b]["neutral"] += neu_c
                        poles_by_bucket[b]["critical"] += crit_c
                        poles_total["supportive"] += sup_c
                        poles_total["neutral"] += neu_c
                        poles_total["critical"] += crit_c

            for h in hit_rows[:12]:
                hd = h.to_dict()
                sample_quotes.append(
                    {
                        "id": hd["id"],
                        "channel_name": hd["channel_name"],
                        "country": hd["country"],
                        "quote": hd["verified_quote"],
                        "stance": hd["stance"],
                        "sentiment": hd["sentiment"],
                        "audio_url": hd["audio_url"],
                        "created_at": hd["created_at"],
                    }
                )

            # Story clusters + First-Mover Propagation Lag calculation
            cl_rows = (
                session.query(SignalCluster)
                .filter(SignalCluster.mission_id == matched_mission.id)
                .order_by(SignalCluster.velocity_score.desc(), SignalCluster.hit_count.desc())
                .limit(15)
                .all()
            )
            hits_by_cluster: dict[str, list[SignalHit]] = defaultdict(list)
            for h in hit_rows:
                if h.cluster_id:
                    hits_by_cluster[h.cluster_id].append(h)

            for cl in cl_rows:
                cd = cl.to_dict()
                cl_hits = sorted(
                    hits_by_cluster.get(cl.id, []),
                    key=lambda x: _naive_utc(x.created_at),
                )
                pickup_lag_min: Optional[float] = None
                if len(cl_hits) >= 2 and cl.first_seen_at:
                    t0 = _naive_utc(cl.first_seen_at)
                    second_outlet_hit = next(
                        (x for x in cl_hits if x.channel_id != cl.first_seen_channel_id),
                        None,
                    )
                    if second_outlet_hit and second_outlet_hit.created_at:
                        lag_sec = max(0.0, (_naive_utc(second_outlet_hit.created_at) - t0).total_seconds())
                        pickup_lag_min = round(lag_sec / 60.0, 1)

                badge = (
                    "Breakout"
                    if (cl.velocity_score >= 35.0 or len(cd.get("unique_channels") or []) >= 3)
                    else f"+{max(20, int(round(cl.velocity_score * 3)))}%"
                )
                rising_angles.append(
                    {
                        "id": cl.id,
                        "title": cl.cluster_title,
                        "hit_count": cl.hit_count,
                        "channel_diversity": cd["channel_diversity"],
                        "first_seen_channel": cl.first_seen_channel_name,
                        "pickup_lag_min": pickup_lag_min,
                        "velocity_score": cd["velocity_score"],
                        "badge": badge,
                    }
                )
        else:
            # Ad-hoc freeform exploration over captured TranscriptPulses (Google Trends Explore style!)
            series_id = f"term:{q_raw.lower()}"
            series_label = q_raw
            series_kind = "term"
            watch_status = None

            minutes_back = int((anchor_naive - start_naive).total_seconds() // 60) + 60
            q_vec = (query_vectors or {}).get(q_raw)
            matched_pulses = hybrid_search_pulses(
                session,
                query_text=q_raw,
                query_vec_blob=q_vec,
                minutes_back=max(60, min(10080, minutes_back)),
                country=next(iter(norm_countries)) if len(norm_countries) == 1 else None,
                limit=250,
            )

            co_phrases: Counter[str] = Counter()
            phrase_first_channel: dict[str, str] = {}
            proper_re = re.compile(r"\b([A-Z][a-zA-Z0-9\-]+(?:\s+[A-Z][a-zA-Z0-9\-]+){0,2})\b")

            for mp in matched_pulses:
                if allowed_channel_ids is not None and mp["channel_id"] not in allowed_channel_ids:
                    continue
                if norm_countries and (mp.get("country") or "").upper() not in norm_countries:
                    continue
                raw_ts = mp.get("created_at")
                ts = _naive_utc(datetime.fromisoformat(raw_ts)) if raw_ts else anchor_naive
                b = _bucket_floor(ts, bucket_min)
                if not (start_naive <= b <= end_bucket):
                    continue

                hits_by_bucket[b] += 1
                pole = _heuristic_pole_from_text(mp.get("text_en") or "")
                poles_by_bucket[b][pole] += 1
                poles_total[pole] += 1

                cname = mp.get("channel_name") or "Unknown"
                ch_entry = channel_stats.setdefault(
                    cname,
                    {
                        "channel_id": mp.get("channel_id") or "",
                        "channel_name": cname,
                        "country": mp.get("country") or "GL",
                        "hits": 0,
                        "supportive": 0,
                        "neutral": 0,
                        "critical": 0,
                    },
                )
                ch_entry["hits"] += 1
                ch_entry[pole] += 1
                if mp.get("country"):
                    country_counts[mp["country"]] += 1

                if len(sample_quotes) < 10:
                    sample_quotes.append(
                        {
                            "id": mp["id"],
                            "channel_name": cname,
                            "country": mp.get("country") or "GL",
                            "quote": (mp.get("text_en") or "")[:240],
                            "stance": "neutral_reporting" if pole == "neutral" else pole,
                            "sentiment": pole,
                            "audio_url": mp.get("audio_url"),
                            "created_at": mp.get("created_at"),
                        }
                    )

                for pm in proper_re.finditer(mp.get("text_en") or ""):
                    cand = pm.group(1).strip()
                    if len(cand) >= 4 and cand.lower() != q_raw.lower():
                        co_phrases[cand] += 1
                        phrase_first_channel.setdefault(cand, cname)

            for phrase, cnt in co_phrases.most_common(10):
                if cnt >= 2:
                    rising_angles.append(
                        {
                            "id": f"co-{phrase.lower()[:20]}",
                            "title": phrase,
                            "hit_count": cnt,
                            "channel_diversity": 1,
                            "first_seen_channel": phrase_first_channel.get(phrase, ""),
                            "pickup_lag_min": None,
                            "velocity_score": float(cnt * 4),
                            "badge": "Breakout" if cnt >= 5 else f"+{cnt * 35}%",
                        }
                    )

        # Build bucket points with raw share %
        points: list[dict[str, Any]] = []
        for b in bucket_grid:
            seg_n = denom_by_bucket.get(b, 0)
            hit_k = hits_by_bucket.get(b, 0)
            share_pct = round((100.0 * hit_k / max(1, seg_n)), 3) if seg_n > 0 else 0.0
            if share_pct > global_peak_share:
                global_peak_share = share_pct
            pb = poles_by_bucket[b]
            pb_tot = pb["supportive"] + pb["neutral"] + pb["critical"]
            net_b = int(round(100.0 * (pb["supportive"] - pb["critical"]) / pb_tot)) if pb_tot > 0 else 0
            points.append(
                {
                    "bucket_utc": b.replace(tzinfo=timezone.utc).isoformat(),
                    "segments_n": seg_n,
                    "hits_k": hit_k,
                    "airtime_share_pct": share_pct,
                    "index_0_100": 0,  # filled in second pass once global_peak_share is known
                    "supportive_n": pb["supportive"],
                    "neutral_n": pb["neutral"],
                    "critical_n": pb["critical"],
                    "net_stance_score": net_b,
                }
            )

        total_hits = sum(p["hits_k"] for p in points)
        avg_share = round((100.0 * total_hits / max(1, total_window_segments)), 3) if total_window_segments > 0 else 0.0

        # Period-over-period delta (second half vs first half of window)
        mid = max(1, len(points) // 2)
        first_share = sum(p["airtime_share_pct"] for p in points[:mid]) / max(1, mid)
        second_share = sum(p["airtime_share_pct"] for p in points[mid:]) / max(1, len(points) - mid)
        if first_share > 0.01:
            delta_pct = int(round(100.0 * (second_share - first_share) / first_share))
        elif second_share > 0.01:
            delta_pct = 100
        else:
            delta_pct = 0

        tot_poles = poles_total["supportive"] + poles_total["neutral"] + poles_total["critical"]
        net_stance = (
            int(round(100.0 * (poles_total["supportive"] - poles_total["critical"]) / tot_poles))
            if tot_poles > 0
            else 0
        )

        sorted_outlets = sorted(channel_stats.values(), key=lambda x: (-x["hits"], x["channel_name"]))
        max_outlet_hits = max((o["hits"] for o in sorted_outlets), default=1)
        outlets_formatted = []
        for o in sorted_outlets[:15]:
            o_tot = max(1, o["supportive"] + o["neutral"] + o["critical"])
            outlets_formatted.append(
                {
                    "channel_id": o["channel_id"],
                    "channel_name": o["channel_name"],
                    "country": o["country"],
                    "hits": o["hits"],
                    "relative_bar_pct": round(100.0 * o["hits"] / max(1, max_outlet_hits), 1),
                    "net_stance_score": int(round(100.0 * (o["supportive"] - o["critical"]) / o_tot)),
                }
            )

        series_raw_list.append(
            {
                "id": series_id,
                "query": q_raw,
                "label": series_label,
                "kind": series_kind,
                "watch_status": watch_status,
                "color": color,
                "total_hits": total_hits,
                "average_share_pct": avg_share,
                "average_index": 0,
                "delta_pct": delta_pct,
                "net_stance_score": net_stance,
                "stance_breakdown": {
                    "supportive": poles_total["supportive"],
                    "neutral": poles_total["neutral"],
                    "critical": poles_total["critical"],
                },
                "countries": [
                    {"country": cty, "hits": cnt} for cty, cnt in country_counts.most_common(10)
                ],
                "outlets": outlets_formatted,
                "rising_angles": rising_angles[:12],
                "sample_quotes": sample_quotes[:8],
                "timeline": points,
            }
        )

    # Normalize 0..100 Google-Trends Index across all series in the comparison
    denom_peak = global_peak_share if global_peak_share > 0 else 1.0
    for s in series_raw_list:
        for pt in s["timeline"]:
            pt["index_0_100"] = (
                int(round(100.0 * pt["airtime_share_pct"] / denom_peak))
                if global_peak_share > 0 and pt["hits_k"] > 0
                else 0
            )
        active_pts = [pt["index_0_100"] for pt in s["timeline"]]
        s["average_index"] = int(round(sum(active_pts) / max(1, len(active_pts))))

    return {
        "window_mode": window_mode,
        "anchor_utc": anchor_naive.replace(tzinfo=timezone.utc).isoformat(),
        "hours_back": hours_back,
        "bucket_minutes": bucket_min,
        "total_segments_denominator": total_window_segments,
        "peak_share_pct": round(global_peak_share, 3),
        "scope": {
            "basket_id": basket_id,
            "countries": sorted(norm_countries),
            "languages": norm_langs,
        },
        "buckets_utc": [b.replace(tzinfo=timezone.utc).isoformat() for b in bucket_grid],
        "series": series_raw_list,
    }
