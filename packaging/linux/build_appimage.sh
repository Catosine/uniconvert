#!/usr/bin/env bash
#
# Assemble an AppImage from the PyInstaller onedir bundle.
#
#   ./packaging/linux/build_appimage.sh
#
# What this does:
#   1. builds the GUI onedir bundle via build_pyinstaller.sh if it is missing;
#   2. assembles an AppDir/ tree (AppRun, desktop entry, frozen payload,
#      vector icon source, AppStream metadata);
#   3. converts AppDir to a single .AppImage only when `appimagetool` is on
#      PATH. Without that tool the AppDir is left in place and no AppImage is
#      claimed to have been produced.
#
# Boundaries:
#   * AppImage execution needs FUSE and a Linux desktop; neither was
#     available for a headless smoke test in the authoring environment.
#   * The AppImage always carries the windowed GUI bundle; the console CLI
#     bundle lives under dist/linux/cli/ and is not packaged here.
#   * The icon source is a committed text SVG (`uniconvert.svg`). appimagetool
#     requires a PNG/XPM `.DirIcon`; a PNG is rendered at build time only when
#     an SVG converter is present. No PNG binary is committed, and if no
#     converter is installed the SVG is shipped as-is and the icon gap is
#     reported rather than faked.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
GUI_BUNDLE="$ROOT/dist/linux/gui/UniConvert"
APPDIR="$ROOT/dist/linux/AppDir"
PAYLOAD_DIR="$APPDIR/uniconvert"
ICON_SVG="$SCRIPT_DIR/uniconvert.svg"
APPSTREAM_XML="$SCRIPT_DIR/uniconvert.appdata.xml"

die() { echo "error: $*" >&2; exit 1; }

# --- 1. Ensure the GUI onedir bundle exists -----------------------------------

if [ ! -x "$GUI_BUNDLE/UniConvert" ]; then
    echo "GUI onedir bundle not found; running build_pyinstaller.sh ..."
    "$SCRIPT_DIR/build_pyinstaller.sh"
fi

[ -x "$GUI_BUNDLE/UniConvert" ] || die "frozen entry $GUI_BUNDLE/UniConvert not found"

# --- 2. Assemble AppDir --------------------------------------------------------

rm -rf "$APPDIR"
mkdir -p "$PAYLOAD_DIR" "$APPDIR/usr/share/metainfo"
cp -r "$GUI_BUNDLE/." "$PAYLOAD_DIR/"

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
Categories=Science;X-DataAnalysis;
Terminal=false
EOF

cp "$ROOT/LICENSE" "$PAYLOAD_DIR/LICENSE"
cp "$ROOT/NOTICE.md" "$PAYLOAD_DIR/NOTICE.md"

# --- Icon: committed SVG source; PNG rendered only if a converter exists ------

cp "$ICON_SVG" "$APPDIR/uniconvert.svg"

render_icon_png() {
    if command -v rsvg-convert >/dev/null 2>&1; then
        rsvg-convert -w 256 -h 256 "$ICON_SVG" -o "$APPDIR/uniconvert.png"
    elif command -v inkscape >/dev/null 2>&1; then
        inkscape "$ICON_SVG" --export-type=png --export-width=256 \
            --export-height=256 --export-filename="$APPDIR/uniconvert.png"
    elif command -v convert >/dev/null 2>&1; then
        convert -background none -resize 256x256 "$ICON_SVG" "$APPDIR/uniconvert.png"
    else
        return 1
    fi
}

if render_icon_png && [ -s "$APPDIR/uniconvert.png" ]; then
    echo "Icon PNG rendered at build time: $APPDIR/uniconvert.png"
else
    rm -f "$APPDIR/uniconvert.png"
    echo "warning: no SVG->PNG converter (rsvg-convert / inkscape / ImageMagick) was" >&2
    echo "available. The AppDir ships uniconvert.svg only. appimagetool requires a" >&2
    echo "PNG/XPM .DirIcon, so its icon warning remains; file managers may not show" >&2
    echo "an icon. Install librsvg2-bin (rsvg-convert) to render the PNG at build time." >&2
fi

# --- AppStream upstream metadata ------------------------------------------------

cp "$APPSTREAM_XML" "$APPDIR/usr/share/metainfo/uniconvert.appdata.xml"

# --- 3. Convert to AppImage when the toolchain is present ----------------------

ARCH="$(uname -m)"
if command -v appimagetool >/dev/null 2>&1; then
    OUTFILE="$ROOT/dist/linux/uniconvert-$ARCH.AppImage"
    ARCH="$ARCH" appimagetool "$APPDIR" "$OUTFILE"
    echo "AppImage produced: $OUTFILE"
    echo "Run it on a FUSE-capable Linux desktop; this environment did not execute it."
else
    echo "appimagetool not found on PATH."
    echo "AppDir assembled at: $APPDIR"
    echo "No .AppImage file was produced. Install appimagetool and re-run this"
    echo "script, or package the AppDir contents through another distribution path."
fi
