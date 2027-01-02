"""Small, deterministic chat-title generation.

Titles are derived from the first user message. For audio-only chats that
message text is the Whisper transcript, so the title follows what was said.
No extra LLM call is made: this keeps titles fast, free, and private.
"""
import re

_PLACEHOLDERS = {
    "",
    "[Audio message]",
    "[No speech detected]",
    "New conversation",
    "Conversation",
}

_LEADING_FILLERS = re.compile(
    r"^(hi|hello|hey|please|actually|so|well|um+|uh+)[,\s]+",
    re.IGNORECASE,
)
_LEADING_PHRASES = re.compile(
    r"^("
    r"i am feeling|i'm feeling|im feeling|i have been feeling|"
    r"i've been feeling|i feel|i am|i'm|im|i have|i've|"
    r"i want to talk about|i need help with|i need to talk about|"
    r"can we talk about|let's talk about|lets talk about"
    r")\s+",
    re.IGNORECASE,
)


def make_chat_title(text: str | None, *, has_audio: bool = False) -> str:
    cleaned = re.sub(r"\s+", " ", text or "").strip(" \t\r\n\"'“”‘’")
    if cleaned in _PLACEHOLDERS:
        return "Audio conversation" if has_audio else "New conversation"

    # Use the first sentence/clause, then remove common conversational
    # lead-ins so the title starts with the actual subject.
    first = re.split(r"[.!?\n]", cleaned, maxsplit=1)[0].strip()
    first = _LEADING_FILLERS.sub("", first)
    first = _LEADING_PHRASES.sub("", first)
    first = first.strip(" ,;:-")

    words = first.split()
    title = " ".join(words[:7]).strip(" ,;:-")
    if len(title) > 48:
        title = title[:48].rsplit(" ", 1)[0].strip(" ,;:-")

    if not title:
        return "Audio conversation" if has_audio else "New conversation"
    return title[0].upper() + title[1:]
