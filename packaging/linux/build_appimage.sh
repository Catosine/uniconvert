#!/usr/bin/env bash
#
# Assemble an AppImage from the PyInstaller onedir bundle.
#
#   ./packaging/linux/build_appimage.sh
#
# What this does:
#   1. builds the onedir bundle via build_pyinstaller.sh if it is missing;
#   2. assembles an AppDir/ tree (AppRun, desktop entry, frozen payload);
#   3. converts AppDir to a single .AppImage only when `appimagetool` is on
#      PATH. Without that tool the AppDir is left in place and no AppImage is
#      claimed to have been produced.
#
# Boundaries:
#   * AppImage execution needs FUSE and a Linux desktop; neither was
#     available for a headless smoke test in the authoring environment.
#   * The bundle inherits whatever the PyInstaller step produced: the
#     windowed GUI by default, or a console CLI bundle only when the
#     PyInstaller step was invoked with --cli.
#   * No application icon is shipped in the repository yet; the desktop file
#     references an `uniconvert` icon name that must be supplied before
#     release.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
DIST_DIR="$ROOT/dist/linux"
APPDIR="$DIST_DIR/AppDir"
PAYLOAD_DIR="$APPDIR/uniconvert"

die() { echo "error: $*" >&2; exit 1; }

# --- 1. Ensure the onedir bundle exists --------------------------------------

if [ ! -x "$DIST_DIR/UniConvert/UniConvert" ]; then
    echo "onedir bundle not found; running build_pyinstaller.sh ..."
    "$SCRIPT_DIR/build_pyinstaller.sh"
fi

[ -x "$DIST_DIR/UniConvert/UniConvert" ] || die "frozen entry $DIST_DIR/UniConvert/UniConvert not found"

# --- 2. Assemble AppDir --------------------------------------------------------

rm -rf "$APPDIR"
mkdir -p "$PAYLOAD_DIR"
cp -r "$DIST_DIR/UniConvert/." "$PAYLOAD_DIR/"

cat > "$APPDIR/AppRun" <<'EOF'
#!/bin/sh
HERE=$(dirname "$(readlink -f "$0")")
exec "$HERE/uniconvert/UniConvert" "$@"
EOF
chmod +x "$APPDIR/AppRun"

cat > "$APPDIR/uniconvert.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=UniConvert
Comment=Read and convert Agilent/MassHunter and ChemStation raw acquisitions
Exec=uniconvert
Icon=uniconvert
Categories=Science;DataAnalysis;
Terminal=false
EOF

cp "$ROOT/LICENSE" "$PAYLOAD_DIR/LICENSE"
cp "$ROOT/NOTICE.md" "$PAYLOAD_DIR/NOTICE.md"

# --- 3. Convert to AppImage when the toolchain is present ----------------------

ARCH="$(uname -m)"
if command -v appimagetool >/dev/null 2>&1; then
    OUTFILE="$DIST_DIR/uniconvert-$ARCH.AppImage"
    ARCH="$ARCH" appimagetool "$APPDIR" "$OUTFILE"
    echo "AppImage produced: $OUTFILE"
    echo "Run it on a FUSE-capable Linux desktop; this environment did not execute it."
else
    echo "appimagetool not found on PATH."
    echo "AppDir assembled at: $APPDIR"
    echo "No .AppImage file was produced. Install appimagetool and re-run this"
    echo "script, or package the AppDir contents through another distribution path."
fi
