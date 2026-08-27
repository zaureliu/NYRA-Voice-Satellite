"""Rotating file + console logging.

Rules (PARTE 61):
    - rotating files in logs/
    - levels INFO/WARNING/ERROR/DEBUG
    - never log audio content
    - transcript debug OFF by default (gated by config privacy.debug_transcript_logging)
"""

from __future__ import annotations

import logging
import logging.handlers
import sys

from ..paths import LOG_DIR

MAX_BYTES = 2 * 1024 * 1024
BACKUP_COUNT = 5

_FORMAT = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"


def setup_logging(level: str = "INFO", console: bool = True) -> None:
    LOG_DIR.mkdir(parents=True, exist_ok=True)

    root = logging.getLogger()
    root.setLevel(getattr(logging, level.upper(), logging.INFO))
    root.handlers.clear()

    file_handler = logging.handlers.RotatingFileHandler(
        LOG_DIR / "satellite.log",
        maxBytes=MAX_BYTES,
        backupCount=BACKUP_COUNT,
        encoding="utf-8",
    )
    file_handler.setFormatter(logging.Formatter(_FORMAT))
    root.addHandler(file_handler)

    if console:
        console_handler = logging.StreamHandler(sys.stderr)
        console_handler.setFormatter(logging.Formatter(_FORMAT))
        root.addHandler(console_handler)

    # Third-party noise reduction
    for noisy in ("httpx", "httpcore", "websockets", "urllib3"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


class TranscriptDebugFilter:
    """Attach to specific loggers; drops transcript records unless enabled."""

    def __init__(self, enabled: bool) -> None:
        self.enabled = enabled

    def filter(self, record: logging.LogRecord) -> bool:  # noqa: A003
        return self.enabled
