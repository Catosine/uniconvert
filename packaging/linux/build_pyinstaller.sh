#!/usr/bin/env bash
#
# Freeze UniConvert into a Linux onedir/onefile bundle with PyInstaller.
#
# Runs on Linux only. PyInstaller is not a cross-compiler: a Linux bundle must
# be produced on a Linux machine.
#
#   ./packaging/linux/build_pyinstaller.sh            # windowed GUI build
#   ./packaging/linux/build_pyinstaller.sh --cli      # explicit console CLI build
#   ./packaging/linux/build_pyinstaller.sh --onefile
#
# A missing GUI entry is a hard failure in GUI mode, not a silent CLI fallback.
# The CLI bundle is produced only with the explicit --cli flag.
#
# Output: dist/linux/UniConvert/ (onedir) or dist/linux/UniConvert (onefile).
#
# Honesty note: no Linux frozen bundle has been launched or verified in the
# environment that authored this script. Smoke-test the result on a Linux
# desktop (or with QT_QPA_PLATFORM=offscreen for the GUI import path) before
# distributing anything.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
VENV="$ROOT/.venv"
PY="$VENV/bin/python"
DIST_DIR="$ROOT/dist/linux"
BUILD_DIR="$ROOT/build/linux"

ONEFILE=0
CLI_ONLY=0
while [ $# -gt 0 ]; do
    case "$1" in
        --onefile) ONEFILE=1; shift ;;
        --cli) CLI_ONLY=1; shift ;;
        *) echo "error: unknown option: $1" >&2; exit 2 ;;
    esac
done

die() { echo "error: $*" >&2; exit 1; }

# --- 1. Interpreter and virtual environment ----------------------------------

command -v python3 >/dev/null 2>&1 || die "python3 (3.10+) was not found"
if [ ! -x "$PY" ]; then
    python3 -m venv "$VENV"
fi
[ -x "$PY" ] || die "virtual environment python not found at $PY"

cd "$ROOT"

# --- 2. Dependencies ----------------------------------------------------------

"$PY" -m pip install --upgrade pip
if "$PY" -m pip install '.[ui]'; then
    :
elif [ "$CLI_ONLY" -eq 1 ]; then
    echo "warning: [ui] extra install failed; continuing core-only for --cli build." >&2
    "$PY" -m pip install .
else
    die "GUI dependency install failed. Run: python -m pip install '.[ui]'  (or use --cli for a console CLI bundle)."
fi
"$PY" -m pip install 'pyinstaller>=6.0,<7'

# --- 3. Detect the GUI entry point --------------------------------------------

GUI_AVAILABLE=0
if "$PY" -c 'import uniconvert.ui.app' 2>/dev/null; then
    GUI_AVAILABLE=1
fi

BUILD_GUI=1
if [ "$CLI_ONLY" -eq 1 ]; then
    BUILD_GUI=0
elif [ "$GUI_AVAILABLE" -eq 0 ]; then
    die "Desktop GUI entry point is unavailable. Run: python -m pip install '.[ui]'  (or use --cli for a console CLI bundle)."
fi

# --- 4. Hidden imports (registry lazy-loads readers/writers) ------------------

HIDDEN_IMPORTS=(
    uniconvert.readers.chemstation_ms
    uniconvert.readers.masshunter_openaraw
    uniconvert.readers.masshunter_rainbow
    uniconvert.readers.auxiliary
    uniconvert.writers.mzml
    uniconvert.writers.text
    uniconvert.writers.abf
)
if [ "$BUILD_GUI" -eq 1 ]; then
    HIDDEN_IMPORTS+=(uniconvert.ui.app)
fi

# Collect optional backend extensions only when installed, so a missing
# backend stays a clean DependencyError at runtime.
for backend in openaraw rainbow lzf; do
    if "$PY" -c "import $backend" 2>/dev/null; then
        HIDDEN_IMPORTS+=("$backend")
    fi
done

# --- 5. Assemble and run PyInstaller ------------------------------------------

PYI_ARGS=(
    -m PyInstaller
    --noconfirm --clean
    --name UniConvert
    --paths src
    --distpath "$DIST_DIR"
    --workpath "$BUILD_DIR"
    --specpath "$SCRIPT_DIR"
    --add-data "LICENSE:."
    --add-data "NOTICE.md:."
)
for module in "${HIDDEN_IMPORTS[@]}"; do
    PYI_ARGS+=(--hidden-import "$module")
done

if [ "$BUILD_GUI" -eq 1 ]; then
    PYI_ARGS+=(--windowed)
    ENTRY="$SCRIPT_DIR/launcher_gui.py"
else
    PYI_ARGS+=(--console)
    ENTRY="$ROOT/src/uniconvert/__main__.py"
fi
if [ "$ONEFILE" -eq 1 ]; then
    PYI_ARGS+=(--onefile)
else
    PYI_ARGS+=(--onedir)
fi
PYI_ARGS+=("$ENTRY")

echo "Building UniConvert ($( [ "$BUILD_GUI" -eq 1 ] && echo 'windowed GUI' || echo 'console CLI' )) ..."
"$PY" "${PYI_ARGS[@]}"

echo
echo "Build finished. Output under: $DIST_DIR"
echo "This artifact has not been launched or verified from the authoring environment."
echo "Run it on a Linux host (or QT_QPA_PLATFORM=offscreen) and confirm import, formats, and a sample conversion before sharing it."
