from __future__ import annotations

import re
from collections import Counter, defaultdict
from datetime import timedelta
from typing import Any, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from ..core.invariants import classify_pole, compute_net_stance
from ..storage.catalog import ChannelSnap, compile_scope_matcher, get_catalog_index
from ..storage.models import Mission, SignalCluster, SignalHit, StreamBasket, TranscriptPulse, utcnow
from .baseline import compute_baseline_movements_batch

_GENERIC_STOP = frozenset({
    "the", "and", "for", "that", "this", "with", "from", "have", "will", "what", "about",
    "into", "your", "they", "their", "there", "been", "were", "said", "says", "just",
    "going", "know", "like", "people", "right", "now", "here", "more", "very", "also",
    "over", "after", "before", "would", "could", "should", "today", "news", "breaking",
    "report", "live", "watch", "president", "senator", "minister", "government", "country",
})
_PROPER_RE = re.compile(r"\b([A-Z][a-zA-Z0-9\-]+(?:\s+[A-Z][a-zA-Z0-9\-]+){1,2})\b")


def _coverage_from_context(
    session: Session, mission: Mission, ingestion_running: bool,
    active_snaps: list[ChannelSnap], baskets_by_id: dict[str, StreamBasket], active_global_name: str,
) -> dict[str, Any]:
    scope = mission.channel_scope or {}
    basket_id = str(scope.get("basket_id") or "").strip() or None
    bsk = baskets_by_id.get(basket_id) if basket_id else None
    matcher = compile_scope_matcher(session, scope, basket_limit=60)
    matched = [ch for ch in active_snaps if matcher.matches(ch.id, ch.country, None, ch.category)]

    countries = sorted({ch.country for ch in matched if ch.country})
    langs = sorted({l for ch in matched for l in ch.languages if l})
    categories = sorted({c for ch in matched for c in ch.categories if c})
    cty_lbl = (", ".join(countries[:4]) + (f" +{len(countries) - 4}" if len(countries) > 4 else "")) or "Global"

    gap_hint: Optional[str] = None
    gap_action: Optional[dict[str, Any]] = None
    if not active_snaps:
        summary, gap_hint, gap_action = "No TV channels armed yet", "Select a channel basket so Subcarrier knows which broadcasts to listen to.", {"type": "open_streams", "label": "Choose Channels"}
    elif not matched:
        summary, gap_hint, gap_action = f"0 of {len(active_snaps)} active channels match this Watch's filters", "Your active channel lineup doesn't overlap with this Watch's country or language filter.", {"type": "clear_scope", "label": "Broaden Watch Scope"}
    elif not ingestion_running:
        summary, gap_hint, gap_action = f"{len(matched)} matching channels ready ({cty_lbl}) · Paused", f"Live listening is paused — {len(matched)} channels are armed and ready when you want live updates.", {"type": "start_ingestion", "label": "Start Listening"}
    else:
        summary = f"Listening to {len(matched)} channels ({cty_lbl})"
        if countries == ["US"] and not scope.get("countries") and not basket_id:
            gap_hint = "Only US streams are currently active — international broadcasts aren't in your active bucket."
            gap_action = {"type": "apply_basket", "basket_id": "multilingual_osint", "pack_id": "multilingual_osint", "label": "Add International News"}

    return {
        "ingestion_running": ingestion_running, "basket_id": basket_id,
        "basket_name": (bsk.name if bsk else None) or active_global_name,
        "is_custom_bucket_bound": bool(basket_id), "total_active_channels": len(active_snaps),
        "matching_active_channels": len(matched), "countries": countries, "languages": langs[:8],
        "categories": categories[:6], "channel_sample": [ch.name for ch in matched[:5]],
        "summary": summary, "gap_hint": gap_hint, "gap_action": gap_action,
    }


def compute_mission_coverage(session: Session, mission: Mission, ingestion_running: bool) -> dict[str, Any]:
    active_snaps = sorted([s for s in get_catalog_index(session).snaps if s.is_active], key=lambda s: (not s.is_pinned_rt, -s.health_score, s.name))
    baskets = {b.id: b for b in session.query(StreamBasket).all()}
    active_global = next((b.name for b in baskets.values() if b.is_active_basket), "Custom Lineup")
    return _coverage_from_context(session, mission, ingestion_running, active_snaps, baskets, active_global)


def compute_watch_surface_summary(mission: Mission, baseline: dict[str, Any], clusters: list[SignalCluster], recent_hits: list[SignalHit]) -> dict[str, Any]:
    poles = baseline.get("poles_1h") or {"critical": 0, "neutral": 0, "supportive": 0}
    sup, neu, crit = int(poles.get("supportive") or 0), int(poles.get("neutral") or 0), int(poles.get("critical") or 0)
    if (sup + neu + crit) == 0 and recent_hits:
        for h in recent_hits:
            p = classify_pole(h.sentiment, h.stance)
            sup += p == "supportive"; crit += p == "critical"; neu += p == "neutral"

    tot = sup + neu + crit
    net_stance = compute_net_stance(sup, neu, crit)
    sup_p, neu_p, crit_p = (round(100.0 * sup / tot, 1), round(100.0 * neu / tot, 1), round(100.0 * crit / tot, 1)) if tot > 0 else (0.0, 100.0, 0.0)
    stance_label = "No quotes yet" if tot == 0 else (f"Critical ({net_stance})" if net_stance <= -25 else (f"Supportive (+{net_stance})" if net_stance >= 25 else (f"Balanced ({net_stance:+d})" if net_stance != 0 else "Balanced (0)")))

    top_angles = [{"id": c.id, "title": c.cluster_title, "hit_count": c.hit_count, "first_channel": c.first_seen_channel_name, "channel_diversity": len(c.unique_channels)} for c in clusters[:4] if c.cluster_title]

    if clusters:
        lead = clusters[0]
        outlets = lead.unique_channels
        if len(outlets) >= 2:
            others = [o for o in outlets if o != lead.first_seen_channel_name] or outlets[1:]
            follow = others[0] if len(others) == 1 else f"{others[0]} and {len(others) - 1} more"
            headline = f"{lead.first_seen_channel_name} broke “{lead.cluster_title}”, followed by {follow} ({lead.hit_count} mentions)."
        else:
            headline = f"Leading angle on {lead.first_seen_channel_name}: “{lead.cluster_title}” ({lead.hit_count} mention{'s' if lead.hit_count != 1 else ''})."
    elif recent_hits:
        snip = (recent_hits[0].verified_quote or "").strip()
        headline = f"Latest on {recent_hits[0].channel_name}: “{snip[:92].rstrip() + '…' if len(snip) > 95 else snip}”"
    elif mission.status != "active":
        headline = "Paused — toggle Live ON anytime to resume listening across TV streams."
    else:
        headline = "Listening for matching broadcast segments across active TV channels."

    return {
        "headline_takeaway": headline, "net_stance_score": net_stance, "stance_label": stance_label,
        "stance_breakdown_pct": {"supportive": sup_p, "neutral": neu_p, "critical": crit_p, "n": tot},
        "top_angles": top_angles,
    }


def compute_mission_suggestions(
    session: Session, mission: Mission, baseline: dict[str, Any], clusters: list[SignalCluster],
    recent_hits: list[SignalHit], coverage: dict[str, Any], recent_pulses_4h: Optional[int] = None,
) -> list[dict[str, Any]]:
    sug: list[dict[str, Any]] = []
    multi_cl = next((c for c in clusters if len(c.unique_channels) >= 2), None)
    if multi_cl is not None:
        ca, cb = multi_cl.unique_channels[:2]
        sug.append({"id": f"cmp-{multi_cl.id}", "kind": "framing", "label": f"Compare {ca} vs. {cb}", "description": f'Both covered "{multi_cl.cluster_title}" — contrast their framing and tone.', "action_type": "prompt", "payload": {"prompt": f'In my Watch "{mission.title}", compare how {ca} and {cb} are framing "{multi_cl.cluster_title}". Quote both sides directly and note who broke it first.'}})
    else:
        d_ch = list(dict.fromkeys(h.channel_name for h in recent_hits if h.channel_name))
        if len(d_ch) >= 2:
            ca, cb = d_ch[:2]
            sug.append({"id": f"cmp-hits-{mission.id}", "kind": "framing", "label": f"Contrast {ca} & {cb}", "description": "See where broadcast tone, emphasis, and cited sources diverge across networks.", "action_type": "prompt", "payload": {"prompt": f'Compare how {ca} and {cb} are covering "{mission.title}" based on our captured quotes.'}})

    t_low = mission.title.lower()
    spinoff = next((c for c in clusters if c.hit_count >= 2 and c.cluster_title and c.cluster_title.lower() not in t_low), None)
    if spinoff is not None:
        sug.append({"id": f"spinoff-{spinoff.id}", "kind": "spinoff", "label": f'Track "{spinoff.cluster_title[:42]}" separately', "description": f"First spotted on {spinoff.first_seen_channel_name} ({spinoff.hit_count} mentions) — spin off a dedicated Watch.", "action_type": "spawn_watch", "payload": {"title": spinoff.cluster_title[:80], "objective_prompt": f"Monitor live broadcast developments, official statements, and cross-network framing regarding: {spinoff.cluster_title}. Capture verbatim quotes, speaker roles, and stance shifts."}})
    else:
        ent_c = Counter(ce for h in recent_hits for ent in h.entities if len(ce := str(ent).strip()) >= 3 and ce.lower() not in t_low)
        if ent_c and ent_c.most_common(1)[0][1] >= 2:
            top_e, cnt = ent_c.most_common(1)[0]
            sug.append({"id": f"ent-{mission.id}-{top_e[:16]}", "kind": "spinoff", "label": f'Create Watch on "{top_e}"', "description": f'Named in {cnt} verified quotes under "{mission.title}".', "action_type": "spawn_watch", "payload": {"title": f"{top_e} broadcast watch", "objective_prompt": f"Track all live broadcast coverage, claims, and reactions involving {top_e}, including how different networks frame its role."}})

    poles = baseline.get("poles_1h") or {}
    hits_1h, crit_pct = int(baseline.get("hits_1h") or 0), float(baseline.get("critical_pct_1h") or 0.0)
    if hits_1h >= 3 and (crit_pct >= 65.0 or int(poles.get("supportive") or 0) == 0):
        sug.append({"id": f"counter-{mission.id}", "kind": "counterpoint", "label": "Search for opposing viewpoints", "description": f"Recent mentions lean {int(round(crit_pct))}% critical/skeptical — check all transcripts for supportive or alternative arguments.", "action_type": "prompt", "payload": {"prompt": f'Recent hits on "{mission.title}" skew critical. Search all live transcripts from the past 4 hours for any supportive arguments, official defenses, or counter-narratives.'}})
    elif (mission.hit_count or 0) < 3:
        p4h = recent_pulses_4h if recent_pulses_4h is not None else (session.query(func.count(TranscriptPulse.id)).filter(TranscriptPulse.created_at >= utcnow() - timedelta(hours=4)).scalar() or 0)
        if p4h > 0:
            sug.append({"id": f"rescan-{mission.id}", "kind": "rescan", "label": "Scan past 4 hours of airwaves", "description": f"Check {p4h:,} already-captured transcript segments and refresh this brief.", "action_type": "rescan", "payload": {"minutes": 240}})

    if (ga := coverage.get("gap_action")) and len(sug) < 4:
        sug.append({"id": f"gap-{mission.id}", "kind": "coverage", "label": ga["label"], "description": coverage.get("gap_hint") or "Broaden active broadcast sources.", "action_type": ga["type"], "payload": ga})
    return sug[:4]


def hydrate_watches_batch(session: Session, missions: list[Mission], ingestion_running: bool, cluster_limit: int = 8, hit_limit: int = 12) -> list[dict[str, Any]]:
    if not missions:
        return []
    m_ids = [m.id for m in missions]
    baselines = compute_baseline_movements_batch(session, missions)
    hits_by_m: dict[str, list[SignalHit]] = defaultdict(list)
    rn_col = func.row_number().over(partition_by=SignalHit.mission_id, order_by=SignalHit.created_at.desc()).label("rn")
    subq = session.query(SignalHit.id, rn_col).filter(SignalHit.mission_id.in_(m_ids)).subquery()
    top_hit_ids = [r[0] for r in session.query(subq.c.id).filter(subq.c.rn <= hit_limit).all()]
    if top_hit_ids:
        for h in session.query(SignalHit).filter(SignalHit.id.in_(top_hit_ids)).order_by(SignalHit.created_at.desc()).all():
            hits_by_m[h.mission_id].append(h)
    active_snaps = sorted([s for s in get_catalog_index(session).snaps if s.is_active], key=lambda s: (not s.is_pinned_rt, -s.health_score, s.name))
    baskets = {b.id: b for b in session.query(StreamBasket).all()}
    active_global = next((b.name for b in baskets.values() if b.is_active_basket), "Custom Lineup")

    clusters_by_m: dict[str, list[SignalCluster]] = defaultdict(list)
    for cl in session.query(SignalCluster).filter(SignalCluster.mission_id.in_(m_ids)).order_by(SignalCluster.velocity_score.desc(), SignalCluster.last_seen_at.desc()).all():
        if len(clusters_by_m[cl.mission_id]) < cluster_limit:
            clusters_by_m[cl.mission_id].append(cl)

    pulses_4h = session.query(func.count(TranscriptPulse.id)).filter(TranscriptPulse.created_at >= utcnow() - timedelta(hours=4)).scalar() or 0
    out = []
    for m in missions:
        cls, hts, base = clusters_by_m[m.id], hits_by_m[m.id], baselines[m.id]
        cov = _coverage_from_context(session, m, ingestion_running, active_snaps, baskets, active_global)
        d = m.to_dict()
        d.update({
            "baseline": base, "coverage": cov,
            "surface": compute_watch_surface_summary(m, base, cls, hts),
            "suggestions": compute_mission_suggestions(session, m, base, cls, hts, cov, recent_pulses_4h=pulses_4h),
            "clusters": [c.to_dict() for c in cls], "recent_hits": [h.to_dict() for h in hts],
        })
        out.append(d)
    return out


def compute_global_discovery(session: Session, ingestion_running: bool) -> dict[str, Any]:
    recent_pulses = session.query(TranscriptPulse).filter(TranscriptPulse.created_at >= utcnow() - timedelta(hours=6)).order_by(TranscriptPulse.id.desc()).limit(120).all()
    watched = {kw.lower() for m in session.query(Mission).filter(Mission.status == "active").all() for kw in ([m.title] + (m.bm25_keywords or [])[:8]) if kw}

    phrase_c: Counter[str] = Counter()
    phrase_ch: dict[str, set[str]] = {}
    for p in recent_pulses:
        seen = {
            cand for m in _PROPER_RE.finditer(p.text_en or "")
            if len(cand := m.group(1).strip()) >= 6 and cand.lower() not in watched
            and not any(w.lower() in _GENERIC_STOP for w in cand.split())
        }
        for c in seen:
            phrase_c[c] += 1; phrase_ch.setdefault(c, set()).add(p.channel_name)

    spotted = [
        {
            "topic": ph, "mentions": cnt, "channels": sorted(phrase_ch.get(ph, set()))[:3],
            "prompt": f"Monitor live broadcast coverage, claims, and network framing around {ph}.",
            "ask_prompt": f"What are live TV channels saying right now about {ph}?",
        }
        for ph, cnt in phrase_c.most_common(12) if cnt >= 2
    ][:4]

    return {
        "ingestion_running": ingestion_running,
        "active_channels_count": sum(1 for s in get_catalog_index(session).snaps if s.is_active),
        "recent_pulses_sampled": len(recent_pulses),
        "spotted_on_air": spotted,
        "curated_ideas": [
            {"title": "Central bank rates & market stress", "subtitle": "Track rate-cut odds, bond yields, and inflation commentary across business & news TV", "action_type": "spawn_watch", "prompt": "Monitor live coverage for central bank rate decisions, bond yield spikes, recession warnings, or inflation surprises. Capture verbatim quotes, speaker roles, and market sentiment."},
            {"title": "Energy grid strain & power prices", "subtitle": "Watch regional and national stations for blackout warnings, AI data-center load, or utility spikes", "action_type": "spawn_watch", "prompt": "Watch active TV streams for discussions of electricity grid strain, utility rate hikes, data-center power demand, or outage warnings. Track framing and regional impact."},
            {"title": "What's leading the airwaves right now?", "subtitle": "Synthesize a quick executive rundown across all recently captured TV transcripts", "action_type": "prompt", "prompt": "Give me a crisp executive summary of the top stories being discussed across all captured live TV transcripts right now."},
        ],
    }
