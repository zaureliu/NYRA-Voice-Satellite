"""Language handling (PARTE 28): default pt, optional auto-detect, hotword prompt."""

from __future__ import annotations

SUPPORTED = ("pt", "auto")
DEFAULT_LANGUAGE = "pt"


def normalize_language(value: str | None) -> str:
    lang = (value or DEFAULT_LANGUAGE).strip().lower()
    return lang if lang in SUPPORTED else DEFAULT_LANGUAGE
