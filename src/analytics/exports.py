from __future__ import annotations

import csv
from datetime import datetime, timedelta, timezone
import io
import json
from typing import Any, Optional

import pyarrow as pa
import pyarrow.parquet as pq
from sqlalchemy.orm import Session

from ..storage.models import Channel, Mission, SignalCluster, SignalHit


def _iso_utc(dt: Optional[datetime]) -> str:
    if dt is None:
        return ""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc).isoformat()
    return dt.astimezone(timezone.utc).isoformat()


def _valence_from_hit(sentiment: str, stance: str) -> int:
    st = (stance or "").lower()
    se = (sentiment or "").lower()
    if st == "supportive" or se == "positive":
        return 1
    if st in {"critical", "skeptical"} or se in {"negative", "alarmed"}:
        return -1
    return 0


def serialize_panel_export(
    comparison: dict[str, Any],
    fmt: str = "csv",
) -> tuple[bytes, str, str]:
    """
    Serializes a synchronized multi-series Explore/Watch comparison into a research-grade
    econometric panel dataset (`parquet`, `csv`, or `ndjson`).
    Each row = (bucket_utc x series_id), carrying explicit denominator `segments_denominator_n`
    so econometric / R / Python models can control for active-channel count shifts.
    """
    rows: list[dict[str, Any]] = []
    bucket_min = int(comparison.get("bucket_minutes") or 60)
    scope = comparison.get("scope") or {}
    cty_filter = ",".join(scope.get("countries") or []) or "ALL"
    lang_filter = ",".join(scope.get("languages") or []) or "ALL"
    bsk_id = str(scope.get("basket_id") or "default")

    for s in comparison.get("series") or []:
        sid = str(s["id"])
        slabel = str(s["label"])
        skind = str(s["kind"])
        for pt in s.get("timeline") or []:
            rows.append(
                {
                    "timestamp_utc": str(pt["bucket_utc"]),
                    "bucket_minutes": bucket_min,
                    "series_id": sid,
                    "series_label": slabel,
                    "series_kind": skind,
                    "basket_scope": bsk_id,
                    "country_scope": cty_filter,
                    "language_scope": lang_filter,
                    "segments_denominator_n": int(pt["segments_n"]),
                    "matched_hits_k": int(pt["hits_k"]),
                    "airtime_share_pct": float(pt["airtime_share_pct"]),
                    "index_0_100": int(pt["index_0_100"]),
                    "stance_supportive_n": int(pt["supportive_n"]),
                    "stance_neutral_n": int(pt["neutral_n"]),
                    "stance_critical_n": int(pt["critical_n"]),
                    "net_stance_score": int(pt["net_stance_score"]),
                }
            )

    fmt_clean = fmt.strip().lower()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")

    if fmt_clean == "parquet":
        schema = pa.schema(
            [
                ("timestamp_utc", pa.string()),
                ("bucket_minutes", pa.int32()),
                ("series_id", pa.string()),
                ("series_label", pa.string()),
                ("series_kind", pa.string()),
                ("basket_scope", pa.string()),
                ("country_scope", pa.string()),
                ("language_scope", pa.string()),
                ("segments_denominator_n", pa.int64()),
                ("matched_hits_k", pa.int64()),
                ("airtime_share_pct", pa.float64()),
                ("index_0_100", pa.int32()),
                ("stance_supportive_n", pa.int64()),
                ("stance_neutral_n", pa.int64()),
                ("stance_critical_n", pa.int64()),
                ("net_stance_score", pa.int32()),
            ]
        )
        table = pa.Table.from_pylist(rows, schema=schema)
        buf = io.BytesIO()
        pq.write_table(table, buf, compression="snappy")
        return (
            buf.getvalue(),
            "application/vnd.apache.parquet",
            f"subcarrier_panel_{stamp}.parquet",
        )

    if fmt_clean in {"ndjson", "jsonl"}:
        lines = "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + ("\n" if rows else "")
        return (
            lines.encode("utf-8"),
            "application/x-ndjson; charset=utf-8",
            f"subcarrier_panel_{stamp}.ndjson",
        )

    fieldnames = [
        "timestamp_utc",
        "bucket_minutes",
        "series_id",
        "series_label",
        "series_kind",
        "basket_scope",
        "country_scope",
        "language_scope",
        "segments_denominator_n",
        "matched_hits_k",
        "airtime_share_pct",
        "index_0_100",
        "stance_supportive_n",
        "stance_neutral_n",
        "stance_critical_n",
        "net_stance_score",
    ]
    sbuf = io.StringIO()
    writer = csv.DictWriter(sbuf, fieldnames=fieldnames, lineterminator="\n")
    writer.writeheader()
    for r in rows:
        writer.writerow(r)
    return (
        sbuf.getvalue().encode("utf-8"),
        "text/csv; charset=utf-8",
        f"subcarrier_panel_{stamp}.csv",
    )


def serialize_utterances_export(
    session: Session,
    *,
    mission_ids: Optional[list[str]] = None,
    hours_back: int = 168,
    fmt: str = "csv",
    limit: int = 5000,
) -> tuple[bytes, str, str]:
    """
    Exports utterance-level verified broadcast quotes for NLP, sentiment software,
    qualitative coding (MAXQDA/NVivo/Qualtrics), R (`quanteda`/`tidyverse`), and Python (`polars`/`pandas`).
    Includes `first_mover_lag_sec` measuring broadcast propagation delay from the breaking channel.
    """
    since = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=max(1, min(2160, hours_back)))
    q = session.query(SignalHit).filter(SignalHit.created_at >= since)
    if mission_ids:
        q = q.filter(SignalHit.mission_id.in_(mission_ids))
    hit_rows = q.order_by(SignalHit.created_at.desc()).limit(max(1, min(20000, limit))).all()

    missions_map = {m.id: m.title for m in session.query(Mission).all()}
    channels_map = {c.id: (c.source_tier or "general") for c in session.query(Channel).all()}
    clusters_map = {c.id: c for c in session.query(SignalCluster).all()}

    rows: list[dict[str, Any]] = []
    for h in hit_rows:
        hd = h.to_dict()
        cl = clusters_map.get(h.cluster_id) if h.cluster_id else None
        lag_sec: Optional[float] = None
        if cl and cl.first_seen_at and h.created_at:
            t0 = cl.first_seen_at.replace(tzinfo=None) if cl.first_seen_at.tzinfo else cl.first_seen_at
            th = h.created_at.replace(tzinfo=None) if h.created_at.tzinfo else h.created_at
            lag_sec = round(max(0.0, (th - t0).total_seconds()), 1)

        rows.append(
            {
                "hit_id": int(h.id),
                "pulse_id": int(h.pulse_id),
                "timestamp_utc": _iso_utc(h.created_at),
                "watch_id": h.mission_id,
                "watch_title": missions_map.get(h.mission_id, h.mission_id),
                "channel_id": h.channel_id,
                "channel_name": h.channel_name,
                "country_iso": h.country or "GL",
                "source_tier": channels_map.get(h.channel_id, "general"),
                "lang_src": h.lang_src or "en",
                "relevance_score": float(round(h.relevance_score or 0.0, 4)),
                "severity": h.severity or "medium",
                "sentiment_5class": h.sentiment or "neutral",
                "stance_4class": h.stance or "neutral_reporting",
                "net_valence": _valence_from_hit(h.sentiment, h.stance),
                "entities_pipe": "|".join(str(x) for x in (hd.get("entities") or [])),
                "verified_quote_en": h.verified_quote or "",
                "quote_src": h.quote_src or "",
                "why_relevant": h.why_relevant or "",
                "cluster_id": h.cluster_id or "",
                "cluster_title": cl.cluster_title if cl else "",
                "first_seen_channel": cl.first_seen_channel_name if cl else h.channel_name,
                "first_mover_lag_sec": lag_sec if lag_sec is not None else 0.0,
                "audio_url": hd.get("audio_url") or "",
            }
        )

    fmt_clean = fmt.strip().lower()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")

    if fmt_clean == "parquet":
        schema = pa.schema(
            [
                ("hit_id", pa.int64()),
                ("pulse_id", pa.int64()),
                ("timestamp_utc", pa.string()),
                ("watch_id", pa.string()),
                ("watch_title", pa.string()),
                ("channel_id", pa.string()),
                ("channel_name", pa.string()),
                ("country_iso", pa.string()),
                ("source_tier", pa.string()),
                ("lang_src", pa.string()),
                ("relevance_score", pa.float64()),
                ("severity", pa.string()),
                ("sentiment_5class", pa.string()),
                ("stance_4class", pa.string()),
                ("net_valence", pa.int32()),
                ("entities_pipe", pa.string()),
                ("verified_quote_en", pa.string()),
                ("quote_src", pa.string()),
                ("why_relevant", pa.string()),
                ("cluster_id", pa.string()),
                ("cluster_title", pa.string()),
                ("first_seen_channel", pa.string()),
                ("first_mover_lag_sec", pa.float64()),
                ("audio_url", pa.string()),
            ]
        )
        table = pa.Table.from_pylist(rows, schema=schema)
        buf = io.BytesIO()
        pq.write_table(table, buf, compression="snappy")
        return (
            buf.getvalue(),
            "application/vnd.apache.parquet",
            f"subcarrier_utterances_{stamp}.parquet",
        )

    if fmt_clean in {"ndjson", "jsonl"}:
        lines = "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + ("\n" if rows else "")
        return (
            lines.encode("utf-8"),
            "application/x-ndjson; charset=utf-8",
            f"subcarrier_utterances_{stamp}.ndjson",
        )

    fieldnames = [
        "hit_id",
        "pulse_id",
        "timestamp_utc",
        "watch_id",
        "watch_title",
        "channel_id",
        "channel_name",
        "country_iso",
        "source_tier",
        "lang_src",
        "relevance_score",
        "severity",
        "sentiment_5class",
        "stance_4class",
        "net_valence",
        "entities_pipe",
        "verified_quote_en",
        "quote_src",
        "why_relevant",
        "cluster_id",
        "cluster_title",
        "first_seen_channel",
        "first_mover_lag_sec",
        "audio_url",
    ]
    sbuf = io.StringIO()
    writer = csv.DictWriter(sbuf, fieldnames=fieldnames, lineterminator="\n")
    writer.writeheader()
    for r in rows:
        writer.writerow(r)
    return (
        sbuf.getvalue().encode("utf-8"),
        "text/csv; charset=utf-8",
        f"subcarrier_utterances_{stamp}.csv",
    )


def build_codebook_payload(base_url: str, sample_query: str = "") -> dict[str, Any]:
    q_param = f"&q={sample_query}" if sample_query else ""
    panel_parquet_url = f"{base_url.rstrip('/')}/api/exports/panel?format=parquet&hours_back=24{q_param}"
    utterances_parquet_url = f"{base_url.rstrip('/')}/api/exports/utterances?format=parquet&hours_back=168"

    return {
        "standard": "Subcarrier Broadcast Intelligence Research Codebook v2.1 (DDI-Lite / Tidy Panel)",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "methodology": {
            "unit_of_ingestion": "Voice-Activity-Detected (Silero VAD) live television speech chunks (~8-16s, 1.5s seam overlap).",
            "denominator_control": (
                "`segments_denominator_n` records total captured speech chunks across the active channel scope in each time bucket, "
                "ensuring `airtime_share_pct = 100 * matched_hits_k / segments_denominator_n` is invariant to stream pool size changes."
            ),
            "index_0_100": "Peak-normalized relative attention index (100 = highest observed airtime_share_pct across compared series in window, matching Google Trends scaling).",
            "net_stance_score": "Survey-style bounded balance index [-100, +100] = round(100 * (supportive_n - critical_n) / total_coded_n).",
            "quote_verification": "Every utterance in `utterances` passed Gate-1 hybrid BM25+vector recall and Gate-2 strict-schema triage with verbatim substring grounding.",
        },
        "datasets": {
            "panel": {
                "formats": ["parquet", "csv", "ndjson"],
                "primary_key": ["timestamp_utc", "series_id"],
                "variables": {
                    "timestamp_utc": "ISO-8601 UTC start of time bucket",
                    "bucket_minutes": "Duration of aggregation bucket in minutes (5, 15, 60, or 360)",
                    "series_id": "Watch ID (`msn-...`) or ad-hoc term (`term:...`)",
                    "segments_denominator_n": "Total speech chunks transcribed in scope during bucket (N)",
                    "matched_hits_k": "Verified matching broadcast utterances in bucket (k)",
                    "airtime_share_pct": "Percentage of monitored airtime (`100 * k / N`)",
                    "index_0_100": "Peak-normalized Google-Trends-style relative index (`0..100`)",
                    "net_stance_score": "Net framing balance (`-100` all critical .. `+100` all supportive)",
                },
            },
            "utterances": {
                "formats": ["parquet", "csv", "ndjson"],
                "primary_key": ["hit_id"],
                "variables": {
                    "timestamp_utc": "ISO-8601 UTC broadcast capture timestamp",
                    "country_iso": "ISO-3166-1 alpha-2 broadcast origin country",
                    "lang_src": "Detected spoken language code prior to neural translation",
                    "sentiment_5class": "Categorical: positive | neutral | mixed | negative | alarmed",
                    "stance_4class": "Categorical: supportive | neutral_reporting | skeptical | critical",
                    "net_valence": "Ordinal score: +1 (supportive/positive), 0 (neutral/mixed), -1 (critical/skeptical/negative)",
                    "first_mover_lag_sec": "Seconds elapsed after `first_seen_channel` broke the story cluster",
                },
            },
        },
        "code_snippets": {
            "python_polars": (
                f'import polars as pl\n'
                f'panel = pl.read_parquet("{panel_parquet_url}")\n'
                f'quotes = pl.read_parquet("{utterances_parquet_url}")\n'
                f'print(panel.head())'
            ),
            "python_pandas": (
                f'import pandas as pd\n'
                f'panel = pd.read_parquet("{panel_parquet_url}")\n'
                f'quotes = pd.read_parquet("{utterances_parquet_url}")'
            ),
            "r_tidyverse_quanteda": (
                f'library(arrow)\nlibrary(dplyr)\n'
                f'panel <- read_parquet("{panel_parquet_url}")\n'
                f'quotes <- read_parquet("{utterances_parquet_url}")'
            ),
            "duckdb_sql": (
                f"SELECT series_label, AVG(airtime_share_pct) AS mean_share, AVG(net_stance_score) AS mean_stance\n"
                f"FROM read_parquet('{panel_parquet_url}')\n"
                f"GROUP BY series_label;"
            ),
        },
    }
