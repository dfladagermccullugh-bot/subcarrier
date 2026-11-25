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


_SENTENCE_END_CHARS = ".?!。？！"


def _trailing_incomplete_clause(prev_text: str, max_chars: int = 240) -> str:
    """Extracts only the trailing sentence/clause of `prev_text` when a sentence bridges into the focus chunk."""
    cleaned = re.sub(r"\s+", " ", (prev_text or "")).strip()
    if not cleaned:
        return ""
    # Find last sentence terminator before the very end
    tail = cleaned[-max_chars:]
    last_term = -1
    for idx in range(len(tail) - 2, -1, -1):
        if tail[idx] in _SENTENCE_END_CHARS and tail[idx + 1] == " ":
            last_term = idx
            break
    if last_term != -1:
        return tail[last_term + 2 :].strip()
    return tail.strip()


def _leading_completion_clause(next_text: str, max_chars: int = 240) -> str:
    """Extracts the leading clause of `next_text` up to the first sentence boundary."""
    cleaned = re.sub(r"\s+", " ", (next_text or "")).strip()
    if not cleaned:
        return ""
    head = cleaned[:max_chars]
    for idx, ch in enumerate(head):
        if ch in _SENTENCE_END_CHARS:
            return head[: idx + 1].strip()
    return head.strip()


def _expand_to_sentence_bounds(stitched: str, start: int, end: int, max_len: int = 420) -> str:
    """
    If a matched verbatim quote begins lowercase/mid-clause or ends without terminal punctuation,
    expands outward to clean sentence boundaries within `stitched` (up to `max_len`).
    """
    span = stitched[start:end].strip()
    if not span:
        return span

    new_start = start
    if span[0].islower() or (start > 0 and stitched[start - 1] not in _SENTENCE_END_CHARS):
        # Walk left to previous sentence terminator
        search_floor = max(0, start - 180)
        boundary = search_floor
        for i in range(start - 1, search_floor - 1, -1):
            if stitched[i] in _SENTENCE_END_CHARS:
                boundary = i + 1
                break
        if end - boundary <= max_len:
            new_start = boundary

    new_end = end
    if stitched[max(0, new_end - 1)] not in _SENTENCE_END_CHARS:
        search_ceil = min(len(stitched), new_end + 180)
        for i in range(new_end, search_ceil):
            if stitched[i] in _SENTENCE_END_CHARS:
                if (i + 1) - new_start <= max_len:
                    new_end = i + 1
                break

    return stitched[new_start:new_end].strip(" ,;:-")


def verify_anchor_quote(
    candidate_quote: str,
    transcript_text: str,
    prev_text: str = "",
    next_text: str = "",
) -> str:
    """
    Verifies that an LLM-extracted quote is 100% grounded in the broadcast transcript.
    When `prev_text` / `next_text` (adjacent chunks on the same channel) are supplied,
    stitches cross-chunk sentence seams so mid-sentence cutoffs are healed into unbroken verbatim sentences,
    while guaranteeing overlap with `transcript_text`.
    """
    src_focus = re.sub(r"\s+", " ", (transcript_text or "")).strip()
    if not src_focus:
        return ""

    # Build seam-aware continuous broadcast window only when adjacent context exists
    has_adjacent = bool((prev_text or "").strip() or (next_text or "").strip())
    prefix = ""
    suffix = ""
    if has_adjacent:
        focus_starts_mid = src_focus[0].islower() or bool(
            prev_text and prev_text.strip() and prev_text.strip()[-1] not in _SENTENCE_END_CHARS
        )
        focus_ends_mid = src_focus[-1] not in _SENTENCE_END_CHARS
        if focus_starts_mid and prev_text:
            prefix = _trailing_incomplete_clause(prev_text)
        elif prev_text:
            prefix = _trailing_incomplete_clause(prev_text, max_chars=140)
        if focus_ends_mid and next_text:
            suffix = _leading_completion_clause(next_text)
        elif next_text:
            suffix = _leading_completion_clause(next_text, max_chars=140)

    parts = [p for p in (prefix, src_focus, suffix) if p]
    stitched = re.sub(r"\s+", " ", " ".join(parts)).strip()
    focus_offset = stitched.find(src_focus)
    focus_end = focus_offset + len(src_focus) if focus_offset != -1 else len(stitched)

    cand = (candidate_quote or "").strip().strip('"“”\'')
    if not cand:
        if has_adjacent and focus_offset != -1:
            return _expand_to_sentence_bounds(
                stitched, focus_offset, min(len(stitched), focus_offset + 220)
            )
        return src_focus[:220]

    norm_cand = re.sub(r"\s+", " ", cand)

    # 1. Exact case-insensitive substring inside focus transcript (with seam sentence completion if clipped)
    idx_focus = src_focus.lower().find(norm_cand.lower())
    if idx_focus != -1:
        if has_adjacent and focus_offset != -1:
            abs_s = focus_offset + idx_focus
            abs_e = abs_s + len(norm_cand)
            if src_focus[idx_focus].islower() or norm_cand[-1] not in _SENTENCE_END_CHARS:
                return _expand_to_sentence_bounds(stitched, abs_s, abs_e)
        return src_focus[idx_focus : idx_focus + len(norm_cand)]

    # 2. Exact case-insensitive substring spanning the stitched cross-chunk seam (must overlap focus_transcript)
    if has_adjacent:
        idx_stitch = stitched.lower().find(norm_cand.lower())
        if idx_stitch != -1:
            end_stitch = idx_stitch + len(norm_cand)
            overlaps_focus = (idx_stitch < focus_end) and (end_stitch > max(0, focus_offset))
            if overlaps_focus:
                return _expand_to_sentence_bounds(stitched, idx_stitch, end_stitch)

    # 3. Token overlap sliding window fallback to extract true verbatim span
    cand_tokens = [t.lower() for t in _WORD_RE.findall(norm_cand)]
    if not cand_tokens:
        return src_focus[:220]

    target_corpus = stitched if has_adjacent else src_focus
    words = target_corpus.split()
    win_size = min(len(words), max(8, len(cand_tokens) + 4))
    cand_set = set(cand_tokens)
    focus_token_set = {t.lower() for t in _WORD_RE.findall(src_focus)}

    best_score = -1.0
    best_span = " ".join(src_focus.split()[: min(len(src_focus.split()), win_size)])

    for i in range(0, max(1, len(words) - win_size + 1)):
        chunk_words = words[i : i + win_size]
        span_str = " ".join(chunk_words)
        chunk_tokens = {t.lower() for t in _WORD_RE.findall(span_str)}
        if not chunk_tokens:
            continue
        if has_adjacent and not (chunk_tokens & focus_token_set):
            continue
        overlap = len(cand_set & chunk_tokens) / max(1, len(cand_set))
        if overlap > best_score:
            best_score = overlap
            best_span = span_str

    if has_adjacent:
        pos = stitched.find(best_span)
        if pos != -1:
            return _expand_to_sentence_bounds(stitched, pos, pos + len(best_span))
    return best_span.strip()


def jaccard_token_similarity(text_a: str, text_b: str) -> float:
    toks_a = {t.lower() for t in _WORD_RE.findall(text_a) if len(t) > 2}
    toks_b = {t.lower() for t in _WORD_RE.findall(text_b) if len(t) > 2}
    if not toks_a or not toks_b:
        return 0.0
    inter = len(toks_a & toks_b)
    union = len(toks_a | toks_b)
    return inter / union if union else 0.0
