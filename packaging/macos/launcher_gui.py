"""GUI launcher used as the PyInstaller entry point on macOS.

The desktop entry lives in ``uniconvert.ui.app:main`` and is added by the UI
workstream. This thin wrapper delegates to that entry and, when the UI
package is not installed yet, reports a clear message instead of letting
PyInstaller raise a bare traceback in a windowed process.

This file is packaging glue under ``packaging/macos/``; it does not
implement any decoding, conversion, or UI behaviour of its own.
"""
from __future__ import annotations

import sys


def main() -> int:
    try:
        from uniconvert.ui.app import main as gui_main
    except ImportError as exc:
        # The macOS build gate (build_app.sh) checks this import before
        # freezing, so reaching this branch means the bundle is incomplete.
        # Report a build/install failure rather than silently degrading to
        # a non-GUI mode.
        print(
            "UniConvert desktop GUI failed to load in this build.\n"
            "The macOS package must be built with the ui extra and\n"
            "PySide6-Essentials; this bundle is incomplete. Rebuild from a\n"
            "clean macOS environment.\n"
            f"(detail: {exc})",
            file=sys.stderr,
        )
        return 2
    return gui_main()


if __name__ == "__main__":
    sys.exit(main())
