#!/usr/bin/env bash
#
# Launch UniConvert on Linux from a source checkout, bootstrapping a local
# virtual environment automatically.
#
# Default mode starts the desktop GUI. A GUI/UI failure is reported loudly with
# a repair hint; the script does NOT silently drop to the command line. The CLI
# is available only via the explicit --cli flag.
#
#   ./packaging/linux/run.sh                 # desktop GUI
#   ./packaging/linux/run.sh --cli formats   # CLI with forwarded arguments
#   UNICONVERT_OFFSCREEN=1 ./packaging/linux/run.sh   # headless Qt offscreen
#
# Every path is quoted so checkout locations containing spaces work.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
VENV="$ROOT/.venv"
PY="$VENV/bin/python"

die() {
    echo "error: $*" >&2
    exit 1
}

# --- 1. Interpreter ----------------------------------------------------------

command -v python3 >/dev/null 2>&1 || die "python3 (3.10+) was not found"

# --- 2. Create/reuse the virtual environment ---------------------------------

if [ ! -x "$PY" ]; then
    python3 -m venv "$VENV"
fi
[ -x "$PY" ] || die "virtual environment python not found at $PY"

# --- 3. Parse arguments -------------------------------------------------------

CLI=0
if [ "${1:-}" = "--cli" ]; then
    CLI=1
    shift
fi

# --- 4. Install the project ----------------------------------------------------

cd "$ROOT"
"$PY" -m pip install --upgrade pip

if "$PY" -m pip install '.[ui]'; then
    :
elif [ "$CLI" -eq 1 ]; then
    echo "warning: [ui] extra install failed; continuing core-only for --cli mode." >&2
    "$PY" -m pip install .
else
    die "GUI dependency install failed. Activate the virtual environment and run: python -m pip install '.[ui]'  (or use --cli for the command line)."
fi

# --- 5. CLI path (explicit only) ----------------------------------------------

if [ "$CLI" -eq 1 ]; then
    exec "$PY" -m uniconvert "$@"
fi

# --- 6. GUI path: entry must be available, no silent CLI fallback ---------------

if ! "$PY" -c 'import uniconvert.ui.app' 2>/dev/null; then
    die "Desktop GUI entry point is unavailable. Run: python -m pip install '.[ui]'  (or use --cli for the command line)."
fi

# Headless verification: Qt renders against the offscreen platform instead
# of requiring a desktop session.
if [ "${UNICONVERT_OFFSCREEN:-0}" = "1" ]; then
    export QT_QPA_PLATFORM=offscreen
fi

GUI_SCRIPT="$VENV/bin/uniconvert-ui"
if [ -x "$GUI_SCRIPT" ]; then
    exec "$GUI_SCRIPT" "$@"
else
    exec "$PY" -m uniconvert.ui.app "$@"
fi
