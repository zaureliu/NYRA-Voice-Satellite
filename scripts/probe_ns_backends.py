"""Probe NS backends (PARTE 10): install/runtime check with strict timebox.

Checks importability of RNNoise / DeepFilterNet style packages WITHOUT
installing heavy deps; optional --install attempts pip install with timeout.
Results are printed as a table for docs; nothing is faked.
"""

from __future__ import annotations

import argparse
import importlib.util
import subprocess
import sys

CANDIDATES = {
    "rnnoise": ["rnnoise"],
    "deepfilternet": ["deepfilternet", "df"],
    "webrtcvad (ns-adjacent vad)": ["webrtcvad"],
}


def probe_import(module: str) -> str:
    try:
        if importlib.util.find_spec(module) is None:
            return "not installed"
        __import__(module)
        return "IMPORT OK"
    except Exception as exc:  # noqa: BLE001
        return f"import failed: {type(exc).__name__}: {exc}"[:90]


def try_install(package: str, timeout_s: int = 120) -> str:
    try:
        result = subprocess.run(
            [sys.executable, "-m", "pip", "install", package,
             "--disable-pip-version-check", "--quiet"],
            capture_output=True, text=True, timeout=timeout_s,
        )
        if result.returncode == 0:
            return "pip OK"
        tail = (result.stderr or result.stdout).strip().splitlines()
        return f"pip fail: {(tail[-1] if tail else 'unknown')[:80]}"
    except subprocess.TimeoutExpired:
        return "pip timeout"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--install", action="store_true")
    args = parser.parse_args()

    print(f"{'component':<30} {'module':<18} status")
    print("-" * 70)
    for label, modules in CANDIDATES.items():
        for mod in modules:
            status = probe_import(mod)
            if args.install and status == "not installed":
                pkg = mod.split("-")[0]
                status = try_install(pkg)
                if status == "pip OK":
                    status = probe_import(mod)
            print(f"{label:<30} {mod:<18} {status}")

    print("\nDecision rule (PARTE 0.4/10): only a backend whose probe prints "
          "'IMPORT OK' plus a\nlatency smoke under realtime budget may be set "
          "ACTIVE in config. Otherwise spectral_gate stays the ACTIVE backend.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
