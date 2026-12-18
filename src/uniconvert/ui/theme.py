"""Light macOS-style theme tokens, semantic status colors and Qt stylesheet.

This module imports no Qt bindings at module load time so a core-only install
can still ``import uniconvert.ui.theme``. :func:`apply_theme` only touches the
QApplication instance it receives.

Color tokens follow the UI design spec (``docs``-level design note): surfaces,
text, hairlines, accent and the six task-state pairs (foreground on a light
tint). Contrast ratios are documented in the spec; status is always paired with
an icon and label elsewhere, color is never the only signal.
"""
from __future__ import annotations

from typing import Final

__all__ = [
    # Surfaces
    "SURFACE_APP",
    "SURFACE_SIDEBAR",
    "SURFACE_CARD",
    "SURFACE_INSET",
    # Text
    "TEXT_PRIMARY",
    "TEXT_SECONDARY",
    "TEXT_TERTIARY",
    "TEXT_DISABLED",
    "TEXT_ON_ACCENT",
    # Borders and focus
    "BORDER_HAIRLINE",
    "BORDER_STRONG",
    "BORDER_FOCUS",
    "FOCUS_RING",
    # Accent
    "ACCENT_FILL",
    "ACCENT_HOVER",
    "ACCENT_PRESSED",
    "ACCENT_LINK",
    # State colors
    "STATUS_COLORS",
    "status_colors",
    # Typography / geometry
    "FONT_UI_FAMILY",
    "FONT_MONO_FAMILY",
    "RADIUS_CONTROL",
    "RADIUS_CARD",
    "RADIUS_SHEET",
    # Entry points
    "build_stylesheet",
    "apply_theme",
]

# --- Surfaces ---------------------------------------------------------------

SURFACE_APP: Final = "#F5F5F7"
SURFACE_SIDEBAR: Final = "#ECECEE"
SURFACE_CARD: Final = "#FFFFFF"
SURFACE_INSET: Final = "#F2F2F5"

# --- Text -------------------------------------------------------------------

TEXT_PRIMARY: Final = "#1D1D1F"
TEXT_SECONDARY: Final = "#515154"
TEXT_TERTIARY: Final = "#6E6E73"
TEXT_DISABLED: Final = "#9A9AA0"
TEXT_ON_ACCENT: Final = "#FFFFFF"

# --- Borders and focus -------------------------------------------------------

BORDER_HAIRLINE: Final = "#D9D9DE"
BORDER_STRONG: Final = "#C7C7CC"
BORDER_FOCUS: Final = "#0066D6"
FOCUS_RING: Final = "rgba(0, 102, 214, 0.35)"

# --- Accent ------------------------------------------------------------------

ACCENT_FILL: Final = "#0066D6"
ACCENT_HOVER: Final = "#0055CC"
ACCENT_PRESSED: Final = "#0047A8"
ACCENT_LINK: Final = "#0055CC"

# --- Task state colors: (foreground, light tint background) -----------------
#
# Canonical keys match the TaskStatus vocabulary: queued, reading,
# converting, writing, succeeded, failed, cancelled, skipped. The three active
# pipeline phases share the running tint.

_STATUS_QUEUED: Final = ("#5E5E63", "#F0F0F2")
_STATUS_RUNNING: Final = ("#0A5CFF", "#E8F2FF")
_STATUS_SUCCESS: Final = ("#167A36", "#E8F5EC")
_STATUS_FAILED: Final = ("#C40012", "#FCE8EA")
_STATUS_SKIPPED: Final = ("#8A5300", "#FFF3E0")

STATUS_COLORS: Final[dict[str, tuple[str, str]]] = {
    "queued": _STATUS_QUEUED,
    "reading": _STATUS_RUNNING,
    "converting": _STATUS_RUNNING,
    "writing": _STATUS_RUNNING,
    "running": _STATUS_RUNNING,
    "succeeded": _STATUS_SUCCESS,
    "success": _STATUS_SUCCESS,
    "failed": _STATUS_FAILED,
    "skipped": _STATUS_SKIPPED,
    "cancelled": _STATUS_QUEUED,
    "canceled": _STATUS_QUEUED,
}


def status_colors(status: str) -> tuple[str, str]:
    """Return ``(foreground, tint background)`` for a task status.

    Unknown statuses fall back to the queued neutral pair rather than raising;
    callers must still render an icon and a text label.
    """
    return STATUS_COLORS.get(status, _STATUS_QUEUED)


# --- Typography and geometry -------------------------------------------------

FONT_UI_FAMILY: Final = (
    "'SF Pro Text', 'Inter', 'PingFang SC', 'Helvetica Neue', Arial, sans-serif"
)
FONT_MONO_FAMILY: Final = "'SF Mono', Menlo, 'DejaVu Sans Mono', monospace"

RADIUS_CONTROL: Final = 6
RADIUS_CARD: Final = 10
RADIUS_SHEET: Final = 12


def _badge_rules() -> str:
    """QSS rules for status badges driven by a ``status`` property.

    Widgets set ``widget.setProperty("status", "failed")`` and re-polish after
    the property changes. Every pair keeps foreground-on-tint contrast above
    the 4.5:1 floor documented in the spec.
    """
    rules = []
    for state, (fg, bg) in STATUS_COLORS.items():
        rules.append(
            f'QLabel[status="{state}"] {{\n'
            f"    color: {fg};\n"
            f"    background-color: {bg};\n"
            f"    border-radius: {RADIUS_CONTROL}px;\n"
            "    padding: 2px 8px;\n"
            "}"
        )
    return "\n".join(rules)


def build_stylesheet() -> str:
    """Assemble the application-wide QSS string.

    Qt Style Sheets do not support box-shadow, so the focus halo from the spec
    is approximated with a 2px solid focus border; the ring color constant is
    kept for delegates that paint their own focus indicator.
    """
    return f"""
/* --- Base surfaces and text --------------------------------------------- */
QWidget {{
    color: {TEXT_PRIMARY};
    font-family: {FONT_UI_FAMILY};
    font-size: 13px;
}}
QMainWindow, QDialog {{
    background-color: {SURFACE_APP};
}}
QLabel {{
    background-color: transparent;
}}
QLabel[role="caption"] {{
    color: {TEXT_TERTIARY};
    font-size: 11px;
}}
QLabel[role="mono"] {{
    font-family: {FONT_MONO_FAMILY};
    font-size: 12px;
}}
QLabel[role="link"] {{
    color: {ACCENT_LINK};
}}

/* --- Buttons ------------------------------------------------------------ */
QPushButton {{
    background-color: {SURFACE_CARD};
    color: {TEXT_PRIMARY};
    border: 1px solid {BORDER_STRONG};
    border-radius: {RADIUS_CONTROL}px;
    padding: 6px 14px;
    min-height: 20px;
}}
QPushButton:hover {{
    background-color: {SURFACE_INSET};
}}
QPushButton:pressed {{
    background-color: {SURFACE_SIDEBAR};
}}
QPushButton:disabled {{
    color: {TEXT_DISABLED};
    background-color: {SURFACE_INSET};
    border-color: {BORDER_HAIRLINE};
}}
QPushButton:focus {{
    border: 2px solid {BORDER_FOCUS};
}}
QPushButton[primary="true"] {{
    background-color: {ACCENT_FILL};
    color: {TEXT_ON_ACCENT};
    border: 1px solid {ACCENT_FILL};
}}
QPushButton[primary="true"]:hover {{
    background-color: {ACCENT_HOVER};
    border-color: {ACCENT_HOVER};
}}
QPushButton[primary="true"]:pressed {{
    background-color: {ACCENT_PRESSED};
    border-color: {ACCENT_PRESSED};
}}
QPushButton[primary="true"]:disabled {{
    background-color: #9AC3EE;
    border-color: #9AC3EE;
    color: {TEXT_ON_ACCENT};
}}

/* --- Inputs ------------------------------------------------------------- */
QLineEdit, QComboBox, QSpinBox, QPlainTextEdit, QTextEdit {{
    background-color: {SURFACE_INSET};
    color: {TEXT_PRIMARY};
    border: 1px solid {BORDER_STRONG};
    border-radius: {RADIUS_CONTROL}px;
    padding: 6px 8px;
    selection-background-color: rgba(0, 102, 214, 0.18);
}}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus,
QPlainTextEdit:focus, QTextEdit:focus {{
    border: 2px solid {BORDER_FOCUS};
}}
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled,
QPlainTextEdit:disabled, QTextEdit:disabled {{
    color: {TEXT_DISABLED};
    background-color: {SURFACE_APP};
}}
QComboBox QAbstractItemView {{
    background-color: {SURFACE_CARD};
    border: 1px solid {BORDER_HAIRLINE};
    border-radius: {RADIUS_CONTROL}px;
    selection-background-color: rgba(0, 102, 214, 0.10);
}}

/* --- Tables ------------------------------------------------------------- */
QTableView, QTableWidget {{
    background-color: {SURFACE_CARD};
    border: 1px solid {BORDER_HAIRLINE};
    border-radius: {RADIUS_CARD}px;
    gridline-color: {SURFACE_SIDEBAR};
    selection-background-color: rgba(0, 102, 214, 0.10);
    selection-color: {TEXT_PRIMARY};
}}
QTableView::item, QTableWidget::item {{
    border: none;
    padding: 4px 8px;
}}
QTableView::item:hover, QTableWidget::item:hover {{
    background-color: {SURFACE_INSET};
}}
QTableView:focus, QTableWidget:focus {{
    border: 2px solid {BORDER_FOCUS};
}}
QHeaderView::section {{
    background-color: {SURFACE_SIDEBAR};
    color: {TEXT_SECONDARY};
    border: none;
    border-bottom: 1px solid {BORDER_HAIRLINE};
    padding: 6px 8px;
    font-size: 12px;
}}

/* --- Progress bars ------------------------------------------------------ */
QProgressBar {{
    background-color: {SURFACE_INSET};
    border: none;
    border-radius: {RADIUS_CONTROL}px;
    height: 8px;
    text-align: center;
    color: {TEXT_SECONDARY};
}}
QProgressBar::chunk {{
    background-color: {ACCENT_FILL};
    border-radius: {RADIUS_CONTROL}px;
}}
QProgressBar:disabled {{
    background-color: {SURFACE_SIDEBAR};
}}

/* --- Menus, tooltips, scrollbars, groups --------------------------------- */
QMenu {{
    background-color: {SURFACE_CARD};
    border: 1px solid {BORDER_HAIRLINE};
    border-radius: {RADIUS_CARD}px;
    padding: 4px;
}}
QMenu::item {{
    padding: 6px 24px 6px 12px;
    border-radius: {RADIUS_CONTROL}px;
}}
QMenu::item:selected {{
    background-color: rgba(0, 102, 214, 0.10);
}}
QToolTip {{
    background-color: {TEXT_PRIMARY};
    color: {TEXT_ON_ACCENT};
    border: none;
    border-radius: {RADIUS_CONTROL}px;
    padding: 4px 8px;
}}
QScrollBar:vertical {{
    background: transparent;
    width: 10px;
    margin: 2px;
}}
QScrollBar::handle:vertical {{
    background: {BORDER_STRONG};
    border-radius: 5px;
    min-height: 24px;
}}
QScrollBar:horizontal {{
    background: transparent;
    height: 10px;
    margin: 2px;
}}
QScrollBar::handle:horizontal {{
    background: {BORDER_STRONG};
    border-radius: 5px;
    min-width: 24px;
}}
QScrollBar::add-line, QScrollBar::sub-line {{
    height: 0;
    width: 0;
}}
QGroupBox {{
    border: 1px solid {BORDER_HAIRLINE};
    border-radius: {RADIUS_CARD}px;
    margin-top: 12px;
    padding-top: 8px;
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 6px;
    color: {TEXT_SECONDARY};
}}

/* --- Status badges ------------------------------------------------------ */
{_badge_rules()}
"""


def apply_theme(app: object) -> None:
    """Apply fonts, palette and the light QSS to the given QApplication.

    The binding is resolved here, not at module import time.
    """
    from PySide6.QtGui import QColor, QFont, QPalette

    font = QFont()
    font.setFamily(FONT_UI_FAMILY.split(",")[0].strip("'"))
    font.setPointSize(10)  # ~13px at 96 DPI; per-class px sizes live in QSS
    app.setFont(font)

    palette = app.palette()
    palette.setColor(QPalette.Window, QColor(SURFACE_APP))
    palette.setColor(QPalette.WindowText, QColor(TEXT_PRIMARY))
    palette.setColor(QPalette.Base, QColor(SURFACE_CARD))
    palette.setColor(QPalette.AlternateBase, QColor(SURFACE_INSET))
    palette.setColor(QPalette.Text, QColor(TEXT_PRIMARY))
    palette.setColor(QPalette.PlaceholderText, QColor(TEXT_TERTIARY))
    palette.setColor(QPalette.Button, QColor(SURFACE_CARD))
    palette.setColor(QPalette.ButtonText, QColor(TEXT_PRIMARY))
    palette.setColor(QPalette.Highlight, QColor(ACCENT_FILL))
    palette.setColor(QPalette.HighlightedText, QColor(TEXT_ON_ACCENT))
    palette.setColor(QPalette.Disabled, QPalette.Text, QColor(TEXT_DISABLED))
    app.setPalette(palette)

    app.setStyleSheet(build_stylesheet())
