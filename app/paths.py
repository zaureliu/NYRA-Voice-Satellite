"""Frozen-safe path resolution (PARTE 88/89).

In dev: repo root. In PyInstaller onedir: folder containing the exe, so that
config/, data/, logs/ live next to NYRA-Voice-Satellite.exe (portable layout).
"""

from __future__ import annotations

import sys
from pathlib import Path


def project_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def bundled_path(relative: str | Path) -> Path:
    """Resolve read-only data collected by PyInstaller, or repo data in dev."""
    bundle_root = Path(getattr(sys, "_MEIPASS", project_root()))
    return bundle_root / relative


ROOT = project_root()
DATA_DIR = ROOT / "data"
MODELS_DIR = DATA_DIR / "models"
CACHE_DIR = DATA_DIR / "cache"
LOG_DIR = ROOT / "logs"
CONFIG_DIR = ROOT / "config"
