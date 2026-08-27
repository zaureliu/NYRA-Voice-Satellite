"""Wake word architecture (PARTE 18/19) with honest backends.

There is NO reliable pretrained model for the name "Nyra" - so per master
prompt rules we implement:

    1. OpenWakeWordEngine : real frame scorer for CUSTOM models (import your
       own trained .onnx later via voice.wake_word_model_path). Status stays
       UNAVAILABLE until such a model file exists. Never faked.
    2. TranscriptKeywordWake (ACTIVE fallback, strategy #2 of PARTE 3.7):
       decides from each VAD-segmented STT transcript whether it starts with
       the wake word (fuzzy match handles mis-hearings), enforces cooldown,
       opens a follow-up window after every successful trigger, and strips
       the wake word from the text sent downstream.
    3. always_listening mode needs no wake word at all.

Modes (PARTE 18): push_to_talk | wake_word | always_listening
"""

from __future__ import annotations

import logging
import time
import unicodedata
from abc import ABC, abstractmethod
from enum import StrEnum

import numpy as np

log = logging.getLogger(__name__)


class WakeDecision(StrEnum):
    SEND_REMAINDER = "send_remainder"   # wake matched -> send text without it
    SEND_FULL = "send_full"             # inside follow-up window -> send as-is
    SUPPRESS = "suppress"               # not addressed / cooldown repeat


def normalize_text(text: str) -> str:
    """lowercase + strip accents/punctuation so comparisons are fair."""
    lowered = (text or "").strip().lower()
    decomposed = unicodedata.normalize("NFD", lowered)
    stripped = "".join(c for c in decomposed if unicodedata.category(c) != "Mn")
    return "".join(
        ch if (ch.isalnum() or ch.isspace()) else (" " if ch == "," else "")
        for ch in stripped
    ).strip()


def levenshtein(a: str, b: str, max_len: int = 12) -> int:
    if abs(len(a) - len(b)) > max_len:
        return max_len + 1
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def fuzzy_ratio(a: str, b: str) -> float:
    m = max(len(a), len(b))
    return 1.0 if m == 0 else 1.0 - levenshtein(a, b) / m


class WakeWordEngine(ABC):
    @abstractmethod
    def process_frame(self, pcm16k_frame: np.ndarray) -> float:
        """Frame-based score in [0,1]; only meaningful for OWW-style engines."""

    @abstractmethod
    def describe(self) -> dict: ...


class UnavailableOpenWakeWord(WakeWordEngine):
    """Real engine slot for custom models; honest until a model file exists."""

    def __init__(self, detail: str) -> None:
        self.detail = detail

    def process_frame(self, pcm16k_frame: np.ndarray) -> float:
        raise RuntimeError("no wake word backend available")

    def describe(self) -> dict:
        return {"backend": "openwakeword", "status": "UNAVAILABLE",
                "detail": self.detail}


class CustomOpenWakeWord(WakeWordEngine):
    def __init__(self, model_path: str, threshold: float = 0.5) -> None:
        from openwakeword.model import Model

        self._model = Model(wakeword_models=[model_path],
                            inference_framework="onnx")
        self.threshold = threshold
        self._buffer = np.zeros((0,), dtype=np.float32)
        self._chunk = 1280  # oww expects 80ms steps

    def process_frame(self, pcm16k_frame: np.ndarray) -> float:
        self._buffer = np.concatenate([self._buffer, pcm16k_frame])
        score = 0.0
        while self._buffer.size >= self._chunk:
            step, self._buffer = self._buffer[:self._chunk], self._buffer[self._chunk:]
            preds = self._model.predict(step)
            score = max(score, float(max(preds.values())))
        return score

    def describe(self) -> dict:
        return {"backend": "openwakeword", "status": "AVAILABLE",
                "model": self._model.models}


class TranscriptKeywordWake:
    """Strategy #2 fallback: decide from final transcripts (ACTIVE path)."""

    def __init__(
        self,
        name: str = "nyra",
        aliases: list[str] | None = None,
        threshold: float = 0.72,
        cooldown_s: float = 2.0,
        followup_window_s: float = 30.0,
    ) -> None:
        self.name = normalize_text(name)
        self.aliases = [normalize_text(a) for a in (aliases or [])]
        self.threshold = threshold
        self.cooldown_s = cooldown_s
        self.followup_s = followup_window_s
        self._last_trigger_ts = -1e9

    # ------------------------------------------------------------------ api
    def evaluate(self, text: str, now: float | None = None) \
            -> tuple[WakeDecision, str, dict]:
        now = time.time() if now is None else now
        norm = normalize_text(text)
        tokens = norm.split(":", 1)[0].split()[:4] if norm else []
        head = " ".join(tokens)

        hit = self._match(head) or self._match(norm[: len(self.name) + 3])
        if hit:
            if now - self._last_trigger_ts < self.cooldown_s:
                info = {"wake": True, "cooldown_repeat": True}
                return WakeDecision.SUPPRESS, text, info
            self._last_trigger_ts = now
            cleaned = self.strip_wake(text)
            info = {"wake": True, "matched": hit, "barge_in_capable": True}
            return WakeDecision.SEND_REMAINDER, cleaned, info

        if now - self._last_trigger_ts <= self.followup_s:
            return WakeDecision.SEND_FULL, text, {"wake": False, "followup": True}
        return WakeDecision.SUPPRESS, text, {"wake": False}

    # ------------------------------------------------------------- internals
    def _match(self, head: str) -> str | None:
        candidates = [self.name] + self.aliases
        words = head.replace(",", " ").replace("!", " ").split()
        for cand in candidates:
            if any(word.startswith(cand[:4]) and
                   fuzzy_ratio(word, cand) >= self.threshold for word in words):
                return cand
            if fuzzy_ratio(words[0] if words else "", cand) >= self.threshold + 0.08:
                return cand
        return None

    def strip_wake(self, text: str) -> str:
        norm = normalize_text(text)
        idx = None
        for cand in [self.name] + self.aliases:
            pos = self._find_first_token(norm, cand)
            if pos is not None and (idx is None or pos < idx):
                idx = pos
        if idx is None:
            return text.strip()
        # map char position in normalized string back proportionally is unsafe;
        # instead drop the first matching token(s) by scanning original tokens.
        out_tokens = []
        consumed = False
        for tok in text.split():
            tnorm = normalize_text(tok.strip(",.!?"))
            if not consumed and (
                tnorm.startswith(self.name) or
                any(tn.startswith(a[:4]) and fuzzy_ratio(tn, a) >= self.threshold
                    for a in [self.name] + self.aliases for tn in [tnorm])
            ):
                consumed = True
                continue
            out_tokens.append(tok)
        cleaned = " ".join(out_tokens).strip()
        # drop leading connector words left behind ("verifica" is fine; "," isn't)
        return cleaned.lstrip(", ").strip()

    @staticmethod
    def _find_first_token(norm: str, cand: str) -> int | None:
        pos = norm.find(cand)
        return pos if pos >= 0 else None

    def describe(self) -> dict:
        return {
            "backend": "transcript_keyword",
            "status": "ACTIVE",
            "name": self.name,
            "aliases": self.aliases,
            "threshold": self.threshold,
            "cooldown_s": self.cooldown_s,
            "followup_s": self.followup_s,
        }


def make_wake_layer(cfg) -> dict:
    """Build configured wake stack; returns dict with optional scorer + decider."""
    enabled = bool(cfg.get("voice.wake_word_enabled", False))
    model_path = cfg.get("voice.wake_word_model_path")
    scorer: WakeWordEngine | None = None
    if model_path:
        try:
            scorer = CustomOpenWakeWord(str(model_path),
                                        threshold=float(cfg.get("voice.wake_word_threshold", .5)))
        except Exception as exc:  # noqa: BLE001
            log.warning("custom wake model failed to load: %s", exc)
            scorer = UnavailableOpenWakeWord(f"{model_path}: {exc}")
    decider = TranscriptKeywordWake(
        name=str(cfg.get("voice.wake_word_name", "nyra")),
        aliases=list(cfg.get("voice.wake_word_aliases", [])),
        threshold=float(cfg.get("voice.wake_match_threshold", 0.72)),
        cooldown_s=float(cfg.get("voice.wake_cooldown_s", 2.0)),
        followup_window_s=float(cfg.get("voice.followup_window_s", 30.0)),
    ) if enabled else None
    return {"enabled": enabled, "scorer": scorer, "decider": decider}
