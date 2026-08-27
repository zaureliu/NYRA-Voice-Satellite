# Changelog

## 0.1.0 — 2026-08-27

Primeira release pública source-only do NYRA Voice Satellite.

- captura Windows por SoundCard/WASAPI, com fallback sounddevice quando aplicável;
- resample para 16 kHz mono e cadeia DSP configurável;
- Silero VAD por ONNX Runtime, endpointing e Faster-Whisper CPU/int8;
- modos Always Listening, Wake Word e Push-to-Talk;
- contrato nyra.voice.v1 por HTTP/WebSocket;
- heartbeat, reconnect com backoff, turn isolation e deduplicação HTTP/WS;
- supressão de self-listening durante fala da NYRA;
- Voice Processor Bridge local com fallback interno e Allow LAN opt-in;
- interface PySide6, tray, close-to-tray e single instance;
- diagnósticos, métricas e support bundle sanitizado;
- fonte de packaging PyInstaller onedir, sem distribuir build ou executável.

Limitações: AEC permanece indisponível; aceleração GPU não é declarada como validada; modelos STT/VAD/Wake Word não são incluídos.
