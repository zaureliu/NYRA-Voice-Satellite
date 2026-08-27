"""Silero VAD streaming wrapper via ONNXRuntime (PARTE 3.6/16, no torch).

Supports both known ONNX schemas and picks at load time:
    - v3-style (sherpa/k2 asset): inputs x(1,512), h, c -> outputs prob,new_h,new_c
    - v5-style: inputs input,state,sr -> outputs output,stateN

Model source is pinned to the k2-fsa release asset; the snakers4 master export
produced constant ~0 probabilities on this host (onnxruntime 1.29 / win10) and
is documented as rejected after runtime probe (PARTE 0.4 fallback rule).
"""

from __future__ import annotations

import logging
import urllib.request
from pathlib import Path

import numpy as np

from ..paths import MODELS_DIR, bundled_path

log = logging.getLogger(__name__)

FRAME_SIZE = 512          # silero requirement @ 16k
SAMPLE_RATE = 16000
MODEL_URL = (
    "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/silero_vad.onnx"
)


class SileroVad:
    def __init__(self, model_path: Path | None = None) -> None:
        if model_path is None:
            packaged_model = bundled_path("data/models/silero_vad.onnx")
            model_path = packaged_model if packaged_model.is_file() else \
                MODELS_DIR / "silero_vad.onnx"
        self.model_path = model_path
        self._ensure_model()
        import onnxruntime as ort

        opts = ort.SessionOptions()
        opts.inter_op_num_threads = 1
        opts.intra_op_num_threads = 1  # tiny model; avoid thread churn in audio path
        self._session = ort.InferenceSession(
            str(self.model_path), sess_options=opts, providers=["CPUExecutionProvider"]
        )
        names = {i.name for i in self._session.get_inputs()}
        if {"x", "h", "c"}.issubset(names):
            self._schema = "v3"
            self._state_h = np.zeros((2, 1, 64), dtype=np.float32)
            self._state_c = np.zeros((2, 1, 64), dtype=np.float32)
        elif {"input", "state", "sr"}.issubset(names):
            self._schema = "v5"
            self._state = np.zeros((2, 1, 128), dtype=np.float32)
            self._sr = np.array(SAMPLE_RATE, dtype=np.int64)
        else:
            raise RuntimeError(f"unsupported silero model inputs: {names}")
        log.info("silero VAD loaded (%s, schema=%s)", self.model_path, self._schema)

    def _ensure_model(self) -> None:
        if self.model_path.is_file():
            return
        self.model_path.parent.mkdir(parents=True, exist_ok=True)
        log.info("downloading %s", MODEL_URL)
        with urllib.request.urlopen(MODEL_URL, timeout=30) as resp:
            data = resp.read()
        tmp = self.model_path.with_suffix(".tmp")
        tmp.write_bytes(data)
        tmp.replace(self.model_path)

    def reset(self) -> None:
        if self._schema == "v3":
            self._state_h.fill(0)
            self._state_c.fill(0)
        else:
            self._state = np.zeros((2, 1, 128), dtype=np.float32)

    def probability(self, frame: np.ndarray) -> float:
        """frame: float32 mono of exactly FRAME_SIZE samples."""
        arr = np.asarray(frame, dtype=np.float32).reshape(-1)
        if arr.size != FRAME_SIZE:
            raise ValueError(f"expected {FRAME_SIZE} samples, got {arr.size}")
        x = arr.reshape(1, FRAME_SIZE)
        if self._schema == "v3":
            prob, h, c = self._session.run(
                None, {"x": x, "h": self._state_h, "c": self._state_c}
            )
            self._state_h = h.astype(np.float32)
            self._state_c = c.astype(np.float32)
            return float(prob.ravel()[0])
        out, state = self._session.run(
            None, {"input": x, "state": self._state, "sr": self._sr}
        )
        self._state = state.astype(np.float32)
        return float(out.ravel()[0])


class VadFramePump:
    """Accumulates arbitrary-size mono chunks and yields FRAME_SIZE frames."""

    def __init__(self, vad: SileroVad) -> None:
        self.vad = vad
        self._acc = np.zeros((0,), dtype=np.float32)

    def process_chunk(self, mono_16k: np.ndarray) -> list[tuple[int, float]]:
        """Returns [(sample_offset_in_chunk, prob), ...] for each full frame."""
        arr = np.asarray(mono_16k, dtype=np.float32).reshape(-1)
        if arr.size == 0:
            return []
        buf = np.concatenate([self._acc, arr])
        n_frames = buf.size // FRAME_SIZE
        out: list[tuple[int, float]] = []
        for i in range(n_frames):
            start = i * FRAME_SIZE
            out.append((start, self.vad.probability(buf[start:start + FRAME_SIZE])))
        self._acc = buf[n_frames * FRAME_SIZE:].copy()
        return out
