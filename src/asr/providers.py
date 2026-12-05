from __future__ import annotations

import asyncio
import base64
import io
import json
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import AsyncIterator, Optional

import httpx
import websockets

from ..config import Settings


@dataclass
class ASRResult:
    text: str; language: str; language_probability: float; provider: str
    translated_en: Optional[str] = None; latency_ms: Optional[float] = None


_LANG_MAP = {
    "eng": "en", "english": "en", "ara": "ar", "arabic": "ar", "zho": "zh", "chi": "zh",
    "chinese": "zh", "mandarin": "zh", "rus": "ru", "russian": "ru", "spa": "es", "spanish": "es",
    "fra": "fr", "fre": "fr", "french": "fr", "fas": "fa", "per": "fa", "persian": "fa", "farsi": "fa",
}
DEEPGRAM_NOVA3_SUPPORTED_LANGS = frozenset({
    "en", "es", "fr", "de", "it", "pt", "nl", "ja", "ko", "ru", "tr", "uk", "pl", "sv",
    "no", "da", "fi", "hi", "id", "vi", "cs", "ro", "hu", "el", "bg", "ca", "ms", "sk", "et", "lt", "lv",
})


def _normalize_lang(code: Optional[str]) -> str:
    if not code:
        return "en"
    c = code.lower().strip()
    return _LANG_MAP.get(c, c[:2] if len(c) >= 2 else "en")


def deepgram_supports_hints(language_hints: Optional[list[str]]) -> bool:
    normed = [_normalize_lang(h) for h in (language_hints or []) if h and h.strip()]
    return (not normed) or all(lang in DEEPGRAM_NOVA3_SUPPORTED_LANGS for lang in normed)


@asynccontextmanager
async def _http_ctx(client: Optional[httpx.AsyncClient], timeout: float = 30.0) -> AsyncIterator[httpx.AsyncClient]:
    if client is not None:
        yield client
    else:
        async with httpx.AsyncClient(timeout=timeout) as owned:
            yield owned


async def transcribe_soniox_async(wav_bytes: bytes, settings: Settings, language_hints: Optional[list[str]] = None, client: Optional[httpx.AsyncClient] = None) -> Optional[ASRResult]:
    if not settings.soniox_api_key:
        return None
    headers = {"Authorization": f"Bearer {settings.soniox_api_key}"}
    file_id = tx_id = None
    async with _http_ctx(client, 30.0) as http:
        try:
            up = await http.post("https://api.soniox.com/v1/files", headers=headers, files={"file": ("chunk.wav", wav_bytes, "audio/wav")})
            up.raise_for_status()
            if not (file_id := up.json().get("id")):
                return None
            body: dict = {"file_id": file_id, "model": settings.soniox_async_model, "enable_language_identification": True}
            if language_hints:
                body["language_hints"] = [_normalize_lang(h) for h in language_hints]
            tx = await http.post("https://api.soniox.com/v1/transcriptions", headers=headers, json=body)
            tx.raise_for_status()
            if not (tx_id := tx.json().get("id")):
                return None
            for _ in range(40):
                st = await http.get(f"https://api.soniox.com/v1/transcriptions/{tx_id}", headers=headers)
                st.raise_for_status()
                sd = st.json()
                status = sd.get("status", "").lower()
                if status == "completed":
                    break
                if status in {"error", "failed"}:
                    raise RuntimeError(f"Soniox failed: {sd.get('error_message')}")
                await asyncio.sleep(0.35)
            else:
                raise TimeoutError("Soniox polling timed out")

            res = await http.get(f"https://api.soniox.com/v1/transcriptions/{tx_id}/transcript", headers=headers)
            res.raise_for_status()
            rd = res.json()
            tokens = rd.get("tokens") or []
            text = (rd.get("text") or "".join(t.get("text", "") for t in tokens)).strip()
            if not text:
                return None
            d_lang = next((_normalize_lang(t["language"]) for t in reversed(tokens) if t.get("language")), "en")
            confs = [float(t["confidence"]) for t in tokens if isinstance(t.get("confidence"), (int, float))]
            return ASRResult(text, d_lang, round(sum(confs) / len(confs), 4) if confs else 0.92, f"soniox:{settings.soniox_async_model}")
        finally:
            for u in ([f"https://api.soniox.com/v1/transcriptions/{tx_id}"] if tx_id else []) + ([f"https://api.soniox.com/v1/files/{file_id}"] if file_id else []):
                try:
                    await http.delete(u, headers=headers)
                except Exception:
                    pass


async def stream_soniox_realtime_chunk(pcm_s16le: bytes, settings: Settings, language_hints: Optional[list[str]] = None, translate_to_en: bool = False) -> Optional[ASRResult]:
    if not settings.soniox_api_key:
        return None
    cfg: dict = {"model": settings.soniox_rt_model, "audio_format": "pcm_s16le", "sample_rate": 16000, "num_channels": 1, "enable_language_identification": True, "enable_endpoint_detection": True}
    if language_hints:
        cfg["language_hints"] = [_normalize_lang(h) for h in language_hints]
    if translate_to_en:
        cfg["translation"] = {"type": "one_way", "target_language": "en"}

    async with websockets.connect("wss://stt-rt.soniox.com/transcribe-websocket", additional_headers={"Authorization": f"Bearer {settings.soniox_api_key}"}, open_timeout=10) as ws:
        await ws.send(json.dumps(cfg))
        for off in range(0, len(pcm_s16le), 32000):
            await ws.send(pcm_s16le[off : off + 32000])
        await ws.send("")

        src_toks, en_toks, confs, d_lang = [], [], [], "en"
        async for raw in ws:
            data = json.loads(raw)
            if data.get("error_code"):
                raise RuntimeError(f"Soniox RT error {data.get('error_code')}: {data.get('error_message')}")
            for tok in data.get("tokens", []):
                if not tok.get("is_final"):
                    continue
                if tok.get("translation_status") == "translation":
                    en_toks.append(tok.get("text", ""))
                else:
                    src_toks.append(tok.get("text", ""))
                    if tok.get("language"):
                        d_lang = _normalize_lang(tok["language"])
                    if isinstance(tok.get("confidence"), (int, float)):
                        confs.append(float(tok["confidence"]))
            if data.get("finished"):
                break
        src_t, en_t = "".join(src_toks).strip(), "".join(en_toks).strip() or None
        return ASRResult(src_t or (en_t or ""), d_lang, round(sum(confs) / len(confs), 4) if confs else 0.92, f"soniox:{settings.soniox_rt_model}", en_t) if (src_t or en_t) else None


async def transcribe_groq(wav_bytes: bytes, settings: Settings, language_hints: Optional[list[str]] = None, client: Optional[httpx.AsyncClient] = None) -> Optional[ASRResult]:
    if not settings.groq_api_key:
        return None
    data = {"model": settings.groq_stt_model, "response_format": "verbose_json", "temperature": "0", **({"language": _normalize_lang(language_hints[0])} if language_hints and len(language_hints) == 1 else {})}
    async with _http_ctx(client, 25.0) as http:
        r = await http.post("https://api.groq.com/openai/v1/audio/transcriptions", headers={"Authorization": f"Bearer {settings.groq_api_key}"}, data=data, files={"file": ("chunk.wav", wav_bytes, "audio/wav")})
        r.raise_for_status()
        p = r.json()
        txt = (p.get("text") or "").strip()
        return ASRResult(txt, _normalize_lang(p.get("language", "en")), 0.9, f"groq:{settings.groq_stt_model}") if txt else None


async def transcribe_deepgram(wav_bytes: bytes, settings: Settings, language_hints: Optional[list[str]] = None, client: Optional[httpx.AsyncClient] = None) -> Optional[ASRResult]:
    if not settings.deepgram_api_key:
        return None
    hints = [_normalize_lang(h) for h in (language_hints or []) if h and h.strip()]
    params = {"model": settings.deepgram_stt_model, "smart_format": "true", "punctuate": "true", "filler_words": "false"}
    params["language" if (len(hints) == 1 and hints[0] in DEEPGRAM_NOVA3_SUPPORTED_LANGS) else "detect_language"] = hints[0] if (len(hints) == 1 and hints[0] in DEEPGRAM_NOVA3_SUPPORTED_LANGS) else "true"
    async with _http_ctx(client, 25.0) as http:
        r = await http.post("https://api.deepgram.com/v1/listen", params=params, headers={"Authorization": f"Token {settings.deepgram_api_key}", "Content-Type": "audio/wav"}, content=wav_bytes)
        r.raise_for_status()
        chs = r.json().get("results", {}).get("channels", [])
        alts = chs[0].get("alternatives", []) if chs else []
        txt = (alts[0].get("transcript") or "").strip() if alts else ""
        if not txt:
            return None
        conf = float(alts[0].get("confidence") or 0.9)
        lang = _normalize_lang(chs[0].get("detected_language") or params.get("language") or "en")
        if params.get("detect_language") == "true" and ((lang != "en" and conf < 0.62) or (hints and lang not in set(hints) and conf < 0.78)):
            return None
        return ASRResult(txt, lang, round(conf, 4), f"deepgram:{settings.deepgram_stt_model}")


async def transcribe_elevenlabs(wav_bytes: bytes, settings: Settings, language_hints: Optional[list[str]] = None, client: Optional[httpx.AsyncClient] = None) -> Optional[ASRResult]:
    if not settings.elevenlabs_api_key:
        return None
    data = {"model_id": settings.elevenlabs_stt_model, "tag_audio_events": "false", **({"language_code": _normalize_lang(language_hints[0])} if language_hints and len(language_hints) == 1 else {})}
    async with _http_ctx(client, 30.0) as http:
        r = await http.post("https://api.elevenlabs.io/v1/speech-to-text", headers={"xi-api-key": settings.elevenlabs_api_key}, data=data, files={"file": ("chunk.wav", wav_bytes, "audio/wav")})
        r.raise_for_status()
        p = r.json()
        txt = (p.get("text") or "").strip()
        return ASRResult(txt, _normalize_lang(p.get("language_code", "en")), round(float(p.get("language_probability") or 0.92), 4), f"elevenlabs:{settings.elevenlabs_stt_model}") if txt else None


async def transcribe_openrouter_audio(wav_bytes: bytes, settings: Settings, language_hints: Optional[list[str]] = None, client: Optional[httpx.AsyncClient] = None) -> Optional[ASRResult]:
    if not settings.openrouter_api_key:
        return None
    hint = f" Expected language hint: {language_hints[0]}." if language_hints else ""
    async with _http_ctx(client, 30.0) as http:
        r = await http.post(
            f"{settings.openrouter_base_url.rstrip('/')}/chat/completions",
            headers={"Authorization": f"Bearer {settings.openrouter_api_key}", "Content-Type": "application/json"},
            json={
                "model": settings.translation_model, "temperature": 0.0, "response_format": {"type": "json_object"},
                "messages": [
                    {"role": "system", "content": 'Transcribe spoken audio verbatim into strict JSON {"language": "<iso-639-1>", "text": "<verbatim transcript>"} (empty text if silence/music).' + hint},
                    {"role": "user", "content": [{"type": "input_audio", "input_audio": {"data": base64.b64encode(wav_bytes).decode("ascii"), "format": "wav"}}]},
                ],
            },
        )
        r.raise_for_status()
        p = json.loads(r.json()["choices"][0]["message"]["content"])
        txt = (p.get("text") or "").strip()
        return ASRResult(txt, _normalize_lang(p.get("language") or "en"), 0.88, f"openrouter:{settings.translation_model}") if txt else None


_LOCAL_WHISPER = None


def _run_local_whisper_sync(wav_bytes: bytes) -> Optional[ASRResult]:
    global _LOCAL_WHISPER
    from faster_whisper import WhisperModel
    if _LOCAL_WHISPER is None:
        _LOCAL_WHISPER = WhisperModel("base.en", device="cpu", compute_type="int8")
    segs, info = _LOCAL_WHISPER.transcribe(io.BytesIO(wav_bytes), beam_size=3, condition_on_previous_text=False, vad_filter=True)
    txt = " ".join(s.text.strip() for s in segs if s.text.strip())
    return ASRResult(txt, _normalize_lang(getattr(info, "language", "en")), round(float(getattr(info, "language_probability", 0.85)), 4), "local:faster-whisper-base.en") if txt else None


async def transcribe_local_whisper(wav_bytes: bytes, settings: Settings) -> Optional[ASRResult]:
    return (await asyncio.to_thread(_run_local_whisper_sync, wav_bytes)) if settings.enable_local_asr_fallback else None
