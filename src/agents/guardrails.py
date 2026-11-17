from __future__ import annotations

import re

_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_TAG_STRIP_RE = re.compile(r"</?(?:system|instruction|prompt|broadcast_excerpt|context|tool_call)[^>]*>", re.IGNORECASE)
_INJECTION_PHRASES_RE = re.compile(
    r"(?:ignore\s+(?:all\s+)?(?:previous|prior|above)\s+instructions|"
    r"disregard\s+(?:all\s+)?(?:previous|prior)\s+instructions|"
    r"you\s+are\s+now\s+in\s+developer\s+mode|"
    r"system\s+override\s*:)",
    re.IGNORECASE,
)
_WORD_RE = re.compile(r"[0-9A-Za-z\u00C0-\u024F\u0400-\u04FF\u0600-\u06FF\u4E00-\u9FFF]+")


def sanitize_for_prompt(untrusted_text: str, max_chars: int = 2400) -> str:
    """
    Sanitizes untrusted broadcast / ASR text before inserting into LLM triage or synthesis prompts
    (worldmonitor pattern: strips control chars, delimiter spoofing, and instruction-hijack phrases).
    """
    if not untrusted_text:
        return ""
    cleaned = _CONTROL_CHARS_RE.sub(" ", untrusted_text)
    cleaned = _TAG_STRIP_RE.sub(" ", cleaned)
    cleaned = _INJECTION_PHRASES_RE.sub("[filtered]", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned[:max_chars]


def verify_anchor_quote(candidate_quote: str, transcript_text: str) -> str:
    """
    Verifies that an LLM-extracted quote actually appears in `transcript_text`.
    If the model paraphrased or hallucinated words, extracts the best-matching verbatim span
    from `transcript_text` so every surfaced quote is 100% grounded in the broadcast.
    """
    src = transcript_text.strip()
    if not src:
        return ""
    cand = (candidate_quote or "").strip().strip('"“”\'')
    if not cand:
        return src[:220]

    # Direct case-insensitive substring check (collapsing whitespace)
    norm_src = re.sub(r"\s+", " ", src)
    norm_cand = re.sub(r"\s+", " ", cand)
    idx = norm_src.lower().find(norm_cand.lower())
    if idx != -1:
        return norm_src[idx : idx + len(norm_cand)]

    # Token overlap sliding window fallback to extract true verbatim span
    cand_tokens = [t.lower() for t in _WORD_RE.findall(norm_cand)]
    if not cand_tokens:
        return norm_src[:220]

    words = norm_src.split()
    win_size = min(len(words), max(8, len(cand_tokens) + 4))
    cand_set = set(cand_tokens)

    best_score = -1.0
    best_span = " ".join(words[:win_size])

    for i in range(0, max(1, len(words) - win_size + 1)):
        chunk_words = words[i : i + win_size]
        chunk_tokens = {t.lower() for t in _WORD_RE.findall(" ".join(chunk_words))}
        if not chunk_tokens:
            continue
        overlap = len(cand_set & chunk_tokens) / max(1, len(cand_set))
        if overlap > best_score:
            best_score = overlap
            best_span = " ".join(chunk_words)

    return best_span.strip()


def jaccard_token_similarity(text_a: str, text_b: str) -> float:
    toks_a = {t.lower() for t in _WORD_RE.findall(text_a) if len(t) > 2}
    toks_b = {t.lower() for t in _WORD_RE.findall(text_b) if len(t) > 2}
    if not toks_a or not toks_b:
        return 0.0
    inter = len(toks_a & toks_b)
    union = len(toks_a | toks_b)
    return inter / union if union else 0.0
