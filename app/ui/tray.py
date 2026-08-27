"""System tray (PARTE 53): Open / Listening / PTT / Mute / Reconnect / Exit."""

from __future__ import annotations

from PySide6.QtGui import QAction, QColor, QIcon, QPixmap
from PySide6.QtWidgets import QMenu, QSystemTrayIcon


def make_icon(color: str = "#29d3e0") -> QIcon:
    pm = QPixmap(64, 64)
    pm.fill(QColor(0, 0, 0, 0))
    from PySide6.QtGui import QPainter

    p = QPainter(pm)
    p.setBrush(QColor(color))
    p.setPen(QColor("#0d1520"))
    p.drawEllipse(8, 8, 48, 48)
    p.end()
    return QIcon(pm)


class TrayController:
    def __init__(self, window) -> None:
        self.window = window
        self.icon_idle = make_icon("#29d3e0")
        self.icon_muted = make_icon("#f2b344")

        self.tray = QSystemTrayIcon(self.icon_idle)
        self.tray.setToolTip("NYRA Voice Satellite")

        menu = QMenu()
        self.open_action = QAction("Open", menu)
        self.open_action.triggered.connect(self._show_window)
        self.listen_action = QAction("Listening: ON", menu)
        self.listen_action.triggered.connect(self.toggle_listening)
        self.ptt_action = QAction("Push to Talk (hold in window)", menu)
        self.ptt_action.setEnabled(False)  # PTT is hold-only in window; no fake action
        self.mute_action = QAction("Mute", menu)
        self.mute_action.triggered.connect(self.toggle_mute)
        self.reconnect_action = QAction("Reconnect NYRA", menu)
        self.reconnect_action.triggered.connect(window.controller.reconnect_nyra)
        self.exit_action = QAction("Exit", menu)
        self.exit_action.triggered.connect(window.controller.shutdown_app)

        for a in (self.open_action, self.listen_action, self.ptt_action,
                  self.mute_action, self.reconnect_action):
            menu.addAction(a)
        menu.addSeparator()
        menu.addAction(self.exit_action)
        self.menu = menu
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._on_activated)

        self.listening = True
        self.muted = False

    # ------------------------------------------------------------------ api
    def show(self) -> None:
        self.tray.show()

    def _show_window(self) -> None:
        self.window.showNormal()
        self.window.activateWindow()

    def _on_activated(self, reason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.DoubleClick:
            self._show_window()

    def toggle_listening(self) -> None:
        self.listening = not self.listening
        status = self.window.status_tab
        if status is not None:
            status.set_listening(self.listening)
        self.listen_action.setText(f"Listening: {'ON' if self.listening else 'OFF'}")
        self._update_icon()

    def toggle_mute(self) -> None:
        self.muted = not self.muted
        status = self.window.status_tab
        if status is not None:
            status.mute_btn.setChecked(self.muted)  # triggers pipeline mute
        self.mute_action.setText("Unmute" if self.muted else "Mute")
        self._update_icon()

    def sync_from_status(self, muted: bool, listening: bool) -> None:
        self.muted = muted
        self.listening = listening
        self.listen_action.setText(f"Listening: {'ON' if listening else 'OFF'}")
        self.mute_action.setText("Unmute" if muted else "Mute")
        self._update_icon()

    def _update_icon(self) -> None:
        self.tray.setIcon(self.icon_muted if self.muted or not self.listening
                          else self.icon_idle)
