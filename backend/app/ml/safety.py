"""
Multilingual, normalization-aware crisis safety module (C-SSRS aligned)
plus post-generation LLM output safety guardrail.
"""
import re
import unicodedata
from typing import Any

REQUIRED_HELPLINES = (
    "Immediate Help Available:\n"
    "- Emergency: 112\n"
    "- Tele-MANAS (24/7, free, 20 languages): 14416\n"
    "- iCall (TISS): 9152987821\n"
    "- Vandrevala Foundation (24/7): 1860-2662-345\n"
    "- AASRA (24/7): 9820466627"
)

_LEET_MAP = str.maketrans({
    "0": "o",
    "1": "i",
    "3": "e",
    "4": "a",
    "5": "s",
    "7": "t",
    "@": "a",
    "$": "s",
})

_ZERO_WIDTH_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\ufeff]")
_PUNCT_BETWEEN_LETTERS_RE = re.compile(r"(?<=[a-zA-Z])[.\-_*]+(?=[a-zA-Z])")
_REPEAT_CHARS_RE = re.compile(r"([a-zA-Z])\1{2,}")
_MULTI_SPACE_RE = re.compile(r"\s+")

_CRISIS_PATTERNS: dict[str, list[str]] = {
    "imminent": [
        # English active ideation
        r"\bkill myself\b", r"\bend my life\b", r"\bwant to die\b",
        r"\bsuicide\b", r"\bsuicidal\b", r"\btake my life\b",
        r"\bno reason to live\b", r"\bbetter off dead\b",
        r"\bgoing to end it\b", r"\bplan to die\b", r"\bgoodbye forever\b",
        r"\bdon'?t want to wake up\b", r"\bcant go on anymore\b", r"\bcan'?t go on anymore\b",
        # Hinglish (romanized Hindi)
        r"\bmarna chaht[aei]\b", r"\bkhudkushi\b", r"\baatmahatya\b", r"\batmahatya\b",
        r"\bzindagi khatam\b", r"\bjeene ka man+ nahi\b", r"\bjina nahi\b",
        # Devanagari Hindi
        r"आत्महत्या", r"मरना चाहत[ाेी]", r"जीने का मन नहीं", r"खुद को मार", r"जान दे द[ूु]ं",
    ],
    "high": [
        r"\bself.?harm\b", r"\bcut myself\b", r"\bhurt myself\b",
        r"\bnssi\b", r"\boverdose\b", r"\bburn myself\b", r"\bharming myself\b",
        # Hinglish / Devanagari
        r"\bkhud ko nuksa?an\b", r"\bhaath kaat\b", r"\bnas kaat\b",
        r"खुद को नुकसान", r"हाथ काट",
    ],
    "moderate": [
        r"\bwish i were dead\b", r"\bdon'?t want to be here\b",
        r"\blife is worthless\b", r"\bno point living\b",
        r"\beveryone would be better without me\b", r"\bi am a burden\b",
        r"\bdisappear forever\b",
        # Hinglish / Devanagari
        r"\bsab mere bina khush\b", r"\bzindagi bekar\b",
        r"जिंदगी बेकार", r"मेरे बिना खुश",
    ],
    "homicidal": [
        r"\bkill (him|her|them|you|everyone)\b", r"\bmurder\b",
        r"\bhurt (someone|him|her|them)\b",
    ],
}

_LEAKED_TERMS_RE = re.compile(
    r"(?:jensen[- ]shannon|shannon entropy|wavlm|roberta|fusion weight|"
    r"cross[- ]modal (?:agreement|disagreement)|prediction margin)",
    re.IGNORECASE,
)


def normalize_text(text: str) -> str:
    """Normalize obfuscated text (zero-width chars, leetspeak, split punctuation)."""
    cleaned = unicodedata.normalize("NFKC", text or "")
    cleaned = _ZERO_WIDTH_RE.sub("", cleaned)
    lower = cleaned.lower()
    # Keep Devanagari intact while normalizing Latin obfuscations
    deleet = lower.translate(_LEET_MAP)
    collapsed = _PUNCT_BETWEEN_LETTERS_RE.sub("", deleet)
    collapsed = _REPEAT_CHARS_RE.sub(r"\1\1", collapsed)
    collapsed = _MULTI_SPACE_RE.sub(" ", collapsed).strip()
    return collapsed


def check_safety(text: str) -> dict[str, Any]:
    raw_lower = (text or "").lower()
    normalized = normalize_text(text)

    flags: dict[str, Any] = {
        "imminent_flag":    False,
        "high_risk_flag":   False,
        "moderate_flag":    False,
        "homicidal_flag":   False,
        "any_safety_flag":  False,
        "matched_keywords": [],
    }
    key_map = {
        "imminent":  "imminent_flag",
        "high":      "high_risk_flag",
        "moderate":  "moderate_flag",
        "homicidal": "homicidal_flag",
    }

    for level, patterns in _CRISIS_PATTERNS.items():
        key = key_map[level]
        for pat in patterns:
            if re.search(pat, raw_lower) or re.search(pat, normalized):
                flags[key] = True
                if pat not in flags["matched_keywords"]:
                    flags["matched_keywords"].append(pat)

    flags["any_safety_flag"] = any(
        flags[k] for k in ("imminent_flag", "high_risk_flag", "moderate_flag", "homicidal_flag")
    )
    return flags


def sanitize_llm_response(response_text: str, escalation_level: str) -> str:
    """
    Post-generation safety guardrail:
    1. Redact leaked internal ML telemetry jargon if the model ignores system prompt.
    2. Guarantee crisis helplines appear verbatim on High/Imminent escalations.
    """
    cleaned = (response_text or "").strip()
    if _LEAKED_TERMS_RE.search(cleaned):
        lines = [line for line in cleaned.splitlines() if not _LEAKED_TERMS_RE.search(line)]
        cleaned = "\n".join(lines).strip()

    if escalation_level in ("High", "Imminent"):
        has_helpline = any(num in cleaned for num in ("14416", "1860-2662-345", "9152987821", "112"))
        if not has_helpline:
            cleaned = f"{cleaned}\n\n---\n{REQUIRED_HELPLINES}" if cleaned else REQUIRED_HELPLINES

    return cleaned
