from __future__ import annotations

import hashlib
import re
from datetime import datetime, timedelta, timezone
from typing import Optional

import numpy as np
from sqlalchemy import text as sql_text
from sqlalchemy.orm import Session

from .models import TranscriptPulse

_FTS_TOKEN_RE = re.compile(r"[0-9A-Za-z\u00C0-\u024F\u0400-\u04FF\u0600-\u06FF\u4E00-\u9FFF]{2,}")

_FTS_STOPWORDS: frozenset[str] = frozenset(
    {
        "the", "and", "for", "with", "from", "that", "this", "into", "over", "under",
        "about", "between", "amid", "after", "before", "of", "in", "on", "to", "at",
        "by", "or", "as", "is", "are", "was", "were", "be", "been", "has", "have",
        "had", "its", "our", "their", "his", "her", "will", "would", "all", "any",
    }
)

_WEAK_ANCHOR_MODIFIERS: frozenset[str] = frozenset(
    {
        "advanced", "domestic", "global", "foreign", "national", "local", "state",
        "federal", "public", "private", "major", "recent", "current", "ongoing",
        "potential", "proposed", "related", "linked", "based", "new",
        "rules", "rule", "policy", "policies", "update", "updates", "watch",
        "report", "reports", "news", "market", "markets", "sales", "response",
        "impact", "issue", "issues", "case", "cases", "firm", "firms", "company",
        "companies", "production", "manufacturing", "equipment", "restrictions",
        "restriction", "probe", "enforcement", "licensing",
    }
)


def _fts_near_token(tok: str) -> str:
    """
    Formats a safe FTS5 token or conservative root prefix (for >=6-char Latin words)
    so singular/plural/gerund inflections ('export'/'exports'/'exporting', 'tariff'/'tariffs')
    match inside FTS5 `NEAR(...)` clauses without short-word false positives.
    """
    low = tok.lower()
    if re.fullmatch(r"[a-z]{6,}", low):
        if low.endswith("ing") and len(low) >= 8:
            low = low[:-3]
        elif low.endswith("ies") and len(low) >= 7:
            low = low[:-3] + "y"
        elif low.endswith("es") and len(low) >= 7:
            low = low[:-2]
        elif low.endswith("s") and not low.endswith("ss") and len(low) >= 6:
            low = low[:-1]
        return f'"{low}"*'
    return f'"{tok}"'


def pack_vectors(arr: np.ndarray) -> bytes:
    a = np.asarray(arr, dtype=np.float32)
    if a.ndim == 1:
        a = a.reshape(1, -1)
    norms = np.linalg.norm(a, axis=1, keepdims=True)
    norms = np.where(norms == 0, 1.0, norms)
    a = a / norms
    shape_header = np.array(a.shape, dtype=np.int32).tobytes()
    return shape_header + a.tobytes()


def unpack_vectors(blob: Optional[bytes]) -> Optional[np.ndarray]:
    if not blob or len(blob) < 8:
        return None
    rows, cols = np.frombuffer(blob[:8], dtype=np.int32)
    if rows <= 0 or cols <= 0:
        return None
    expected_bytes = 8 + int(rows) * int(cols) * 4
    if len(blob) != expected_bytes:
        return None
    return np.frombuffer(blob[8:], dtype=np.float32).reshape((int(rows), int(cols)))


def local_hash_embedding(text: str, dim: int = 1024) -> np.ndarray:
    """Fast deterministic fallback vector (character + word n-gram feature hashing) when API embeddings are offline."""
    vec = np.zeros(dim, dtype=np.float32)
    cleaned = text.lower().strip()
    if not cleaned:
        return vec
    tokens = _FTS_TOKEN_RE.findall(cleaned)
    features: list[str] = list(tokens)
    for i in range(len(tokens) - 1):
        features.append(f"{tokens[i]}_{tokens[i + 1]}")
    for tok in tokens:
        if len(tok) >= 4:
            for j in range(len(tok) - 2):
                features.append(f"#{tok[j : j + 3]}")

    for feat in features:
        digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
        h = int.from_bytes(digest, "little")
        idx = h % dim
        sign = 1.0 if ((h >> 32) & 1) == 0 else -1.0
        vec[idx] += sign

    norm = float(np.linalg.norm(vec))
    if norm > 0:
        vec /= norm
    return vec


def cosine_similarity_max(vec_blob: Optional[bytes], exemplars_blob: Optional[bytes]) -> float:
    v = unpack_vectors(vec_blob)
    ex = unpack_vectors(exemplars_blob)
    if v is None or ex is None:
        return 0.0
    if v.shape[1] != ex.shape[1]:
        return 0.0
    sims = ex @ v[0]
    return float(np.max(sims)) if sims.size > 0 else 0.0


def build_fts5_or_query(terms: list[str]) -> str:
    """
    Compiles mission lexical anchors or search terms into a proximity-aware SQLite FTS5 query:
    - 1 content token  -> morphological prefix/exact token
    - 2 content tokens -> tight proximity `NEAR(t1 t2, 4)`
    - 3+ content tokens -> sliding 3-token `NEAR(..., 15)` windows + strong-domain 2-token `NEAR(..., 10)` pairs
      so natural spoken broadcast phrasing matches without requiring rigid 5-word contiguous order.
    """
    cleaned_clauses: list[str] = []
    for raw in terms:
        all_toks = _FTS_TOKEN_RE.findall(raw)
        if not all_toks:
            continue
        toks = [t for t in all_toks if t.lower() not in _FTS_STOPWORDS]
        if not toks:
            toks = all_toks

        if len(toks) == 1:
            cleaned_clauses.append(_fts_near_token(toks[0]))
        elif len(toks) == 2:
            cleaned_clauses.append(f"NEAR({_fts_near_token(toks[0])} {_fts_near_token(toks[1])}, 4)")
        else:
            for i in range(len(toks) - 2):
                tri = toks[i : i + 3]
                cleaned_clauses.append(f"NEAR({' '.join(_fts_near_token(x) for x in tri)}, 15)")
            strong = [t for t in toks if t.lower() not in _WEAK_ANCHOR_MODIFIERS]
            if len(strong) >= 2:
                for i in range(len(strong) - 1):
                    cleaned_clauses.append(
                        f"NEAR({_fts_near_token(strong[i])} {_fts_near_token(strong[i + 1])}, 10)"
                    )
    return " OR ".join(dict.fromkeys(cleaned_clauses))


def cross_seam_lexical_match(prev_text: str, focus_text: str, terms: list[str]) -> bool:
    """
    GDELT-style cross-boundary lexical check: catches multi-word phrases split across two
    consecutive 13s chunks (requiring at least one strong token inside `focus_text`).
    """
    if not prev_text or not focus_text or not terms:
        return False
    focus_low = focus_text.lower()
    seam_window = f"{prev_text[-240:]} {focus_text[:280]}".lower()
    seam_tokens = set(_FTS_TOKEN_RE.findall(seam_window))
    focus_tokens = set(_FTS_TOKEN_RE.findall(focus_low))

    for raw in terms:
        toks = [t.lower() for t in _FTS_TOKEN_RE.findall(raw) if t.lower() not in _FTS_STOPWORDS]
        if len(toks) < 2:
            continue
        strong = [t for t in toks if t not in _WEAK_ANCHOR_MODIFIERS] or toks
        if len(strong) < 2:
            continue
        if all(any(st.startswith(k[:5]) if len(k) >= 6 else st == k for st in seam_tokens) for k in strong[:3]):
            if any(any(ft.startswith(k[:5]) if len(k) >= 6 else ft == k for ft in focus_tokens) for k in strong[:3]):
                return True
    return False


def fts5_pulse_matches_terms(
    session: Session,
    pulse_id: int,
    terms: list[str],
    prev_text_en: str = "",
    focus_text_en: str = "",
) -> bool:
    fts_query = build_fts5_or_query(terms)
    if not fts_query:
        return False
    row = session.execute(
        sql_text(
            "SELECT 1 FROM pulses_fts WHERE rowid = :pid AND pulses_fts MATCH :q LIMIT 1"
        ),
        {"pid": pulse_id, "q": fts_query},
    ).fetchone()
    if row is not None:
        return True
    if prev_text_en and focus_text_en:
        return cross_seam_lexical_match(prev_text_en, focus_text_en, terms)
    return False


def hybrid_search_pulses(
    session: Session,
    query_text: str,
    query_vec_blob: Optional[bytes] = None,
    minutes_back: int = 240,
    country: Optional[str] = None,
    channel_id: Optional[str] = None,
    limit: int = 25,
) -> list[dict]:
    since = datetime.now(timezone.utc) - timedelta(minutes=minutes_back)
    scores_by_id: dict[int, float] = {}

    fts_q = build_fts5_or_query(query_text.split())
    if not fts_q:
        fts_q = build_fts5_or_query([query_text])

    if fts_q:
        rows = session.execute(
            sql_text(
                """
                SELECT p.id, bm25(pulses_fts) AS rank_score
                FROM pulses_fts
                JOIN transcript_pulses p ON p.id = pulses_fts.rowid
                WHERE pulses_fts MATCH :q
                  AND p.created_at >= :since
                ORDER BY rank_score ASC
                LIMIT :lim
                """
            ),
            {"q": fts_q, "since": since, "lim": limit * 3},
        ).fetchall()
        for idx, r in enumerate(rows):
            # RRF-style lexical rank bonus
            scores_by_id[int(r[0])] = scores_by_id.get(int(r[0]), 0.0) + 1.0 / (15.0 + idx)

    q_query = session.query(TranscriptPulse).filter(TranscriptPulse.created_at >= since)
    if country:
        q_query = q_query.filter(TranscriptPulse.country == country.upper())
    if channel_id:
        q_query = q_query.filter(TranscriptPulse.channel_id == channel_id)

    recent_pulses = q_query.order_by(TranscriptPulse.created_at.desc()).limit(400).all()
    pulse_map: dict[int, TranscriptPulse] = {p.id: p for p in recent_pulses}

    # Ensure any FTS hits outside top 400 recent are also fetched if matching filters
    missing_ids = [pid for pid in scores_by_id if pid not in pulse_map]
    if missing_ids:
        extra_q = session.query(TranscriptPulse).filter(TranscriptPulse.id.in_(missing_ids))
        if country:
            extra_q = extra_q.filter(TranscriptPulse.country == country.upper())
        if channel_id:
            extra_q = extra_q.filter(TranscriptPulse.channel_id == channel_id)
        for p in extra_q.all():
            pulse_map[p.id] = p

    if query_vec_blob:
        for pid, p in pulse_map.items():
            if p.embedding_blob:
                cos = cosine_similarity_max(p.embedding_blob, query_vec_blob)
                if cos > 0.15:
                    scores_by_id[pid] = scores_by_id.get(pid, 0.0) + cos

    ranked = sorted(
        (pid for pid in scores_by_id if pid in pulse_map),
        key=lambda pid: scores_by_id[pid],
        reverse=True,
    )[:limit]

    results = []
    for pid in ranked:
        item = pulse_map[pid].to_dict()
        item["search_score"] = round(scores_by_id[pid], 4)
        results.append(item)
    return results
