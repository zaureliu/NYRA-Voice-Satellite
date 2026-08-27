"""Dark navy / graphite theme with cyan accents (PARTE 46/86)."""

from __future__ import annotations

BG = "#0d1520"
PANEL = "#111c2a"
PANEL_ALT = "#16233400"
BORDER = "#1f3247"
TEXT = "#d5e2ef"
TEXT_DIM = "#8aa0b6"
ACCENT = "#29d3e0"
OK = "#39d98a"
WARN = "#f2b344"
ERR = "#ff6b6b"

FONT_MIN_PX = 12

STATE_COLOR = {
    "READY": OK,
    "CONNECTED": OK,
    "ACTIVE": OK,
    "STARTING": WARN,
    "CONNECTING": WARN,
    "RECONNECTING": WARN,
    "DEGRADED": WARN,
    "DISABLED": TEXT_DIM,
    "STOPPED": TEXT_DIM,
    "DISCONNECTED": ERR,
    "UNAVAILABLE": TEXT_DIM,
    "FAILED": ERR,
    "INCOMPATIBLE": ERR,
    "PORT_IN_USE": ERR,
    "OFFLINE": ERR,
}


def stylesheet() -> str:
    return f"""
    QWidget {{ background: {BG}; color: {TEXT}; font-size: {FONT_MIN_PX}px; }}
    QLabel#title {{ font-size: 15px; font-weight: 600; color: {ACCENT}; }}
    QLabel.dim {{ color: {TEXT_DIM}; }}
    QFrame#panel {{ background: {PANEL}; border: 1px solid {BORDER}; border-radius: 6px; }}
    QTabWidget::pane {{ border: 1px solid {BORDER}; top: -1px; }}
    QTabBar::tab {{
        background: {PANEL}; color: {TEXT_DIM}; padding: 6px 14px;
        border: 1px solid {BORDER};
    }}
    QTabBar::tab:selected {{ color: {ACCENT}; border-bottom: 2px solid {ACCENT}; }}
    QPushButton {{
        background: {PANEL}; border: 1px solid {BORDER};
        padding: 6px 14px; border-radius: 4px;
    }}
    QPushButton:hover {{ border-color: {ACCENT}; color: {ACCENT}; }}
    QPushButton:pressed {{ background: {BORDER}; }}
    QPushButton:checked {{ border-color: {ACCENT}; color: {ACCENT}; }}
    QComboBox, QSpinBox, QDoubleSpinBox, QLineEdit {{
        background: {BG}; border: 1px solid {BORDER}; padding: 4px 6px; border-radius: 3px;
    }}
    QCheckBox::indicator, QRadioButton::indicator {{ width: 15px; height: 15px; }}
    QProgressBar {{
        background: {PANEL}; border: 1px solid {BORDER}; border-radius: 3px;
        text-align: center; height: 16px;
    }}
    QProgressBar::chunk {{ background: {ACCENT}; }}
    QTableWidget {{
        background: {PANEL}; border: 1px solid {BORDER};
        gridline-color: {BORDER}; alternate-background-color: #14202f;
    }}
    QHeaderView::section {{
        background: {PANEL}; color: {TEXT_DIM};
        border: 1px solid {BORDER}; padding: 4px;
    }}
    QTextEdit, QPlainTextEdit {{ background: {PANEL}; border: 1px solid {BORDER}; }}
    QMenu {{ background: {PANEL}; border: 1px solid {BORDER}; }}
    QMenu::item:selected {{ background: {BORDER}; color: {ACCENT}; }}
    """
