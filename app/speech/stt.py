"""SpeechToTextEngine interface + FasterWhisperEngine (PARTE 22/26/27/66).

Runs transcriptions synchronously; callers own threading. Reports audio
duration, transcription duration and RTF for every job.
"""

from __future__ import annotations

import logging
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass

import numpy as np

log = logging.getLogger(__name__)

SAMPLE_RATE = 16000

# PARTE 28 - domain hotwords passed to the engine when supported.
DEFAULT_HOTWORDS = "Nyra, Home Assistant, Proxmox, OpenWrt, UTAMO, Sentinel"


@dataclass
class TranscriptResult:
    text: str
    language: str | None
    confidence: float | None      # avg segment probability when available
    audio_duration_s: float
    transcription_duration_s: float
    rtf: float

    @property
    def latency_ms(self) -> float:
        return round(self.transcription_duration_s * 1000.0, 1)


class SpeechToTextEngine(ABC):
    @abstractmethod
    def load(self) -> None: ...

    @abstractmethod
    def transcribe(
        self,
        pcm16k: np.ndarray,
        language: str = "pt",
        beam_size: int = 5,
        is_partial: bool = False,
        initial_prompt: str | None = None,
    ) -> TranscriptResult: ...

    @abstractmethod
    def describe(self) -> dict: ...


class FasterWhisperEngine(SpeechToTextEngine):
    def __init__(
        self,
        model_name: str = "base",
        device: str = "cpu",
        compute_type: str = "int8",
        cpu_threads: int = 0,
        hotwords: str = DEFAULT_HOTWORDS,
        min_rms_dbfs: float = -45.0,
    ) -> None:
        self.model_name = model_name
        self.device = device
        self.compute_type = compute_type
        self.cpu_threads = cpu_threads
        self.hotwords = hotwords
        # Whisper hallucinates on near-silence; energy gate prevents it honestly.
        self.min_rms_dbfs = min_rms_dbfs
        self._model = None

    # ------------------------------------------------------------------ api
    def load(self) -> None:
        if self._model is not None:
            return
        from faster_whisper import WhisperModel

        t0 = time.perf_counter()
        kwargs: dict = {"device": self.device, "compute_type": self.compute_type}
        if self.cpu_threads:
            kwargs["cpu_threads"] = self.cpu_threads
        self._model = WhisperModel(self.model_name, **kwargs)
        log.info("stt model '%s' loaded on %s/%s in %.1fs",
                 self.model_name, self.device, self.compute_type, time.perf_counter() - t0)

    def transcribe(
        self,
        pcm16k: np.ndarray,
        language: str = "pt",
        beam_size: int = 5,
        is_partial: bool = False,
        initial_prompt: str | None = None,
    ) -> TranscriptResult:
        if self._model is None:
            raise RuntimeError("engine not loaded")
        audio = np.asarray(pcm16k, dtype=np.float32).reshape(-1)
        audio_duration = audio.size / SAMPLE_RATE
        if audio.size == 0:
            return TranscriptResult("", language, None, 0.0, 0.0, 0.0)
        from ..audio.meter import rms_dbfs

        if rms_dbfs(audio) < self.min_rms_dbfs:
            return TranscriptResult("", language, None, audio_duration, 0.0, 0.0)

        t0 = time.perf_counter()
        segments, info = self._model.transcribe(
            audio,
            language=None if language == "auto" else language,
            beam_size=1 if is_partial else beam_size,
            without_timestamps=True,
            condition_on_previous_text=False,
            vad_filter=False,  # external VAD already gated the segment (PARTE 3.4)
            hotwords=self.hotwords or None,
            initial_prompt=initial_prompt,
        )
        parts: list[str] = []
        probs: list[float] = []
        for seg in segments:
            parts.append(seg.text.strip())
            if seg.avg_logprob is not None:
                probs.append(min(1.0, max(0.0, (seg.avg_logprob + 1.0))))  # rough mapping
        elapsed = time.perf_counter() - t0
        rtf = elapsed / audio_duration if audio_duration else 0.0
        text = " ".join(p for p in parts if p)
        confidence = sum(probs) / len(probs) if probs else None
        return TranscriptResult(
            text=text,
            language=getattr(info, "language", None),
            confidence=confidence,
            audio_duration_s=audio_duration,
            transcription_duration_s=elapsed,
            rtf=rtf,
        )

    def describe(self) -> dict:
        return {
            "engine": "faster-whisper",
            "model": self.model_name,
            "device": self.device,
            "compute_type": self.compute_type,
            "loaded": self._model is not None,
        }


def choose_model_for_hardware(ram_gb: float, has_cuda: bool) -> str:
    """PARTE 24 - balanced first model based on real hardware only."""
    if has_cuda:
        return "small"
    if ram_gb >= 16:
        return "base"     # measured RTF 0.24 on this host's CPU
    return "tiny"
