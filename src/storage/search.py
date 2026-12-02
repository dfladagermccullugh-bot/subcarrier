from __future__ import annotations

import hashlib
import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import lru_cache
from typing import Any, Optional

import numpy as np
from sqlalchemy import event, text as sql_text
from sqlalchemy.orm import Session

from .models import TranscriptPulse, as_utc, sql_utc_param, utcnow

_FTS_TOKEN_RE = re.compile(r"[0-9A-Za-z\u00C0-\u024F\u0400-\u04FF\u0600-\u06FF\u4E00-\u9FFF]{2,}")
_FTS_STOPWORDS: frozenset[str] = frozenset({
    "the", "and", "for", "with", "from", "that", "this", "into", "over", "under",
    "about", "between", "amid", "after", "before", "of", "in", "on", "to", "at",
    "by", "or", "as", "is", "are", "was", "were", "be", "been", "has", "have",
    "had", "its", "our", "their", "his", "her", "will", "would", "all", "any",
})
_WEAK_ANCHOR_MODIFIERS: frozenset[str] = frozenset({
    "advanced", "domestic", "global", "foreign", "national", "local", "state",
    "federal", "public", "private", "major", "recent", "current", "ongoing",
    "potential", "proposed", "related", "linked", "based", "new", "rules", "rule",
    "policy", "policies", "update", "updates", "watch", "report", "reports", "news",
    "market", "markets", "sales", "response", "impact", "issue", "issues", "case",
    "cases", "firm", "firms", "company", "companies", "production", "manufacturing",
    "equipment", "restrictions", "restriction", "probe", "enforcement", "licensing",
})


def fold_unicode_token(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", s.lower()) if not unicodedata.combining(c))


def _fts_near_token(tok: str) -> str:
    low = tok.lower()
    if re.fullmatch(r"[a-z]{6,}", low):
        stem = (
            low[:-3] if (low.endswith("ing") and len(low) >= 8) else
            (low[:-3] + "y") if (low.endswith("ies") and len(low) >= 7) else
            low[:-2] if (low.endswith("es") and len(low) >= 7) else
            low[:-1] if (low.endswith("s") and not low.endswith("ss") and len(low) >= 6) else low
        )
        if len(stem) >= 4:
            return f'"{stem}"*'
    return f'"{tok}"'


def pack_vectors(arr: np.ndarray) -> bytes:
    a = np.asarray(arr, dtype=np.float32)
    if a.ndim == 1:
        a = a.reshape(1, -1)
    norms = np.linalg.norm(a, axis=1, keepdims=True)
    a = a / np.where(norms == 0, 1.0, norms)
    return np.array(a.shape, dtype=np.int32).tobytes() + a.tobytes()


def unpack_vectors(blob: Optional[bytes]) -> Optional[np.ndarray]:
    if not blob or len(blob) < 8:
        return None
    rows, cols = np.frombuffer(blob[:8], dtype=np.int32)
    if rows <= 0 or cols <= 0 or len(blob) != 8 + int(rows) * int(cols) * 4:
        return None
    return np.frombuffer(blob[8:], dtype=np.float32).reshape((int(rows), int(cols)))


def local_hash_embedding(text: str, dim: int = 1024) -> np.ndarray:
    vec = np.zeros(dim, dtype=np.float32)
    cleaned = (text or "").lower().strip()
    if not cleaned:
        return vec
    tokens = _FTS_TOKEN_RE.findall(cleaned)
    features = list(tokens) + [f"{tokens[i]}_{tokens[i + 1]}" for i in range(len(tokens) - 1)]
    for tok in tokens:
        if len(tok) >= 4:
            features.extend(f"#{tok[j : j + 3]}" for j in range(len(tok) - 2))
    for feat in features:
        h = int.from_bytes(hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest(), "little")
        vec[h % dim] += 1.0 if ((h >> 32) & 1) == 0 else -1.0
    norm = float(np.linalg.norm(vec))
    return (vec / norm) if norm > 0 else vec


def cosine_similarity_max(vec_blob: Optional[bytes], exemplars_blob: Optional[bytes]) -> float:
    v, ex = unpack_vectors(vec_blob), unpack_vectors(exemplars_blob)
    if v is None or ex is None or v.shape[1] != ex.shape[1]:
        return 0.0
    sims = ex @ v[0]
    return float(np.max(sims)) if sims.size > 0 else 0.0


@lru_cache(maxsize=1024)
def _compile_fts5_tuple(terms: tuple[str, ...]) -> str:
    clauses: list[str] = []
    for raw in terms:
        all_toks = _FTS_TOKEN_RE.findall(raw or "")
        if not all_toks:
            continue
        toks = [t for t in all_toks if t.lower() not in _FTS_STOPWORDS] or all_toks
        if len(toks) == 1:
            clauses.append(_fts_near_token(toks[0]))
        elif len(toks) == 2:
            clauses.append(f"NEAR({_fts_near_token(toks[0])} {_fts_near_token(toks[1])}, 4)")
        else:
            for i in range(len(toks) - 2):
                clauses.append(f"NEAR({' '.join(_fts_near_token(x) for x in toks[i : i + 3])}, 15)")
            strong = [t for t in toks if t.lower() not in _WEAK_ANCHOR_MODIFIERS]
            for i in range(len(strong) - 1):
                clauses.append(f"NEAR({_fts_near_token(strong[i])} {_fts_near_token(strong[i + 1])}, 10)")
    return " OR ".join(dict.fromkeys(clauses))


def build_fts5_or_query(terms: list[str]) -> str:
    return _compile_fts5_tuple(tuple(str(t) for t in terms if t)) if terms else ""


def cross_seam_lexical_match(prev_text: str, focus_text: str, terms: list[str]) -> bool:
    if not prev_text or not focus_text or not terms:
        return False
    seam_tokens = set(_FTS_TOKEN_RE.findall(f"{prev_text[-240:]} {focus_text[:280]}".lower()))
    focus_tokens = set(_FTS_TOKEN_RE.findall(focus_text.lower()))
    for raw in terms:
        toks = [t.lower() for t in _FTS_TOKEN_RE.findall(raw) if t.lower() not in _FTS_STOPWORDS]
        strong = [t for t in toks if t not in _WEAK_ANCHOR_MODIFIERS] or toks
        if len(toks) >= 2 and len(strong) >= 2:
            anchors = strong[:3]
            if all(any(st.startswith(k[:5]) if len(k) >= 6 else st == k for st in seam_tokens) for k in anchors):
                if any(any(ft.startswith(k[:5]) if len(k) >= 6 else ft == k for ft in focus_tokens) for k in anchors):
                    return True
    return False


def _compile_inmem_clauses(terms: tuple[str, ...]) -> tuple[tuple[int, tuple[tuple[str, bool], ...]], ...]:
    """Compiles FTS5 terms into in-memory `(max_span, ((token, is_prefix), ...))` proximity matchers."""
    out: list[tuple[int, tuple[tuple[str, bool], ...]]] = []
    for raw in terms:
        all_toks = _FTS_TOKEN_RE.findall(raw or "")
        if not all_toks:
            continue
        toks = [t for t in all_toks if t.lower() not in _FTS_STOPWORDS] or all_toks

        def _m(tok: str) -> tuple[str, bool]:
            nt = _fts_near_token(tok)
            is_pref = nt.endswith("*")
            return (fold_unicode_token(nt.strip('"').rstrip("*")), is_pref)

        if len(toks) == 1:
            out.append((0, (_m(toks[0]),)))
        elif len(toks) == 2:
            out.append((5, (_m(toks[0]), _m(toks[1]))))
        else:
            for i in range(len(toks) - 2):
                out.append((17, tuple(_m(x) for x in toks[i : i + 3])))
            strong = [t for t in toks if t.lower() not in _WEAK_ANCHOR_MODIFIERS]
            for i in range(len(strong) - 1):
                out.append((11, (_m(strong[i]), _m(strong[i + 1]))))
    return tuple(dict.fromkeys(out))


@lru_cache(maxsize=1024)
def compile_inmem_matcher(terms: tuple[str, ...]) -> tuple[tuple[int, tuple[tuple[str, bool], ...]], ...]:
    return _compile_inmem_clauses(terms)


def match_hot_pulse_in_memory(
    col_tokens: tuple[tuple[str, ...], ...],
    terms: list[str],
    prev_text_en: str = "",
    focus_text_en: str = "",
    clauses: Optional[tuple[tuple[int, tuple[tuple[str, bool], ...]], ...]] = None,
) -> bool:
    compiled = clauses if clauses is not None else compile_inmem_matcher(tuple(str(t) for t in terms if t))
    if not compiled:
        return False

    for max_span, matchers in compiled:
        m_len = len(matchers)
        for col in col_tokens:
            if not col:
                continue
            if m_len == 1:
                pat, is_pref = matchers[0]
                if any(w.startswith(pat) if is_pref else (w == pat) for w in col):
                    return True
                continue
            pos_lists = [
                [idx for idx, w in enumerate(col) if (w.startswith(pat) if is_pref else (w == pat))]
                for pat, is_pref in matchers
            ]
            if any(not pl for pl in pos_lists):
                continue
            if m_len == 2:
                if any(p0 != p1 and abs(p0 - p1) <= max_span for p0 in pos_lists[0] for p1 in pos_lists[1]):
                    return True
            else:
                if any(
                    len({p0, p1, p2}) == 3 and (max(p0, p1, p2) - min(p0, p1, p2)) <= max_span
                    for p0 in pos_lists[0] for p1 in pos_lists[1] for p2 in pos_lists[2]
                ):
                    return True

    return cross_seam_lexical_match(prev_text_en, focus_text_en, terms) if (prev_text_en and focus_text_en) else False


def fts5_pulse_matches_terms(
    session: Session,
    pulse_id: int,
    terms: list[str],
    prev_text_en: str = "",
    focus_text_en: str = "",
    compiled_fts_query: Optional[str] = None,
) -> bool:
    fts_query = compiled_fts_query if compiled_fts_query is not None else build_fts5_or_query(terms)
    if not fts_query:
        return False
    row = session.execute(
        sql_text("SELECT 1 FROM pulses_fts WHERE rowid = :pid AND pulses_fts MATCH :q LIMIT 1"),
        {"pid": pulse_id, "q": fts_query},
    ).fetchone()
    return True if row is not None else (cross_seam_lexical_match(prev_text_en, focus_text_en, terms) if (prev_text_en and focus_text_en) else False)


# --- Coherent Hot Pulse Ring (Vectors + Metadata + Token Sets) ---

_RING_CAP = 4096


@dataclass(slots=True)
class HotPulse:
    id: int
    channel_id: str
    country: str
    lang_src: str
    created_at: datetime
    epoch: float
    text_en: str
    vec: Optional[np.ndarray]
    col_tokens: tuple[tuple[str, ...], ...]
    doc_words: frozenset[str]
    doc_p4: frozenset[str]
    payload: dict[str, Any]


class PulseHotCache:
    def __init__(self) -> None:
        self.last_id = 0
        self.dirty = True
        self.entries: list[HotPulse] = []
        self.by_id: dict[int, HotPulse] = {}
        self.by_channel: dict[str, list[HotPulse]] = {}
        self.vec_ids: np.ndarray = np.empty(0, dtype=np.int64)
        self.vec_epochs: np.ndarray = np.empty(0, dtype=np.float64)
        self.vec_countries: list[str] = []
        self.vec_channels: list[str] = []
        self.matrix: Optional[np.ndarray] = None
        self.complete_table = False

    def sync(self, session: Session) -> None:
        if self.dirty:
            rows = session.query(TranscriptPulse).order_by(TranscriptPulse.id.desc()).limit(_RING_CAP + 1).all()
            self.complete_table = len(rows) <= _RING_CAP
            rows = rows[:_RING_CAP]
            rows.reverse()
            self.entries.clear()
            self.by_id.clear()
            self.by_channel.clear()
            self.matrix = None
            self.vec_ids = np.empty(0, dtype=np.int64)
            self.vec_epochs = np.empty(0, dtype=np.float64)
            self.vec_countries.clear()
            self.vec_channels.clear()
            self._ingest(rows)
            self.last_id = self.entries[-1].id if self.entries else 0
            self.dirty = False
            return

        new_rows = session.query(TranscriptPulse).filter(TranscriptPulse.id > self.last_id).order_by(TranscriptPulse.id.asc()).all()
        if not new_rows:
            return
        self._ingest(new_rows)
        self.last_id = self.entries[-1].id if self.entries else self.last_id

    def _ingest(self, rows: list[TranscriptPulse]) -> None:
        v_ids, v_eps, v_ctys, v_chs, vecs = [], [], [], [], []
        target_dim = self.matrix.shape[1] if self.matrix is not None else None

        for p in rows:
            cat = as_utc(p.created_at)
            ep = cat.timestamp()
            unpacked = unpack_vectors(p.embedding_blob)
            v0 = unpacked[0] if unpacked is not None else None
            cols = tuple(
                tuple(fold_unicode_token(t) for t in _FTS_TOKEN_RE.findall(txt or ""))
                for txt in (p.text_en, p.text_src, p.channel_name)
            )
            folded = {t for c in cols for t in c}
            hp = HotPulse(
                id=int(p.id),
                channel_id=p.channel_id or "",
                country=(p.country or "").upper(),
                lang_src=(p.lang_src or "en").lower(),
                created_at=cat,
                epoch=ep,
                text_en=p.text_en or "",
                vec=v0,
                col_tokens=cols,
                doc_words=frozenset(folded),
                doc_p4=frozenset(t[:4] for t in folded if len(t) >= 4),
                payload=p.to_dict(),
            )
            self.entries.append(hp)
            self.by_id[hp.id] = hp
            self.by_channel.setdefault(hp.channel_id, []).append(hp)

            if v0 is not None:
                if target_dim is None:
                    target_dim = int(v0.shape[0])
                if int(v0.shape[0]) == target_dim:
                    v_ids.append(hp.id)
                    v_eps.append(ep)
                    v_ctys.append(hp.country)
                    v_chs.append(hp.channel_id)
                    vecs.append(v0)

        if len(self.entries) > _RING_CAP:
            evicted = self.entries[: len(self.entries) - _RING_CAP]
            self.entries = self.entries[-_RING_CAP:]
            self.complete_table = False
            for ev in evicted:
                self.by_id.pop(ev.id, None)
                ch_list = self.by_channel.get(ev.channel_id)
                if ch_list and ch_list[0].id == ev.id:
                    ch_list.pop(0)

        if vecs:
            add_mat = np.stack(vecs, axis=0)
            if self.matrix is None or self.matrix.shape[0] == 0:
                self.vec_ids = np.array(v_ids, dtype=np.int64)
                self.vec_epochs = np.array(v_eps, dtype=np.float64)
                self.vec_countries = v_ctys
                self.vec_channels = v_chs
                self.matrix = add_mat
            else:
                self.vec_ids = np.concatenate([self.vec_ids, np.array(v_ids, dtype=np.int64)])[-_RING_CAP:]
                self.vec_epochs = np.concatenate([self.vec_epochs, np.array(v_eps, dtype=np.float64)])[-_RING_CAP:]
                self.vec_countries = (self.vec_countries + v_ctys)[-_RING_CAP:]
                self.vec_channels = (self.vec_channels + v_chs)[-_RING_CAP:]
                self.matrix = np.vstack([self.matrix, add_mat])[-_RING_CAP:]

    def prev_text_for(self, hp: HotPulse, max_gap_sec: float = 35.0) -> str:
        ch_list = self.by_channel.get(hp.channel_id)
        if not ch_list or len(ch_list) < 2:
            return ""
        for idx in range(len(ch_list) - 1, -1, -1):
            cand = ch_list[idx]
            if cand.id < hp.id:
                return cand.text_en if (hp.epoch - cand.epoch) <= max_gap_sec else ""
        return ""


_HOT_RING_BY_URL: dict[str, PulseHotCache] = {}
_HOT_MUTATION_EPOCH = 0


def invalidate_vector_cache(url: Optional[str] = None) -> None:
    if url and url in _HOT_RING_BY_URL:
        _HOT_RING_BY_URL[url].dirty = True
    else:
        for c in _HOT_RING_BY_URL.values():
            c.dirty = True


def _on_pulse_mutated(_m: Any, conn: Any, _t: Any) -> None:
    global _HOT_MUTATION_EPOCH
    _HOT_MUTATION_EPOCH += 1


event.listen(TranscriptPulse, "after_insert", _on_pulse_mutated)
for _ev in ("after_delete", "after_update"):
    event.listen(TranscriptPulse, _ev, lambda _m, conn, _t: (_on_pulse_mutated(_m, conn, _t), invalidate_vector_cache(str(conn.engine.url))))


_SYNCED_EPOCH_BY_URL: dict[str, int] = {}


def peek_hot_pulse_cache(engine_url: str) -> Optional[PulseHotCache]:
    ring = _HOT_RING_BY_URL.get(engine_url)
    if ring is not None and not ring.dirty and _SYNCED_EPOCH_BY_URL.get(engine_url) == _HOT_MUTATION_EPOCH:
        return ring
    return None


def get_hot_pulse_cache(session: Session) -> PulseHotCache:
    url_key = str(session.get_bind().url)
    ring = _HOT_RING_BY_URL.setdefault(url_key, PulseHotCache())
    if ring.dirty or _SYNCED_EPOCH_BY_URL.get(url_key) != _HOT_MUTATION_EPOCH:
        ring.sync(session)
        _SYNCED_EPOCH_BY_URL[url_key] = _HOT_MUTATION_EPOCH
    return ring


def hybrid_search_pulses(
    session: Session,
    query_text: str,
    query_vec_blob: Optional[bytes] = None,
    minutes_back: int = 240,
    country: Optional[str] = None,
    channel_id: Optional[str] = None,
    limit: int = 25,
) -> list[dict]:
    since = utcnow() - timedelta(minutes=minutes_back)
    since_epoch = since.timestamp()
    cty_up = country.upper().strip() if country else None
    scores_by_id: dict[int, float] = {}
    ring = get_hot_pulse_cache(session)

    fts_q = build_fts5_or_query(query_text.split()) or build_fts5_or_query([query_text])
    if fts_q:
        sql_parts = [
            "SELECT p.id, bm25(pulses_fts) AS rank_score FROM pulses_fts",
            "JOIN transcript_pulses p ON p.id = pulses_fts.rowid",
            "WHERE pulses_fts MATCH :q AND p.created_at >= :since",
        ]
        params: dict[str, object] = {"q": fts_q, "since": sql_utc_param(since), "lim": limit * 3}
        if cty_up:
            sql_parts.append("AND p.country = :cty")
            params["cty"] = cty_up
        if channel_id:
            sql_parts.append("AND p.channel_id = :cid")
            params["cid"] = channel_id
        sql_parts.append("ORDER BY rank_score ASC LIMIT :lim")
        for idx, r in enumerate(session.execute(sql_text(" ".join(sql_parts)), params).fetchall()):
            pid = int(r[0])
            scores_by_id[pid] = scores_by_id.get(pid, 0.0) + 1.0 / (15.0 + idx)

    if query_vec_blob and ring.matrix is not None and ring.matrix.shape[0] > 0:
        qv = unpack_vectors(query_vec_blob)
        if qv is not None and ring.matrix.shape[1] == qv.shape[1]:
            mask = ring.vec_epochs >= since_epoch
            if cty_up:
                mask = mask & np.fromiter((c == cty_up for c in ring.vec_countries), dtype=bool, count=len(ring.vec_countries))
            if channel_id:
                mask = mask & np.fromiter((c == channel_id for c in ring.vec_channels), dtype=bool, count=len(ring.vec_channels))
            if np.any(mask):
                sub_ids = ring.vec_ids[mask]
                sims = ring.matrix[mask] @ qv.T
                max_sims = sims[:, 0] if sims.ndim == 2 and sims.shape[1] == 1 else np.max(sims, axis=1)
                for hi in np.flatnonzero(max_sims > 0.15):
                    pid = int(sub_ids[hi])
                    scores_by_id[pid] = scores_by_id.get(pid, 0.0) + float(max_sims[hi])

    if not scores_by_id:
        return []

    ranked_ids = sorted(scores_by_id, key=scores_by_id.__getitem__, reverse=True)[:limit]
    cold_ids = [pid for pid in ranked_ids if pid not in ring.by_id]
    cold_map = (
        {p.id: p.to_dict() for p in session.query(TranscriptPulse).filter(TranscriptPulse.id.in_(cold_ids)).all()}
        if cold_ids else {}
    )

    results = []
    for pid in ranked_ids:
        hp = ring.by_id.get(pid)
        base_dict = dict(hp.payload) if hp is not None else cold_map.get(pid)
        if base_dict is not None:
            base_dict["search_score"] = round(scores_by_id[pid], 4)
            results.append(base_dict)
    return results
