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
  by the UI workstream. If the UI is missing, the scripts fail loudly with a
  `pip install '.[ui]'` repair hint; they do **not** silently launch the CLI.
  The CLI is available only via the explicit `--cli` flag.
- Optional backends are platform-limited: see `docs/PLATFORMS.md` for the
  wheel/arch matrix. Wheel availability is not proof of a verified runtime.

## Prerequisites

- Linux x86_64 (aarch64 is untested; see the platform matrix)
- Python 3.10 or newer
- For the GUI: PySide6 (pulled in by the `ui` extra). For an AppImage: FUSE at
  runtime and `appimagetool` at build time.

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

Output: `dist/linux/UniConvert/` (onedir) or `dist/linux/UniConvert` (onefile).

## Build an AppImage (optional)

```bash
./packaging/linux/build_appimage.sh
```

The script assembles `dist/linux/AppDir/`. It writes a `.AppImage` only when
`appimagetool` is installed; otherwise the AppDir is left in place and no
AppImage is claimed. AppImage execution requires FUSE and a Linux desktop.

## Files

| File | Purpose |
| --- | --- |
| `run.sh` | Bootstrap a local venv, install `.[ui]`, launch GUI; `--cli` for explicit CLI |
| `build_pyinstaller.sh` | PyInstaller freeze on Linux (windowed GUI default; `--cli` for console CLI) |
| `build_appimage.sh` | Assemble AppDir; produce `.AppImage` if `appimagetool` exists |
| `launcher_gui.py` | Thin GUI entry wrapper used as the PyInstaller entry point |
