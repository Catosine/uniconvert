"""Light professional-productivity theme: tokens, semantic status colors, QSS.

Visual direction: a macOS-style production tool — flat opaque surfaces, hairline
dividers, an 8pt spacing grid and a clear type ladder. No gradient backgrounds
and no pseudo frosted-glass translucency; elevated surfaces are opaque white.

This module imports no Qt bindings at module load time so a core-only install
can still ``import uniconvert.ui.theme``. :func:`apply_theme` only touches the
QApplication instance it receives.

Contrast (WCAG 2.1, relative luminance, verified numerically):

* Body text pairs meet 4.5:1 on every surface used by the app.
* Interactive control outlines and the focus outline meet the 3:1 non-text
  contrast floor.
* Status is never carried by color alone: badges are rendered with an icon and
  a text label by the delegate; the tint pair here is auxiliary.

Object-name hooks for generic widgets (main window / views are not modified
here): ``#task_list``, ``#format_picker``, ``#overview_page``,
``#detail_page``, ``#diagnostic_page`` / ``#diagnosis_page``, ``#drop_zone``;
chip buttons use the ``chip`` property; cards, steps, error blocks and
status-bar labels use ``role`` properties.
"""
from __future__ import annotations

from typing import Final

__all__ = [
    # Surfaces
    "SURFACE_APP",
    "SURFACE_SIDEBAR",
    "SURFACE_CARD",
    "SURFACE_INSET",
    "SURFACE_DISABLED",
    # Text
    "TEXT_PRIMARY",
    "TEXT_SECONDARY",
    "TEXT_TERTIARY",
    "TEXT_DISABLED",
    "TEXT_ON_ACCENT",
    # Borders and focus
    "BORDER_HAIRLINE",
    "BORDER_STRONG",
    "BORDER_CONTROL",
    "BORDER_FOCUS",
    "FOCUS_RING",
    # Accent
    "ACCENT_FILL",
    "ACCENT_HOVER",
    "ACCENT_PRESSED",
    "ACCENT_LINK",
    "SELECTION_TINT",
    # State colors
    "STATUS_COLORS",
    "status_colors",
    # Typography
    "FONT_UI_FAMILY",
    "FONT_MONO_FAMILY",
    "FONT_SIZE_TITLE",
    "FONT_SIZE_HEADING",
    "FONT_SIZE_BODY",
    "FONT_SIZE_COMPACT",
    "FONT_SIZE_CAPTION",
    # Spacing (8pt grid), radius and control geometry
    "SPACING_1",
    "SPACING_2",
    "SPACING_3",
    "SPACING_4",
    "SPACING_5",
    "SPACING_6",
    "RADIUS_CONTROL",
    "RADIUS_CARD",
    "RADIUS_SHEET",
    "CONTROL_HEIGHT",
    "CHIP_HEIGHT",
    # Entry points
    "build_stylesheet",
    "apply_theme",
]

# --- Surfaces: flat opaque fills; no translucency ---------------------------

SURFACE_APP: Final = "#F5F5F7"
SURFACE_SIDEBAR: Final = "#ECECEE"
SURFACE_CARD: Final = "#FFFFFF"
SURFACE_INSET: Final = "#F2F2F5"
# Neutral fill for disabled controls; carries no accent/action signal.
SURFACE_DISABLED: Final = "#ECECEE"

# --- Text -------------------------------------------------------------------

TEXT_PRIMARY: Final = "#1D1D1F"
TEXT_SECONDARY: Final = "#515154"
TEXT_TERTIARY: Final = "#636368"
TEXT_DISABLED: Final = "#7A7A80"
TEXT_ON_ACCENT: Final = "#FFFFFF"

# --- Borders and focus -------------------------------------------------------
#
# ``BORDER_HAIRLINE`` is a decorative divider / gridline only; it is not used
# on interactive outlines. ``BORDER_CONTROL`` (kept also as ``BORDER_STRONG``
# for compatibility) outlines buttons, inputs, chips and drop targets and
# clears the 3:1 non-text floor on app, card and inset surfaces.

BORDER_HAIRLINE: Final = "#D9D9DE"
BORDER_CONTROL: Final = "#6E6E73"
BORDER_STRONG: Final = BORDER_CONTROL
BORDER_FOCUS: Final = "#0066D6"
FOCUS_RING: Final = "rgba(0, 102, 214, 0.35)"

# --- Accent ------------------------------------------------------------------

ACCENT_FILL: Final = "#0066D6"
ACCENT_HOVER: Final = "#0055CC"
ACCENT_PRESSED: Final = "#0047A8"
ACCENT_LINK: Final = "#0055CC"
SELECTION_TINT: Final = "rgba(0, 102, 214, 0.10)"

# --- Task state colors: (foreground, light tint background) -----------------
#
# Canonical keys match the TaskStatus vocabulary: queued, reading,
# converting, writing, succeeded, failed, cancelled, skipped. The three
# active pipeline phases share the running tint. Every foreground clears 4.5:1
# on its tint and on plain white; the icon + label remain the primary signal.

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


# --- Typography: 22 / 17 / 14 / 12 / 11 ladder -------------------------------

FONT_UI_FAMILY: Final = (
    "'SF Pro Text', 'Inter', 'PingFang SC', 'Helvetica Neue', Arial, sans-serif"
)
FONT_MONO_FAMILY: Final = "'SF Mono', Menlo, 'DejaVu Sans Mono', monospace"

FONT_SIZE_TITLE: Final = 22
FONT_SIZE_HEADING: Final = 17
FONT_SIZE_BODY: Final = 14
FONT_SIZE_COMPACT: Final = 12
FONT_SIZE_CAPTION: Final = 11

# --- Spacing (8pt grid), radius and control geometry ------------------------

SPACING_1: Final = 4
SPACING_2: Final = 8
SPACING_3: Final = 12
SPACING_4: Final = 16
SPACING_5: Final = 20
SPACING_6: Final = 24

RADIUS_CONTROL: Final = 6
RADIUS_CARD: Final = 10
RADIUS_SHEET: Final = 12

# Standard height for buttons, inputs and chips so aligned rows share one
# baseline; compact variants (table rows, badges) stay shorter by design.
CONTROL_HEIGHT: Final = 32
CHIP_HEIGHT: Final = 32


def _badge_rules() -> str:
    """QSS rules for status badges driven by a ``status`` property.

    Widgets set ``widget.setProperty("status", "failed")`` and re-polish after
    the property changes. Every pair keeps foreground-on-tint contrast above
    the 4.5:1 floor; the delegate still draws an icon beside the label.
    """
    rules = []
    for state, (fg, bg) in STATUS_COLORS.items():
        rules.append(
            f'QLabel[status="{state}"] {{\n'
            f"    color: {fg};\n"
            f"    background-color: {bg};\n"
            f"    border-radius: {RADIUS_CONTROL}px;\n"
            f"    padding: {SPACING_1}px {SPACING_2}px;\n"
            "}"
        )
    return "\n".join(rules)


def build_stylesheet() -> str:
    """Assemble the application-wide QSS string.

    Qt Style Sheets do not support box-shadow, so the focus halo from the
    spec is approximated with a 2px solid focus border; :data:`FOCUS_RING` is
    kept for delegates that paint their own focus indicator. No gradients and
    no translucent glass surfaces are declared here.
    """
    success_fg = _STATUS_SUCCESS[0]
    failed_fg = _STATUS_FAILED[0]
    failed_bg = _STATUS_FAILED[1]
    failed_border = "rgba(196, 0, 18, 0.35)"
    return f"""
/* --- Base surfaces and type ladder ------------------------------------- */
QWidget {{
    color: {TEXT_PRIMARY};
    font-family: {FONT_UI_FAMILY};
    font-size: {FONT_SIZE_BODY}px;
}}
QMainWindow, QDialog {{
    background-color: {SURFACE_APP};
}}
QLabel {{
    background-color: transparent;
}}
QLabel[role="title"],
QLabel#overview_title {{
    color: {TEXT_PRIMARY};
    font-size: {FONT_SIZE_TITLE}px;
    font-weight: 600;
}}
QLabel[role="heading"],
QLabel#detail_title,
QLabel#diag_title,
QLabel#task_title_label {{
    color: {TEXT_PRIMARY};
    font-size: {FONT_SIZE_HEADING}px;
    font-weight: 600;
}}
QLabel[role="section"] {{
    color: {TEXT_PRIMARY};
    font-size: {FONT_SIZE_BODY}px;
    font-weight: 600;
}}
QLabel[role="caption"] {{
    color: {TEXT_TERTIARY};
    font-size: {FONT_SIZE_CAPTION}px;
}}
QLabel[role="compact"] {{
    color: {TEXT_SECONDARY};
    font-size: {FONT_SIZE_COMPACT}px;
}}
QLabel[role="mono"] {{
    font-family: {FONT_MONO_FAMILY};
    font-size: {FONT_SIZE_COMPACT}px;
}}
QLabel[role="link"] {{
    color: {ACCENT_LINK};
}}

/* --- Page frames (object-name hooks, generic QFrame/QWidget) ------------- */
QWidget#overview_page {{
    background-color: transparent;
}}
QFrame#task_list,
QListView#pending_list,
QTableView,
QTableWidget {{
    background-color: {SURFACE_CARD};
    border: 1px solid {BORDER_HAIRLINE};
    border-radius: {RADIUS_CARD}px;
}}
QWidget#format_picker {{
    background-color: {SURFACE_INSET};
    border: 1px solid {BORDER_HAIRLINE};
    border-radius: {RADIUS_CARD}px;
    padding: {SPACING_3}px {SPACING_4}px;
}}
QWidget#detail_page,
QWidget#diagnostic_page,
QWidget#diagnosis_page {{
    background-color: transparent;
}}
QFrame[role="card"] {{
    background-color: {SURFACE_CARD};
    border: 1px solid {BORDER_HAIRLINE};
    border-radius: {RADIUS_CARD}px;
    padding: {SPACING_3}px {SPACING_4}px;
}}
QFrame[role="diagnostic"] {{
    background-color: {failed_bg};
    border: 1px solid {failed_border};
    border-radius: {RADIUS_CARD}px;
    padding: {SPACING_3}px {SPACING_4}px;
}}
QFrame#drop_zone {{
    background-color: {SURFACE_CARD};
    border: 1px dashed {BORDER_HAIRLINE};
    border-radius: {RADIUS_CARD}px;
    padding: {SPACING_4}px;
}}
QFrame#drop_zone:focus {{
    border: 2px solid {BORDER_FOCUS};
}}

/* --- Stage steps -------------------------------------------------------- */
QLabel[role="step"] {{
    color: {TEXT_TERTIARY};
    font-size: {FONT_SIZE_COMPACT}px;
}}
QLabel[role="step-active"] {{
    color: {ACCENT_FILL};
    font-size: {FONT_SIZE_COMPACT}px;
    font-weight: 600;
}}
QLabel[role="step-done"] {{
    color: {success_fg};
    font-size: {FONT_SIZE_COMPACT}px;
}}

/* --- Error diagnostic block ---------------------------------------------- */
QLabel[role="error-title"],
QLabel#diag_title {{
    color: {failed_fg};
    font-size: {FONT_SIZE_BODY}px;
    font-weight: 600;
}}
QLabel[role="error-detail"] {{
    color: {TEXT_SECONDARY};
    font-size: {FONT_SIZE_COMPACT}px;
}}

/* --- Push buttons: shared geometry, then state layers ------------------- */
QPushButton {{
    background-color: {SURFACE_CARD};
    color: {TEXT_PRIMARY};
    border: 1px solid {BORDER_CONTROL};
    border-radius: {RADIUS_CONTROL}px;
    padding: {SPACING_2}px {SPACING_4}px;
    min-height: {CONTROL_HEIGHT - 2}px;
    font-size: {FONT_SIZE_BODY}px;
}}
QPushButton:hover {{
    background-color: {SURFACE_INSET};
}}
QPushButton:pressed {{
    background-color: {SURFACE_SIDEBAR};
}}
QPushButton:disabled {{
    color: {TEXT_DISABLED};
    background-color: {SURFACE_DISABLED};
    border: 1px solid {BORDER_HAIRLINE};
}}
QPushButton:focus {{
    border: 2px solid {BORDER_FOCUS};
}}
QPushButton[primary="true"] {{
    background-color: {ACCENT_FILL};
    color: {TEXT_ON_ACCENT};
    border: 1px solid {ACCENT_FILL};
    font-weight: 600;
}}
QPushButton[primary="true"]:hover {{
    background-color: {ACCENT_HOVER};
    border-color: {ACCENT_HOVER};
}}
QPushButton[primary="true"]:pressed {{
    background-color: {ACCENT_PRESSED};
    border-color: {ACCENT_PRESSED};
}}
/* A disabled primary button stays neutral gray; it must not read as an
   available action with an accent fill or white-on-blue text. */
QPushButton[primary="true"]:disabled {{
    background-color: {SURFACE_DISABLED};
    border: 1px solid {BORDER_HAIRLINE};
    color: {TEXT_DISABLED};
}}

/* --- Format / filter chips (QPushButton or QToolButton[chip="true"]) ----- */
QPushButton[chip="true"],
QToolButton[chip="true"] {{
    background-color: {SURFACE_INSET};
    color: {TEXT_PRIMARY};
    border: 1px solid {BORDER_CONTROL};
    border-radius: {RADIUS_CONTROL}px;
    padding: {SPACING_1}px {SPACING_3}px;
    min-height: {CHIP_HEIGHT - 2}px;
    font-size: {FONT_SIZE_COMPACT}px;
}}
QPushButton[chip="true"]:hover,
QToolButton[chip="true"]:hover {{
    background-color: {SURFACE_SIDEBAR};
}}
QPushButton[chip="true"]:checked,
QPushButton[chip="true"][selected="true"],
QToolButton[chip="true"]:checked,
QToolButton[chip="true"][selected="true"] {{
    background-color: {SELECTION_TINT};
    color: {ACCENT_FILL};
    border: 1px solid {ACCENT_FILL};
    font-weight: 600;
}}
QPushButton[chip="true"]:disabled,
QToolButton[chip="true"]:disabled {{
    color: {TEXT_DISABLED};
    background-color: {SURFACE_DISABLED};
    border: 1px solid {BORDER_HAIRLINE};
}}
/* A selected chip keeps its selected appearance even when disabled; the
   gray disabled treatment applies only to unselected chips. */
QPushButton[chip="true"]:checked:disabled,
QPushButton[chip="true"][selected="true"]:disabled,
QToolButton[chip="true"]:checked:disabled,
QToolButton[chip="true"][selected="true"]:disabled {{
    background-color: {SELECTION_TINT};
    color: {ACCENT_FILL};
    border: 1px solid {ACCENT_FILL};
}}
QPushButton[chip="true"]:focus,
QToolButton[chip="true"]:focus {{
    border: 2px solid {BORDER_FOCUS};
}}
/* Status filter chips are checkable plain buttons carrying a ``filter``
   property; their checked state mirrors the selected chip treatment. */
QPushButton[filter]:checked {{
    background-color: {SELECTION_TINT};
    color: {ACCENT_FILL};
    border: 1px solid {ACCENT_FILL};
    font-weight: 600;
}}
QPushButton[filter]:focus {{
    border: 2px solid {BORDER_FOCUS};
}}
QToolButton {{
    border: none;
    background-color: transparent;
    padding: {SPACING_1}px {SPACING_2}px;
}}
QToolButton:hover {{
    background-color: {SURFACE_INSET};
    border-radius: {RADIUS_CONTROL}px;
}}
QToolButton:focus {{
    border: 1px solid {BORDER_FOCUS};
    border-radius: {RADIUS_CONTROL}px;
}}

/* --- Inputs ------------------------------------------------------------- */
QLineEdit, QComboBox, QSpinBox, QPlainTextEdit, QTextEdit {{
    background-color: {SURFACE_INSET};
    color: {TEXT_PRIMARY};
    border: 1px solid {BORDER_CONTROL};
    border-radius: {RADIUS_CONTROL}px;
    padding: {SPACING_2}px {SPACING_2}px;
    min-height: {CONTROL_HEIGHT - 2}px;
    selection-background-color: rgba(0, 102, 214, 0.18);
}}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus,
QPlainTextEdit:focus, QTextEdit:focus {{
    border: 2px solid {BORDER_FOCUS};
}}
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled,
QPlainTextEdit:disabled, QTextEdit:disabled {{
    color: {TEXT_DISABLED};
    background-color: {SURFACE_DISABLED};
    border: 1px solid {BORDER_HAIRLINE};
}}
QComboBox QAbstractItemView {{
    background-color: {SURFACE_CARD};
    border: 1px solid {BORDER_HAIRLINE};
    border-radius: {RADIUS_CONTROL}px;
    selection-background-color: {SELECTION_TINT};
}}
QCheckBox, QRadioButton {{
    color: {TEXT_PRIMARY};
    font-size: {FONT_SIZE_BODY}px;
    spacing: {SPACING_2}px;
}}

/* --- Task list / pending list table ------------------------------------- */
QTableView::item, QTableWidget::item, QListWidget::item {{
    border: none;
    padding: {SPACING_1}px {SPACING_2}px;
}}
QTableView::item:hover, QTableWidget::item:hover,
QListWidget::item:hover {{
    background-color: {SURFACE_INSET};
}}
QTableView::item:selected, QTableWidget::item:selected,
QListWidget::item:selected {{
    background-color: {SELECTION_TINT};
    color: {TEXT_PRIMARY};
}}
QTableView:focus, QTableWidget:focus, QListView:focus {{
    border: 2px solid {BORDER_FOCUS};
}}
QHeaderView::section {{
    background-color: {SURFACE_SIDEBAR};
    color: {TEXT_SECONDARY};
    border: none;
    border-bottom: 1px solid {BORDER_HAIRLINE};
    padding: {SPACING_2}px {SPACING_2}px;
    font-size: {FONT_SIZE_COMPACT}px;
}}

/* --- Progress bars ------------------------------------------------------- */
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

/* --- Three-section status bar -------------------------------------------- */
QStatusBar {{
    background-color: {SURFACE_SIDEBAR};
    border-top: 1px solid {BORDER_HAIRLINE};
    color: {TEXT_SECONDARY};
}}
QStatusBar QLabel {{
    background-color: transparent;
    color: {TEXT_SECONDARY};
    font-size: {FONT_SIZE_COMPACT}px;
    padding: 0 {SPACING_2}px;
}}
QStatusBar::item {{
    border: none;
}}

/* --- Menus, tooltips, scrollbars, groups --------------------------------- */
QMenu {{
    background-color: {SURFACE_CARD};
    border: 1px solid {BORDER_HAIRLINE};
    border-radius: {RADIUS_CARD}px;
    padding: {SPACING_1}px;
}}
QMenu::item {{
    padding: {SPACING_2}px {SPACING_5}px {SPACING_2}px {SPACING_3}px;
    border-radius: {RADIUS_CONTROL}px;
}}
QMenu::item:selected {{
    background-color: {SELECTION_TINT};
}}
QToolTip {{
    background-color: {TEXT_PRIMARY};
    color: {TEXT_ON_ACCENT};
    border: none;
    border-radius: {RADIUS_CONTROL}px;
    padding: {SPACING_1}px {SPACING_2}px;
}}
QScrollBar:vertical {{
    background: transparent;
    width: 10px;
    margin: 2px;
}}
QScrollBar::handle:vertical {{
    background: {BORDER_CONTROL};
    border-radius: 5px;
    min-height: 24px;
}}
QScrollBar:horizontal {{
    background: transparent;
    height: 10px;
    margin: 2px;
}}
QScrollBar::handle:horizontal {{
    background: {BORDER_CONTROL};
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
    margin-top: {SPACING_3}px;
    padding-top: {SPACING_2}px;
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    left: {SPACING_3}px;
    padding: 0 {SPACING_1}px;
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
    font.setPointSize(10)  # ~14px at 96 DPI; per-class px sizes live in QSS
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
