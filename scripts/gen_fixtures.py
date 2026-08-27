"""Generate test audio fixtures (PARTE 74) - all synthetic/generated.

Outputs into data/cache/fixtures/:
    silence.wav, tone_440.wav, white_noise.wav, speech_ptbr.wav,
    speech_plus_noise.wav

speech_ptbr.wav uses Windows SAPI with an installed Portuguese voice when
available (falls back to default voice; documented honestly).
No copyrighted audio is used. Files are cache artifacts (gitignored).
"""

from __future__ import annotations

import math
import struct
import subprocess
import sys
import wave
from pathlib import Path

import numpy as np

FIXTURES = Path("data/cache/fixtures")
SR = 16000


def write_wav(path: Path, samples: np.ndarray) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pcm = np.clip(samples, -1.0, 1.0)
    ints = (pcm * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(ints.tobytes())


def synth_silence() -> np.ndarray:
    return np.zeros(SR * 2, dtype=np.float32)


def synth_tone(freq: float = 440.0, seconds: float = 2.0) -> np.ndarray:
    t = np.arange(int(SR * seconds)) / SR
    x = 0.4 * np.sin(2 * math.pi * freq * t)
    # short fade in/out to avoid clicks
    n = len(x)
    fade = int(0.01 * SR)
    env = np.ones(n, dtype=np.float32)
    env[:fade] = np.linspace(0, 1, fade)
    env[-fade:] = np.linspace(1, 0, fade)
    return (x * env).astype(np.float32)


def synth_noise(seconds: float = 2.0, sigma: float = 0.05) -> np.ndarray:
    rng = np.random.default_rng(11)
    return rng.normal(0, sigma, int(SR * seconds)).astype(np.float32)


def sapi_voices() -> list[str]:
    ps = (
        "Add-Type -AssemblyName System.Speech; "
        "(New-Object System.Speech.Synthesis.SpeechSynthesizer).GetInstalledVoices() "
        "| ForEach-Object { $_.VoiceInfo.Name + '|' + $_.VoiceInfo.Culture }"
    )
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps],
            capture_output=True, text=True, timeout=20,
        )
        return [l.strip() for l in out.stdout.splitlines() if l.strip()]
    except Exception as exc:  # noqa: BLE001
        print(f"SAPI probe failed: {exc}")
        return []


def generate_sapi_speech(text: str, out_path: Path, prefer_pt: bool = True) -> bool:
    voices = sapi_voices()
    print("installed SAPI voices:", voices or "none")
    chosen = ""
    if prefer_pt:
        for v in voices:
            if "pt" in v.lower().split("|")[-1]:
                chosen = v.split("|")[0]
                break
    if not chosen and voices:
        chosen = voices[0].split("|")[0]
        if prefer_pt:
            print("WARNING: no pt-BR voice found; using fallback voice "
                  "(accuracy expectations reduced)")

    voice_ps = f"$s.SelectVoice('{chosen}');" if chosen else ""
    ps = (
        "Add-Type -AssemblyName System.Speech; "
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
        f"{voice_ps}"
        "$s.Rate = 0; $fmt = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo("
        f"{SR}, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen, "
        "[System.Speech.AudioFormat.AudioChannel]::Mono); "
        f"$s.SetOutputToWaveFile('{out_path.resolve()}', $fmt); "
        f"$s.Speak('{text}'); $s.Dispose()"
    )
    result = subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps],
        capture_output=True, text=True, timeout=60,
    )
    ok = out_path.is_file() and out_path.stat().st_size > 1000
    if not ok:
        print("SAPI generation failed:", result.stderr[-400:])
    return ok


def main() -> int:
    write_wav(FIXTURES / "silence.wav", synth_silence())
    write_wav(FIXTURES / "tone_440.wav", synth_tone())
    write_wav(FIXTURES / "white_noise.wav", synth_noise())

    phrase = "Nyra, verifica o Home Assistant"
    speech_path = FIXTURES / "speech_ptbr.wav"
    if not generate_sapi_speech(phrase, speech_path):
        return 1

    rng = np.random.default_rng(5)
    import wave as _w

    with _w.open(str(speech_path)) as w:
        data = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype(np.float32) / 32767.0
    noisy = data + rng.normal(0, 0.02, data.size).astype(np.float32)
    write_wav(FIXTURES / "speech_plus_noise.wav", noisy)

    for f in sorted(FIXTURES.glob("*.wav")):
        print(f"{f.name}: {f.stat().st_size} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
