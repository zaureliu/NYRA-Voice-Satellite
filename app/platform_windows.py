"""Windows platform integration (PARTE 55/56): single instance + autostart."""

from __future__ import annotations

import logging
import sys

log = logging.getLogger(__name__)

MUTEX_NAME = "NYRA-Voice-Satellite-SingleInstance-Mutex"
WINDOW_TITLE = "NYRA Voice Satellite"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE = "NYRA-Voice-Satellite"

ERROR_ALREADY_EXISTS = 183


def acquire_single_instance() -> bool:
    """Create a process-lifetime mutex; False when another instance runs."""
    import ctypes

    ctypes.windll.kernel32.CreateMutexW(None, False, MUTEX_NAME)
    return ctypes.windll.kernel32.GetLastError() != ERROR_ALREADY_EXISTS


def focus_existing_window() -> bool:
    """Best-effort bring the running Satellite window to front."""
    import ctypes

    hwnd = ctypes.windll.user32.FindWindowW(None, WINDOW_TITLE)
    if not hwnd:
        return False
    try:
        SW_RESTORE = 9
        ctypes.windll.user32.ShowWindow(hwnd, SW_RESTORE)
        ctypes.windll.user32.SetForegroundWindow(hwnd)
        return True
    except Exception:  # noqa: BLE001
        return False


def exe_command_for_autostart() -> str:
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"'
    # dev: launch via python -m app.main from project root
    root = str(sys.path[0] or ".")
    return f'"{sys.executable}" -m app.main --tray --workdir "{root}"'


def set_autostart(enabled: bool) -> bool:
    """HKCU Run key; default OFF (PARTE 56)."""
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0,
                            winreg.KEY_SET_VALUE) as key:
            if enabled:
                winreg.SetValueEx(key, RUN_VALUE, 0, winreg.REG_SZ,
                                  exe_command_for_autostart())
            else:
                try:
                    winreg.DeleteValue(key, RUN_VALUE)
                except FileNotFoundError:
                    pass
        return True
    except OSError as exc:
        log.warning("autostart toggle failed: %s", exc)
        return False


def autostart_enabled() -> bool:
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            winreg.QueryValueEx(key, RUN_VALUE)
            return True
    except OSError:
        return False
