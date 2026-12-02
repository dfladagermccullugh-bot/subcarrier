from __future__ import annotations

import csv
import io
import json
from datetime import timedelta
from typing import Any, Optional

import pyarrow as pa
import pyarrow.parquet as pq
from sqlalchemy.orm import Session

from ..core.invariants import valence_from_hit
from ..storage.catalog import get_catalog_index
from ..storage.models import Mission, SignalCluster, SignalHit, as_utc, utcnow

_PANEL_COLS = (
    ("timestamp_utc", pa.string()), ("bucket_minutes", pa.int32()), ("series_id", pa.string()),
    ("series_label", pa.string()), ("series_kind", pa.string()), ("basket_scope", pa.string()),
    ("country_scope", pa.string()), ("language_scope", pa.string()), ("segments_denominator_n", pa.int64()),
    ("matched_hits_k", pa.int64()), ("airtime_share_pct", pa.float64()), ("index_0_100", pa.int32()),
    ("stance_supportive_n", pa.int64()), ("stance_neutral_n", pa.int64()), ("stance_critical_n", pa.int64()),
    ("net_stance_score", pa.int32()),
)
_UTTERANCE_COLS = (
    ("hit_id", pa.int64()), ("pulse_id", pa.int64()), ("timestamp_utc", pa.string()),
    ("watch_id", pa.string()), ("watch_title", pa.string()), ("channel_id", pa.string()),
    ("channel_name", pa.string()), ("country_iso", pa.string()), ("source_tier", pa.string()),
    ("lang_src", pa.string()), ("relevance_score", pa.float64()), ("severity", pa.string()),
    ("sentiment_5class", pa.string()), ("stance_4class", pa.string()), ("net_valence", pa.int32()),
    ("entities_pipe", pa.string()), ("verified_quote_en", pa.string()), ("quote_src", pa.string()),
    ("why_relevant", pa.string()), ("cluster_id", pa.string()), ("cluster_title", pa.string()),
    ("first_seen_channel", pa.string()), ("first_mover_lag_sec", pa.float64()), ("audio_url", pa.string()),
)


def _encode(rows: list[dict[str, Any]], col_spec: tuple[tuple[str, pa.DataType], ...], prefix: str, fmt: str) -> tuple[bytes, str, str]:
    f = fmt.strip().lower()
    stamp = utcnow().strftime("%Y%m%d_%H%M%S")
    if f == "parquet":
        buf = io.BytesIO()
        pq.write_table(pa.Table.from_pylist(rows, schema=pa.schema(list(col_spec))), buf, compression="snappy")
        return buf.getvalue(), "application/vnd.apache.parquet", f"{prefix}_{stamp}.parquet"
    if f in {"ndjson", "jsonl"}:
        return ("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + ("\n" if rows else "")).encode("utf-8"), "application/x-ndjson; charset=utf-8", f"{prefix}_{stamp}.ndjson"
    sbuf = io.StringIO()
    w = csv.DictWriter(sbuf, fieldnames=[c[0] for c in col_spec], lineterminator="\n")
    w.writeheader(); w.writerows(rows)
    return sbuf.getvalue().encode("utf-8"), "text/csv; charset=utf-8", f"{prefix}_{stamp}.csv"


def serialize_panel_export(comparison: dict[str, Any], fmt: str = "csv") -> tuple[bytes, str, str]:
    b_min = int(comparison.get("bucket_minutes") or 60)
    sc = comparison.get("scope") or {}
    cty, lng, bsk = ",".join(sc.get("countries") or []) or "ALL", ",".join(sc.get("languages") or []) or "ALL", str(sc.get("basket_id") or "default")
    rows = [
        {
            "timestamp_utc": str(pt["bucket_utc"]), "bucket_minutes": b_min, "series_id": str(s["id"]),
            "series_label": str(s["label"]), "series_kind": str(s["kind"]), "basket_scope": bsk,
            "country_scope": cty, "language_scope": lng, "segments_denominator_n": int(pt["segments_n"]),
            "matched_hits_k": int(pt["hits_k"]), "airtime_share_pct": float(pt["airtime_share_pct"]),
            "index_0_100": int(pt["index_0_100"]), "stance_supportive_n": int(pt["supportive_n"]),
            "stance_neutral_n": int(pt["neutral_n"]), "stance_critical_n": int(pt["critical_n"]),
            "net_stance_score": int(pt["net_stance_score"]),
        }
        for s in (comparison.get("series") or []) for pt in (s.get("timeline") or [])
    ]
    return _encode(rows, _PANEL_COLS, "subcarrier_panel", fmt)


def serialize_utterances_export(session: Session, *, mission_ids: Optional[list[str]] = None, hours_back: int = 168, fmt: str = "csv", limit: int = 5000) -> tuple[bytes, str, str]:
    q = session.query(SignalHit).filter(SignalHit.created_at >= utcnow() - timedelta(hours=max(1, min(2160, hours_back))))
    if mission_ids:
        q = q.filter(SignalHit.mission_id.in_(mission_ids))
    hits = q.order_by(SignalHit.created_at.desc()).limit(max(1, min(20000, limit))).all()
    m_ids, c_ids = {h.mission_id for h in hits if h.mission_id}, {h.cluster_id for h in hits if h.cluster_id}
    m_map = {m.id: m.title for m in session.query(Mission).filter(Mission.id.in_(m_ids)).all()} if m_ids else {}
    c_map = {c.id: c for c in session.query(SignalCluster).filter(SignalCluster.id.in_(c_ids)).all()} if c_ids else {}
    cat_by_id = get_catalog_index(session).by_id

    rows: list[dict[str, Any]] = []
    for h in hits:
        cl = c_map.get(h.cluster_id) if h.cluster_id else None
        rows.append({
            "hit_id": int(h.id), "pulse_id": int(h.pulse_id), "timestamp_utc": h.broadcast_at.isoformat(),
            "watch_id": h.mission_id, "watch_title": m_map.get(h.mission_id, h.mission_id),
            "channel_id": h.channel_id, "channel_name": h.channel_name, "country_iso": h.country or "GL",
            "source_tier": cat_by_id[h.channel_id].source_tier if h.channel_id in cat_by_id else "general",
            "lang_src": h.lang_src or "en", "relevance_score": float(round(h.relevance_score or 0.0, 4)),
            "severity": h.severity or "medium", "sentiment_5class": h.sentiment or "neutral",
            "stance_4class": h.stance or "neutral_reporting", "net_valence": valence_from_hit(h.sentiment, h.stance),
            "entities_pipe": "|".join(str(x) for x in h.entities), "verified_quote_en": h.verified_quote or "",
            "quote_src": h.quote_src or "", "why_relevant": h.why_relevant or "",
            "cluster_id": h.cluster_id or "", "cluster_title": cl.cluster_title if cl else "",
            "first_seen_channel": cl.first_seen_channel_name if cl else h.channel_name,
            "first_mover_lag_sec": round(max(0.0, (h.broadcast_at - as_utc(cl.first_seen_at)).total_seconds()), 1) if (cl and cl.first_seen_at) else 0.0,
            "audio_url": f"/clips/{h.audio_clip_relpath}" if h.audio_clip_relpath else "",
        })
    return _encode(rows, _UTTERANCE_COLS, "subcarrier_utterances", fmt)


def build_codebook_payload(base_url: str, sample_query: str = "") -> dict[str, Any]:
    root = base_url.rstrip("/")
    p_url = f"{root}/api/exports/panel?format=parquet&hours_back=24{f'&q={sample_query}' if sample_query else ''}"
    u_url = f"{root}/api/exports/utterances?format=parquet&hours_back=168"
    return {
        "standard": "Subcarrier Broadcast Intelligence Research Codebook v2.1 (DDI-Lite / Tidy Panel)",
        "generated_at_utc": utcnow().isoformat(),
        "methodology": {
            "unit_of_ingestion": "Voice-Activity-Detected (Silero VAD) live television speech chunks (~8-16s, 1.5s seam overlap).",
            "denominator_control": "`segments_denominator_n` records total captured speech chunks across the active channel scope in each time bucket, ensuring `airtime_share_pct = 100 * matched_hits_k / segments_denominator_n` is invariant to stream pool size changes.",
            "index_0_100": "Peak-normalized relative attention index (100 = highest observed airtime_share_pct across compared series in window).",
            "net_stance_score": "Survey-style bounded balance index [-100, +100] = round(100 * (supportive_n - critical_n) / total_coded_n).",
            "quote_verification": "Every utterance passed Gate-1 hybrid BM25+vector recall and Gate-2 strict-schema triage with verbatim substring grounding.",
        },
        "datasets": {
            "panel": {
                "formats": ["parquet", "csv", "ndjson"], "primary_key": ["timestamp_utc", "series_id"],
                "variables": {
                    "timestamp_utc": "ISO-8601 UTC start of time bucket", "bucket_minutes": "Aggregation bucket in minutes",
                    "series_id": "Watch ID or ad-hoc term", "segments_denominator_n": "Total speech chunks in scope (N)",
                    "matched_hits_k": "Verified matching utterances (k)", "airtime_share_pct": "100 * k / N",
                    "index_0_100": "Peak-normalized 0..100 index", "net_stance_score": "Net framing balance [-100..+100]",
                },
            },
            "utterances": {
                "formats": ["parquet", "csv", "ndjson"], "primary_key": ["hit_id"],
                "variables": {
                    "timestamp_utc": "ISO-8601 UTC broadcast capture timestamp", "country_iso": "ISO-3166-1 alpha-2 country",
                    "lang_src": "Detected spoken language code", "sentiment_5class": "positive | neutral | mixed | negative | alarmed",
                    "stance_4class": "supportive | neutral_reporting | skeptical | critical",
                    "net_valence": "+1 supportive, 0 neutral, -1 critical", "first_mover_lag_sec": "Seconds elapsed after breaking channel",
                },
            },
        },
        "code_snippets": {
            "python_polars": f'import polars as pl\npanel = pl.read_parquet("{p_url}")\nquotes = pl.read_parquet("{u_url}")\nprint(panel.head())',
            "python_pandas": f'import pandas as pd\npanel = pd.read_parquet("{p_url}")\nquotes = pd.read_parquet("{u_url}")',
            "r_tidyverse_quanteda": f'library(arrow)\nlibrary(dplyr)\npanel <- read_parquet("{p_url}")\nquotes <- read_parquet("{u_url}")',
            "duckdb_sql": f"SELECT series_label, AVG(airtime_share_pct) AS mean_share, AVG(net_stance_score) AS mean_stance\nFROM read_parquet('{p_url}')\nGROUP BY series_label;",
        },
    }
