from __future__ import annotations

import hashlib
import json
import logging
import re
import uuid
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional

from sqlalchemy import event, func, text as sql_text
from sqlalchemy.orm import Session

from ..config import ALL_STREAMS_CATALOG_PATH, DATA_DIR, NEWS_CATALOG_PATH, TAXONOMY_PATH
from ..core.invariants import interleave_round_robin
from .models import Channel, StreamBasket, utcnow

logger = logging.getLogger(__name__)

_RULES: dict[str, Any] = json.loads((DATA_DIR / "catalog_rules.json").read_text(encoding="utf-8"))
_US_REGION_HINTS: dict[str, str] = _RULES["us_region_hints"]
PREFERRED_ENGLISH_NEWS_PATTERNS: tuple[str, ...] = tuple(_RULES["preferred_english_news_patterns"])
MISLABELED_ENG_EXCLUSIONS: tuple[str, ...] = tuple(_RULES["mislabeled_eng_exclusions"])
NON_OSINT_CATEGORIES: frozenset[str] = frozenset(_RULES["non_osint_categories"])
HIGH_SIGNAL_CATEGORIES: tuple[str, ...] = tuple(_RULES["high_signal_categories"])
CATEGORY_LABELS: dict[str, str] = _RULES["category_labels"]
_CATEGORY_KEYWORD_RULES = tuple((cat, tuple(pats)) for cat, pats in _RULES["category_keyword_rules"])
STREAM_PACK_DEFINITIONS: dict[str, dict[str, Any]] = _RULES["builtin_packs"]

_ISO_TO_CANONICAL_3: dict[str, str] = {}
_CANONICAL_3_TO_2: dict[str, str] = {}
LANGUAGE_LABELS: dict[str, str] = {}
for _c3, _c2, _lbl, _als in _RULES["languages"]:
    _CANONICAL_3_TO_2[_c3] = _c2
    LANGUAGE_LABELS[_c3] = _lbl
    for _a in (_c3, _c2, *_als):
        _ISO_TO_CANONICAL_3[_a] = _c3

_SUBCHANNEL_RE = re.compile(r"\b\d{1,2}\.\d\b")
_CATALOG_SCHEMA_STAMP = 3
_TAXONOMY_CACHE: Optional[dict[str, dict[str, Any]]] = None
_TIER_ORDER = {"flagship_news": 0, "business": 1, "civic_legislative": 1, "regional_news": 2, "custom": 2, "general": 3, "local_subchannel": 4, "non_news": 5}


@lru_cache(maxsize=512)
def expand_lang_variants(code: str) -> frozenset[str]:
    c = (code or "").strip().lower()
    if not c:
        return frozenset()
    c3 = _ISO_TO_CANONICAL_3.get(c, c)
    return frozenset({c, c3, *([_CANONICAL_3_TO_2[c3]] if c3 in _CANONICAL_3_TO_2 else [])})


def parse_and_normalize_languages(raw: Any) -> list[str]:
    if not raw:
        return []
    tokens: list[str] = []
    if isinstance(raw, str):
        tokens = [t.strip().lower() for t in re.split(r"[,;/|\s]+", raw) if t.strip()]
    elif isinstance(raw, (list, tuple, set)):
        items = [str(x) for x in raw if x is not None]
        joined = ["".join(items)] if (items and all(len(x) <= 1 for x in items)) else items
        for it in joined:
            tokens.extend(s.strip().lower() for s in re.split(r"[,;/|\s]+", it) if s.strip())
    out: list[str] = []
    for tok in tokens:
        clean = re.sub(r"[^a-z]", "", tok)
        if len(clean) >= 2:
            canon = _ISO_TO_CANONICAL_3.get(clean, clean[:3])
            if canon not in out:
                out.append(canon)
    return out


def channel_matches_languages(ch_langs: list[str] | tuple[str, ...], target_langs: list[str]) -> bool:
    if not target_langs:
        return True
    wanted = set().union(*(expand_lang_variants(tl) for tl in target_langs))
    have = set().union(*(expand_lang_variants(cl) for cl in ch_langs)) if ch_langs else set()
    return bool(wanted & have)


def _norm_lookup_name(s: str) -> str:
    s = re.sub(r"\b(hd|sd|uhd|4k|fhd|tv|channel|live)\b", " ", (s or "").lower().strip())
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\u00c0-\u024f\u0400-\u04ff\u0600-\u06ff\u4e00-\u9fff]+", " ", s)).strip()


def _load_taxonomy_lookup(taxonomy_path: Path = TAXONOMY_PATH) -> dict[str, dict[str, Any]]:
    global _TAXONOMY_CACHE
    if _TAXONOMY_CACHE is not None and taxonomy_path == TAXONOMY_PATH:
        return _TAXONOMY_CACHE
    if not taxonomy_path.is_file():
        return {"exact": {}, "norm": {}}
    try:
        data = json.loads(taxonomy_path.read_text(encoding="utf-8"))
        if taxonomy_path == TAXONOMY_PATH:
            _TAXONOMY_CACHE = data
        return data
    except Exception:
        return {"exact": {}, "norm": {}}


def _infer_region(country: str, name: str) -> Optional[str]:
    if (country or "").upper() != "US":
        return None
    low = (name or "").lower()
    return next((code for hint, code in _US_REGION_HINTS.items() if hint in low), None)


def classify_channel_taxonomy(
    name: str, country: str, seed_source: str = "all", taxonomy_db: Optional[dict[str, dict[str, Any]]] = None,
) -> tuple[str, list[str], Optional[str], str]:
    tax = taxonomy_db if taxonomy_db is not None else _load_taxonomy_lookup()
    c_up, lname = (country or "").strip().upper(), (name or "").strip().lower()
    entry = tax.get("exact", {}).get(f"{c_up}:{lname}") or tax.get("norm", {}).get(f"{c_up}:{_norm_lookup_name(name)}")

    cats: list[str] = []
    network = str(entry["n"]).strip() if (entry and entry.get("n")) else None
    for c in (entry.get("c") or [] if entry else []):
        c = "news" if c == "news_or_civic" else c
        if c and c not in cats:
            cats.append(c)

    for rule_cat, patterns in _CATEGORY_KEYWORD_RULES:
        if rule_cat not in cats and any(pat in lname for pat in patterns):
            cats.insert(0, rule_cat)
    if seed_source == "news_catalog" and not (NON_OSINT_CATEGORIES & set(cats)) and not ({"news", "business", "legislative"} & set(cats)):
        cats.append("news")
    if ({"comedy", "family", "woman"} & set(cats)) and "entertainment" not in cats:
        cats.append("entertainment")
    if ({"cooking", "travel"} & set(cats)) and "lifestyle" not in cats:
        cats.append("lifestyle")
    cats = [c for c in ("news" if x == "news_or_civic" else x for x in cats) if c] or ["general"]

    primary = next(
        (p for p, gn in (("shop", False), ("xxx", False), ("religious", True), ("kids", True), ("music", True), ("sports", True), ("business", False), ("legislative", False), ("news", False), ("weather", False), ("documentary", False)) if p in cats and (not gn or "news" not in cats)),
        cats[0],
    )
    ordered = [primary] + [c for c in cats if c != primary]
    tier = (
        "non_news" if (primary in NON_OSINT_CATEGORIES or ({"shop", "xxx"} & set(ordered))) else
        "business" if primary == "business" else
        "civic_legislative" if primary == "legislative" else
        "flagship_news" if any(p in lname for p in PREFERRED_ENGLISH_NEWS_PATTERNS) else
        "local_subchannel" if (bool(_SUBCHANNEL_RE.search(name or "")) and not network) else
        ("regional_news" if _infer_region(c_up, name) else "flagship_news") if primary == "news" else "general"
    )
    return primary, ordered, network, tier


def _slug_id(country: str, name: str, nanoid: Optional[str] = None) -> str:
    if nanoid and nanoid.strip():
        return nanoid.strip()[:64]
    digest = hashlib.sha1(f"{country.lower()}:{name.lower().strip()}".encode("utf-8")).hexdigest()[:12]
    return f"{country.lower()}-{re.sub(r'[^a-z0-9]+', '-', name.lower()).strip('-')[:32]}-{digest}"[:64]


@dataclass(frozen=True, slots=True)
class ChannelSnap:
    id: str; name: str; lname: str; country: str; region: Optional[str]
    languages: tuple[str, ...]; lang_variants: frozenset[str]; category: str; categories: frozenset[str]
    network: Optional[str]; source_tier: str; is_geo_blocked: bool; is_active: bool; is_pinned_rt: bool
    health_score: float; consecutive_failures: int; haystack: str; is_clean_eng: bool


class CatalogIndex:
    def __init__(self, snaps: list[ChannelSnap], builtins_seeded: bool) -> None:
        self.snaps = snaps
        self.by_id = {s.id: s for s in snaps}
        self.builtins_seeded = builtins_seeded
        self.basket_ids_cache: dict[tuple[str, int], tuple[str, ...]] = {}
        self.facets_cache: Optional[dict[str, Any]] = None


_INDEX_BY_URL: dict[str, CatalogIndex] = {}


def invalidate_catalog_index(engine_or_session: Any = None) -> None:
    if engine_or_session is None:
        _INDEX_BY_URL.clear()
        return
    url = str(getattr(getattr(engine_or_session, "bind", None) or engine_or_session, "url", ""))
    _INDEX_BY_URL.pop(url, None) if url else _INDEX_BY_URL.clear()


for _mc in (Channel, StreamBasket):
    for _ev in ("after_insert", "after_update", "after_delete"):
        event.listen(_mc, _ev, lambda _m, conn, _t: _INDEX_BY_URL.pop(str(conn.engine.url), None))


def _snap_from_channel(ch: Channel) -> ChannelSnap:
    langs = tuple(ch.languages)
    lvars = frozenset().union(*(expand_lang_variants(lc) for lc in langs)) if langs else frozenset()
    lname = (ch.name or "").lower()
    return ChannelSnap(
        ch.id, ch.name, lname, (ch.country or "").upper(), ch.region, langs, lvars,
        (ch.category or "general").lower(), frozenset(c.lower() for c in ch.categories), ch.network,
        ch.source_tier or "general", bool(ch.is_geo_blocked), bool(ch.is_active), bool(ch.is_pinned_rt),
        float(ch.health_score or 0.5), int(ch.consecutive_failures or 0),
        f"{lname} {(ch.region or '').lower()} {(ch.country or '').lower()} {(ch.network or '').lower()}",
        ("eng" in lvars) and not any(ex in lname for ex in MISLABELED_ENG_EXCLUSIONS),
    )


def get_catalog_index(session: Session) -> CatalogIndex:
    key = str(session.get_bind().url)
    if key not in _INDEX_BY_URL:
        rows = session.query(Channel).all()
        bc = session.query(func.count(StreamBasket.id)).filter(StreamBasket.is_builtin.is_(True)).scalar() or 0
        _INDEX_BY_URL[key] = CatalogIndex([_snap_from_channel(r) for r in rows], bc >= len(STREAM_PACK_DEFINITIONS))
    return _INDEX_BY_URL[key]


@dataclass(frozen=True, slots=True)
class ScopeMatcher:
    unrestricted: bool
    allowed_ids: Optional[frozenset[str]]
    countries: frozenset[str]
    categories: frozenset[str]
    lang_variants: frozenset[str]
    catalog_by_id: dict[str, ChannelSnap]

    def matches(self, channel_id: str, country: Optional[str] = None, lang_src: Optional[str] = None, category: Optional[str] = None) -> bool:
        if self.unrestricted:
            return True
        if self.allowed_ids is not None and channel_id not in self.allowed_ids:
            return False
        snap = self.catalog_by_id.get(channel_id)
        if self.countries and (country if country is not None else (snap.country if snap else "")).upper() not in self.countries:
            return False
        if self.categories and not ((snap.categories if snap else ({category.lower()} if category else set())) & self.categories):
            return False
        if self.lang_variants:
            if lang_src and not (expand_lang_variants(lang_src) & self.lang_variants):
                return False
            if not lang_src and snap and not (snap.lang_variants & self.lang_variants):
                return False
        return True


def compile_scope_matcher(session: Session, scope: Optional[dict[str, Any]], basket_limit: int = 80) -> ScopeMatcher:
    idx = get_catalog_index(session)
    if not scope:
        return ScopeMatcher(True, None, frozenset(), frozenset(), frozenset(), idx.by_id)
    bid = str(scope.get("basket_id") or "").strip()
    ch_ids = frozenset(str(x).strip() for x in (scope.get("channel_ids") or []) if str(x).strip())
    allowed: Optional[frozenset[str]] = None
    if bid and bid != "all":
        bids = resolve_basket_channel_ids(session, bid, limit=basket_limit)
        if bids:
            allowed = frozenset(bids)
    if ch_ids:
        allowed = (allowed & ch_ids) if allowed is not None else ch_ids
    ctys = frozenset(str(c).strip().upper() for c in (scope.get("countries") or []) if str(c).strip())
    cats = frozenset(str(c).strip().lower() for c in (scope.get("categories") or []) if str(c).strip())
    lvars = frozenset().union(*(expand_lang_variants(str(l).strip()) for l in (scope.get("languages") or []) if str(l).strip()))
    return ScopeMatcher((allowed is None and not ctys and not cats and not lvars), allowed, ctys, cats, lvars, idx.by_id)


def seed_catalog_if_empty(
    session: Session, news_path: Path = NEWS_CATALOG_PATH, all_streams_path: Path = ALL_STREAMS_CATALOG_PATH,
    taxonomy_path: Path = TAXONOMY_PATH, initial_english_active_limit: int = 24,
) -> int:
    cached = _INDEX_BY_URL.get(str(session.get_bind().url))
    if cached is not None and cached.snaps and cached.builtins_seeded:
        return len(cached.snaps)

    existing = session.query(func.count(Channel.id)).scalar() or 0
    if existing > 0:
        if int(session.execute(sql_text("PRAGMA user_version")).scalar() or 0) < _CATALOG_SCHEMA_STAMP:
            repair_and_enrich_catalog(session, taxonomy_path=taxonomy_path)
            ensure_builtin_baskets(session)
            session.execute(sql_text(f"PRAGMA user_version = {_CATALOG_SCHEMA_STAMP}"))
            session.commit()
        else:
            ensure_builtin_baskets(session)
        get_catalog_index(session)
        return int(existing)

    tax_db = _load_taxonomy_lookup(taxonomy_path)
    seen: set[tuple[str, str]] = set()
    to_insert: list[Channel] = []
    for sp, seed_src, def_h in ((news_path, "news_catalog", 0.6), (all_streams_path, "all", 0.5)):
        if not sp.exists():
            continue
        for item in json.loads(sp.read_text(encoding="utf-8-sig")):
            urls = [u.strip() for u in (item.get("sources", {}).get("streams") or item.get("streams") or []) if isinstance(u, str) and u.strip().startswith("http")]
            name = (item.get("name") or "").strip()
            country = (item.get("country") or "").strip().upper()
            if not urls or not name or (country, name.lower()) in seen:
                continue
            seen.add((country, name.lower()))
            langs = parse_and_normalize_languages(item.get("languages"))
            p_cat, cats_l, net, tier = classify_channel_taxonomy(name, country, seed_src, tax_db)
            is_geo = bool(item.get("isGeoBlocked", False)) if seed_src == "news_catalog" else False
            to_insert.append(Channel(
                id=_slug_id(country, name, item.get("nanoid") if seed_src == "news_catalog" else None),
                name=name, country=country, region=_infer_region(country, name),
                languages_json=json.dumps(langs), category=p_cat, categories_json=json.dumps(cats_l),
                network=net, source_tier=tier, stream_urls_json=json.dumps(urls),
                is_geo_blocked=is_geo, is_active=False, health_score=(0.2 if is_geo else def_h),
            ))

    eng_cands = [
        c for c in to_insert
        if c.category in {"news", "business", "legislative"} and c.source_tier not in {"non_news", "local_subchannel"}
        and not c.is_geo_blocked and channel_matches_languages(c.languages, ["eng"])
        and not any(ex in c.name.lower() for ex in MISLABELED_ENG_EXCLUSIONS)
    ]
    eng_cands.sort(key=lambda c: (
        (0, next(i for i, p in enumerate(PREFERRED_ENGLISH_NEWS_PATTERNS) if p in c.name.lower()), c.name)
        if any(p in c.name.lower() for p in PREFERRED_ENGLISH_NEWS_PATTERNS)
        else (1, 0 if c.country in {"US", "UK", "GB", "CA", "AU"} else 1, c.name)
    ))
    for ch in eng_cands[:initial_english_active_limit]:
        ch.is_active, ch.health_score = True, 0.75

    session.add_all(to_insert)
    session.commit()
    ensure_builtin_baskets(session)
    session.execute(sql_text(f"PRAGMA user_version = {_CATALOG_SCHEMA_STAMP}"))
    session.commit()
    invalidate_catalog_index(session)
    return len(to_insert)


def repair_and_enrich_catalog(session: Session, taxonomy_path: Path = TAXONOMY_PATH) -> dict[str, int]:
    tax_db = _load_taxonomy_lookup(taxonomy_path)
    rep_l = enr_c = 0
    for ch in session.query(Channel).all():
        if ch.category == "custom":
            if not ch.categories_json or ch.categories_json == "[]":
                ch.categories_json = '["custom"]'
            continue
        fl = parse_and_normalize_languages(ch.languages)
        if ch.verified_lang and not ch.verified_lang.lower().startswith("en") and fl == ["eng"]:
            fl = parse_and_normalize_languages([ch.verified_lang]) or fl
        fl_j = json.dumps(fl)
        if fl_j != ch.languages_json:
            ch.languages_json = fl_j
            rep_l += 1
        p_cat, c_list, net, tier = classify_channel_taxonomy(ch.name, ch.country, "news_catalog" if ch.category in {"news", "business"} else "all", tax_db)
        nc_j = json.dumps(c_list)
        if (ch.category, ch.categories_json, ch.network, ch.source_tier) != (p_cat, nc_j, net, tier):
            ch.category, ch.categories_json, ch.network, ch.source_tier = p_cat, nc_j, net, tier
            enr_c += 1
        if ch.region is None and ch.country == "US":
            ch.region = _infer_region(ch.country, ch.name)
    if rep_l or enr_c:
        session.commit()
        invalidate_catalog_index(session)
    return {"repaired_languages": rep_l, "enriched_taxonomy": enr_c}


def add_custom_channel(
    session: Session, name: str, stream_url: str, country: str = "US", language: str = "eng",
    category: str = "custom", region: Optional[str] = None, activate: bool = True,
) -> Channel:
    url_c, ch_id = stream_url.strip(), _slug_id(country, name)
    langs = parse_and_normalize_languages(language) or ["eng"]
    ex = session.get(Channel, ch_id)
    if ex:
        urls = ex.stream_urls
        if url_c not in urls:
            ex.stream_urls_json = json.dumps([url_c, *urls])
        ex.languages_json, ex.is_active = json.dumps(langs), activate
        session.commit()
        invalidate_catalog_index(session)
        return ex
    cat_c = (category or "custom").strip().lower()
    ch = Channel(
        id=ch_id, name=name.strip(), country=country.upper().strip()[:8],
        region=region or _infer_region(country, name), languages_json=json.dumps(langs),
        category=cat_c, categories_json=json.dumps([cat_c]), source_tier="custom",
        stream_urls_json=json.dumps([url_c]), is_geo_blocked=False, is_active=activate, health_score=0.8,
    )
    session.add(ch)
    session.commit()
    invalidate_catalog_index(session)
    return ch


def ensure_builtin_baskets(session: Session) -> None:
    idx = _INDEX_BY_URL.get(str(session.get_bind().url))
    if idx is not None and idx.builtins_seeded:
        return
    now, changed = utcnow(), False
    for pid, meta in STREAM_PACK_DEFINITIONS.items():
        if session.get(StreamBasket, pid) is None:
            session.add(StreamBasket(
                id=pid, name=str(meta["label"]), description=str(meta["description"]),
                is_builtin=True, is_active_basket=False,
                countries_json=json.dumps(meta.get("countries") or []),
                languages_json=json.dumps(meta.get("languages") or []),
                categories_json=json.dumps(meta.get("categories") or ["news", "business"]),
                excluded_categories_json=json.dumps(sorted(NON_OSINT_CATEGORIES)),
                max_channels=25, auto_infill=None, created_at=now, updated_at=now,
            ))
            changed = True
    if changed:
        session.commit()
        invalidate_catalog_index(session)
    elif idx is not None:
        idx.builtins_seeded = True


def list_stream_packs() -> list[dict[str, object]]:
    return [dict(v) for v in STREAM_PACK_DEFINITIONS.values()]


def _pref_rank(s: ChannelSnap, pats: tuple[str, ...]) -> tuple[int, int, float, str]:
    pen = 2 if s.source_tier == "local_subchannel" else (3 if s.source_tier == "non_news" else 0)
    hit = next((i for i, p in enumerate(pats) if p in s.lname), -1)
    return (0, hit, -s.health_score, s.name) if hit >= 0 else (1 + pen, len(pats) + 1, -s.health_score, s.name)


def _select_snaps(
    all_snaps: list[ChannelSnap], countries: Optional[list[str]] = None, languages: Optional[list[str]] = None,
    categories: Optional[list[str]] = None, excluded_categories: Optional[list[str]] = None, search_query: str = "",
    manual_channel_ids: Optional[list[str]] = None, excluded_channel_ids: Optional[list[str]] = None, limit: int = 25,
) -> list[str]:
    excl_ids = {str(x) for x in (excluded_channel_ids or []) if x}
    by_id = {s.id: s for s in all_snaps}
    chosen: list[str] = []
    for mid in (str(x) for x in (manual_channel_ids or []) if x and str(x) not in excl_ids):
        if mid in by_id and mid not in chosen:
            chosen.append(mid)
            if len(chosen) >= limit:
                return chosen[:limit]

    picked = set(chosen)
    n_cty = {c.strip().upper() for c in (countries or []) if c.strip()}
    n_lng = [l.strip().lower() for l in (languages or []) if l.strip()]
    n_cat = {c.strip().lower() for c in (categories or []) if c.strip()}
    s_cln = (search_query or "").strip().lower()
    if not (n_cty or n_lng or n_cat or s_cln) and manual_channel_ids:
        return chosen[:limit]

    w_lvars = frozenset().union(*(expand_lang_variants(l) for l in n_lng)) if n_lng else frozenset()
    single_eng = len(n_lng) == 1 and ("eng" in w_lvars)
    ex_cat = ({c.strip().lower() for c in excluded_categories if c.strip()} - n_cat) if excluded_categories is not None else ({"shop", "xxx"} - n_cat)

    matched = [
        s for s in all_snaps
        if s.id not in picked and s.id not in excl_ids and not s.is_geo_blocked
        and (not n_cty or s.country in n_cty)
        and (not w_lvars or (bool(s.lang_variants & w_lvars) and (not single_eng or s.is_clean_eng)))
        and not (ex_cat and (s.categories & ex_cat) and not (n_cat & s.categories))
        and (not n_cat or bool(s.categories & n_cat))
        and (not s_cln or s_cln in s.haystack)
    ]
    matched.sort(key=lambda s: (
        1 if s.consecutive_failures >= 3 else 0, _TIER_ORDER.get(s.source_tier, 3),
        next((i for i, p in enumerate(PREFERRED_ENGLISH_NEWS_PATTERNS) if p in s.lname), 999),
        -round(s.health_score, 3), s.name,
    ))
    rem = limit - len(chosen)
    if rem <= 0:
        return chosen[:limit]
    if len(n_lng) > 1 or len(n_cty) > 1:
        buckets: dict[str, list[str]] = {}
        for s in matched:
            bk = ":".join([*( [s.country] if len(n_cty) > 1 else [] ), *( [s.languages[0] if s.languages else "unk"] if len(n_lng) > 1 else [] )]) or "all"
            buckets.setdefault(bk, []).append(s.id)
        chosen.extend(interleave_round_robin([buckets[k] for k in sorted(buckets)], rem))
    else:
        chosen.extend(s.id for s in matched[:rem])
    return chosen[:limit]


def select_channels_for_basket_criteria(
    all_candidates: list[Channel], countries: Optional[list[str]] = None, languages: Optional[list[str]] = None,
    categories: Optional[list[str]] = None, excluded_categories: Optional[list[str]] = None, search_query: str = "",
    manual_channel_ids: Optional[list[str]] = None, excluded_channel_ids: Optional[list[str]] = None, limit: int = 25,
) -> list[Channel]:
    by_id = {c.id: c for c in all_candidates}
    ids = _select_snaps([_snap_from_channel(c) for c in all_candidates], countries, languages, categories, excluded_categories, search_query, manual_channel_ids, excluded_channel_ids, limit)
    return [by_id[i] for i in ids if i in by_id]


def _resolve_builtin_pack_ids(snaps: list[ChannelSnap], pack_id: str, cap: int) -> list[str]:
    clean = [s for s in snaps if not s.is_geo_blocked and s.source_tier != "non_news"]
    if pack_id == "global_english":
        pool = sorted([s for s in clean if s.category in {"news", "business", "legislative"} and s.source_tier != "local_subchannel" and s.is_clean_eng], key=lambda s: _pref_rank(s, PREFERRED_ENGLISH_NEWS_PATTERNS))
        return [s.id for s in pool[:cap]]
    if pack_id == "multilingual_osint":
        quotas = (
            ("eng", max(6, cap // 3), PREFERRED_ENGLISH_NEWS_PATTERNS),
            ("ara", max(4, cap // 5), ("al jazeera", "al arabiya", "al hadath", "al araby", "al ghad", "al ekhbariya")),
            ("spa", max(4, cap // 6), ("dw", "france 24", "rt", "adn 40", "24", "noticias", "milenio", "tn")),
            ("fra", max(4, cap // 6), ("france 24", "bfm", "africanews", "tv5", "cgtn french", "al24")),
            ("rus", max(3, cap // 8), ("rt", "mir 24", "rbc", "izvestia", "360")),
            ("zho", max(2, cap // 10), ("cgtn", "cctv", "phoenix", "tvbs", "cti")),
        )
        out, picked = [], set()
        for lc, q, pats in quotas:
            lv = expand_lang_variants(lc)
            lp = sorted([s for s in clean if s.id not in picked and s.category in {"news", "business", "legislative"} and (s.is_clean_eng if lc == "eng" else bool(s.lang_variants & lv))], key=lambda s: _pref_rank(s, pats))
            for s in lp[:q]:
                if len(out) < cap:
                    out.append(s.id); picked.add(s.id)
        return out
    if pack_id == "us_national_civic":
        reg = sorted([s for s in clean if s.country == "US" and s.region is not None and s.source_tier != "local_subchannel" and (s.is_clean_eng or not s.languages)], key=lambda s: (0 if s.category in {"news", "legislative"} else 1, 0 if s.region in {"US-WA", "US-DC/WA"} else 1, -s.health_score, s.name))
        nat = sorted([s for s in clean if s.country == "US" and s.category in {"news", "business", "legislative"} and s.source_tier != "local_subchannel" and s.is_clean_eng], key=lambda s: _pref_rank(s, PREFERRED_ENGLISH_NEWS_PATTERNS))
        return list(dict.fromkeys([s.id for s in reg[: min(len(reg), max(10, cap // 2))]] + [s.id for s in nat]))[:cap]
    if pack_id == "global_markets":
        bp = ("bloomberg", "cnbc", "yahoo finance", "bfm business", "al arabiya business", "asharq business", "cheddar", "business", "finance", "market")
        biz = sorted([s for s in clean if "business" in s.categories], key=lambda s: _pref_rank(s, bp))
        eng = sorted([s for s in clean if s.category in {"news", "legislative"} and s.source_tier != "local_subchannel" and s.is_clean_eng], key=lambda s: _pref_rank(s, PREFERRED_ENGLISH_NEWS_PATTERNS))
        return list(dict.fromkeys([s.id for s in biz] + [s.id for s in eng]))[:cap]
    return []


def resolve_basket_channel_ids(session: Session, basket_id: str, limit: int = 25) -> tuple[str, ...]:
    ensure_builtin_baskets(session)
    idx = get_catalog_index(session)
    ck = (basket_id, int(limit or 0))
    if ck in idx.basket_ids_cache:
        return idx.basket_ids_cache[ck]
    b = session.get(StreamBasket, basket_id)
    cap = max(1, min(100, int(limit or (b.max_channels if b else 25))))
    ids = (
        tuple(_resolve_builtin_pack_ids(idx.snaps, basket_id, cap)) if (basket_id in STREAM_PACK_DEFINITIONS and (b is None or b.is_builtin)) else
        () if b is None else
        tuple(_select_snaps(idx.snaps, b.countries, b.languages, b.categories, b.excluded_categories, b.search_query, b.manual_channel_ids, b.excluded_channel_ids, cap))
    )
    idx.basket_ids_cache[ck] = ids
    return ids


def resolve_channels_for_basket_id(session: Session, basket_id: str, limit: int = 25) -> list[Channel]:
    ids = resolve_basket_channel_ids(session, basket_id, limit=limit)
    if not ids:
        return []
    rows = {c.id: c for c in session.query(Channel).filter(Channel.id.in_(ids)).all()}
    return [rows[i] for i in ids if i in rows]


def apply_basket(session: Session, basket_id: str, limit_override: Optional[int] = None, replace_existing: bool = True) -> dict[str, Any]:
    ensure_builtin_baskets(session)
    b = session.get(StreamBasket, basket_id)
    if b is None and basket_id not in STREAM_PACK_DEFINITIONS:
        raise ValueError(f"Basket '{basket_id}' not found")
    cap = max(1, min(100, int(limit_override or (b.max_channels if b else 25) or 25)))
    chosen_ids = resolve_basket_channel_ids(session, basket_id, limit=cap)
    chosen_set = set(chosen_ids)

    if replace_existing:
        session.query(Channel).filter(Channel.is_active.is_(True), Channel.is_pinned_rt.is_(False), ~Channel.id.in_(chosen_set or {"__none__"})).update({Channel.is_active: False}, synchronize_session=False)
    rows: dict[str, Channel] = {}
    if chosen_set:
        for r in session.query(Channel).filter(Channel.id.in_(chosen_set)).all():
            r.is_active, r.consecutive_failures = True, 0
            if r.health_score < 0.55:
                r.health_score = 0.65
            rows[r.id] = r
    for sb in session.query(StreamBasket).all():
        sb.is_active_basket = sb.id == basket_id
    if b is not None:
        b.updated_at = utcnow()
    session.commit()
    invalidate_catalog_index(session)

    chosen = [rows[i] for i in chosen_ids if i in rows]
    out: dict[str, Any] = {
        "pack_id": basket_id, "basket_id": basket_id,
        "label": b.name if b else str(STREAM_PACK_DEFINITIONS[basket_id]["label"]),
        "description": b.description if b else str(STREAM_PACK_DEFINITIONS[basket_id]["description"]),
        "activated_count": len(chosen), "channels": [c.to_dict() for c in chosen],
    }
    if b is not None:
        out["basket"] = b.to_dict()
    return out


def apply_stream_pack(session: Session, pack_id: str, limit: int = 25, replace_existing: bool = True) -> dict[str, Any]:
    return apply_basket(session, basket_id=pack_id, limit_override=limit, replace_existing=replace_existing)


def list_baskets(session: Session) -> list[dict[str, Any]]:
    ensure_builtin_baskets(session)
    return [r.to_dict() for r in session.query(StreamBasket).order_by(StreamBasket.is_active_basket.desc(), StreamBasket.is_builtin.asc(), StreamBasket.updated_at.desc()).all()]


def preview_basket_spec(
    session: Session, countries: Optional[list[str]] = None, languages: Optional[list[str]] = None,
    categories: Optional[list[str]] = None, excluded_categories: Optional[list[str]] = None, search_query: str = "",
    manual_channel_ids: Optional[list[str]] = None, excluded_channel_ids: Optional[list[str]] = None, limit: int = 25,
) -> dict[str, Any]:
    ids = _select_snaps(get_catalog_index(session).snaps, countries, languages, categories, excluded_categories, search_query, manual_channel_ids, excluded_channel_ids, limit)
    rows = {c.id: c for c in session.query(Channel).filter(Channel.id.in_(ids)).all()} if ids else {}
    sel = [rows[i] for i in ids if i in rows]
    return {"count": len(sel), "limit": limit, "channels": [c.to_dict() for c in sel]}


def upsert_custom_basket(
    session: Session, name: str, description: str = "", basket_id: Optional[str] = None,
    countries: Optional[list[str]] = None, languages: Optional[list[str]] = None,
    categories: Optional[list[str]] = None, excluded_categories: Optional[list[str]] = None,
    search_query: str = "", manual_channel_ids: Optional[list[str]] = None,
    excluded_channel_ids: Optional[list[str]] = None, max_channels: int = 25, auto_infill: Optional[bool] = None,
) -> StreamBasket:
    ensure_builtin_baskets(session)
    now = utcnow()
    n_cats = [c.strip().lower() for c in (categories or []) if c.strip()]
    ex_cats = [c.strip().lower() for c in excluded_categories if c.strip()] if excluded_categories is not None else sorted(NON_OSINT_CATEGORIES - set(n_cats))
    row = session.get(StreamBasket, basket_id) if basket_id else None
    if row is not None and row.is_builtin:
        row, basket_id = None, None
    if row is None:
        row = StreamBasket(id=basket_id or f"bsk-{uuid.uuid4().hex[:8]}", is_builtin=False, is_active_basket=False, created_at=now)
        session.add(row)
    row.name = (name or "").strip()[:120] or "Custom Stream Basket"
    row.description = description.strip()[:500]
    row.countries_json = json.dumps([c.strip().upper() for c in (countries or []) if c.strip()])
    row.languages_json = json.dumps(parse_and_normalize_languages(languages or []))
    row.categories_json = json.dumps(n_cats)
    row.excluded_categories_json = json.dumps(ex_cats)
    row.search_query = (search_query or "").strip()[:200]
    row.manual_channel_ids_json = json.dumps(list(dict.fromkeys(str(x).strip() for x in (manual_channel_ids or []) if str(x).strip())))
    row.excluded_channel_ids_json = json.dumps(list(dict.fromkeys(str(x).strip() for x in (excluded_channel_ids or []) if str(x).strip())))
    row.max_channels = max(1, min(100, int(max_channels or 25)))
    row.auto_infill = auto_infill
    row.updated_at = now
    session.commit()
    invalidate_catalog_index(session)
    return row


def delete_custom_basket(session: Session, basket_id: str) -> bool:
    b = session.get(StreamBasket, basket_id)
    if b is None or b.is_builtin:
        return False
    session.delete(b)
    session.commit()
    invalidate_catalog_index(session)
    return True


def reconcile_watch_driven_channels(session: Session, max_active_streams: int = 25) -> dict[str, Any]:
    from .models import Mission

    ensure_builtin_baskets(session)
    active_m = session.query(Mission).filter(Mission.status == "active").all()
    bucket_ids = list(dict.fromkeys(str(m.channel_scope.get("basket_id")).strip() for m in active_m if m.channel_scope and m.channel_scope.get("basket_id")))

    if bucket_ids:
        id_lists = [list(resolve_basket_channel_ids(session, bid, limit=max_active_streams)) for bid in bucket_ids]
        if any(not (m.channel_scope or {}).get("basket_id") for m in active_m):
            ab = session.query(StreamBasket).filter(StreamBasket.is_active_basket.is_(True)).first()
            if ab and ab.id not in bucket_ids:
                id_lists.append(list(resolve_basket_channel_ids(session, ab.id, limit=max_active_streams)))
        chosen_ids = interleave_round_robin(id_lists, max_active_streams)
        if chosen_ids:
            cs = set(chosen_ids)
            session.query(Channel).filter(Channel.is_active.is_(True), Channel.is_pinned_rt.is_(False), ~Channel.id.in_(cs)).update({Channel.is_active: False}, synchronize_session=False)
            session.query(Channel).filter(Channel.id.in_(cs)).update({Channel.is_active: True, Channel.consecutive_failures: 0}, synchronize_session=False)
            session.commit()
            invalidate_catalog_index(session)

    armed = session.query(func.count(Channel.id)).filter(Channel.is_active.is_(True)).scalar() or 0
    if armed == 0 and active_m:
        apply_basket(session, "global_english", limit_override=max_active_streams, replace_existing=True)
        armed = session.query(func.count(Channel.id)).filter(Channel.is_active.is_(True)).scalar() or 0
    return {"active_watch_count": len(active_m), "explicit_bucket_ids": bucket_ids, "armed_channel_count": int(armed)}


def pick_scoped_infill_standby(session: Session, benched_channel_id: str, global_auto_infill: bool = False, max_active_streams: int = 25) -> Optional[dict[str, Any]]:
    ab = session.query(StreamBasket).filter(StreamBasket.is_active_basket.is_(True)).first()
    if not (ab.auto_infill if (ab is not None and ab.auto_infill is not None) else global_auto_infill):
        return None
    if (session.query(func.count(Channel.id)).filter(Channel.is_active.is_(True)).scalar() or 0) >= max_active_streams:
        return None

    idx = get_catalog_index(session)
    benched = idx.by_id.get(benched_channel_id)
    standby = [s for s in idx.snaps if not s.is_active and not s.is_geo_blocked and s.id != benched_channel_id and s.consecutive_failures < 3 and s.health_score >= 0.35]
    if not standby:
        return None

    cand_ids: list[str] = []
    scope_label = "strict channel match"
    if ab is not None:
        if not (ab.countries or ab.languages or ab.categories or (ab.search_query or "").strip()) and ab.manual_channel_ids:
            ms = set(ab.manual_channel_ids)
            cand_ids, scope_label = [s.id for s in standby if s.id in ms], f"manual basket '{ab.name}'"
        else:
            cand_ids = _select_snaps(standby, ab.countries, ab.languages, ab.categories, ab.excluded_categories or sorted(NON_OSINT_CATEGORIES), ab.search_query, None, [benched_channel_id, *ab.excluded_channel_ids], 5)
            scope_label = f"basket '{ab.name}'"
    elif benched is not None:
        b_cats = [c for c in benched.categories if c not in NON_OSINT_CATEGORIES] or ["news", "business"]
        for c_opt in ([benched.country] if benched.country else None, None):
            cand_ids = _select_snaps(standby, c_opt, list(benched.languages) or None, b_cats, sorted(NON_OSINT_CATEGORIES), "", None, [benched_channel_id], 5)
            if cand_ids or not benched.languages:
                break
        scope_label = f"{benched.category} ({','.join(benched.languages) or 'any'})"

    promoted = session.get(Channel, cand_ids[0]) if cand_ids else None
    if promoted is None:
        return None
    promoted.is_active, promoted.consecutive_failures = True, 0
    session.commit()
    invalidate_catalog_index(session)
    return {"benched_channel_id": benched_channel_id, "benched_channel_name": benched.name if benched else benched_channel_id, "promoted_channel": promoted.to_dict(), "scope_label": scope_label}


def get_catalog_facets(session: Session) -> dict[str, Any]:
    idx = get_catalog_index(session)
    if idx.facets_cache is not None:
        return idx.facets_cache
    non_geo = [s for s in idx.snaps if not s.is_geo_blocked]
    cat_c, lang_c, cty_c, reg_c = Counter(), Counter(), Counter(), Counter()
    for s in non_geo:
        cat_c.update(s.categories); lang_c.update(s.languages)
        if s.country: cty_c[s.country] += 1
        if s.region: reg_c[s.region] += 1
    idx.facets_cache = {
        "total_non_geoblocked": len(non_geo),
        "categories": [{"id": c, "label": CATEGORY_LABELS.get(c, c.replace("_", " ").title()), "count": n, "is_osint": c not in NON_OSINT_CATEGORIES} for c, n in cat_c.most_common()],
        "languages": [{"code": l, "label": LANGUAGE_LABELS.get(l, l.upper()), "count": n} for l, n in lang_c.most_common(30)],
        "countries": [{"code": c, "count": n} for c, n in cty_c.most_common(60)],
        "regions": [{"code": r, "count": n} for r, n in reg_c.most_common(30)],
    }
    return idx.facets_cache
