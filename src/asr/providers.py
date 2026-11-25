from __future__ import annotations

import asyncio
import base64
import io
import json
import logging
from dataclasses import dataclass
from typing import Optional

import httpx
import websockets

from ..config import Settings

logger = logging.getLogger(__name__)


@dataclass
class ASRResult:
    text: str
    language: str
    language_probability: float
    provider: str
    translated_en: Optional[str] = None


def _normalize_lang(code: Optional[str]) -> str:
    if not code:
        return "en"
    c = code.lower().strip()
    mapping = {
        "eng": "en",
        "english": "en",
        "ara": "ar",
        "arabic": "ar",
        "zho": "zh",
        "chi": "zh",
        "chinese": "zh",
        "mandarin": "zh",
        "rus": "ru",
        "russian": "ru",
        "spa": "es",
        "spanish": "es",
        "fra": "fr",
        "fre": "fr",
        "french": "fr",
        "fas": "fa",
        "per": "fa",
        "persian": "fa",
        "farsi": "fa",
    }
    return mapping.get(c, c[:2] if len(c) >= 2 else "en")


# Languages natively supported by Deepgram Nova-3; non-supported scripts (Arabic, Persian, Chinese, Hebrew, etc.)
# must bypass Nova-3 to prevent cross-language phonetic hallucinations (e.g. Arabic -> fake Norwegian/Swedish).
DEEPGRAM_NOVA3_SUPPORTED_LANGS: frozenset[str] = frozenset(
    {
        "en", "es", "fr", "de", "it", "pt", "nl", "ja", "ko", "ru", "tr",
        "uk", "pl", "sv", "no", "da", "fi", "hi", "id", "vi", "cs", "ro",
        "hu", "el", "bg", "ca", "ms", "sk", "et", "lt", "lv",
    }
)


def deepgram_supports_hints(language_hints: Optional[list[str]]) -> bool:
    if not language_hints:
        return True
    normed = [_normalize_lang(h) for h in language_hints if h and h.strip()]
    if not normed:
        return True
    return all(lang in DEEPGRAM_NOVA3_SUPPORTED_LANGS for lang in normed)


async def transcribe_soniox_async(
    wav_bytes: bytes,
    settings: Settings,
    language_hints: Optional[list[str]] = None,
    client: Optional[httpx.AsyncClient] = None,
) -> Optional[ASRResult]:
    """
    Transcribes a VAD-gated WAV micro-batch via Soniox v6 REST Async API
    (POST /v1/files -> POST /v1/transcriptions -> poll -> GET transcript -> DELETE cleanup).
    """
    if not settings.soniox_api_key:
        return None

    headers = {"Authorization": f"Bearer {settings.soniox_api_key}"}
    owns_client = client is None
    http = client or httpx.AsyncClient(timeout=30.0)
    file_id: Optional[str] = None
    tx_id: Optional[str] = None

    try:
        # 1. Upload WAV chunk
        up_resp = await http.post(
            "https://api.soniox.com/v1/files",
            headers=headers,
            files={"file": ("chunk.wav", wav_bytes, "audio/wav")},
        )
        up_resp.raise_for_status()
        file_id = up_resp.json().get("id")
        if not file_id:
            return None

        # 2. Start async transcription
        body: dict = {
            "file_id": file_id,
            "model": settings.soniox_async_model,
            "enable_language_identification": True,
        }
        if language_hints:
            body["language_hints"] = [_normalize_lang(h) for h in language_hints]

        tx_resp = await http.post(
            "https://api.soniox.com/v1/transcriptions",
            headers=headers,
            json=body,
        )
        tx_resp.raise_for_status()
        tx_id = tx_resp.json().get("id")
        if not tx_id:
            return None

        # 3. Poll until completed (12-15s chunk typically completes in 0.4-1.5s)
        for _ in range(40):
            status_resp = await http.get(
                f"https://api.soniox.com/v1/transcriptions/{tx_id}",
                headers=headers,
            )
            status_resp.raise_for_status()
            st_data = status_resp.json()
            status = st_data.get("status", "").lower()
            if status == "completed":
                break
            if status in {"error", "failed"}:
                raise RuntimeError(f"Soniox transcription failed: {st_data.get('error_message')}")
            await asyncio.sleep(0.35)
        else:
            raise TimeoutError("Soniox async transcription polling timed out")

        # 4. Retrieve tokens/text
        res_resp = await http.get(
            f"https://api.soniox.com/v1/transcriptions/{tx_id}/transcript",
            headers=headers,
        )
        res_resp.raise_for_status()
        res_data = res_resp.json()
        tokens = res_data.get("tokens") or []
        text = res_data.get("text") or "".join(t.get("text", "") for t in tokens)
        text = text.strip()
        if not text:
            return None

        detected_lang = "en"
        confs: list[float] = []
        for tok in tokens:
            if tok.get("language"):
                detected_lang = _normalize_lang(tok["language"])
            if isinstance(tok.get("confidence"), (int, float)):
                confs.append(float(tok["confidence"]))
        avg_conf = sum(confs) / len(confs) if confs else 0.92

        return ASRResult(
            text=text,
            language=detected_lang,
            language_probability=round(avg_conf, 4),
            provider=f"soniox:{settings.soniox_async_model}",
        )
    finally:
        # Clean up ephemeral cloud objects best-effort
        if tx_id:
            try:
                await http.delete(f"https://api.soniox.com/v1/transcriptions/{tx_id}", headers=headers)
            except Exception:
                pass
        if file_id:
            try:
                await http.delete(f"https://api.soniox.com/v1/files/{file_id}", headers=headers)
            except Exception:
                pass
        if owns_client:
            await http.aclose()


async def stream_soniox_realtime_chunk(
    pcm_s16le: bytes,
    settings: Settings,
    language_hints: Optional[list[str]] = None,
    translate_to_en: bool = False,
) -> Optional[ASRResult]:
    """
    Streams PCM directly over Soniox v6 WebSocket (`wss://stt-rt.soniox.com/transcribe-websocket`)
    using Bearer header auth (compliant with Jan 2027 auth mandate) for ultra-low-latency pinned streams.
    """
    if not settings.soniox_api_key:
        return None

    uri = "wss://stt-rt.soniox.com/transcribe-websocket"
    extra_headers = {"Authorization": f"Bearer {settings.soniox_api_key}"}

    cfg: dict = {
        "model": settings.soniox_rt_model,
        "audio_format": "pcm_s16le",
        "sample_rate": 16000,
        "num_channels": 1,
        "enable_language_identification": True,
        "enable_endpoint_detection": True,
    }
    if language_hints:
        cfg["language_hints"] = [_normalize_lang(h) for h in language_hints]
    if translate_to_en:
        cfg["translation"] = {"type": "one_way", "target_language": "en"}

    async with websockets.connect(uri, additional_headers=extra_headers, open_timeout=10) as ws:
        await ws.send(json.dumps(cfg))
        step = 32000  # 1s slices of 16kHz s16le
        for offset in range(0, len(pcm_s16le), step):
            await ws.send(pcm_s16le[offset : offset + step])
        # Empty text frame gracefully finalizes and closes Soniox RT session
        await ws.send("")

        src_tokens: list[str] = []
        en_tokens: list[str] = []
        detected_lang = "en"
        confs: list[float] = []

        async for raw_msg in ws:
            data = json.loads(raw_msg)
            if data.get("error_code"):
                raise RuntimeError(f"Soniox RT error {data.get('error_code')}: {data.get('error_message')}")
            for tok in data.get("tokens", []):
                if not tok.get("is_final"):
                    continue
                t_status = tok.get("translation_status")
                if t_status == "translation":
                    en_tokens.append(tok.get("text", ""))
                else:
                    src_tokens.append(tok.get("text", ""))
                    if tok.get("language"):
                        detected_lang = _normalize_lang(tok["language"])
                    if isinstance(tok.get("confidence"), (int, float)):
                        confs.append(float(tok["confidence"]))
            if data.get("finished"):
                break

        src_text = "".join(src_tokens).strip()
        en_text = "".join(en_tokens).strip() or None
        if not src_text and not en_text:
            return None

        return ASRResult(
            text=src_text or (en_text or ""),
            language=detected_lang,
            language_probability=round(sum(confs) / len(confs), 4) if confs else 0.92,
            provider=f"soniox:{settings.soniox_rt_model}",
            translated_en=en_text,
        )


async def transcribe_groq(
    wav_bytes: bytes,
    settings: Settings,
    language_hints: Optional[list[str]] = None,
    client: Optional[httpx.AsyncClient] = None,
) -> Optional[ASRResult]:
    if not settings.groq_api_key:
        return None

    owns_client = client is None
    http = client or httpx.AsyncClient(timeout=25.0)
    try:
        data: dict[str, str] = {
            "model": settings.groq_stt_model,
            "response_format": "verbose_json",
            "temperature": "0",
        }
        if language_hints and len(language_hints) == 1:
            data["language"] = _normalize_lang(language_hints[0])

        resp = await http.post(
            "https://api.groq.com/openai/v1/audio/transcriptions",
            headers={"Authorization": f"Bearer {settings.groq_api_key}"},
            data=data,
            files={"file": ("chunk.wav", wav_bytes, "audio/wav")},
        )
        resp.raise_for_status()
        payload = resp.json()
        text = (payload.get("text") or "").strip()
        if not text:
            return None
        lang = _normalize_lang(payload.get("language", "en"))
        return ASRResult(
            text=text,
            language=lang,
            language_probability=0.9,
            provider=f"groq:{settings.groq_stt_model}",
        )
    finally:
        if owns_client:
            await http.aclose()


async def transcribe_deepgram(
    wav_bytes: bytes,
    settings: Settings,
    language_hints: Optional[list[str]] = None,
    client: Optional[httpx.AsyncClient] = None,
) -> Optional[ASRResult]:
    if not settings.deepgram_api_key:
        return None

    owns_client = client is None
    http = client or httpx.AsyncClient(timeout=25.0)
    try:
        params: dict[str, str] = {
            "model": settings.deepgram_stt_model,
            "smart_format": "true",
            "punctuate": "true",
            "filler_words": "false",
        }
        norm_hints = [_normalize_lang(h) for h in (language_hints or []) if h and h.strip()]
        if len(norm_hints) == 1 and norm_hints[0] in DEEPGRAM_NOVA3_SUPPORTED_LANGS:
            params["language"] = norm_hints[0]
        else:
            params["detect_language"] = "true"

        resp = await http.post(
            "https://api.deepgram.com/v1/listen",
            params=params,
            headers={
                "Authorization": f"Token {settings.deepgram_api_key}",
                "Content-Type": "audio/wav",
            },
            content=wav_bytes,
        )
        resp.raise_for_status()
        payload = resp.json()
        channels = payload.get("results", {}).get("channels", [])
        if not channels:
            return None
        ch0 = channels[0]
        alts = ch0.get("alternatives", [])
        if not alts:
            return None
        text = (alts[0].get("transcript") or "").strip()
        if not text:
            return None
        conf = float(alts[0].get("confidence") or 0.9)
        lang = _normalize_lang(ch0.get("detected_language") or params.get("language") or "en")

        # Guard against low-confidence detect_language hallucinations on foreign speech/music beds
        if params.get("detect_language") == "true":
            if lang != "en" and conf < 0.62:
                return None
            if norm_hints and lang not in set(norm_hints) and conf < 0.78:
                return None

        return ASRResult(
            text=text,
            language=lang,
            language_probability=round(conf, 4),
            provider=f"deepgram:{settings.deepgram_stt_model}",
        )
    finally:
        if owns_client:
            await http.aclose()


async def transcribe_elevenlabs(
    wav_bytes: bytes,
    settings: Settings,
    language_hints: Optional[list[str]] = None,
    client: Optional[httpx.AsyncClient] = None,
) -> Optional[ASRResult]:
    if not settings.elevenlabs_api_key:
        return None

    owns_client = client is None
    http = client or httpx.AsyncClient(timeout=30.0)
    try:
        data: dict[str, str] = {
            "model_id": settings.elevenlabs_stt_model,
            "tag_audio_events": "false",
        }
        if language_hints and len(language_hints) == 1:
            data["language_code"] = _normalize_lang(language_hints[0])

        resp = await http.post(
            "https://api.elevenlabs.io/v1/speech-to-text",
            headers={"xi-api-key": settings.elevenlabs_api_key},
            data=data,
            files={"file": ("chunk.wav", wav_bytes, "audio/wav")},
        )
        resp.raise_for_status()
        payload = resp.json()
        text = (payload.get("text") or "").strip()
        if not text:
            return None
        lang = _normalize_lang(payload.get("language_code", "en"))
        prob = float(payload.get("language_probability") or 0.92)
        return ASRResult(
            text=text,
            language=lang,
            language_probability=round(prob, 4),
            provider=f"elevenlabs:{settings.elevenlabs_stt_model}",
        )
    finally:
        if owns_client:
            await http.aclose()


async def transcribe_openrouter_audio(
    wav_bytes: bytes,
    settings: Settings,
    language_hints: Optional[list[str]] = None,
    client: Optional[httpx.AsyncClient] = None,
) -> Optional[ASRResult]:
    """
    Fallback multimodal audio transcription via OpenRouter (e.g. google/gemini-2.5-flash)
    when dedicated STT providers are unconfigured or experiencing an outage.
    """
    if not settings.openrouter_api_key:
        return None

    owns_client = client is None
    http = client or httpx.AsyncClient(timeout=30.0)
    try:
        b64 = base64.b64encode(wav_bytes).decode("ascii")
        hint_note = f" Expected language hint: {language_hints[0]}." if language_hints else ""
        resp = await http.post(
            f"{settings.openrouter_base_url.rstrip('/')}/chat/completions",
            headers={
                "Authorization": f"Bearer {settings.openrouter_api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": settings.translation_model,
                "temperature": 0.0,
                "response_format": {"type": "json_object"},
                "messages": [
                    {
                        "role": "system",
                        "content": (
                            "Transcribe the spoken broadcast audio verbatim. If there is no intelligible human speech "
                            '(only silence, static, or music), return {"language": "en", "text": ""}. '
                            'Otherwise return strict JSON: {"language": "<iso-639-1>", "text": "<verbatim transcript>"}.'
                            + hint_note
                        ),
                    },
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "input_audio",
                                "input_audio": {"data": b64, "format": "wav"},
                            }
                        ],
                    },
                ],
            },
        )
        resp.raise_for_status()
        raw_content = resp.json()["choices"][0]["message"]["content"]
        parsed = json.loads(raw_content)
        text = (parsed.get("text") or "").strip()
        if not text:
            return None
        lang = _normalize_lang(parsed.get("language") or "en")
        return ASRResult(
            text=text,
            language=lang,
            language_probability=0.88,
            provider=f"openrouter:{settings.translation_model}",
        )
    finally:
        if owns_client:
            await http.aclose()


_LOCAL_WHISPER = None


def _run_local_whisper_sync(wav_bytes: bytes) -> Optional[ASRResult]:
    global _LOCAL_WHISPER
    from faster_whisper import WhisperModel

    if _LOCAL_WHISPER is None:
        _LOCAL_WHISPER = WhisperModel("base.en", device="cpu", compute_type="int8")
    segments, info = _LOCAL_WHISPER.transcribe(
        io.BytesIO(wav_bytes),
        beam_size=3,
        condition_on_previous_text=False,
        vad_filter=True,
    )
    text = " ".join(s.text.strip() for s in segments if s.text.strip())
    if not text:
        return None
    return ASRResult(
        text=text,
        language=_normalize_lang(info.language),
        language_probability=round(float(info.language_probability), 4),
        provider="local:faster-whisper-base.en",
    )


async def transcribe_local_whisper(wav_bytes: bytes, settings: Settings) -> Optional[ASRResult]:
    if not settings.enable_local_asr_fallback:
        return None
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, _run_local_whisper_sync, wav_bytes)
