"""GUI launcher used as the PyInstaller entry point on Windows.

The desktop entry lives in ``uniconvert.ui.app:main``. This thin wrapper
delegates to that entry and, when the UI package is missing, reports a clear
repair message instead of letting PyInstaller raise a bare traceback in a
windowed process. It does not fall back to the CLI.

This file is packaging glue under ``packaging/windows/``; it does not implement
any decoding, conversion, or UI behaviour of its own.
"""

from __future__ import annotations

import sys


def _report_unavailable(exc: ImportError) -> None:
    """Surface the repair hint visibly.

    A ``--windowed`` PyInstaller bundle attaches no console, so writing the
    repair message to stderr alone leaves a double-clicked process silently
    closing. Show a modal message box when Qt is available; fall back to
    stderr if Qt is missing or cannot be initialized.
    """
    message = (
        "UniConvert desktop GUI is not available in this installation.\n\n"
        "Install the UI components: pip install '.[ui]'\n"
        "The CLI can be used explicitly: `uniconvert` or `python -m uniconvert`.\n\n"
        f"Detail: {exc}"
    )
    try:
        from PySide6.QtWidgets import QApplication, QMessageBox

        app = QApplication.instance()
        if app is None:
            app = QApplication(sys.argv)
        QMessageBox.critical(None, "UniConvert", message)
    except Exception:
        # PySide6 missing, or Qt could not initialize (e.g. no platform
        # plugin): last-resort stderr copy. A windowed bundle has no console,
        # but this still preserves the hint for any attached terminal.
        print(message, file=sys.stderr)


def main() -> int:
    try:
        from uniconvert.ui.app import main as gui_main
    except ImportError as exc:
        _report_unavailable(exc)
        return 2
    return gui_main()


if __name__ == "__main__":
    sys.exit(main())
