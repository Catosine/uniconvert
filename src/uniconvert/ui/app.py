"""Desktop application entry point for UniConvert.

``main`` backs the ``uniconvert-ui`` console script. The PySide6 binding is
imported lazily: on a core-only install a short install hint is printed
instead of an opaque ``ModuleNotFoundError`` traceback.

Diagnostic flags (offscreen acceptance only; no file is written by default):

``--smoke-seconds N``
    Run the event loop for ``N`` seconds, then quit headlessly. ``0`` processes
    pending events and exits immediately.

``--screenshot PATH``
    Grab the main window and save it to ``PATH``. Only honored when explicitly
    passed.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Sequence

__all__ = ["main"]

# Aligned with the CLI dependency exit code.
EXIT_OK = 0
EXIT_DEPENDENCY = 5

_INSTALL_HINT = (
    "UniConvert 界面依赖 PySide6 Essentials，当前环境未安装。\n"
    "安装界面组件：pip install 'uniconvert[ui]'\n"
    "或直接安装：pip install 'PySide6-Essentials>=6.8,<7'"
)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="uniconvert-ui",
        description="UniConvert desktop conversion interface.",
    )
    parser.add_argument(
        "--smoke-seconds",
        type=float,
        default=None,
        metavar="N",
        help="Run the event loop for N seconds, then exit headlessly (acceptance only).",
    )
    parser.add_argument(
        "--screenshot",
        type=Path,
        default=None,
        metavar="PATH",
        help="Save a grab of the main window to PATH; nothing is written unless set.",
    )
    return parser


def _load_main_window_cls():
    """Load the real conversion window after Qt is available."""
    from .main_window import MainWindow

    return MainWindow


def main(argv: Sequence[str] | None = None) -> int:
    """Create the QApplication, apply the theme, show the window and run."""
    args = _build_parser().parse_args(argv)

    try:
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QApplication
    except ImportError:
        print(_INSTALL_HINT, file=sys.stderr)
        return EXIT_DEPENDENCY

    from .theme import apply_theme

    app = QApplication(list(sys.argv if argv is None else [sys.argv[0], *argv]))
    app.setApplicationName("UniConvert")
    apply_theme(app)

    window = _load_main_window_cls()()
    window.resize(1200, 760)
    window.setMinimumSize(960, 600)
    window.show()

    def _capture() -> None:
        if args.screenshot is not None:
            target: Path = args.screenshot
            if target.parent and str(target.parent) not in ("", "."):
                target.parent.mkdir(parents=True, exist_ok=True)
            window.grab().save(str(target))

    if args.smoke_seconds is not None:
        delay_ms = int(max(args.smoke_seconds, 0.0) * 1000)

        def _after_frame() -> None:
            # Capture before quitting so a smoke run with ``--smoke-seconds 0``
            # still grabs the laid-out window; the quit follows in the same turn.
            _capture()
            if delay_ms <= 0:
                app.quit()
            else:
                QTimer.singleShot(delay_ms, app.quit)

        # Defer the grab to the event loop: show/resize/layout events are
        # processed first, otherwise the window may be grabbed before layout.
        QTimer.singleShot(0, _after_frame)
    elif args.screenshot is not None:
        QTimer.singleShot(0, _capture)

    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
