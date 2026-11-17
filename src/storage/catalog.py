from __future__ import annotations

import hashlib
import json
import logging
import re
from pathlib import Path
from typing import Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from ..config import ALL_STREAMS_CATALOG_PATH, NEWS_CATALOG_PATH
from .models import Channel

logger = logging.getLogger(__name__)

# Region hints for local US news stations (supports regional policy / state legislative tracking)
_US_REGION_HINTS: dict[str, str] = {
    "seattle": "US-WA",
    "washington": "US-DC/WA",
    "king 5": "US-WA",
    "kiro": "US-WA",
    "komo": "US-WA",
    "spokane": "US-WA",
    "portland": "US-OR",
    "los angeles": "US-CA",
    "sacramento": "US-CA",
    "san francisco": "US-CA",
    "bay area": "US-CA",
    "miami": "US-FL",
    "boston": "US-MA",
    "new york": "US-NY",
    "chicago": "US-IL",
    "baltimore": "US-MD",
    "dallas": "US-TX",
    "houston": "US-TX",
    "atlanta": "US-GA",
    "philadelphia": "US-PA",
    "pittsburgh": "US-PA",
    "minnesota": "US-MN",
    "detroit": "US-MI",
    "denver": "US-CO",
    "colorado": "US-CO",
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
)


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
    initial_english_active_limit: int = 24,
) -> int:
    existing = session.query(func.count(Channel.id)).scalar() or 0
    if existing > 0:
        return int(existing)

    seen_keys: set[tuple[str, str]] = set()
    to_insert: list[Channel] = []

    # 1. Load curated news_category.json first (highest signal for OSINT / news / business)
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

            langs = [str(x).lower() for x in (item.get("languages") or []) if x]
            cat = "business" if any(k in name.lower() for k in ("business", "finance", "bloomberg", "cnbc", "market")) else "news"
            is_geo = bool(item.get("isGeoBlocked", False))

            to_insert.append(
                Channel(
                    id=_slug_id(country, name, item.get("nanoid")),
                    name=name,
                    country=country,
                    region=_infer_region(country, name),
                    languages_json=json.dumps(langs),
                    category=cat,
                    stream_urls_json=json.dumps(urls),
                    is_geo_blocked=is_geo,
                    is_active=False,
                    health_score=0.6 if not is_geo else 0.2,
                )
            )

    # 2. Load remaining global channels from famelack_all_tv_streams.json so global/local channels are queryable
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

            langs = [str(x).lower() for x in (item.get("languages") or []) if x]
            lname = name.lower()
            if any(k in lname for k in ("business", "finance", "bloomberg", "cnbc")):
                cat = "business"
            elif any(k in lname for k in ("news", "noticias", "akhbar", "info", "press", "parliament", "c-span", "gov", "legislat")):
                cat = "news_or_civic"
            else:
                cat = "general"

            to_insert.append(
                Channel(
                    id=_slug_id(country, name),
                    name=name,
                    country=country,
                    region=_infer_region(country, name),
                    languages_json=json.dumps(langs),
                    category=cat,
                    stream_urls_json=json.dumps(urls),
                    is_geo_blocked=False,
                    is_active=False,
                    health_score=0.5,
                )
            )

    # 3. Auto-select an initial curated English News & Business starter pool (up to initial_english_active_limit)
    english_candidates = [
        ch
        for ch in to_insert
        if ch.category in {"news", "business"}
        and not ch.is_geo_blocked
        and ("eng" in ch.languages or "en" in ch.languages)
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
    logger.info(
        "Seeded %d global channels (%d initial English news/business channels marked active)",
        len(to_insert),
        min(len(english_candidates), initial_english_active_limit),
    )
    return len(to_insert)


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
    existing = session.get(Channel, ch_id)
    if existing:
        urls = existing.stream_urls
        if stream_url not in urls:
            urls.insert(0, stream_url)
            existing.stream_urls_json = json.dumps(urls)
        existing.is_active = activate
        session.commit()
        return existing

    ch = Channel(
        id=ch_id,
        name=name.strip(),
        country=country.upper().strip()[:8],
        region=region or _infer_region(country, name),
        languages_json=json.dumps([language.lower().strip()]),
        category=category,
        stream_urls_json=json.dumps([stream_url.strip()]),
        is_geo_blocked=False,
        is_active=activate,
        health_score=0.8,
    )
    session.add(ch)
    session.commit()
    return ch
