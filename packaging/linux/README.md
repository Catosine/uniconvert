# Linux launch and packaging

This directory holds the Linux entry-point helpers for UniConvert. They are
configuration and glue only; no decoding or conversion logic lives here.

## Status and boundaries

- Linux is one of the two declared contract targets. Source-level checks have
  been run on Linux x86_64 (Python 3.12): package import, `python -m uniconvert
  --help` / `formats`, an offscreen launch of the real main window, and the
  static packaging suite. A frozen bundle or AppImage has **not** been executed
  in the authoring environment.
- PyInstaller is **not a cross-compiler**: the Linux bundle must be built on a
  Linux machine.
- The desktop GUI entry (`uniconvert.ui.app`) and the `ui` extra are provided
  by the desktop interface package. If the UI is missing, the scripts fail loudly with a
  `pip install '.[ui]'` repair hint; they do **not** silently launch the CLI.
  The CLI is available only via the explicit `--cli` flag.
- Optional backends are platform-limited: see `docs/PLATFORMS.md` for the
  wheel/arch matrix. Wheel availability is not proof of a verified runtime.

## Prerequisites

- Linux x86_64 (aarch64 is untested; see the platform matrix)
- Python 3.10 or newer
- For the GUI: PySide6 (pulled in by the `ui` extra). For an AppImage: FUSE at
  runtime and `appimagetool` at build time.

### GUI runtime system libraries (X11 desktop)

The frozen GUI bundles the PySide6/Qt libraries, but the XCB platform plugin
still loads a small set of system X11 libraries from the host. On a Debian/
Ubuntu desktop the required package is **`libxcb-cursor0`** (provides
`libxcb-cursor.so.0`); without it the X11 platform plugin can warn or fail to
start. The `offscreen` platform (`QT_QPA_PLATFORM=offscreen`) does not need
these XCB libraries and is the headless smoke path. Minimal headless servers
may also lack the rest of the XCB/GL stack; install the usual Qt X11 runtime
packages if a desktop session is required.

## Run from a source checkout

```bash
./packaging/linux/run.sh
```

Explicit CLI mode (only way to get the command line from this script):

```bash
./packaging/linux/run.sh --cli formats
```

Headless / offscreen GUI import check (no desktop session required):

```bash
UNICONVERT_OFFSCREEN=1 ./packaging/linux/run.sh
```

Checkout paths containing spaces are supported.

## Freeze with PyInstaller

```bash
./packaging/linux/build_pyinstaller.sh          # onedir, windowed GUI
./packaging/linux/build_pyinstaller.sh --onefile
./packaging/linux/build_pyinstaller.sh --cli  # explicit console CLI build
```

Outputs are mode-separated so the two bundles never overwrite each other:

- GUI: `dist/linux/gui/UniConvert/`, work directory `build/linux/gui/`
- CLI: `dist/linux/cli/UniConvert/`, work directory `build/linux/cli/`

(`--onefile` places the `UniConvert` executable in the same mode-specific dist
directory.)

### Optional backend extras

Core packaging collects only the self-built readers/writers. Optional vendor
backends are installed as extras and are picked up by the freeze script
automatically when importable in the build venv; a missing backend stays a clean
`DependencyError` at runtime rather than breaking the bundle.

```bash
# MassHunter OpenARaw reader (Agilent .D AcqData)
python -m pip install '.[masshunter]'
# rainbow chunked-reader backend (Python 3.11+ only; 3.10 floor excluded by marker)
python -m pip install '.[rainbow]'
# LZF decompression helper
python -m pip install '.[lzf]'
# Reference parsers for validation/round-trip checks (not required to convert)
python -m pip install '.[validation]'
```

Install the desired extras into the same venv the freeze script creates
(`.venv/`), then run the freeze. Building without the extras produces a bundle
that only handles the legacy ChemStation path and reports a missing-dependency
error for the backend-backed formats.

## Build an AppImage (optional)

```bash
./packaging/linux/build_appimage.sh
```

The script assembles `dist/linux/AppDir/` from the GUI bundle in
`dist/linux/gui/`. It writes a `.AppImage` only when `appimagetool` is
installed; otherwise the AppDir is left in place and no AppImage is claimed.
AppImage execution requires FUSE and a Linux desktop.

### Icon and AppStream metadata

- `uniconvert.svg` is the committed text-only vector icon source. No PNG binary
  is committed to the repository.
- At assembly time the SVG is copied into the AppDir. If an SVG→PNG converter
  is available (`rsvg-convert` from `librsvg2-bin`, `inkscape`, or ImageMagick
  `convert`), a 256×256 `uniconvert.png` is rendered for the `.DirIcon`.
  appimagetool requires a PNG/XPM directory icon and cannot derive one from an
  SVG; if no converter is installed, the SVG ships as-is and the missing PNG
  `.DirIcon` is reported as a warning rather than faked.
- `uniconvert.appdata.xml` is the AppStream upstream metadata source, copied to
  `usr/share/metainfo/` in the AppDir. `appstreamcli` is not required to
  assemble the AppImage; install it separately to validate the metadata.

## Files

| File | Purpose |
| --- | --- |
| `run.sh` | Bootstrap a local venv, install `.[ui]`, launch GUI; `--cli` for explicit CLI |
| `build_pyinstaller.sh` | PyInstaller freeze on Linux (windowed GUI default; `--cli` for console CLI; mode-separated output dirs) |
| `build_appimage.sh` | Assemble AppDir from the GUI bundle; produce `.AppImage` if `appimagetool` exists |
| `launcher_gui.py` | Thin GUI entry wrapper used as the PyInstaller entry point |
| `uniconvert.svg` | Vector icon source (text SVG; PNG rendered at build time only) |
| `uniconvert.appdata.xml` | AppStream upstream metadata source |
