from __future__ import annotations

import hashlib
import json
import logging
import re
import uuid
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from ..config import ALL_STREAMS_CATALOG_PATH, NEWS_CATALOG_PATH, TAXONOMY_PATH
from .models import Channel, StreamBasket

logger = logging.getLogger(__name__)

# Region hints for local US news stations (supports regional policy / state legislative tracking)
_US_REGION_HINTS: dict[str, str] = {
    "seattle": "US-WA",
    "washington": "US-DC/WA",
    "king 5": "US-WA",
    "kiro": "US-WA",
    "komo": "US-WA",
    "spokane": "US-WA",
    "tvw": "US-WA",
    "portland": "US-OR",
    "los angeles": "US-CA",
    "sacramento": "US-CA",
    "san francisco": "US-CA",
    "bay area": "US-CA",
    "san diego": "US-CA",
    "miami": "US-FL",
    "orlando": "US-FL",
    "tampa": "US-FL",
    "boston": "US-MA",
    "new york": "US-NY",
    "chicago": "US-IL",
    "baltimore": "US-MD",
    "dallas": "US-TX",
    "houston": "US-TX",
    "austin": "US-TX",
    "atlanta": "US-GA",
    "philadelphia": "US-PA",
    "pittsburgh": "US-PA",
    "minnesota": "US-MN",
    "minneapolis": "US-MN",
    "detroit": "US-MI",
    "denver": "US-CO",
    "colorado": "US-CO",
    "phoenix": "US-AZ",
    "arizona": "US-AZ",
}

# Known-clean English broadcast news/business channels prioritized for default activation
PREFERRED_ENGLISH_NEWS_PATTERNS: tuple[str, ...] = (
    "top stories by newsy",
    "scripps news",
    "newsy",
    "free speech tv",
    "al arabiya english",
    "sky news",
    "dw english",
    "france 24 english",
    "trt world",
    "nhk world",
    "cna",
    "cbs news",
    "abc news",
    "nbc news",
    "bloomberg",
    "yahoo finance",
    "cnbc",
    "euronews english",
    "al jazeera english",
    "c-span",
    "un web tv",
    "arirang",
    "cgtn",
    "rt india",
    "wion",
    "ndtv 24x7",
    "india today",
    "africanews english",
    "channels television",
    "gb news",
    "i24news english",
    "citynews",
    "today all day",
)

# Exclude South Asian / regional channels mislabeled as English in community catalogs
MISLABELED_ENG_EXCLUSIONS: tuple[str, ...] = (
    "dunya news",
    "cvr english",
    "mirror now",
    "dd mizoram",
    "abante",
    "traillers",
    "trailers",
    "payvand",
    "hornbill",
    "indywood",
)

# Non-OSINT / entertainment / commercial categories blocked from automatic infill unless explicitly requested
NON_OSINT_CATEGORIES: frozenset[str] = frozenset(
    {
        "shop",
        "music",
        "religious",
        "kids",
        "movies",
        "series",
        "sports",
        "comedy",
        "animation",
        "relax",
        "xxx",
        "cooking",
        "lifestyle",
        "auto",
        "outdoor",
    }
)

HIGH_SIGNAL_CATEGORIES: tuple[str, ...] = (
    "news",
    "business",
    "legislative",
    "weather",
    "documentary",
    "public",
    "education",
    "science",
)

_SUBCHANNEL_RE = re.compile(r"\b\d{1,2}\.\d\b")

# Bidirectional ISO-639-1 <-> ISO-639-3 canonical language map
_ISO_TO_CANONICAL_3: dict[str, str] = {
    "en": "eng",
    "eng": "eng",
    "english": "eng",
    "ar": "ara",
    "ara": "ara",
    "arabic": "ara",
    "es": "spa",
    "spa": "spa",
    "spanish": "spa",
    "fr": "fra",
    "fra": "fra",
    "fre": "fra",
    "french": "fra",
    "ru": "rus",
    "rus": "rus",
    "russian": "rus",
    "zh": "zho",
    "zho": "zho",
    "chi": "zho",
    "cmn": "zho",
    "yue": "zho",
    "chinese": "zho",
    "mandarin": "zho",
    "fa": "fas",
    "fas": "fas",
    "per": "fas",
    "farsi": "fas",
    "persian": "fas",
    "de": "deu",
    "deu": "deu",
    "ger": "deu",
    "german": "deu",
    "pt": "por",
    "por": "por",
    "portuguese": "por",
    "it": "ita",
    "ita": "ita",
    "italian": "ita",
    "ja": "jpn",
    "jpn": "jpn",
    "japanese": "jpn",
    "ko": "kor",
    "kor": "kor",
    "korean": "kor",
    "tr": "tur",
    "tur": "tur",
    "turkish": "tur",
    "hi": "hin",
    "hin": "hin",
    "hindi": "hin",
    "ur": "urd",
    "urd": "urd",
    "urdu": "urd",
    "uk": "ukr",
    "ukr": "ukr",
    "ukrainian": "ukr",
    "he": "heb",
    "heb": "heb",
    "hebrew": "heb",
    "nl": "nld",
    "nld": "nld",
    "dut": "nld",
    "dutch": "nld",
    "pl": "pol",
    "pol": "pol",
    "polish": "pol",
    "sv": "swe",
    "swe": "swe",
    "id": "ind",
    "ind": "ind",
    "vi": "vie",
    "vie": "vie",
    "th": "tha",
    "tha": "tha",
    "ca": "cat",
    "cat": "cat",
}

_CANONICAL_3_TO_2: dict[str, str] = {
    "eng": "en",
    "ara": "ar",
    "spa": "es",
    "fra": "fr",
    "rus": "ru",
    "zho": "zh",
    "fas": "fa",
    "deu": "de",
    "por": "pt",
    "ita": "it",
    "jpn": "ja",
    "kor": "ko",
    "tur": "tr",
    "hin": "hi",
    "urd": "ur",
    "ukr": "uk",
    "heb": "he",
    "nld": "nl",
    "pol": "pl",
    "swe": "sv",
    "ind": "id",
    "vie": "vi",
    "tha": "th",
    "cat": "ca",
}

LANGUAGE_LABELS: dict[str, str] = {
    "eng": "English",
    "ara": "Arabic",
    "spa": "Spanish",
    "fra": "French",
    "rus": "Russian",
    "zho": "Chinese",
    "fas": "Farsi / Persian",
    "deu": "German",
    "por": "Portuguese",
    "ita": "Italian",
    "jpn": "Japanese",
    "kor": "Korean",
    "tur": "Turkish",
    "hin": "Hindi",
    "urd": "Urdu",
    "ukr": "Ukrainian",
    "heb": "Hebrew",
    "nld": "Dutch",
    "pol": "Polish",
    "cat": "Catalan",
    "ind": "Indonesian",
}

CATEGORY_LABELS: dict[str, str] = {
    "news": "News & Current Affairs",
    "business": "Markets, Business & Finance",
    "legislative": "Legislative, C-SPAN & Civic",
    "weather": "Weather & Climate",
    "documentary": "Documentary & Geopolitics",
    "public": "Public Service Broadcast",
    "education": "Education & University",
    "science": "Science & Technology",
    "general": "General / Local Broadcast",
    "culture": "Culture & Society",
    "entertainment": "Entertainment & Variety",
    "sports": "Sports",
    "music": "Music & Radio",
    "movies": "Movies & Cinema",
    "series": "Series & Drama",
    "kids": "Kids & Family",
    "religious": "Religious",
    "shop": "Shopping & Infomercials",
    "lifestyle": "Lifestyle, Food & Travel",
    "custom": "Custom User Streams",
}


def parse_and_normalize_languages(raw: Any) -> list[str]:
    """
    Safely parses channel language metadata whether supplied as:
    - a list of strings `["ara", "eng"]`
    - a comma/space-delimited string `"ara, eng"` (as in famelack_all_tv_streams.json)
    - or a previously character-split list `["a", "r", "a", ",", " ", "e", "n", "g"]`
    Returns deduplicated canonical ISO-639-3 codes (e.g. `["ara", "eng"]`).
    """
    if not raw:
        return []

    tokens: list[str] = []
    if isinstance(raw, str):
        tokens = [t.strip().lower() for t in re.split(r"[,;/|\s]+", raw) if t.strip()]
    elif isinstance(raw, (list, tuple, set)):
        str_items = [str(x) for x in raw if x is not None]
        if str_items and all(len(x) <= 1 for x in str_items):
            rejoined = "".join(str_items)
            tokens = [t.strip().lower() for t in re.split(r"[,;/|\s]+", rejoined) if t.strip()]
        else:
            for item in str_items:
                for sub in re.split(r"[,;/|\s]+", item):
                    if sub.strip():
                        tokens.append(sub.strip().lower())

    normalized: list[str] = []
    for tok in tokens:
        clean = re.sub(r"[^a-z]", "", tok)
        if not clean or len(clean) < 2:
            continue
        canon = _ISO_TO_CANONICAL_3.get(clean, clean[:3])
        if canon not in normalized:
            normalized.append(canon)
    return normalized


def expand_lang_variants(code: str) -> set[str]:
    """Returns both ISO-639-3 and ISO-639-1 equivalents so 'en' and 'eng' always match."""
    c = (code or "").strip().lower()
    if not c:
        return set()
    canon3 = _ISO_TO_CANONICAL_3.get(c, c)
    out = {c, canon3}
    if canon3 in _CANONICAL_3_TO_2:
        out.add(_CANONICAL_3_TO_2[canon3])
    return out


def channel_matches_languages(ch_langs: list[str], target_langs: list[str]) -> bool:
    if not target_langs:
        return True
    wanted: set[str] = set()
    for tl in target_langs:
        wanted.update(expand_lang_variants(tl))
    ch_expanded: set[str] = set()
    for cl in ch_langs:
        ch_expanded.update(expand_lang_variants(cl))
    return bool(wanted & ch_expanded)


_TAXONOMY_CACHE: Optional[dict[str, dict[str, Any]]] = None


def _norm_lookup_name(s: str) -> str:
    s = (s or "").lower().strip()
    s = re.sub(r"\b(hd|sd|uhd|4k|fhd|tv|channel|live)\b", " ", s)
    s = re.sub(r"[^a-z0-9\u00c0-\u024f\u0400-\u04ff\u0600-\u06ff\u4e00-\u9fff]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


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
    except Exception as exc:
        logger.warning("Could not load taxonomy file %s: %s", taxonomy_path, exc)
        return {"exact": {}, "norm": {}}


# Keyword rules catching channels absent from or generic in upstream registries
_CATEGORY_KEYWORD_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "shop",
        (
            "qvc",
            "hsn",
            "home shopping",
            "teleshopping",
            "televenta",
            "ideal world",
            "juwelo",
            "shophq",
            "shop lc",
            "gems tv",
            "jtv",
            "shopping",
            "boutique tv",
        ),
    ),
    (
        "business",
        (
            "bloomberg",
            "cnbc",
            "yahoo finance",
            "bfm business",
            "al arabiya business",
            "asharq business",
            "business",
            "finance",
            "finanzas",
            "wirtschaft",
            "market",
            "rbc",
            "cheddar",
        ),
    ),
    (
        "legislative",
        (
            "c-span",
            "cspan",
            "parliament",
            "parlamento",
            "parlement",
            "bundestag",
            "congreso",
            "congresso",
            "senado",
            "knesset",
            "legislat",
            "city council",
            "county council",
            "un web tv",
            "cpac",
            "tvw",
            "gov tv",
        ),
    ),
    (
        "weather",
        (
            "weather",
            "accuweather",
            "weathernation",
            "fox weather",
            "meteo",
            "météo",
            "wetter",
            "clima",
        ),
    ),
    (
        "religious",
        (
            "ewtn",
            "daystar",
            "3abn",
            "tbn",
            "god tv",
            "gospel",
            "church",
            "catholic",
            "christian",
            "bible",
            "quran",
            "sunnah",
            "islam",
            "peace tv",
            "shalom",
            "hope channel",
            "aastha",
            "sanskar",
            "vatican",
            "iglesia",
            "católica",
        ),
    ),
    (
        "sports",
        (
            "espn",
            "bein sport",
            "fox sports",
            "cbs sports",
            "sky sports",
            "eurosport",
            "sport",
            "sports",
            "deportes",
            "fútbol",
            "futbol",
            "golf channel",
            "tennis channel",
            "nba tv",
            "nfl",
            "mlb",
            "nhl",
            "motorsport",
            "racing",
        ),
    ),
    (
        "music",
        (
            "mtv",
            "vh1",
            "vevo",
            "stingray",
            "trace urban",
            "music",
            "musica",
            "musique",
            "musik",
            "radio ",
            " fm",
            "hits tv",
            "k-pop",
            "deluxe music",
        ),
    ),
    (
        "kids",
        (
            "nickelodeon",
            "nick jr",
            "cartoon network",
            "pbs kids",
            "disney",
            "boomerang",
            "cbeebies",
            "baby tv",
            "kids",
            "infantil",
            "gulli",
        ),
    ),
    (
        "movies",
        (
            "movies",
            "movie",
            "cinema",
            "cine ",
            "film ",
            "films",
            "hallmark",
            "tcm",
        ),
    ),
    (
        "documentary",
        (
            "documentary",
            "nat geo",
            "national geographic",
            "discovery",
            "history channel",
            "curiosity",
            "smithsonian",
            "docu",
        ),
    ),
    (
        "news",
        (
            "news",
            "noticias",
            "akhbar",
            "إخبارية",
            "الجزيرة",
            "العربية",
            "الحدث",
            "euronews",
            "france 24",
            "dw ",
            "trt world",
            "nhk world",
            "al jazeera",
            "al arabiya",
            "al hadath",
            "al ghad",
            "cgtn",
            "wion",
            "ndtv",
            "india today",
            "africanews",
            "bfm tv",
            "bfmtv",
            "cnews",
            "lci",
            "tagesschau",
            "n-tv",
            "welt",
            "rainews",
            "tgcom24",
            "rtve 24h",
            "canal 24 horas",
            "milenio",
            "adn 40",
            "telesur",
            "mir 24",
            "izvestia",
            "free speech tv",
            "today all day",
            "i24news",
            "gb news",
            "talktv",
            "arirang",
            "cna",
            "info ",
            "infos",
            "haber",
            "nachrichten",
        ),
    ),
)


def classify_channel_taxonomy(
    name: str,
    country: str,
    seed_source: str = "all",
    taxonomy_db: Optional[dict[str, dict[str, Any]]] = None,
) -> tuple[str, list[str], Optional[str], str]:
    """
    Returns (primary_category, categories_list, network, source_tier).
    Combines official `iptv-org` channel registry with deterministic broadcast heuristics.
    """
    tax = taxonomy_db if taxonomy_db is not None else _load_taxonomy_lookup()
    c_up = (country or "").strip().upper()
    lname = (name or "").strip().lower()

    entry = tax.get("exact", {}).get(f"{c_up}:{lname}")
    if entry is None:
        nn = _norm_lookup_name(name)
        if nn:
            entry = tax.get("norm", {}).get(f"{c_up}:{nn}")

    cats: list[str] = []
    network: Optional[str] = None
    if entry:
        for c in entry.get("c") or []:
            if c == "news_or_civic":
                c = "news"
            if c and c not in cats:
                cats.append(c)
        if entry.get("n"):
            network = str(entry["n"]).strip()

    # Apply keyword rules so specialized shopping/business/legislative/news streams are never missed
    for rule_cat, patterns in _CATEGORY_KEYWORD_RULES:
        if any(pat in lname for pat in patterns):
            if rule_cat not in cats:
                cats.insert(0, rule_cat)

    if seed_source == "news_catalog" and not any(c in NON_OSINT_CATEGORIES for c in cats):
        if "news" not in cats and "business" not in cats and "legislative" not in cats:
            cats.append("news")

    # Normalize legacy category label
    cats = ["news" if c == "news_or_civic" else c for c in cats]
    if "comedy" in cats or "family" in cats or "woman" in cats:
        if "entertainment" not in cats:
            cats.append("entertainment")
    if "cooking" in cats or "travel" in cats:
        if "lifestyle" not in cats:
            cats.append("lifestyle")

    if not cats:
        cats = ["general"]

    # Choose primary category with OSINT clarity:
    # 1. If explicitly commercial/non-news (shop, religious, music, kids, sports, xxx) AND not a known news network -> surface that tag!
    if "shop" in cats:
        primary = "shop"
    elif "xxx" in cats:
        primary = "xxx"
    elif "religious" in cats and "news" not in cats:
        primary = "religious"
    elif "kids" in cats and "news" not in cats:
        primary = "kids"
    elif "music" in cats and "news" not in cats:
        primary = "music"
    elif "sports" in cats and "news" not in cats:
        primary = "sports"
    elif "business" in cats:
        primary = "business"
    elif "legislative" in cats:
        primary = "legislative"
    elif "news" in cats:
        primary = "news"
    elif "weather" in cats:
        primary = "weather"
    elif "documentary" in cats:
        primary = "documentary"
    else:
        primary = cats[0]

    # Put primary first in `cats`
    ordered_cats = [primary] + [c for c in cats if c != primary]

    # Determine source_tier
    is_subchannel = bool(_SUBCHANNEL_RE.search(name or ""))
    if primary in NON_OSINT_CATEGORIES or any(c in {"shop", "xxx"} for c in ordered_cats):
        tier = "non_news"
    elif primary == "business":
        tier = "business"
    elif primary == "legislative":
        tier = "civic_legislative"
    elif any(pat in lname for pat in PREFERRED_ENGLISH_NEWS_PATTERNS):
        tier = "flagship_news"
    elif is_subchannel and not network:
        tier = "local_subchannel"
    elif primary == "news":
        tier = "regional_news" if _infer_region(c_up, name) else "flagship_news"
    else:
        tier = "general"

    return primary, ordered_cats, network, tier


def _slug_id(country: str, name: str, nanoid: Optional[str] = None) -> str:
    if nanoid and nanoid.strip():
        return nanoid.strip()[:64]
    raw = f"{country.lower()}:{name.lower().strip()}"
    digest = hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]
    clean = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:32]
    return f"{country.lower()}-{clean}-{digest}"[:64]


def _infer_region(country: str, name: str) -> Optional[str]:
    if country.upper() != "US":
        return None
    lower = name.lower()
    for hint, code in _US_REGION_HINTS.items():
        if hint in lower:
            return code
    return None


def _extract_streams(entry: dict) -> list[str]:
    urls = entry.get("sources", {}).get("streams") or entry.get("streams") or []
    return [u.strip() for u in urls if isinstance(u, str) and u.strip().startswith("http")]


def seed_catalog_if_empty(
    session: Session,
    news_path: Path = NEWS_CATALOG_PATH,
    all_streams_path: Path = ALL_STREAMS_CATALOG_PATH,
    taxonomy_path: Path = TAXONOMY_PATH,
    initial_english_active_limit: int = 24,
) -> int:
    existing = session.query(func.count(Channel.id)).scalar() or 0
    if existing > 0:
        repair_and_enrich_catalog(session, taxonomy_path=taxonomy_path)
        ensure_builtin_baskets(session)
        return int(existing)

    tax_db = _load_taxonomy_lookup(taxonomy_path)
    seen_keys: set[tuple[str, str]] = set()
    to_insert: list[Channel] = []

    # 1. Load curated news_category.json first
    if news_path.exists():
        with open(news_path, encoding="utf-8-sig") as f:
            news_items = json.load(f)
        for item in news_items:
            urls = _extract_streams(item)
            if not urls:
                continue
            name = (item.get("name") or "").strip()
            if not name:
                continue
            country = (item.get("country") or "").strip().upper()
            dedupe_key = (country, name.lower())
            if dedupe_key in seen_keys:
                continue
            seen_keys.add(dedupe_key)

            langs = parse_and_normalize_languages(item.get("languages"))
            primary_cat, cats_list, network, tier = classify_channel_taxonomy(
                name=name, country=country, seed_source="news_catalog", taxonomy_db=tax_db
            )
            is_geo = bool(item.get("isGeoBlocked", False))

            to_insert.append(
                Channel(
                    id=_slug_id(country, name, item.get("nanoid")),
                    name=name,
                    country=country,
                    region=_infer_region(country, name),
                    languages_json=json.dumps(langs),
                    category=primary_cat,
                    categories_json=json.dumps(cats_list),
                    network=network,
                    source_tier=tier,
                    stream_urls_json=json.dumps(urls),
                    is_geo_blocked=is_geo,
                    is_active=False,
                    health_score=0.6 if not is_geo else 0.2,
                )
            )

    # 2. Load remaining global channels from famelack_all_tv_streams.json
    if all_streams_path.exists():
        with open(all_streams_path, encoding="utf-8-sig") as f:
            all_items = json.load(f)
        for item in all_items:
            urls = _extract_streams(item)
            if not urls:
                continue
            name = (item.get("name") or "").strip()
            if not name:
                continue
            country = (item.get("country") or "").strip().upper()
            dedupe_key = (country, name.lower())
            if dedupe_key in seen_keys:
                continue
            seen_keys.add(dedupe_key)

            langs = parse_and_normalize_languages(item.get("languages"))
            primary_cat, cats_list, network, tier = classify_channel_taxonomy(
                name=name, country=country, seed_source="all", taxonomy_db=tax_db
            )

            to_insert.append(
                Channel(
                    id=_slug_id(country, name),
                    name=name,
                    country=country,
                    region=_infer_region(country, name),
                    languages_json=json.dumps(langs),
                    category=primary_cat,
                    categories_json=json.dumps(cats_list),
                    network=network,
                    source_tier=tier,
                    stream_urls_json=json.dumps(urls),
                    is_geo_blocked=False,
                    is_active=False,
                    health_score=0.5,
                )
            )

    # 3. Auto-select an initial curated English News & Business starter pool
    english_candidates = [
        ch
        for ch in to_insert
        if ch.category in {"news", "business", "legislative"}
        and ch.source_tier not in {"non_news", "local_subchannel"}
        and not ch.is_geo_blocked
        and channel_matches_languages(json.loads(ch.languages_json or "[]"), ["eng"])
        and not any(excl in ch.name.lower() for excl in MISLABELED_ENG_EXCLUSIONS)
    ]

    def _priority_key(ch: Channel) -> tuple[int, int, str]:
        lname = ch.name.lower()
        for idx, pat in enumerate(PREFERRED_ENGLISH_NEWS_PATTERNS):
            if pat in lname:
                return (0, idx, ch.name)
        country_rank = 0 if ch.country in {"US", "UK", "GB", "CA", "AU"} else 1
        return (1, country_rank, ch.name)

    english_candidates.sort(key=_priority_key)
    for ch in english_candidates[:initial_english_active_limit]:
        ch.is_active = True
        ch.health_score = 0.75

    session.add_all(to_insert)
    session.commit()
    ensure_builtin_baskets(session)
    logger.info(
        "Seeded %d global channels (%d initial English news/business channels marked active)",
        len(to_insert),
        min(len(english_candidates), initial_english_active_limit),
    )
    return len(to_insert)


def repair_and_enrich_catalog(
    session: Session,
    taxonomy_path: Path = TAXONOMY_PATH,
) -> dict[str, int]:
    """
    Idempotently repairs single-character language arrays (from string iteration bug)
    and enriches all channels with structured multi-category taxonomy, network, and source_tier.
    """
    tax_db = _load_taxonomy_lookup(taxonomy_path)
    rows = session.query(Channel).all()
    repaired_langs = 0
    enriched_cats = 0

    for ch in rows:
        if ch.category == "custom":
            if not ch.categories_json or ch.categories_json == "[]":
                ch.categories_json = json.dumps(["custom"])
            continue

        raw_langs = ch.languages
        fixed_langs = parse_and_normalize_languages(raw_langs)
        # If live ASR verified a non-English language on a channel mislabeled as ['eng'], align catalog truth
        if ch.verified_lang and not ch.verified_lang.lower().startswith("en") and fixed_langs == ["eng"]:
            ver_norm = parse_and_normalize_languages([ch.verified_lang])
            if ver_norm:
                fixed_langs = ver_norm
        fixed_langs_json = json.dumps(fixed_langs)
        if fixed_langs_json != ch.languages_json:
            ch.languages_json = fixed_langs_json
            repaired_langs += 1

        seed_hint = "news_catalog" if ch.category in {"news", "business"} else "all"
        primary_cat, cats_list, network, tier = classify_channel_taxonomy(
            name=ch.name,
            country=ch.country,
            seed_source=seed_hint,
            taxonomy_db=tax_db,
        )
        new_cats_json = json.dumps(cats_list)
        if (
            ch.category != primary_cat
            or ch.categories_json != new_cats_json
            or ch.network != network
            or ch.source_tier != tier
        ):
            ch.category = primary_cat
            ch.categories_json = new_cats_json
            ch.network = network
            ch.source_tier = tier
            enriched_cats += 1

        if ch.region is None and ch.country == "US":
            reg = _infer_region(ch.country, ch.name)
            if reg:
                ch.region = reg

    if repaired_langs > 0 or enriched_cats > 0:
        session.commit()
        logger.info(
            "Catalog taxonomy sync: repaired %d language rows, enriched %d channel taxonomy records.",
            repaired_langs,
            enriched_cats,
        )
    return {"repaired_languages": repaired_langs, "enriched_taxonomy": enriched_cats}


def add_custom_channel(
    session: Session,
    name: str,
    stream_url: str,
    country: str = "US",
    language: str = "eng",
    category: str = "custom",
    region: Optional[str] = None,
    activate: bool = True,
) -> Channel:
    ch_id = _slug_id(country, name)
    langs = parse_and_normalize_languages(language) or ["eng"]
    existing = session.get(Channel, ch_id)
    if existing:
        urls = existing.stream_urls
        if stream_url not in urls:
            urls.insert(0, stream_url)
            existing.stream_urls_json = json.dumps(urls)
        existing.languages_json = json.dumps(langs)
        existing.is_active = activate
        session.commit()
        return existing

    cat_clean = (category or "custom").strip().lower()
    ch = Channel(
        id=ch_id,
        name=name.strip(),
        country=country.upper().strip()[:8],
        region=region or _infer_region(country, name),
        languages_json=json.dumps(langs),
        category=cat_clean,
        categories_json=json.dumps([cat_clean]),
        source_tier="custom",
        stream_urls_json=json.dumps([stream_url.strip()]),
        is_geo_blocked=False,
        is_active=activate,
        health_score=0.8,
    )
    session.add(ch)
    session.commit()
    return ch


STREAM_PACK_DEFINITIONS: dict[str, dict[str, Any]] = {
    "global_english": {
        "id": "global_english",
        "label": "Global English Flagship",
        "description": "Top international & domestic English news desks (US, UK, EU, MENA, APAC, Africa).",
        "languages": ["eng"],
        "countries": [],
        "categories": ["news", "business", "legislative"],
    },
    "multilingual_osint": {
        "id": "multilingual_osint",
        "label": "Multilingual Geopolitical Mix",
        "description": "Balanced 6-language OSINT matrix (English, Arabic, Spanish, French, Russian, Chinese) for narrative-split analysis.",
        "languages": ["eng", "ara", "spa", "fra", "rus", "zho"],
        "countries": [],
        "categories": ["news", "business", "legislative"],
    },
    "us_national_civic": {
        "id": "us_national_civic",
        "label": "US National & State Regional",
        "description": "US national news wires plus regional local stations (US-WA, CA, NY, TX, FL, MA, CO, MD) for state policy & civic tracking.",
        "languages": ["eng"],
        "countries": ["US"],
        "categories": ["news", "business", "legislative"],
    },
    "global_markets": {
        "id": "global_markets",
        "label": "Global Markets & Finance",
        "description": "Financial networks (Bloomberg, CNBC, Yahoo Finance, BFM Business, Al Arabiya Business) + macro news desks.",
        "languages": ["eng", "fra", "ara"],
        "countries": [],
        "categories": ["business", "news"],
    },
}


def ensure_builtin_baskets(session: Session) -> None:
    """Ensures the 4 flagship presets also exist as queryable StreamBasket rows."""
    now = datetime.now(timezone.utc)
    changed = False
    for pack_id, meta in STREAM_PACK_DEFINITIONS.items():
        existing = session.get(StreamBasket, pack_id)
        if existing is None:
            session.add(
                StreamBasket(
                    id=pack_id,
                    name=str(meta["label"]),
                    description=str(meta["description"]),
                    is_builtin=True,
                    is_active_basket=False,
                    countries_json=json.dumps(meta.get("countries") or []),
                    languages_json=json.dumps(meta.get("languages") or []),
                    categories_json=json.dumps(meta.get("categories") or ["news", "business"]),
                    excluded_categories_json=json.dumps(sorted(NON_OSINT_CATEGORIES)),
                    max_channels=25,
                    auto_infill=None,
                    created_at=now,
                    updated_at=now,
                )
            )
            changed = True
    if changed:
        session.commit()


def list_stream_packs() -> list[dict[str, object]]:
    return [dict(v) for v in STREAM_PACK_DEFINITIONS.values()]


def _is_clean_eng(ch: Channel) -> bool:
    return channel_matches_languages(ch.languages, ["eng"]) and not any(
        ex in ch.name.lower() for ex in MISLABELED_ENG_EXCLUSIONS
    )


def _pref_rank(ch: Channel, patterns: tuple[str, ...]) -> tuple[int, int, float, str]:
    lname = ch.name.lower()
    tier_penalty = 2 if ch.source_tier == "local_subchannel" else (3 if ch.source_tier == "non_news" else 0)
    for idx, pat in enumerate(patterns):
        if pat in lname:
            return (0, idx, -ch.health_score, ch.name)
    return (1 + tier_penalty, len(patterns) + 1, -ch.health_score, ch.name)


def select_channels_for_basket_criteria(
    all_candidates: list[Channel],
    countries: Optional[list[str]] = None,
    languages: Optional[list[str]] = None,
    categories: Optional[list[str]] = None,
    excluded_categories: Optional[list[str]] = None,
    search_query: str = "",
    manual_channel_ids: Optional[list[str]] = None,
    excluded_channel_ids: Optional[list[str]] = None,
    limit: int = 25,
) -> list[Channel]:
    """
    Evaluates arbitrary combinatorial Basket rules:
    - Explicit manual inclusions (`manual_channel_ids`) always take top priority.
    - Faceted filter (`countries`, `languages`, `categories`, `excluded_categories`, `search_query`)
      fills remaining slots up to `limit`, ranked by signal tier & stream health.
    - If `countries`/`languages`/`categories`/`search_query` are ALL empty and `manual_channel_ids`
      is non-empty, acts as a pure hand-picked manual Basket with zero uninvited channels.
    """
    excl_ids = {str(x) for x in (excluded_channel_ids or []) if x}
    manual_ids = [str(x) for x in (manual_channel_ids or []) if x and str(x) not in excl_ids]
    by_id = {c.id: c for c in all_candidates}

    chosen: list[Channel] = []
    picked_set: set[str] = set()

    for mid in manual_ids:
        ch = by_id.get(mid)
        if ch and ch.id not in picked_set:
            chosen.append(ch)
            picked_set.add(ch.id)
            if len(chosen) >= limit:
                return chosen[:limit]

    norm_countries = {c.strip().upper() for c in (countries or []) if c.strip()}
    norm_langs = [l.strip().lower() for l in (languages or []) if l.strip()]
    norm_cats = {c.strip().lower() for c in (categories or []) if c.strip()}
    s_clean = (search_query or "").strip().lower()

    has_dynamic_filter = bool(norm_countries or norm_langs or norm_cats or s_clean)
    if not has_dynamic_filter and manual_ids:
        # Pure manual selection basket — do not pad with random channels!
        return chosen[:limit]

    # Default safety rail: unless user explicitly asked for a non-OSINT category (e.g. 'sports' or 'shop'),
    # exclude shopping/adult/infomercial pollution when building dynamic pools.
    if excluded_categories is not None:
        excl_cats = {c.strip().lower() for c in excluded_categories if c.strip()} - norm_cats
    else:
        excl_cats = {"shop", "xxx"} - norm_cats

    matched: list[Channel] = []
    for ch in all_candidates:
        if ch.id in picked_set or ch.id in excl_ids or ch.is_geo_blocked:
            continue
        if norm_countries and ch.country.upper() not in norm_countries:
            continue
        if norm_langs:
            if not channel_matches_languages(ch.languages, norm_langs):
                continue
            if len(norm_langs) == 1 and "eng" in expand_lang_variants(norm_langs[0]):
                if any(ex in ch.name.lower() for ex in MISLABELED_ENG_EXCLUSIONS):
                    continue

        ch_cats = {c.lower() for c in ch.categories}
        if excl_cats and (ch_cats & excl_cats) and not (norm_cats & ch_cats):
            continue
        if norm_cats and not (ch_cats & norm_cats):
            continue

        if s_clean:
            hay = f"{ch.name} {ch.region or ''} {ch.country} {ch.network or ''}".lower()
            if s_clean not in hay:
                continue

        matched.append(ch)

    tier_order = {
        "flagship_news": 0,
        "business": 1,
        "civic_legislative": 1,
        "regional_news": 2,
        "custom": 2,
        "general": 3,
        "local_subchannel": 4,
        "non_news": 5,
    }

    def _rank_key(ch: Channel) -> tuple[int, int, int, float, str]:
        t_rank = tier_order.get(ch.source_tier or "general", 3)
        pref_hit = 999
        lname = ch.name.lower()
        for idx, pat in enumerate(PREFERRED_ENGLISH_NEWS_PATTERNS):
            if pat in lname:
                pref_hit = idx
                break
        fail_pen = 1 if (ch.consecutive_failures or 0) >= 3 else 0
        return (fail_pen, t_rank, pref_hit, -round(ch.health_score or 0.5, 3), ch.name)

    matched.sort(key=_rank_key)

    # If multiple countries or multiple languages were selected, interleave round-robin so one country
    # doesn't monopolize all 25 slots before smaller countries/languages get representation!
    if len(norm_langs) > 1 or len(norm_countries) > 1:
        buckets: dict[str, list[Channel]] = {}
        for ch in matched:
            key_parts = []
            if len(norm_countries) > 1:
                key_parts.append(ch.country.upper())
            if len(norm_langs) > 1:
                ch_l = ch.languages[0] if ch.languages else "unk"
                key_parts.append(ch_l)
            bkey = ":".join(key_parts) or "all"
            buckets.setdefault(bkey, []).append(ch)

        bucket_keys = sorted(buckets.keys())
        idx_map = {k: 0 for k in bucket_keys}
        while len(chosen) < limit:
            progressed = False
            for bk in bucket_keys:
                arr = buckets[bk]
                pos = idx_map[bk]
                if pos < len(arr):
                    cand = arr[pos]
                    idx_map[bk] = pos + 1
                    if cand.id not in picked_set:
                        chosen.append(cand)
                        picked_set.add(cand.id)
                        progressed = True
                        if len(chosen) >= limit:
                            break
            if not progressed:
                break
    else:
        for ch in matched:
            if len(chosen) >= limit:
                break
            chosen.append(ch)
            picked_set.add(ch.id)

    return chosen[:limit]


def apply_stream_pack(
    session: Session,
    pack_id: str,
    limit: int = 25,
    replace_existing: bool = True,
) -> dict[str, object]:
    ensure_builtin_baskets(session)
    # Also support applying custom basket IDs transparently via apply_stream_pack / Chief Agent
    basket = session.get(StreamBasket, pack_id)
    if pack_id not in STREAM_PACK_DEFINITIONS and basket is None:
        raise ValueError(f"Unknown stream pack or basket '{pack_id}'.")

    if basket is not None and not basket.is_builtin:
        return apply_basket(session, basket_id=pack_id, limit_override=limit, replace_existing=replace_existing)

    meta = STREAM_PACK_DEFINITIONS[pack_id]
    all_candidates = session.query(Channel).filter(Channel.is_geo_blocked.is_(False)).all()
    clean_pool = [c for c in all_candidates if c.source_tier != "non_news"]

    chosen: list[Channel] = []

    if pack_id == "global_english":
        pool = [
            c
            for c in clean_pool
            if c.category in {"news", "business", "legislative"}
            and c.source_tier != "local_subchannel"
            and _is_clean_eng(c)
        ]
        pool.sort(key=lambda c: _pref_rank(c, PREFERRED_ENGLISH_NEWS_PATTERNS))
        chosen = pool[:limit]

    elif pack_id == "multilingual_osint":
        quotas: list[tuple[str, int, tuple[str, ...]]] = [
            ("eng", max(6, limit // 3), PREFERRED_ENGLISH_NEWS_PATTERNS),
            ("ara", max(4, limit // 5), ("al jazeera", "al arabiya", "al hadath", "al araby", "al ghad", "al ekhbariya")),
            ("spa", max(4, limit // 6), ("dw", "france 24", "rt", "adn 40", "24", "noticias", "milenio", "tn")),
            ("fra", max(4, limit // 6), ("france 24", "bfm", "africanews", "tv5", "cgtn french", "al24")),
            ("rus", max(3, limit // 8), ("rt", "mir 24", "rbc", "izvestia", "360")),
            ("zho", max(2, limit // 10), ("cgtn", "cctv", "phoenix", "tvbs", "cti")),
        ]
        picked_ids: set[str] = set()
        for lang_code, quota, pats in quotas:
            lang_pool = [
                c
                for c in clean_pool
                if c.id not in picked_ids
                and c.category in {"news", "business", "legislative"}
                and (_is_clean_eng(c) if lang_code == "eng" else channel_matches_languages(c.languages, [lang_code]))
            ]
            lang_pool.sort(key=lambda c: _pref_rank(c, pats))
            for ch in lang_pool[:quota]:
                if len(chosen) < limit:
                    chosen.append(ch)
                    picked_ids.add(ch.id)

    elif pack_id == "us_national_civic":
        regional = [
            c
            for c in clean_pool
            if c.country == "US"
            and c.region is not None
            and c.source_tier != "local_subchannel"
            and (_is_clean_eng(c) or not c.languages)
        ]
        regional.sort(
            key=lambda c: (
                0 if c.category in {"news", "legislative"} else 1,
                0 if c.region in {"US-WA", "US-DC/WA"} else 1,
                -c.health_score,
                c.name,
            )
        )
        us_national = [
            c
            for c in clean_pool
            if c.country == "US"
            and c.category in {"news", "business", "legislative"}
            and c.source_tier != "local_subchannel"
            and _is_clean_eng(c)
        ]
        us_national.sort(key=lambda c: _pref_rank(c, PREFERRED_ENGLISH_NEWS_PATTERNS))

        picked_ids = set()
        reg_quota = min(len(regional), max(10, limit // 2))
        for ch in regional[:reg_quota]:
            chosen.append(ch)
            picked_ids.add(ch.id)
        for ch in us_national:
            if len(chosen) >= limit:
                break
            if ch.id not in picked_ids:
                chosen.append(ch)
                picked_ids.add(ch.id)

    elif pack_id == "global_markets":
        biz_pats = (
            "bloomberg",
            "cnbc",
            "yahoo finance",
            "bfm business",
            "al arabiya business",
            "asharq business",
            "cheddar",
            "business",
            "finance",
            "market",
        )
        biz_pool = [c for c in clean_pool if "business" in c.categories]
        biz_pool.sort(key=lambda c: _pref_rank(c, biz_pats))
        eng_news = [
            c
            for c in clean_pool
            if c.category in {"news", "legislative"} and c.source_tier != "local_subchannel" and _is_clean_eng(c)
        ]
        eng_news.sort(key=lambda c: _pref_rank(c, PREFERRED_ENGLISH_NEWS_PATTERNS))

        picked_ids = set()
        for ch in biz_pool + eng_news:
            if len(chosen) >= limit:
                break
            if ch.id not in picked_ids:
                chosen.append(ch)
                picked_ids.add(ch.id)

    chosen_ids = {c.id for c in chosen}
    for row in session.query(Channel).all():
        if row.id in chosen_ids:
            row.is_active = True
            row.consecutive_failures = 0
            if row.health_score < 0.55:
                row.health_score = 0.65
        elif replace_existing and row.is_active and not row.is_pinned_rt:
            row.is_active = False

    # Mark active basket in DB
    for b in session.query(StreamBasket).all():
        b.is_active_basket = b.id == pack_id

    session.commit()
    return {
        "pack_id": pack_id,
        "basket_id": pack_id,
        "label": meta["label"],
        "description": meta["description"],
        "activated_count": len(chosen),
        "channels": [c.to_dict() for c in chosen],
    }


def list_baskets(session: Session) -> list[dict[str, Any]]:
    ensure_builtin_baskets(session)
    rows = (
        session.query(StreamBasket)
        .order_by(StreamBasket.is_active_basket.desc(), StreamBasket.is_builtin.asc(), StreamBasket.updated_at.desc())
        .all()
    )
    return [r.to_dict() for r in rows]


def preview_basket_spec(
    session: Session,
    countries: Optional[list[str]] = None,
    languages: Optional[list[str]] = None,
    categories: Optional[list[str]] = None,
    excluded_categories: Optional[list[str]] = None,
    search_query: str = "",
    manual_channel_ids: Optional[list[str]] = None,
    excluded_channel_ids: Optional[list[str]] = None,
    limit: int = 25,
) -> dict[str, Any]:
    all_candidates = session.query(Channel).all()
    selected = select_channels_for_basket_criteria(
        all_candidates=all_candidates,
        countries=countries,
        languages=languages,
        categories=categories,
        excluded_categories=excluded_categories,
        search_query=search_query,
        manual_channel_ids=manual_channel_ids,
        excluded_channel_ids=excluded_channel_ids,
        limit=limit,
    )
    return {
        "count": len(selected),
        "limit": limit,
        "channels": [c.to_dict() for c in selected],
    }


def upsert_custom_basket(
    session: Session,
    name: str,
    description: str = "",
    basket_id: Optional[str] = None,
    countries: Optional[list[str]] = None,
    languages: Optional[list[str]] = None,
    categories: Optional[list[str]] = None,
    excluded_categories: Optional[list[str]] = None,
    search_query: str = "",
    manual_channel_ids: Optional[list[str]] = None,
    excluded_channel_ids: Optional[list[str]] = None,
    max_channels: int = 25,
    auto_infill: Optional[bool] = None,
) -> StreamBasket:
    ensure_builtin_baskets(session)
    now = datetime.now(timezone.utc)
    clean_name = (name or "").strip()[:120] or "Custom Stream Basket"

    norm_countries = [c.strip().upper() for c in (countries or []) if c.strip()]
    norm_langs = parse_and_normalize_languages(languages or [])
    norm_cats = [c.strip().lower() for c in (categories or []) if c.strip()]
    norm_excl_cats = (
        [c.strip().lower() for c in excluded_categories if c.strip()]
        if excluded_categories is not None
        else sorted(NON_OSINT_CATEGORIES - set(norm_cats))
    )
    norm_manual = list(dict.fromkeys(str(x).strip() for x in (manual_channel_ids or []) if str(x).strip()))
    norm_excl_ids = list(dict.fromkeys(str(x).strip() for x in (excluded_channel_ids or []) if str(x).strip()))

    row: Optional[StreamBasket] = session.get(StreamBasket, basket_id) if basket_id else None
    if row is not None and row.is_builtin:
        # Clone instead of mutating a built-in preset
        row = None
        basket_id = None

    if row is None:
        new_id = basket_id or f"bsk-{uuid.uuid4().hex[:8]}"
        row = StreamBasket(
            id=new_id,
            name=clean_name,
            description=description.strip()[:500],
            is_builtin=False,
            is_active_basket=False,
            countries_json=json.dumps(norm_countries),
            languages_json=json.dumps(norm_langs),
            categories_json=json.dumps(norm_cats),
            excluded_categories_json=json.dumps(norm_excl_cats),
            search_query=(search_query or "").strip()[:200],
            manual_channel_ids_json=json.dumps(norm_manual),
            excluded_channel_ids_json=json.dumps(norm_excl_ids),
            max_channels=max(1, min(100, int(max_channels or 25))),
            auto_infill=auto_infill,
            created_at=now,
            updated_at=now,
        )
        session.add(row)
    else:
        row.name = clean_name
        row.description = description.strip()[:500]
        row.countries_json = json.dumps(norm_countries)
        row.languages_json = json.dumps(norm_langs)
        row.categories_json = json.dumps(norm_cats)
        row.excluded_categories_json = json.dumps(norm_excl_cats)
        row.search_query = (search_query or "").strip()[:200]
        row.manual_channel_ids_json = json.dumps(norm_manual)
        row.excluded_channel_ids_json = json.dumps(norm_excl_ids)
        row.max_channels = max(1, min(100, int(max_channels or 25)))
        row.auto_infill = auto_infill
        row.updated_at = now

    session.commit()
    return row


def apply_basket(
    session: Session,
    basket_id: str,
    limit_override: Optional[int] = None,
    replace_existing: bool = True,
) -> dict[str, Any]:
    ensure_builtin_baskets(session)
    basket = session.get(StreamBasket, basket_id)
    if basket is None:
        raise ValueError(f"Basket '{basket_id}' not found")

    if basket.is_builtin and basket.id in STREAM_PACK_DEFINITIONS:
        return apply_stream_pack(
            session,
            pack_id=basket.id,
            limit=limit_override or basket.max_channels,
            replace_existing=replace_existing,
        )

    cap = max(1, min(100, int(limit_override or basket.max_channels or 25)))
    all_rows = session.query(Channel).all()
    chosen = select_channels_for_basket_criteria(
        all_candidates=all_rows,
        countries=basket.countries,
        languages=basket.languages,
        categories=basket.categories,
        excluded_categories=basket.excluded_categories,
        search_query=basket.search_query,
        manual_channel_ids=basket.manual_channel_ids,
        excluded_channel_ids=basket.excluded_channel_ids,
        limit=cap,
    )

    chosen_ids = {c.id for c in chosen}
    for row in all_rows:
        if row.id in chosen_ids:
            row.is_active = True
            row.consecutive_failures = 0
            if row.health_score < 0.55:
                row.health_score = 0.65
        elif replace_existing and row.is_active and not row.is_pinned_rt:
            row.is_active = False

    for b in session.query(StreamBasket).all():
        b.is_active_basket = b.id == basket.id
    basket.updated_at = datetime.now(timezone.utc)
    session.commit()

    return {
        "pack_id": basket.id,
        "basket_id": basket.id,
        "label": basket.name,
        "description": basket.description,
        "activated_count": len(chosen),
        "basket": basket.to_dict(),
        "channels": [c.to_dict() for c in chosen],
    }


def delete_custom_basket(session: Session, basket_id: str) -> bool:
    basket = session.get(StreamBasket, basket_id)
    if basket is None or basket.is_builtin:
        return False
    session.delete(basket)
    session.commit()
    return True


def resolve_channels_for_basket_id(
    session: Session,
    basket_id: str,
    limit: int = 25,
) -> list[Channel]:
    """
    Non-destructively resolves the Channel list for any built-in pack ID or custom StreamBasket ID
    without mutating global Channel.is_active flags.
    """
    ensure_builtin_baskets(session)
    basket = session.get(StreamBasket, basket_id)
    cap = max(1, min(100, int(limit or (basket.max_channels if basket else 25))))

    if basket_id in STREAM_PACK_DEFINITIONS and (basket is None or basket.is_builtin):
        all_candidates = session.query(Channel).filter(Channel.is_geo_blocked.is_(False)).all()
        clean_pool = [c for c in all_candidates if c.source_tier != "non_news"]
        if basket_id == "global_english":
            pool = [
                c
                for c in clean_pool
                if c.category in {"news", "business", "legislative"}
                and c.source_tier != "local_subchannel"
                and _is_clean_eng(c)
            ]
            pool.sort(key=lambda c: _pref_rank(c, PREFERRED_ENGLISH_NEWS_PATTERNS))
            return pool[:cap]
        if basket_id == "multilingual_osint":
            quotas: list[tuple[str, int, tuple[str, ...]]] = [
                ("eng", max(6, cap // 3), PREFERRED_ENGLISH_NEWS_PATTERNS),
                ("ara", max(4, cap // 5), ("al jazeera", "al arabiya", "al hadath", "al araby", "al ghad", "al ekhbariya")),
                ("spa", max(4, cap // 6), ("dw", "france 24", "rt", "adn 40", "24", "noticias", "milenio", "tn")),
                ("fra", max(4, cap // 6), ("france 24", "bfm", "africanews", "tv5", "cgtn french", "al24")),
                ("rus", max(3, cap // 8), ("rt", "mir 24", "rbc", "izvestia", "360")),
                ("zho", max(2, cap // 10), ("cgtn", "cctv", "phoenix", "tvbs", "cti")),
            ]
            chosen: list[Channel] = []
            picked_ids: set[str] = set()
            for lang_code, quota, pats in quotas:
                lang_pool = [
                    c
                    for c in clean_pool
                    if c.id not in picked_ids
                    and c.category in {"news", "business", "legislative"}
                    and (_is_clean_eng(c) if lang_code == "eng" else channel_matches_languages(c.languages, [lang_code]))
                ]
                lang_pool.sort(key=lambda c: _pref_rank(c, pats))
                for ch in lang_pool[:quota]:
                    if len(chosen) < cap:
                        chosen.append(ch)
                        picked_ids.add(ch.id)
            return chosen
        if basket_id == "us_national_civic":
            regional = [
                c
                for c in clean_pool
                if c.country == "US"
                and c.region is not None
                and c.source_tier != "local_subchannel"
                and (_is_clean_eng(c) or not c.languages)
            ]
            regional.sort(
                key=lambda c: (
                    0 if c.category in {"news", "legislative"} else 1,
                    0 if c.region in {"US-WA", "US-DC/WA"} else 1,
                    -c.health_score,
                    c.name,
                )
            )
            us_national = [
                c
                for c in clean_pool
                if c.country == "US"
                and c.category in {"news", "business", "legislative"}
                and c.source_tier != "local_subchannel"
                and _is_clean_eng(c)
            ]
            us_national.sort(key=lambda c: _pref_rank(c, PREFERRED_ENGLISH_NEWS_PATTERNS))
            chosen = []
            picked_ids = set()
            for ch in regional[: min(len(regional), max(10, cap // 2))] + us_national:
                if len(chosen) >= cap:
                    break
                if ch.id not in picked_ids:
                    chosen.append(ch)
                    picked_ids.add(ch.id)
            return chosen
        if basket_id == "global_markets":
            biz_pats = (
                "bloomberg", "cnbc", "yahoo finance", "bfm business",
                "al arabiya business", "asharq business", "cheddar", "business", "finance", "market",
            )
            biz_pool = [c for c in clean_pool if "business" in c.categories]
            biz_pool.sort(key=lambda c: _pref_rank(c, biz_pats))
            eng_news = [
                c
                for c in clean_pool
                if c.category in {"news", "legislative"} and c.source_tier != "local_subchannel" and _is_clean_eng(c)
            ]
            eng_news.sort(key=lambda c: _pref_rank(c, PREFERRED_ENGLISH_NEWS_PATTERNS))
            chosen = []
            picked_ids = set()
            for ch in biz_pool + eng_news:
                if len(chosen) >= cap:
                    break
                if ch.id not in picked_ids:
                    chosen.append(ch)
                    picked_ids.add(ch.id)
            return chosen

    if basket is None:
        return []

    all_rows = session.query(Channel).all()
    return select_channels_for_basket_criteria(
        all_candidates=all_rows,
        countries=basket.countries,
        languages=basket.languages,
        categories=basket.categories,
        excluded_categories=basket.excluded_categories,
        search_query=basket.search_query,
        manual_channel_ids=basket.manual_channel_ids,
        excluded_channel_ids=basket.excluded_channel_ids,
        limit=cap,
    )


def reconcile_watch_driven_channels(
    session: Session,
    max_active_streams: int = 25,
) -> dict[str, Any]:
    """
    Ensures active TV channels reflect the union of Channel Buckets assigned to currently
    active (`ON`) Watches while respecting `max_active_streams` and pinned stations.
    """
    from .models import Mission

    ensure_builtin_baskets(session)
    active_missions = session.query(Mission).filter(Mission.status == "active").all()
    explicit_bucket_ids = list(
        dict.fromkeys(
            str(m.channel_scope.get("basket_id")).strip()
            for m in active_missions
            if m.channel_scope and m.channel_scope.get("basket_id")
        )
    )

    if explicit_bucket_ids:
        # Interleave channels round-robin across all distinct Buckets requested by ON Watches
        bucket_lists = [
            resolve_channels_for_basket_id(session, bid, limit=max_active_streams)
            for bid in explicit_bucket_ids
        ]
        bucket_lists = [bl for bl in bucket_lists if bl]
        if bucket_lists:
            has_default_watch = any(
                not (m.channel_scope or {}).get("basket_id") for m in active_missions
            )
            if has_default_watch:
                active_bsk = (
                    session.query(StreamBasket)
                    .filter(StreamBasket.is_active_basket.is_(True))
                    .first()
                )
                if active_bsk and active_bsk.id not in explicit_bucket_ids:
                    bucket_lists.append(
                        resolve_channels_for_basket_id(session, active_bsk.id, limit=max_active_streams)
                    )

            chosen_ids: list[str] = []
            seen: set[str] = set()
            idx_map = {i: 0 for i in range(len(bucket_lists))}
            while len(chosen_ids) < max_active_streams:
                progressed = False
                for i, bl in enumerate(bucket_lists):
                    pos = idx_map[i]
                    if pos < len(bl):
                        idx_map[i] = pos + 1
                        cid = bl[pos].id
                        if cid not in seen:
                            chosen_ids.append(cid)
                            seen.add(cid)
                            progressed = True
                            if len(chosen_ids) >= max_active_streams:
                                break
                if not progressed:
                    break

            if chosen_ids:
                chosen_set = set(chosen_ids)
                for ch in session.query(Channel).all():
                    if ch.id in chosen_set:
                        ch.is_active = True
                        ch.consecutive_failures = 0
                    elif ch.is_active and not ch.is_pinned_rt:
                        ch.is_active = False
                session.commit()

    armed_count = session.query(Channel).filter(Channel.is_active.is_(True)).count()
    if armed_count == 0 and active_missions:
        apply_stream_pack(session, pack_id="global_english", limit=max_active_streams, replace_existing=True)
        armed_count = session.query(Channel).filter(Channel.is_active.is_(True)).count()

    return {
        "active_watch_count": len(active_missions),
        "explicit_bucket_ids": explicit_bucket_ids,
        "armed_channel_count": int(armed_count),
    }


def pick_scoped_infill_standby(
    session: Session,
    benched_channel_id: str,
    global_auto_infill: bool = False,
    max_active_streams: int = 25,
) -> Optional[dict[str, Any]]:
    """
    Opt-in, contamination-safe standby replacement when a live stream is auto-benched:
    - Checks active StreamBasket's `auto_infill` override first, otherwise `global_auto_infill`.
    - If False (default), returns None immediately — never modifies the user's channel selection.
    - If True:
      * For a pure manual Basket (no dynamic filters), NEVER adds unpicked channels.
      * Otherwise selects the single highest-health inactive standby channel strictly matching
        the active Basket's countries, languages, and categories (or, if no Basket is active,
        matching the benched channel's country + language + category while blocking NON_OSINT_CATEGORIES).
    """
    active_basket = (
        session.query(StreamBasket)
        .filter(StreamBasket.is_active_basket.is_(True))
        .first()
    )

    effective_infill = (
        active_basket.auto_infill
        if (active_basket is not None and active_basket.auto_infill is not None)
        else global_auto_infill
    )
    if not effective_infill:
        return None

    active_count = session.query(func.count(Channel.id)).filter(Channel.is_active.is_(True)).scalar() or 0
    if active_count >= max_active_streams:
        return None

    benched = session.get(Channel, benched_channel_id)
    standby_pool = (
        session.query(Channel)
        .filter(
            Channel.is_active.is_(False),
            Channel.is_geo_blocked.is_(False),
            Channel.id != benched_channel_id,
            Channel.consecutive_failures < 3,
            Channel.health_score >= 0.35,
        )
        .all()
    )
    if not standby_pool:
        return None

    candidates: list[Channel] = []
    scope_label = "strict channel match"

    if active_basket is not None:
        has_filters = bool(
            active_basket.countries
            or active_basket.languages
            or active_basket.categories
            or (active_basket.search_query or "").strip()
        )
        if not has_filters and active_basket.manual_channel_ids:
            # Pure manual basket: only infill from remaining manual_channel_ids if any exist
            manual_standby = [c for c in standby_pool if c.id in set(active_basket.manual_channel_ids)]
            candidates = manual_standby
            scope_label = f"manual basket '{active_basket.name}'"
        else:
            candidates = select_channels_for_basket_criteria(
                all_candidates=standby_pool,
                countries=active_basket.countries,
                languages=active_basket.languages,
                categories=active_basket.categories,
                excluded_categories=active_basket.excluded_categories or sorted(NON_OSINT_CATEGORIES),
                search_query=active_basket.search_query,
                excluded_channel_ids=[benched_channel_id, *active_basket.excluded_channel_ids],
                limit=5,
            )
            scope_label = f"basket '{active_basket.name}'"
    elif benched is not None:
        # No active basket: match benched station's exact language & category, blocking non-OSINT categories
        b_cats = [c for c in benched.categories if c not in NON_OSINT_CATEGORIES] or ["news", "business"]
        candidates = select_channels_for_basket_criteria(
            all_candidates=standby_pool,
            countries=[benched.country] if benched.country else None,
            languages=benched.languages or None,
            categories=b_cats,
            excluded_categories=sorted(NON_OSINT_CATEGORIES),
            excluded_channel_ids=[benched_channel_id],
            limit=5,
        )
        if not candidates and benched.languages:
            # Relax country while keeping exact language + strict OSINT category
            candidates = select_channels_for_basket_criteria(
                all_candidates=standby_pool,
                countries=None,
                languages=benched.languages,
                categories=b_cats,
                excluded_categories=sorted(NON_OSINT_CATEGORIES),
                excluded_channel_ids=[benched_channel_id],
                limit=5,
            )
        scope_label = f"{benched.category} ({','.join(benched.languages) or 'any'})"

    if not candidates:
        return None

    promoted = candidates[0]
    promoted.is_active = True
    promoted.consecutive_failures = 0
    session.commit()
    logger.info(
        "Opt-in Auto-Infill promoted '%s' (%s, %s) to replace benched '%s' [%s]",
        promoted.name,
        promoted.country,
        promoted.category,
        benched.name if benched else benched_channel_id,
        scope_label,
    )
    return {
        "benched_channel_id": benched_channel_id,
        "benched_channel_name": benched.name if benched else benched_channel_id,
        "promoted_channel": promoted.to_dict(),
        "scope_label": scope_label,
    }


def get_catalog_facets(session: Session) -> dict[str, Any]:
    """Computes live channel counts across categories, languages, countries, and US regions for the Basket Builder."""
    rows = session.query(Channel).filter(Channel.is_geo_blocked.is_(False)).all()
    cat_counts: Counter[str] = Counter()
    lang_counts: Counter[str] = Counter()
    country_counts: Counter[str] = Counter()
    region_counts: Counter[str] = Counter()

    for ch in rows:
        for c in ch.categories:
            cat_counts[c] += 1
        for l in ch.languages:
            lang_counts[l] += 1
        if ch.country:
            country_counts[ch.country] += 1
        if ch.region:
            region_counts[ch.region] += 1

    categories_out = [
        {
            "id": cat_id,
            "label": CATEGORY_LABELS.get(cat_id, cat_id.replace("_", " ").title()),
            "count": count,
            "is_osint": cat_id not in NON_OSINT_CATEGORIES,
        }
        for cat_id, count in cat_counts.most_common()
    ]
    languages_out = [
        {
            "code": lang_code,
            "label": LANGUAGE_LABELS.get(lang_code, lang_code.upper()),
            "count": count,
        }
        for lang_code, count in lang_counts.most_common(30)
    ]
    countries_out = [
        {"code": c_code, "count": count}
        for c_code, count in country_counts.most_common(60)
    ]
    regions_out = [
        {"code": r_code, "count": count}
        for r_code, count in region_counts.most_common(30)
    ]

    return {
        "total_non_geoblocked": len(rows),
        "categories": categories_out,
        "languages": languages_out,
        "countries": countries_out,
        "regions": regions_out,
    }
