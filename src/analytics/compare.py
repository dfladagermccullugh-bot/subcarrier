from __future__ import annotations

import re
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from typing import Any, Optional

from sqlalchemy.orm import Session

from ..agents.baseline import _extract_rollup_poles
from ..core.invariants import bounded_airtime_share_pct, classify_pole, compute_net_stance
from ..storage.catalog import compile_scope_matcher
from ..storage.models import HourlyChannelRollup, HourlyMissionRollup, Mission, SignalCluster, SignalHit, TranscriptPulse, as_utc, utcnow
from ..storage.search import get_hot_pulse_cache, hybrid_search_pulses

SERIES_PALETTE = ["#0fa89f", "#2a333a", "#637381", "#b45309", "#4e5d6c"]
_NEG_LEX = frozenset({"crisis", "threat", "retaliation", "violation", "guilty", "fraud", "ban", "warning", "inflation", "collapse", "attack", "oppose", "pushback", "concern", "fear", "sanctions", "lawsuit", "shortage", "blackout", "fail", "critical", "worse", "recession"})
_POS_LEX = frozenset({"support", "growth", "agreement", "truce", "solution", "relief", "progress", "approve", "opportunity", "investment", "recovery", "boost", "success", "benefit", "reform"})
_PROPER_RE = re.compile(r"\b([A-Z][a-zA-Z0-9\-]+(?:\s+[A-Z][a-zA-Z0-9\-]+){0,2})\b")


def _bucket_floor(dt_utc: datetime, bucket_min: int) -> datetime:
    u = as_utc(dt_utc)
    if bucket_min >= 60:
        hr_step = max(1, bucket_min // 60)
        return u.replace(hour=(u.hour // hr_step) * hr_step, minute=0, second=0, microsecond=0)
    return u.replace(minute=(u.minute // bucket_min) * bucket_min, second=0, microsecond=0)


def _heuristic_pole(text: str) -> str:
    toks = set(re.findall(r"[a-z]{3,}", (text or "").lower()))
    neg, pos = len(toks & _NEG_LEX), len(toks & _POS_LEX)
    return "critical" if neg > pos else ("supportive" if pos > neg else "neutral")


def explore_and_compare_signals_sync(
    session: Session, queries: list[str], *, hours_back: int = 24, basket_id: Optional[str] = None,
    countries: Optional[list[str]] = None, languages: Optional[list[str]] = None,
    query_vectors: Optional[dict[str, Optional[bytes]]] = None,
) -> dict[str, Any]:
    clean_queries = [q.strip() for q in queries if q and q.strip()][:5]
    hours_back = max(1, min(336, int(hours_back or 24)))
    bucket_min = 5 if hours_back <= 1 else (15 if hours_back <= 6 else (60 if hours_back <= 36 else 360))

    now_utc = utcnow()
    latest_ts = session.query(TranscriptPulse.created_at).order_by(TranscriptPulse.id.desc()).first()
    anchor_utc, window_mode = now_utc, "live"
    if latest_ts and latest_ts[0]:
        lp = as_utc(latest_ts[0])
        idle = now_utc - lp
        if (hours_back <= 6 and idle > timedelta(minutes=45)) or idle > timedelta(hours=hours_back):
            anchor_utc, window_mode = lp, "last_active"

    end_bucket = _bucket_floor(anchor_utc, bucket_min)
    num_buckets = max(4, int((hours_back * 60) // bucket_min))
    start_utc = end_bucket - timedelta(minutes=bucket_min * (num_buckets - 1))
    bucket_grid = [start_utc + timedelta(minutes=bucket_min * i) for i in range(num_buckets)]

    norm_countries = [c.strip().upper() for c in (countries or []) if c and c.strip()]
    norm_langs = [l.strip().lower() for l in (languages or []) if l and l.strip()]
    scope_d: dict[str, Any] = {}
    if basket_id and basket_id != "all": scope_d["basket_id"] = basket_id
    if norm_countries: scope_d["countries"] = norm_countries
    if norm_langs: scope_d["languages"] = norm_langs
    matcher = compile_scope_matcher(session, scope_d, basket_limit=80)

    denom_by_bucket: dict[datetime, int] = defaultdict(int)
    live_pulse_hours: set[datetime] = set()
    ring = get_hot_pulse_cache(session)
    start_epoch = start_utc.timestamp()

    if ring.complete_table or (ring.entries and ring.entries[0].epoch <= start_epoch):
        for hp in ring.entries:
            if hp.epoch >= start_epoch and matcher.matches(hp.channel_id, hp.country, hp.lang_src):
                b = _bucket_floor(hp.created_at, bucket_min)
                if start_utc <= b <= end_bucket:
                    denom_by_bucket[b] += 1
                    live_pulse_hours.add(hp.created_at.replace(minute=0, second=0, microsecond=0))
    else:
        pq = session.query(TranscriptPulse.channel_id, TranscriptPulse.country, TranscriptPulse.lang_src, TranscriptPulse.created_at).filter(TranscriptPulse.created_at >= start_utc)
        if norm_countries: pq = pq.filter(TranscriptPulse.country.in_(norm_countries))
        if matcher.allowed_ids is not None: pq = pq.filter(TranscriptPulse.channel_id.in_(list(matcher.allowed_ids) or ["__none__"]))
        for ch_id, cty, lsrc, c_at in pq.all():
            if matcher.matches(ch_id, cty or "", lsrc or "en"):
                ts = as_utc(c_at)
                b = _bucket_floor(ts, bucket_min)
                if start_utc <= b <= end_bucket:
                    denom_by_bucket[b] += 1
                    live_pulse_hours.add(ts.replace(minute=0, second=0, microsecond=0))

    if bucket_min >= 60:
        rq = session.query(HourlyChannelRollup).filter(HourlyChannelRollup.bucket_hour >= start_utc)
        if norm_countries: rq = rq.filter(HourlyChannelRollup.country.in_(norm_countries))
        if matcher.allowed_ids is not None: rq = rq.filter(HourlyChannelRollup.channel_id.in_(list(matcher.allowed_ids) or ["__none__"]))
        for rr in rq.all():
            hr_utc = as_utc(rr.bucket_hour)
            if hr_utc not in live_pulse_hours and matcher.matches(rr.channel_id, rr.country, rr.lang_src, rr.category):
                b = _bucket_floor(hr_utc, bucket_min)
                if start_utc <= b <= end_bucket:
                    denom_by_bucket[b] += int(rr.pulse_count or 0)

    total_window_segments = sum(denom_by_bucket.values())
    all_missions = session.query(Mission).all()
    m_by_id = {m.id: m for m in all_missions}
    m_by_title = {m.title.strip().lower(): m for m in all_missions}
    if not clean_queries and all_missions:
        clean_queries = [m.id for m in sorted(all_missions, key=lambda x: (0 if x.status == "active" else 1, -(x.hit_count or 0)))[:2]]

    series_list: list[dict[str, Any]] = []
    global_peak_share = 0.0

    for idx, q_raw in enumerate(clean_queries):
        matched_m = m_by_id.get(q_raw) or m_by_title.get(q_raw.lower())
        color = SERIES_PALETTE[idx % len(SERIES_PALETTE)]
        hits_by_b: dict[datetime, int] = defaultdict(int)
        poles_by_b: dict[datetime, dict[str, int]] = defaultdict(lambda: {"supportive": 0, "neutral": 0, "critical": 0})
        poles_tot = {"supportive": 0, "neutral": 0, "critical": 0}
        ch_stats: dict[str, dict[str, Any]] = {}
        cty_c: Counter[str] = Counter()
        quotes: list[dict[str, Any]] = []
        angles: list[dict[str, Any]] = []

        if matched_m is not None:
            sid, slabel, skind, w_status = matched_m.id, matched_m.title, "watch", matched_m.status
            hq = session.query(SignalHit).filter(SignalHit.mission_id == matched_m.id, (SignalHit.pulse_created_at >= start_utc) | (SignalHit.created_at >= start_utc))
            if norm_countries: hq = hq.filter(SignalHit.country.in_(norm_countries))
            if matcher.allowed_ids is not None: hq = hq.filter(SignalHit.channel_id.in_(list(matcher.allowed_ids) or ["__none__"]))
            hit_rows = [h for h in hq.order_by(SignalHit.created_at.desc()).all() if matcher.matches(h.channel_id, h.country, h.lang_src) and h.broadcast_at >= start_utc]

            seen_pids: dict[datetime, set[int]] = defaultdict(set)
            live_h_hrs: set[datetime] = set()
            for h in hit_rows:
                ts, pole = h.broadcast_at, classify_pole(h.sentiment, h.stance)
                b = _bucket_floor(ts, bucket_min)
                if start_utc <= b <= end_bucket and h.pulse_id not in seen_pids[b]:
                    seen_pids[b].add(h.pulse_id)
                    hits_by_b[b] += 1; live_h_hrs.add(ts.replace(minute=0, second=0, microsecond=0))
                    poles_by_b[b][pole] += 1; poles_tot[pole] += 1
                ce = ch_stats.setdefault(h.channel_name, {"channel_id": h.channel_id, "channel_name": h.channel_name, "country": h.country or "GL", "hits": 0, "supportive": 0, "neutral": 0, "critical": 0})
                ce["hits"] += 1; ce[pole] += 1
                if h.country: cty_c[h.country] += 1

            if bucket_min >= 60 and matcher.unrestricted:
                for mr in session.query(HourlyMissionRollup).filter(HourlyMissionRollup.mission_id == matched_m.id, HourlyMissionRollup.bucket_hour >= start_utc).all():
                    hr_u = as_utc(mr.bucket_hour)
                    if hr_u not in live_h_hrs and start_utc <= (b := _bucket_floor(hr_u, bucket_min)) <= end_bucket:
                        hits_by_b[b] += int(mr.hit_count or 0)
                        mp = _extract_rollup_poles(mr)
                        for pk in ("supportive", "neutral", "critical"):
                            poles_by_b[b][pk] += mp[pk]; poles_tot[pk] += mp[pk]

            quotes = [
                {
                    "id": (hd := h.to_dict())["id"],
                    "channel_name": hd["channel_name"],
                    "country": hd["country"],
                    "lang_src": hd["lang_src"],
                    "quote": hd["verified_quote"],
                    "quote_src": hd.get("quote_src"),
                    "stance": hd["stance"],
                    "sentiment": hd["sentiment"],
                    "audio_url": hd["audio_url"],
                    "created_at": h.broadcast_at.isoformat(),
                }
                for h in hit_rows[:40]
            ]
            hits_by_cl: dict[str, list[SignalHit]] = defaultdict(list)
            for h in hit_rows:
                if h.cluster_id: hits_by_cl[h.cluster_id].append(h)

            for cl in session.query(SignalCluster).filter(SignalCluster.mission_id == matched_m.id).order_by(SignalCluster.velocity_score.desc(), SignalCluster.hit_count.desc()).limit(15).all():
                cd = cl.to_dict()
                cl_hits = sorted(hits_by_cl.get(cl.id, []), key=lambda x: x.broadcast_at)
                second_h = next((x for x in cl_hits if x.channel_id != cl.first_seen_channel_id), None) if (len(cl_hits) >= 2 and cl.first_seen_at) else None
                lag_min = round(max(0.0, (second_h.broadcast_at - as_utc(cl.first_seen_at)).total_seconds()) / 60.0, 1) if second_h else None
                badge = "Breakout" if (cl.velocity_score >= 35.0 or len(cd.get("unique_channels") or []) >= 3) else f"+{max(20, int(round(cl.velocity_score * 3)))}%"
                angles.append({"id": cl.id, "title": cl.cluster_title, "hit_count": cl.hit_count, "channel_diversity": cd["channel_diversity"], "first_seen_channel": cl.first_seen_channel_name, "pickup_lag_min": lag_min, "velocity_score": cd["velocity_score"], "badge": badge})
        else:
            sid, slabel, skind, w_status = f"term:{q_raw.lower()}", q_raw, "term", None
            m_back = max(60, min(10080, int((anchor_utc - start_utc).total_seconds() // 60) + 60))
            matched_p = hybrid_search_pulses(session, q_raw, (query_vectors or {}).get(q_raw), m_back, norm_countries[0] if len(norm_countries) == 1 else None, limit=250)
            co_ph: Counter[str] = Counter()
            ph_ch: dict[str, str] = {}
            for mp in matched_p:
                if not matcher.matches(mp["channel_id"], mp.get("country") or "", mp.get("lang_src") or "en"):
                    continue
                ts = as_utc(datetime.fromisoformat(mp["created_at"])) if mp.get("created_at") else anchor_utc
                b = _bucket_floor(ts, bucket_min)
                if not (start_utc <= b <= end_bucket):
                    continue
                pole = _heuristic_pole(mp.get("text_en") or "")
                hits_by_b[b] += 1; poles_by_b[b][pole] += 1; poles_tot[pole] += 1
                cname = mp.get("channel_name") or "Unknown"
                ce = ch_stats.setdefault(cname, {"channel_id": mp.get("channel_id") or "", "channel_name": cname, "country": mp.get("country") or "GL", "hits": 0, "supportive": 0, "neutral": 0, "critical": 0})
                ce["hits"] += 1; ce[pole] += 1
                if mp.get("country"): cty_c[mp["country"]] += 1
                if len(quotes) < 24:
                    quotes.append({
                        "id": mp["id"],
                        "channel_name": cname,
                        "country": mp.get("country") or "GL",
                        "lang_src": mp.get("lang_src") or "en",
                        "quote": (mp.get("text_en") or "")[:240],
                        "quote_src": mp.get("text_src") if (mp.get("lang_src") or "en") != "en" else None,
                        "stance": "neutral_reporting" if pole == "neutral" else pole,
                        "sentiment": pole,
                        "audio_url": mp.get("audio_url"),
                        "created_at": mp.get("created_at"),
                    })
                for pm in _PROPER_RE.finditer(mp.get("text_en") or ""):
                    if len(cand := pm.group(1).strip()) >= 4 and cand.lower() != q_raw.lower():
                        co_ph[cand] += 1; ph_ch.setdefault(cand, cname)
            angles = [{"id": f"co-{ph.lower()[:20]}", "title": ph, "hit_count": cnt, "channel_diversity": 1, "first_seen_channel": ph_ch.get(ph, ""), "pickup_lag_min": None, "velocity_score": float(cnt * 4), "badge": "Breakout" if cnt >= 5 else f"+{cnt * 35}%"} for ph, cnt in co_ph.most_common(10) if cnt >= 2]

        points = []
        for b in bucket_grid:
            seg_n, hit_k, pb = denom_by_bucket.get(b, 0), hits_by_b.get(b, 0), poles_by_b[b]
            sh = bounded_airtime_share_pct(hit_k, seg_n, ndigits=3)
            global_peak_share = max(global_peak_share, sh)
            points.append({
                "bucket_utc": b.isoformat(), "segments_n": seg_n, "hits_k": hit_k, "airtime_share_pct": sh, "index_0_100": 0,
                "supportive_n": pb["supportive"], "neutral_n": pb["neutral"], "critical_n": pb["critical"],
                "net_stance_score": compute_net_stance(pb["supportive"], pb["neutral"], pb["critical"]),
            })

        total_hits = sum(p["hits_k"] for p in points)
        mid = max(1, len(points) // 2)
        f_sh, s_sh = sum(p["airtime_share_pct"] for p in points[:mid]) / mid, sum(p["airtime_share_pct"] for p in points[mid:]) / max(1, len(points) - mid)
        sorted_o = sorted(ch_stats.values(), key=lambda x: (-x["hits"], x["channel_name"]))
        max_oh = max((o["hits"] for o in sorted_o), default=1)

        series_list.append({
            "id": sid, "query": q_raw, "label": slabel, "kind": skind, "watch_status": w_status, "color": color,
            "total_hits": total_hits, "average_share_pct": bounded_airtime_share_pct(total_hits, total_window_segments, ndigits=3),
            "average_index": 0,
            "delta_pct": int(round(100.0 * (s_sh - f_sh) / f_sh)) if f_sh > 0.01 else (100 if s_sh > 0.01 else 0),
            "net_stance_score": compute_net_stance(poles_tot["supportive"], poles_tot["neutral"], poles_tot["critical"]),
            "stance_breakdown": dict(poles_tot),
            "countries": [{"country": c, "hits": n} for c, n in cty_c.most_common(10)],
            "outlets": [{"channel_id": o["channel_id"], "channel_name": o["channel_name"], "country": o["country"], "hits": o["hits"], "relative_bar_pct": round(100.0 * o["hits"] / max_oh, 1), "net_stance_score": compute_net_stance(o["supportive"], o["neutral"], o["critical"])} for o in sorted_o[:15]],
            "rising_angles": angles[:12], "sample_quotes": quotes[:24], "timeline": points,
        })

    denom_peak = global_peak_share if global_peak_share > 0 else 1.0
    for s in series_list:
        for pt in s["timeline"]:
            pt["index_0_100"] = min(100, max(0, int(round(100.0 * pt["airtime_share_pct"] / denom_peak)))) if (global_peak_share > 0 and pt["hits_k"] > 0) else 0
        s["average_index"] = int(round(sum(pt["index_0_100"] for pt in s["timeline"]) / max(1, len(s["timeline"]))))

    return {
        "window_mode": window_mode, "anchor_utc": anchor_utc.isoformat(), "hours_back": hours_back,
        "bucket_minutes": bucket_min, "total_segments_denominator": total_window_segments,
        "peak_share_pct": round(global_peak_share, 3),
        "scope": {"basket_id": basket_id, "countries": sorted(norm_countries), "languages": norm_langs},
        "buckets_utc": [b.isoformat() for b in bucket_grid], "series": series_list,
    }
