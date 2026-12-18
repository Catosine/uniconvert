"""UniConvert desktop UI package (PySide6 Essentials, optional ``ui`` extra).

The Qt binding is resolved lazily: ``import uniconvert.ui`` must stay cheap on a
core-only install, and a missing PySide6 produces a short install hint from
:mod:`uniconvert.ui.app` rather than an opaque traceback.

* :mod:`uniconvert.ui.app` — application entry point (``uniconvert-ui`` script).
* :mod:`uniconvert.ui.theme` — light macOS-style tokens, status colors and QSS.
"""
from __future__ import annotations

__all__ = ["main", "apply_theme"]


def __getattr__(name: str):
    if name == "main":
        from .app import main

        return main
    if name == "apply_theme":
        from .theme import apply_theme

        return apply_theme
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
