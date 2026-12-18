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


def main() -> int:
    try:
        from uniconvert.ui.app import main as gui_main
    except ImportError as exc:
        print(
            "UniConvert desktop GUI is not available in this installation.\n"
            "Install the UI components: pip install '.[ui]'\n"
            "The CLI can be used explicitly: `uniconvert` or `python -m uniconvert`.\n"
            f"(detail: {exc})",
            file=sys.stderr,
        )
        return 2
    return gui_main()


if __name__ == "__main__":
    sys.exit(main())
