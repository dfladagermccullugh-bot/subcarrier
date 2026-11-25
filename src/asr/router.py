from __future__ import annotations

import logging
import time
from typing import Any, Optional

import httpx

from ..config import Settings, get_settings
from .providers import (
    ASRResult,
    deepgram_supports_hints,
    stream_soniox_realtime_chunk,
    transcribe_deepgram,
    transcribe_elevenlabs,
    transcribe_groq,
    transcribe_local_whisper,
    transcribe_openrouter_audio,
    transcribe_soniox_async,
)
from .translator import translate_to_english

logger = logging.getLogger(__name__)

COOLDOWN_SECONDS = 45.0
PROVEN_PROVIDER_STRIKE_THRESHOLD = 3


class ASRRouter:
    """
    Health-aware multi-provider speech-to-text router with automatic failover
    and rolling translation cascade for global channels.
    """

    def __init__(self, settings: Optional[Settings] = None):
        self.settings = settings or get_settings()
        self._http = httpx.AsyncClient(timeout=35.0)
        self._cooldown_until: dict[str, float] = {}
        self._stats: dict[str, dict[str, int]] = {}
        self._channel_context: dict[str, list[str]] = {}

    async def close(self) -> None:
        await self._http.aclose()

    def _record_stat(self, provider: str, ok: bool) -> None:
        entry = self._stats.setdefault(provider, {"ok": 0, "err": 0, "consecutive_err": 0})
        if ok:
            entry["ok"] += 1
            entry["consecutive_err"] = 0
            self._cooldown_until.pop(provider, None)
        else:
            entry["err"] += 1
            entry["consecutive_err"] = entry.get("consecutive_err", 0) + 1
            # Cold/unproven providers trip cooldown immediately on first error; proven providers
            # (ok >= 5) require 3 consecutive failures so isolated network blips don't stampede 25 streams.
            required_strikes = PROVEN_PROVIDER_STRIKE_THRESHOLD if entry["ok"] >= 5 else 1
            if entry["consecutive_err"] >= required_strikes:
                self._cooldown_until[provider] = time.monotonic() + COOLDOWN_SECONDS

    def status_summary(self) -> dict[str, Any]:
        now = time.monotonic()
        configured = self.settings.configured_asr_providers()
        return {
            "configured_order": configured,
            "has_any_provider": len(configured) > 0,
            "providers": {
                p: {
                    "healthy": self._cooldown_until.get(p, 0.0) <= now,
                    "cooldown_remaining_sec": max(0.0, round(self._cooldown_until.get(p, 0.0) - now, 1)),
                    "ok": self._stats.get(p, {}).get("ok", 0),
                    "err": self._stats.get(p, {}).get("err", 0),
                }
                for p in configured
            },
        }

    async def transcribe_chunk(
        self,
        wav_bytes: bytes,
        pcm_s16le: bytes,
        channel_id: str,
        channel_name: str,
        language_hints: Optional[list[str]] = None,
        pinned_realtime: bool = False,
    ) -> Optional[tuple[ASRResult, str]]:
        """
        Returns (ASRResult, english_text) or None if silence / unconfigured / all providers failed.
        """
        providers = self.settings.configured_asr_providers()
        if not providers:
            return None

        if self._http.is_closed:
            self._http = httpx.AsyncClient(timeout=35.0)

        now = time.monotonic()
        healthy = [p for p in providers if self._cooldown_until.get(p, 0.0) <= now]
        ordered = healthy if healthy else providers  # Try anyway if all cooling down

        result: Optional[ASRResult] = None

        # Pinned channels prefer Soniox RT WebSocket for sub-second finalization + inline translation
        if pinned_realtime and "soniox" in ordered and self.settings.soniox_api_key:
            try:
                want_translate = bool(
                    language_hints and not any(h.startswith("en") for h in language_hints)
                )
                result = await stream_soniox_realtime_chunk(
                    pcm_s16le,
                    self.settings,
                    language_hints=language_hints,
                    translate_to_en=want_translate,
                )
                self._record_stat("soniox", True)
            except Exception as exc:
                logger.warning("Soniox RT failed on %s, failing over: %s", channel_name, exc)
                self._record_stat("soniox", False)

        if result is None:
            has_multilingual_alt = any(p != "deepgram" for p in ordered)
            for prov in ordered:
                if prov == "deepgram" and has_multilingual_alt and not deepgram_supports_hints(language_hints):
                    # Route Arabic/Persian/Chinese/Hebrew channels directly to multilingual-capable providers
                    continue
                try:
                    if prov == "soniox":
                        result = await transcribe_soniox_async(
                            wav_bytes, self.settings, language_hints=language_hints, client=self._http
                        )
                    elif prov == "groq":
                        result = await transcribe_groq(
                            wav_bytes, self.settings, language_hints=language_hints, client=self._http
                        )
                    elif prov == "deepgram":
                        result = await transcribe_deepgram(
                            wav_bytes, self.settings, language_hints=language_hints, client=self._http
                        )
                    elif prov == "elevenlabs":
                        result = await transcribe_elevenlabs(
                            wav_bytes, self.settings, language_hints=language_hints, client=self._http
                        )
                    elif prov == "openrouter":
                        result = await transcribe_openrouter_audio(
                            wav_bytes, self.settings, language_hints=language_hints, client=self._http
                        )
                    elif prov == "local_whisper":
                        result = await transcribe_local_whisper(wav_bytes, self.settings)
                    else:
                        continue

                    self._record_stat(prov, True)
                    # Empty speech result is valid (e.g. non-speech music), do not failover
                    break
                except Exception as exc:
                    logger.warning("ASR provider '%s' failed on %s: %s", prov, channel_name, exc)
                    self._record_stat(prov, False)

        if result is None or not result.text.strip():
            return None

        prior = self._channel_context.setdefault(channel_id, [])
        if result.translated_en:
            text_en = result.translated_en
        elif result.language.startswith("en"):
            text_en = result.text
        else:
            text_en = await translate_to_english(
                result.text,
                result.language,
                channel_name=channel_name,
                prior_context=prior,
                settings=self.settings,
                client=self._http,
            )

        prior.append(result.text)
        if len(prior) > 4:
            del prior[:-4]

        return result, text_en
