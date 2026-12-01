from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta, timezone
import re
from typing import Any, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from ..storage.catalog import channel_matches_languages, resolve_channels_for_basket_id
from ..storage.models import (
    Channel,
    Mission,
    SignalCluster,
    SignalHit,
    StreamBasket,
    TranscriptPulse,
)


_GENERIC_STOP = {
    "the", "and", "for", "that", "this", "with", "from", "have", "will", "what", "about",
    "into", "your", "they", "their", "there", "been", "were", "said", "says", "just",
    "going", "know", "like", "people", "right", "now", "here", "more", "very", "also",
    "over", "after", "before", "would", "could", "should", "today", "news", "breaking",
    "report", "live", "watch", "president", "senator", "minister", "government", "country",
}


def compute_mission_coverage(
    session: Session,
    mission: Mission,
    ingestion_running: bool,
) -> dict[str, Any]:
    """
    Computes transparent channel coverage and actionable blind-spot hints for a Watch
    (following NN/g's context-boundary & coverage-transparency pattern).
    """
    active_channels = (
        session.query(Channel)
        .filter(Channel.is_active.is_(True))
        .order_by(Channel.is_pinned_rt.desc(), Channel.health_score.desc())
        .all()
    )
    scope = mission.channel_scope or {}
    basket_id = str(scope.get("basket_id") or "").strip() or None
    basket_name: Optional[str] = None
    basket_allowed_ids: Optional[set[str]] = None
    if basket_id:
        bsk = session.get(StreamBasket, basket_id)
        if bsk:
            basket_name = bsk.name
            basket_allowed_ids = {
                c.id for c in resolve_channels_for_basket_id(session, basket_id, limit=60)
            }

    scope_countries = {str(c).strip().upper() for c in (scope.get("countries") or []) if str(c).strip()}
    scope_ids = {str(cid).strip() for cid in (scope.get("channel_ids") or []) if str(cid).strip()}
    scope_langs = [str(l).strip().lower() for l in (scope.get("languages") or []) if str(l).strip()]
    scope_cats = {str(c).strip().lower() for c in (scope.get("categories") or []) if str(c).strip()}

    matched: list[Channel] = []
    for ch in active_channels:
        if basket_allowed_ids is not None and ch.id not in basket_allowed_ids:
            continue
        if scope_ids and ch.id not in scope_ids:
            continue
        if scope_countries and (ch.country or "").upper() not in scope_countries:
            continue
        if scope_langs and not channel_matches_languages(ch.languages, scope_langs):
            continue
        if scope_cats and not ({c.lower() for c in ch.categories} & scope_cats):
            continue
        matched.append(ch)

    countries = sorted({ch.country for ch in matched if ch.country})
    langs = sorted({l for ch in matched for l in (ch.languages or []) if l})
    categories = sorted({c for ch in matched for c in (ch.categories or []) if c})

    gap_hint: Optional[str] = None
    gap_action: Optional[dict[str, Any]] = None

    if len(active_channels) == 0:
        summary = "No TV channels armed yet"
        gap_hint = "Select a channel basket so Subcarrier knows which broadcasts to listen to."
        gap_action = {"type": "open_streams", "label": "Choose Channels"}
    elif len(matched) == 0:
        summary = f"0 of {len(active_channels)} active channels match this Watch's filters"
        gap_hint = "Your active channel lineup doesn't overlap with this Watch's country or language filter."
        gap_action = {"type": "clear_scope", "label": "Broaden Watch Scope"}
    elif not ingestion_running:
        cty_label = ", ".join(countries[:4]) + (f" +{len(countries) - 4}" if len(countries) > 4 else "")
        summary = f"{len(matched)} matching channels ready ({cty_label or 'Global'}) · Paused"
        gap_hint = f"Live listening is paused — {len(matched)} channels are armed and ready when you want live updates."
        gap_action = {"type": "start_ingestion", "label": "Start Listening"}
    else:
        cty_label = ", ".join(countries[:4]) + (f" +{len(countries) - 4}" if len(countries) > 4 else "")
        summary = f"Listening to {len(matched)} channels ({cty_label or 'Global'})"
        if len(countries) == 1 and countries[0] == "US" and not scope_countries and not basket_id:
            gap_hint = "Only US streams are currently active — international broadcasts aren't in your active bucket."
            gap_action = {
                "type": "apply_basket",
                "basket_id": "multilingual_osint",
                "pack_id": "multilingual_osint",
                "label": "Add International News",
            }

    active_global_bsk = (
        session.query(StreamBasket).filter(StreamBasket.is_active_basket.is_(True)).first()
    )

    return {
        "ingestion_running": ingestion_running,
        "basket_id": basket_id,
        "basket_name": basket_name or (active_global_bsk.name if active_global_bsk else "Custom Lineup"),
        "is_custom_bucket_bound": bool(basket_id),
        "total_active_channels": len(active_channels),
        "matching_active_channels": len(matched),
        "countries": countries,
        "languages": langs[:8],
        "categories": categories[:6],
        "channel_sample": [ch.name for ch in matched[:5]],
        "summary": summary,
        "gap_hint": gap_hint,
        "gap_action": gap_action,
    }


def compute_watch_surface_summary(
    mission: Mission,
    baseline: dict[str, Any],
    clusters: list[SignalCluster],
    recent_hits: list[SignalHit],
) -> dict[str, Any]:
    """
    Produces crisp Google-Trends-style surface metrics so Level 1 never dumps 250 words
    of prose:
      - `headline_takeaway`: single plain-English sentence (<= 28 words)
      - `net_stance_score`: survey-style [-100..+100] Net Stance Index (% supportive - % critical)
      - `stance_label`: human-readable stance balance
      - `top_angles`: up to 3 compact angle tags for table breakdown pills
    """
    poles = baseline.get("poles_1h") or {"critical": 0, "neutral": 0, "supportive": 0}
    sup = int(poles.get("supportive") or 0)
    neu = int(poles.get("neutral") or 0)
    crit = int(poles.get("critical") or 0)
    tot_poles = sup + neu + crit

    if tot_poles == 0 and recent_hits:
        for h in recent_hits:
            st = (h.stance or "").lower()
            se = (h.sentiment or "").lower()
            if st == "supportive" or se == "positive":
                sup += 1
            elif st in {"critical", "skeptical"} or se in {"negative", "alarmed"}:
                crit += 1
            else:
                neu += 1
        tot_poles = sup + neu + crit

    if tot_poles > 0:
        net_stance = int(round(100.0 * (sup - crit) / tot_poles))
        sup_pct = round(100.0 * sup / tot_poles, 1)
        neu_pct = round(100.0 * neu / tot_poles, 1)
        crit_pct = round(100.0 * crit / tot_poles, 1)
    else:
        net_stance = 0
        sup_pct = 0.0
        neu_pct = 100.0
        crit_pct = 0.0

    if tot_poles == 0:
        stance_label = "No quotes yet"
    elif net_stance <= -25:
        stance_label = f"Critical ({net_stance})"
    elif net_stance >= 25:
        stance_label = f"Supportive (+{net_stance})"
    else:
        stance_label = f"Balanced ({net_stance:+d})" if net_stance != 0 else "Balanced (0)"

    top_angles = [
        {
            "id": c.id,
            "title": c.cluster_title,
            "hit_count": c.hit_count,
            "first_channel": c.first_seen_channel_name,
            "channel_diversity": len((c.to_dict().get("unique_channels") or [])),
        }
        for c in clusters[:4]
        if c.cluster_title
    ]

    # Build a crisp, zero-jargon 1-sentence takeaway
    if clusters:
        lead = clusters[0]
        cd = lead.to_dict()
        outlets = cd.get("unique_channels") or []
        if len(outlets) >= 2:
            others = [o for o in outlets if o != lead.first_seen_channel_name]
            follow_txt = others[0] if len(others) == 1 else f"{others[0]} and {len(others) - 1} more"
            headline = (
                f"{lead.first_seen_channel_name} broke “{lead.cluster_title}”, "
                f"followed by {follow_txt} ({lead.hit_count} mentions)."
            )
        else:
            headline = (
                f"Leading angle on {lead.first_seen_channel_name}: "
                f"“{lead.cluster_title}” ({lead.hit_count} mention{'s' if lead.hit_count != 1 else ''})."
            )
    elif recent_hits:
        h0 = recent_hits[0]
        snippet = (h0.verified_quote or "").strip()
        if len(snippet) > 95:
            snippet = snippet[:92].rstrip() + "…"
        headline = f"Latest on {h0.channel_name}: “{snippet}”"
    elif mission.status != "active":
        headline = "Paused — toggle Live ON anytime to resume listening across TV streams."
    else:
        headline = "Listening for matching broadcast segments across active TV channels."

    return {
        "headline_takeaway": headline,
        "net_stance_score": net_stance,
        "stance_label": stance_label,
        "stance_breakdown_pct": {
            "supportive": sup_pct,
            "neutral": neu_pct,
            "critical": crit_pct,
            "n": tot_poles,
        },
        "top_angles": top_angles,
    }


def compute_mission_suggestions(
    session: Session,
    mission: Mission,
    baseline: dict[str, Any],
    clusters: list[SignalCluster],
    recent_hits: list[SignalHit],
    coverage: dict[str, Any],
) -> list[dict[str, Any]]:
    """
    Generates 2-4 contextual 'latent intent' discovery actions tailored to what is
    actually happening inside this Watch right now, helping users discover analytical
    moves they may not have thought to ask for.
    """
    suggestions: list[dict[str, Any]] = []

    # 1. Cross-network framing comparison when >=2 outlets covered a story cluster or the Watch
    multi_outlet_cluster = next(
        (c for c in clusters if len(c.to_dict().get("unique_channels") or []) >= 2),
        None,
    )
    if multi_outlet_cluster is not None:
        cd = multi_outlet_cluster.to_dict()
        chans = cd.get("unique_channels") or []
        ch_a, ch_b = chans[0], chans[1]
        suggestions.append(
            {
                "id": f"cmp-{multi_outlet_cluster.id}",
                "kind": "framing",
                "label": f"Compare {ch_a} vs. {ch_b}",
                "description": f'Both covered "{multi_outlet_cluster.cluster_title}" — contrast their framing and tone.',
                "action_type": "prompt",
                "payload": {
                    "prompt": (
                        f'In my Watch "{mission.title}", compare how {ch_a} and {ch_b} are framing '
                        f'"{multi_outlet_cluster.cluster_title}". Quote both sides directly and note who broke it first.'
                    )
                },
            }
        )
    else:
        distinct_hit_channels = list(dict.fromkeys(h.channel_name for h in recent_hits if h.channel_name))
        if len(distinct_hit_channels) >= 2:
            ch_a, ch_b = distinct_hit_channels[0], distinct_hit_channels[1]
            suggestions.append(
                {
                    "id": f"cmp-hits-{mission.id}",
                    "kind": "framing",
                    "label": f"Contrast {ch_a} & {ch_b}",
                    "description": "See where broadcast tone, emphasis, and cited sources diverge across networks.",
                    "action_type": "prompt",
                    "payload": {
                        "prompt": (
                            f'Compare how {ch_a} and {ch_b} are covering "{mission.title}" based on our captured quotes.'
                        )
                    },
                }
            )

    # 2. Spin off a distinct emerging sub-story or recurring entity as its own dedicated Watch
    title_low = mission.title.lower()
    spinoff_cluster = next(
        (
            c
            for c in clusters
            if c.hit_count >= 2
            and c.cluster_title
            and c.cluster_title.lower() not in title_low
        ),
        None,
    )
    if spinoff_cluster is not None:
        suggestions.append(
            {
                "id": f"spinoff-{spinoff_cluster.id}",
                "kind": "spinoff",
                "label": f'Track "{spinoff_cluster.cluster_title[:42]}" separately',
                "description": (
                    f"First spotted on {spinoff_cluster.first_seen_channel_name} ({spinoff_cluster.hit_count} mentions) "
                    "— spin off a dedicated Watch."
                ),
                "action_type": "spawn_watch",
                "payload": {
                    "title": spinoff_cluster.cluster_title[:80],
                    "objective_prompt": (
                        f"Monitor live broadcast developments, official statements, and cross-network framing regarding: "
                        f"{spinoff_cluster.cluster_title}. Capture verbatim quotes, speaker roles, and stance shifts."
                    ),
                },
            }
        )
    else:
        entity_counts: Counter[str] = Counter()
        for h in recent_hits:
            hd = h.to_dict()
            for ent in (hd.get("entities") or []):
                clean_ent = str(ent).strip()
                if len(clean_ent) >= 3 and clean_ent.lower() not in title_low:
                    entity_counts[clean_ent] += 1
        if entity_counts:
            top_entity, count = entity_counts.most_common(1)[0]
            if count >= 2:
                suggestions.append(
                    {
                        "id": f"ent-{mission.id}-{top_entity[:16]}",
                        "kind": "spinoff",
                        "label": f'Create Watch on "{top_entity}"',
                        "description": f'Named in {count} verified quotes under "{mission.title}".',
                        "action_type": "spawn_watch",
                        "payload": {
                            "title": f"{top_entity} broadcast watch",
                            "objective_prompt": (
                                f"Track all live broadcast coverage, claims, and reactions involving {top_entity}, "
                                f"including how different networks frame its role."
                            ),
                        },
                    }
                )

    # 3. Tone skew / counter-narrative check OR historical rescan if sparse
    poles = baseline.get("poles_1h") or {}
    hits_1h = int(baseline.get("hits_1h") or 0)
    crit_pct = float(baseline.get("critical_pct_1h") or 0.0)
    if hits_1h >= 3 and (crit_pct >= 65.0 or int(poles.get("supportive") or 0) == 0):
        suggestions.append(
            {
                "id": f"counter-{mission.id}",
                "kind": "counterpoint",
                "label": "Search for opposing viewpoints",
                "description": f"Recent mentions lean {int(round(crit_pct))}% critical/skeptical — check all transcripts for supportive or alternative arguments.",
                "action_type": "prompt",
                "payload": {
                    "prompt": (
                        f'Recent hits on "{mission.title}" skew critical. Search all live transcripts from the past 4 hours '
                        f"for any supportive arguments, official defenses, or counter-narratives."
                    )
                },
            }
        )
    elif (mission.hit_count or 0) < 3:
        recent_pulses_4h = (
            session.query(func.count(TranscriptPulse.id))
            .filter(TranscriptPulse.created_at >= datetime.now(timezone.utc) - timedelta(hours=4))
            .scalar()
            or 0
        )
        if recent_pulses_4h > 0:
            suggestions.append(
                {
                    "id": f"rescan-{mission.id}",
                    "kind": "rescan",
                    "label": "Scan past 4 hours of airwaves",
                    "description": f"Check {recent_pulses_4h:,} already-captured transcript segments and refresh this brief.",
                    "action_type": "rescan",
                    "payload": {"minutes": 240},
                }
            )

    # 4. Coverage blind-spot action if present
    gap_action = coverage.get("gap_action")
    if gap_action and len(suggestions) < 4:
        suggestions.append(
            {
                "id": f"gap-{mission.id}",
                "kind": "coverage",
                "label": gap_action["label"],
                "description": coverage.get("gap_hint") or "Broaden active broadcast sources.",
                "action_type": gap_action["type"],
                "payload": gap_action,
            }
        )

    return suggestions[:4]


def compute_global_discovery(session: Session, ingestion_running: bool) -> dict[str, Any]:
    """
    Surfaces ambient 'Spotted on Air' topics from recent transcripts plus curated starter
    Watches so users immediately see things happening on live TV they might want to explore.
    """
    since = datetime.now(timezone.utc) - timedelta(hours=6)
    recent_pulses = (
        session.query(TranscriptPulse)
        .filter(TranscriptPulse.created_at >= since)
        .order_by(TranscriptPulse.id.desc())
        .limit(120)
        .all()
    )
    active_missions = session.query(Mission).filter(Mission.status == "active").all()
    watched_terms = {
        kw.lower()
        for m in active_missions
        for kw in ([m.title] + (m.bm25_keywords or [])[:8])
        if kw
    }

    # Extract capitalized multi-word proper noun phrases from recent English transcripts
    phrase_counter: Counter[str] = Counter()
    phrase_channels: dict[str, set[str]] = {}
    proper_re = re.compile(r"\b([A-Z][a-zA-Z0-9\-]+(?:\s+[A-Z][a-zA-Z0-9\-]+){1,2})\b")

    for p in recent_pulses:
        txt = p.text_en or ""
        seen_in_pulse: set[str] = set()
        for match in proper_re.finditer(txt):
            cand = match.group(1).strip()
            words = cand.split()
            if any(w.lower() in _GENERIC_STOP for w in words):
                continue
            if len(cand) < 6 or cand.lower() in watched_terms:
                continue
            seen_in_pulse.add(cand)
        for cand in seen_in_pulse:
            phrase_counter[cand] += 1
            phrase_channels.setdefault(cand, set()).add(p.channel_name)

    spotted_on_air: list[dict[str, Any]] = []
    for phrase, count in phrase_counter.most_common(12):
        chans = sorted(phrase_channels.get(phrase, set()))
        if count >= 2:
            spotted_on_air.append(
                {
                    "topic": phrase,
                    "mentions": count,
                    "channels": chans[:3],
                    "prompt": f"Monitor live broadcast coverage, claims, and network framing around {phrase}.",
                    "ask_prompt": f"What are live TV channels saying right now about {phrase}?",
                }
            )
        if len(spotted_on_air) >= 4:
            break

    active_channels_count = session.query(func.count(Channel.id)).filter(Channel.is_active.is_(True)).scalar() or 0

    curated_ideas = [
        {
            "title": "Central bank rates & market stress",
            "subtitle": "Track rate-cut odds, bond yields, and inflation commentary across business & news TV",
            "action_type": "spawn_watch",
            "prompt": (
                "Monitor live coverage for central bank rate decisions, bond yield spikes, recession warnings, "
                "or inflation surprises. Capture verbatim quotes, speaker roles, and market sentiment."
            ),
        },
        {
            "title": "Energy grid strain & power prices",
            "subtitle": "Watch regional and national stations for blackout warnings, AI data-center load, or utility spikes",
            "action_type": "spawn_watch",
            "prompt": (
                "Watch active TV streams for discussions of electricity grid strain, utility rate hikes, "
                "data-center power demand, or outage warnings. Track framing and regional impact."
            ),
        },
        {
            "title": "What's leading the airwaves right now?",
            "subtitle": "Synthesize a quick executive rundown across all recently captured TV transcripts",
            "action_type": "prompt",
            "prompt": "Give me a crisp executive summary of the top stories being discussed across all captured live TV transcripts right now.",
        },
    ]

    return {
        "ingestion_running": ingestion_running,
        "active_channels_count": int(active_channels_count),
        "recent_pulses_sampled": len(recent_pulses),
        "spotted_on_air": spotted_on_air,
        "curated_ideas": curated_ideas,
    }
