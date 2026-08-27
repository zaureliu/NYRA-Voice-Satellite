"""Voice pipeline: capture -> resample -> meter -> VAD -> endpointing -> STT -> NYRA.

Thread topology (PARTE 8/62):
    capture thread  : WASAPI chunks (48k, ch) -> bounded queue
    process thread  : downmix + resample + meter + VAD pump + segmenter
    stt thread      : transcribe segments (+rate-limited partials), submit to NYRA

Crash policy: each stage restarts up to MAX_RESTARTS times, then reports FAILED.
Raw audio is never persisted (PARTE 0.6).
"""

from __future__ import annotations

import logging
import queue
import threading
import time

import numpy as np

from .audio.capture import MicrophoneCapture
from .audio.devices import enumerate_devices
from .audio.loopback import LoopbackMonitor
from .audio.meter import LevelMeter
from .audio.resample import Resampler
from .dsp.pipeline import DspChain
from .diagnostics.system import SystemMonitor
from .events import EventBus, EventType, HealthRegistry, HealthState, NyraConnectionState
from .nyra.client import NyraHttpClient
from .nyra.reconnect import WsSupervisor
from .speech.endpointing import SpeechSegment, SpeechSegmenter
from .speech.language import normalize_language
from .speech.partials import PartialPolicy
from .speech.stt import FasterWhisperEngine
from .speech.vad import SileroVad, VadFramePump
from .speech.wakeword import WakeDecision, make_wake_layer

log = logging.getLogger(__name__)

MAX_RESTARTS = 3


class VoicePipeline:
    def __init__(self, ctx) -> None:
        self.ctx = ctx
        cfg = ctx.config
        self.cfg = cfg
        self.bus = ctx.bus
        self.health = ctx.health
        self.metrics = ctx.metrics

        self.send_to_nyra = bool(cfg.get("nyra.connect_on_start", True))
        self.language = normalize_language(cfg.get("voice.language"))
        self.beam_size = int(cfg.get("voice.beam_size", 5))

        # audio chain state
        self._capture_q: "queue.Queue[tuple[np.ndarray, float]]" = queue.Queue(maxsize=250)
        self._stt_q: "queue.Queue[SpeechSegment]" = queue.Queue(maxsize=20)
        self._partial_q: "queue.Queue[tuple[np.ndarray, float]]" = queue.Queue(maxsize=2)
        self.meter = LevelMeter()
        self._resampler: Resampler | None = None
        self._vad_pump: VadFramePump | None = None

        self._stop = threading.Event()
        self._process_thread: threading.Thread | None = None
        self._stt_thread: threading.Thread | None = None
        self._process_restarts = MAX_RESTARTS
        self._stt_restarts = MAX_RESTARTS

        # nyra bridge
        self.nyra_http = NyraHttpClient(cfg, self.bus, self.health, self.metrics)
        self.ws = WsSupervisor(
            str(cfg.get("nyra.ws_endpoint", "ws://127.0.0.1:8000/api/ws")),
            self.bus,
            backoff_min=float(cfg.get("nyra.reconnect_backoff_s_min", 1.0)),
            backoff_max=float(cfg.get("nyra.reconnect_backoff_s_max", 30.0)),
            satellite_id=str(cfg.get("satellite.id", "desktop-satellite-01")),
            health=self.health,
        )
        self.assistant_state = "IDLE"

        # stt engine (lazy load in worker)
        self.engine = FasterWhisperEngine(
            model_name=str(cfg.get("voice.stt_model", "base")),
            device=str(cfg.get("voice.stt_device", "cpu")),
            compute_type=str(cfg.get("voice.stt_compute_type", "int8")),
        )
        self.partial_policy = PartialPolicy(enabled=bool(cfg.get("voice.partials_enabled", True)))
        self.last_transcript: str | None = None
        self.ptt_active = threading.Event()
        self.dsp: DspChain | None = None
        self.loopback: LoopbackMonitor | None = None
        self.wake = make_wake_layer(cfg)

        self.bus.subscribe(self._on_bus_event)

    # ------------------------------------------------------------------ life
    def start(self) -> None:
        inputs, outputs = enumerate_devices()
        self.ctx.services["audio_inputs"] = inputs
        self.ctx.services["audio_outputs"] = outputs
        if not inputs:
            self.health.set("audio.capture", HealthState.FAILED, "no input devices")
            log.error("pipeline cannot start without input devices")
            return

        endpoint_ms = int(self.cfg.get("voice.endpointing_ms", 400))
        segmenter = SpeechSegmenter(
            bus=self.bus,
            metrics=self.metrics,
            start_threshold=float(self.cfg.get("voice.vad_start_threshold", 0.55)),
            end_threshold=float(self.cfg.get("voice.vad_end_threshold", 0.38)),
            endpoint_ms=endpoint_ms,
        )
        self.segmenter = segmenter

        self.capture = MicrophoneCapture(
            inputs, self.cfg, self._capture_q, bus=self.bus,
            metrics=self.metrics, health=self.health,
        )
        vad = SileroVad()
        self._vad_pump = VadFramePump(vad)
        self.health.set("vad", HealthState.READY, "silero carregado")

        target_rate = int(self.cfg.get("audio.target_sample_rate", 16000))
        frame_ms = int(self.cfg.get("audio.frame_ms", 20))
        self.dsp = DspChain(self.cfg, rate=target_rate, frame_ms=frame_ms,
                            health=self.health)
        if bool(self.cfg.get("audio.loopback_monitor_enabled", True)):
            self.loopback = LoopbackMonitor(bus=self.bus, health=self.health,
                                            metrics=self.metrics)
            self.loopback.start()
        self.sysmon = SystemMonitor(metrics=self.metrics)
        self.sysmon.start()

        self.capture.start()
        self._stop.clear()
        self._process_thread = threading.Thread(target=self._process_loop_safe, name="dsp-vad")
        self._stt_thread = threading.Thread(target=self._stt_loop_safe, name="stt")
        self._process_thread.start()
        self._stt_thread.start()

        if self.send_to_nyra:
            self.health.set("nyra", HealthState.STARTING)
            if self.nyra_http.reachable():
                log.info("NYRA reachable at %s", self.nyra_http.http_endpoint)
            else:
                log.warning("NYRA unreachable; will keep retrying via WS supervisor")
            self.ws.start()
        else:
            self.health.set("nyra", HealthState.DISABLED, "connect_on_start=false")

    def stop(self) -> None:
        self._stop.set()
        self.capture.stop()
        for t in (self._process_thread, self._stt_thread):
            if t and t.is_alive():
                t.join(timeout=4.0)
        self.ws.stop()
        self.nyra_http.close()
        if self.loopback is not None:
            self.loopback.stop()
        if getattr(self, "sysmon", None) is not None:
            self.sysmon.stop()
        self.health.set("audio.capture", HealthState.DISCONNECTED, "stopped")
        log.info("pipeline stopped")

    def set_muted(self, muted: bool) -> None:
        self.capture.set_muted(muted)
        if muted:
            self.segmenter.abort()

    def set_ptt(self, active: bool) -> None:
        (self.ptt_active.set if active else self.ptt_active.clear)()

    def _on_bus_event(self, event) -> None:
        if event.type.name == "NYRA_STATE":
            assistant = event.payload.get("assistant")
            if assistant:
                self.assistant_state = assistant

    # -------------------------------------------------------------- process
    def _process_loop_safe(self) -> None:
        while not self._stop.is_set() and self._process_restarts >= 0:
            try:
                self._process_loop()
                return
            except Exception as exc:  # noqa: BLE001 - PARTE 62
                self._process_restarts -= 1
                self.health.set("dsp", HealthState.DEGRADED,
                                f"restart ({self._process_restarts} left): {type(exc).__name__}")
                log.exception("process loop crashed; restarts left=%d", self._process_restarts)
                time.sleep(1.0)
        if self._process_restarts < 0:
            self.health.set("dsp", HealthState.FAILED, "restart limit reached")

    def _process_loop(self) -> None:
        capture_rate = int(self.cfg.get("audio.sample_rate_capture", 48000))
        target_rate = int(self.cfg.get("audio.target_sample_rate", 16000))
        channel = self.cfg.get("audio.channel", None)
        resampler = Resampler(capture_rate, target_rate)
        self._resampler = resampler
        self.health.set("dsp", HealthState.READY,
                        f"{capture_rate}->{target_rate}Hz mono")

        last_partial_ts = 0.0
        while not self._stop.is_set():
            try:
                chunk, ts = self._capture_q.get(timeout=0.5)
            except queue.Empty:
                continue

            t0 = time.perf_counter()
            mono = chunk.mean(axis=1, dtype=np.float32) if chunk.ndim > 1 else chunk.reshape(-1)
            if channel is not None:
                idx = int(channel)
                mono = chunk[:, idx] if chunk.ndim > 1 and idx < chunk.shape[1] else mono
            pcm16k = resampler.process(mono)
            if self.dsp is not None:
                pcm16k = self.dsp.process(pcm16k)
            level, pk = self.meter.process(pcm16k)
            self.metrics.gauge("input_level_dbfs", level)
            dsp_ms = (time.perf_counter() - t0) * 1000.0
            self.metrics.observe("dsp.latency", dsp_ms / 1000.0)

            assert self._vad_pump is not None
            for offset, prob in self._vad_pump.process_chunk(pcm16k):
                frame_ts = ts + offset / target_rate
                frame = pcm16k[offset:offset + 512]
                reaction_t = time.perf_counter()
                segment = self.segmenter.feed(prob, frame_ts, frame)
                self.metrics.observe("vad.frame_latency",
                                     (time.perf_counter() - reaction_t) / 1000.0)
                if segment is not None and segment.audio.size:
                    self._enqueue_segment(segment, frame_ts)
                    last_partial_ts = 0.0
                    self.partial_policy.reset()

            # partial transcription feedback (UI only; PARTE 27)
            if (self.segmenter._in_speech
                    and self.partial_policy.enabled
                    and frame_ts - last_partial_ts >= self.partial_policy.min_interval_s):
                elapsed = frame_ts - (self.segmenter._speech_started or frame_ts)
                if self.partial_policy.should_emit(elapsed):
                    snapshot = self.segmenter.active.tail().copy()
                    if snapshot.size:
                        try:
                            self._partial_q.put_nowait((snapshot, frame_ts))
                            last_partial_ts = frame_ts
                        except queue.Full:
                            pass

    def _enqueue_segment(self, segment: SpeechSegment, ts: float) -> None:
        try:
            self._stt_q.put_nowait(segment)
            self.metrics.incr("speech.segments")
            self.metrics.observe(
                "speech.speechend_to_stt_enqueue", max(0.0, time.time() - segment.speech_end_ts)
            )
        except queue.Full:
            log.warning("stt queue full; segment dropped (%.1fs)", segment.duration_s)
            self.metrics.incr("stt.segments_dropped")

    # ------------------------------------------------------------------ stt
    def _stt_loop_safe(self) -> None:
        loaded = False
        while not self._stop.is_set() and self._stt_restarts >= 0:
            try:
                if not loaded:
                    self.health.set("stt", HealthState.STARTING,
                                    f"{self.engine.model_name}/{self.engine.device}")
                    self.engine.load()
                    self.health.set("stt", HealthState.READY,
                                    f"{self.engine.model_name}/{self.engine.device}")
                    loaded = True
                self._stt_loop()
                return
            except Exception as exc:  # noqa: BLE001 - PARTE 62
                self._stt_restarts -= 1
                self.health.set("stt", HealthState.DEGRADED,
                                f"restart ({self._stt_restarts} left): {type(exc).__name__}")
                log.exception("stt loop crashed; restarts left=%d", self._stt_restarts)
                loaded = False
                time.sleep(2.0)
        if self._stt_restarts < 0:
            self.health.set("stt", HealthState.FAILED, "restart limit reached")

    def _stt_loop(self) -> None:
        while not self._stop.is_set():
            # partials first only when no finals pending (never delay finals)
            partial_job = None
            try:
                segment = self._stt_q.get(timeout=0.3)
            except queue.Empty:
                try:
                    partial_job = self._partial_q.get_nowait()
                except queue.Empty:
                    continue
                self._run_partial(*partial_job)
                continue

            t_end = segment.speech_end_ts
            result = self.engine.transcribe(
                segment.audio, language=self.language, beam_size=self.beam_size
            )
            self.metrics.observe("stt.latency", result.transcription_duration_s)
            self.metrics.gauge("stt.rtf", result.rtf)
            total = max(0.0, time.time() - t_end)
            self.metrics.observe("speech_end_to_transcript", total)

            if not result.text:
                log.debug("segment %.1fs produced empty transcript", segment.duration_s)
                continue
            self.last_transcript = result.text
            payload = {
                "text": result.text,
                "language": result.language or self.language,
                "confidence": result.confidence,
                "speech_start": segment.speech_start_ts,
                "speech_end": segment.speech_end_ts,
                "stt_finished": time.time(),
                "latency_ms": round(total * 1000.0, 1),
                "source_device": getattr(self.capture.current_device, "name", None),
                "activation_mode": str(self.cfg.get("voice.mode", "always_listening")),
                "rtf": round(result.rtf, 3),
                "final": True,
            }
            self.bus.publish(EventType.TRANSCRIPT_FINAL, payload)
            log.info("transcript.final (%.1fs, rtf=%.2f): %s",
                     segment.duration_s, result.rtf, result.text[:120])

            if not self.send_to_nyra:
                continue

            # ---- activation gate (PARTE 18/20) --------------------------
            mode = str(self.cfg.get("voice.mode", "always_listening"))
            send_text = result.text
            wake_matched = False
            if mode == "push_to_talk":
                if not self.ptt_active.is_set():
                    log.debug("ptt inactive; transcript suppressed")
                    continue
            elif mode == "wake_word" and self.wake.get("decider"):
                decision, send_text, winfo = self.wake["decider"].evaluate(result.text)
                wake_matched = bool(winfo.get("wake")) and \
                    decision == WakeDecision.SEND_REMAINDER
                if decision == WakeDecision.SEND_REMAINDER:
                    if wake_matched:
                        self.metrics.incr("wake.triggers")
                        self.bus.publish(EventType.WAKE_DETECTED, {
                            "matched": winfo.get("matched"),
                            "text": result.text,
                            "remainder": send_text,
                            "timestamp": time.time(),
                        })
                    if not send_text.strip():
                        log.info("wake-only phrase; nothing to send")
                        continue
                elif decision != WakeDecision.SEND_FULL:
                    log.debug("wake gate suppressed: %s", result.text[:60])
                    self.metrics.incr("wake.suppressed")
                    continue

            # ---- self-listening protection + barge-in (PARTE 40/41) -----
            speaking = self.assistant_state == "SPEAKING"
            playback_active = bool(self.loopback.playback_active) if self.loopback else False
            suppress_cfg = bool(self.cfg.get("voice.suppress_during_speaking", True))
            if speaking and playback_active and suppress_cfg \
                    and not wake_matched and not self.ptt_active.is_set():
                self.metrics.incr("selflisten.suppressed")
                log.info("self-listening guard: echo-suspect transcript suppressed "
                         "(NYRA speaking + loopback active)")
                continue
            if speaking:
                self.metrics.incr("bargein.events")
                self.bus.publish(EventType.BARGE_IN, {
                    "text": send_text[:80], "wake": wake_matched,
                    "note": "new turn supersedes NYRA turn server-side",
                })

            if self.ws.state == NyraConnectionState.CONNECTED:
                response = self.nyra_http.send_transcript(send_text)
                if response is not None:
                    self.metrics.observe(
                        "speech_end_to_nyra_response",
                        max(0.0, time.time() - t_end),
                    )
            else:
                self.nyra_http.dropped_transcripts += 1
                log.info("NYRA not connected; transcript dropped (total %d)",
                         self.nyra_http.dropped_transcripts)

    def _run_partial(self, audio: np.ndarray, ts: float) -> None:
        try:
            result = self.engine.transcribe(audio, language=self.language,
                                            beam_size=1, is_partial=True)
        except Exception:  # noqa: BLE001
            return
        if result.text:
            self.bus.publish(
                EventType.TRANSCRIPT_PARTIAL,
                {"text": result.text, "timestamp": ts},
            )
