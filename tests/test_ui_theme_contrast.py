"""Permanent WCAG contrast + QSS hygiene tests for the UI theme.

Contrast is computed from the actual theme color tokens with WCAG 2.1
relative luminance — these are numeric checks over parsed hex/rgb values, not
matches against doc comments:

* Body text on every surface: >= 4.5:1.
* On-accent text on accent fills: >= 4.5:1.
* Status foreground on its tint, and on plain white: >= 4.5:1.
* Control / focus outlines on surfaces: >= 3:1 (non-text contrast).
* The generated application QSS and every inline ``setStyleSheet`` payload in
  ``src/uniconvert/ui`` carry no gradient function, blur or pseudo-glass
  declaration. CSS comments are stripped before the hygiene scan so the check
  covers real rules, not documentation.

Disabled text is intentionally exempt from the 4.5:1 body-text floor (WCAG
does not require contrast for disabled UI components).
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from uniconvert.ui import theme  # noqa: E402


# ---------------------------------------------------------------------------
# Color parsing + WCAG relative luminance
# ---------------------------------------------------------------------------


def _parse_rgb(color: str) -> tuple[int, int, int]:
    """Parse ``#rgb`` / ``#rrggbb`` / ``rgba(r, g, b, a)`` to 0-255 RGB.

    An alpha channel is composited over white so translucent tints are measured
    against the surface they actually appear on.
    """
    text = color.strip()
    rgba_match = re.match(
        r"rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*(?:,\s*([0-9.]+)\s*)?\)",
        text,
    )
    if rgba_match:
        r, g, b = (int(rgba_match.group(i)) for i in (1, 2, 3))
        alpha = float(rgba_match.group(4) or 1.0)
        if alpha < 1.0:
            r = round(r * alpha + 255 * (1 - alpha))
            g = round(g * alpha + 255 * (1 - alpha))
            b = round(b * alpha + 255 * (1 - alpha))
        return r, g, b
    hexd = text.lstrip("#")
    if len(hexd) == 3:
        hexd = "".join(ch * 2 for ch in hexd)
    r, g, b = (int(hexd[i : i + 2], 16) for i in (0, 2, 4))
    return r, g, b


def _channel_lin(value: float) -> float:
    c = value / 255
    return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4


def _luminance(color: str) -> float:
    r, g, b = _parse_rgb(color)
    return 0.2126 * _channel_lin(r) + 0.7152 * _channel_lin(g) + 0.0722 * _channel_lin(b)


def _contrast(a: str, b: str) -> float:
    la, lb = _luminance(a), _luminance(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


# ---------------------------------------------------------------------------
# Token groups (read from the theme module, not hard-coded duplicates)
# ---------------------------------------------------------------------------


_SURFACES = {
    "app": theme.SURFACE_APP,
    "sidebar": theme.SURFACE_SIDEBAR,
    "card": theme.SURFACE_CARD,
    "inset": theme.SURFACE_INSET,
}

_BODY_TEXT = {
    "primary": theme.TEXT_PRIMARY,
    "secondary": theme.TEXT_SECONDARY,
    "tertiary": theme.TEXT_TERTIARY,
}

_ACCENT_FILLS = {
    "fill": theme.ACCENT_FILL,
    "hover": theme.ACCENT_HOVER,
    "pressed": theme.ACCENT_PRESSED,
}

_OUTLINES = {
    "control": theme.BORDER_CONTROL,
    "focus": theme.BORDER_FOCUS,
}


# ---------------------------------------------------------------------------
# Contrast floors
# ---------------------------------------------------------------------------


def test_body_text_meets_45_on_every_surface() -> None:
    for text_name, text_color in _BODY_TEXT.items():
        for surface_name, surface_color in _SURFACES.items():
            ratio = _contrast(text_color, surface_color)
            assert ratio >= 4.5, (
                f"body text {text_name} ({text_color}) on {surface_name} "
                f"({surface_name}={surface_color}): {ratio:.2f} < 4.5"
            )


def test_on_accent_text_meets_45_on_accent_fills() -> None:
    for fill_name, fill_color in _ACCENT_FILLS.items():
        ratio = _contrast(theme.TEXT_ON_ACCENT, fill_color)
        assert ratio >= 4.5, (
            f"on-accent text on {fill_name} ({fill_color}): {ratio:.2f} < 4.5"
        )


def test_accent_link_meets_45_on_light_surfaces() -> None:
    for surface_name in ("card", "app"):
        ratio = _contrast(theme.ACCENT_LINK, _SURFACES[surface_name])
        assert ratio >= 4.5, (
            f"link {theme.ACCENT_LINK} on {surface_name}: {ratio:.2f} < 4.5"
        )


def test_status_foreground_meets_45_on_tint_and_white() -> None:
    for status, (fg, tint) in theme.STATUS_COLORS.items():
        on_tint = _contrast(fg, tint)
        on_white = _contrast(fg, "#FFFFFF")
        assert on_tint >= 4.5, f"status {status} fg {fg} on tint {tint}: {on_tint:.2f} < 4.5"
        assert on_white >= 4.5, f"status {status} fg {fg} on white: {on_white:.2f} < 4.5"


def test_control_and_focus_outlines_meet_3_on_surfaces() -> None:
    # Non-text contrast floor (WCAG 1.4.11). The hairline divider is a
    # decorative gridline and is deliberately not an interactive outline.
    for outline_name, outline_color in _OUTLINES.items():
        for surface_name, surface_color in _SURFACES.items():
            ratio = _contrast(outline_color, surface_color)
            assert ratio >= 3.0, (
                f"outline {outline_name} ({outline_color}) on {surface_name} "
                f"({surface_color}): {ratio:.2f} < 3.0"
            )


# ---------------------------------------------------------------------------
# QSS hygiene: no gradients, blur or pseudo-glass
# ---------------------------------------------------------------------------


def _collect_stylesheet_payloads() -> list[str]:
    """Real generated QSS plus every inline ``setStyleSheet`` source payload."""
    payloads = [theme.build_stylesheet()]
    ui_dir = SRC_DIR / "uniconvert" / "ui"
    for source_file in sorted(ui_dir.glob("*.py")):
        source = source_file.read_text(encoding="utf-8")
        for match in re.finditer(r"setStyleSheet\((.*?)\)", source, re.S):
            payloads.append(match.group(1))
    return payloads


def _strip_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)


_FORBIDDEN_QSS = (
    "qlineargradient",
    "qradialgradient",
    "gradient(",
    "blur(",
    "backdrop-filter",
    "frosted",
    "glass",
)


def test_stylesheet_has_no_gradient_or_pseudo_glass() -> None:
    for payload in _collect_stylesheet_payloads():
        css = _strip_comments(payload).lower()
        for token in _FORBIDDEN_QSS:
            assert token not in css, f"forbidden QSS token {token!r} in payload: {payload[:120]}"


def test_surface_tokens_are_opaque_hex() -> None:
    """The four surface tokens are opaque hex fills, not translucent glass.

    Selection tints and focus rings are accent overlays, not surface fills;
    this check only covers the SURFACE_* tokens themselves.
    """
    for name, color in _SURFACES.items():
        assert color.lstrip("#").isalnum() and not color.startswith("rgba"), (
            f"surface {name} {color!r} is not an opaque hex color"
        )
        _parse_rgb(color)  # well-formed
