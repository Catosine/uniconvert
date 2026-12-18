# Windows launch and packaging

This directory holds the Windows entry-point helpers for UniConvert. They are
configuration and glue only; no decoding or conversion logic lives here.

## Status and boundaries

- **Untested on Windows.** These scripts were authored on a Linux host and
  have never been executed against a real Windows install. No `.exe`, setup
  package, or launcher output has been produced here.
- PyInstaller is **not a cross-compiler**: the frozen executable must be built
  on a Windows machine.
- The current project contract names Linux and macOS as supported targets;
  Windows is an experimental path pending an explicit scope decision. See
  [`docs/PLATFORMS.md`](../../docs/PLATFORMS.md).
- The desktop GUI entry (`uniconvert.ui.app`) and the `ui` extra are provided
  by the desktop interface package. If the UI is missing, the scripts fail loudly with a
  `pip install '.[ui]'` repair hint; they do **not** silently launch the CLI.
  The CLI is available only via the explicit `-Cli` switch.
- Optional MassHunter backends (`openaraw`, `rainbow-api`, `python-lzf`) are
  platform-limited; wheel availability is not proof of a verified runtime. The
  matrix is in `docs/PLATFORMS.md`. To freeze a backend-enabled bundle, install
  the extras into the build venv before running `build.ps1` (see
  [Optional backends](#optional-backends)).

## Prerequisites

- Windows 10/11 64-bit (experimental)
- Python 3.10 or newer, installed from python.org or the `py` launcher
- PowerShell 5.1 or newer (included with Windows)

## Run from a source checkout

One step; the script creates/reuses `.venv`, installs the project with the
`ui` extra, and starts the GUI. A missing UI fails with a repair hint:

```powershell
powershell -ExecutionPolicy Bypass -File .\packaging\windows\run.ps1
```

Explicit CLI mode (only way to get the command line from this script):

```powershell
powershell -ExecutionPolicy Bypass -File .\packaging\windows\run.ps1 -Cli formats
```

Checkout paths containing spaces are supported.

## Build a frozen executable

On a Windows host:

```powershell
powershell -ExecutionPolicy Bypass -File .\packaging\windows\build.ps1
```

Output: `dist\windows\UniConvert\` (onedir, default) or
`dist\windows\UniConvert.exe` with `-OneFile`. The default build freezes the
windowed GUI; a missing GUI entry fails with a repair hint. A console CLI
bundle is produced only with the explicit `-Cli` switch.

## Optional backends

The core/GUI build ships NumPy, `filelock`, and PySide6 Essentials only. The
build script collects an optional backend into the frozen bundle only when it
is already installed in the build venv; a missing backend stays a clean
`DependencyError` at runtime instead of a frozen-package import failure.

Install the extras into `.venv` before freezing, on the Windows host:

```powershell
# OpenARaw MassHunter acceleration backend.
.\.venv\Scripts\python.exe -m pip install "openaraw>=2.0"

# rainbow-api: gated to Python 3.11+ by its environment marker.
.\.venv\Scripts\python.exe -m pip install "rainbow-api>=1.10; python_version >= '3.11'"

# python-lzf: sdist-only; compiling it on Windows needs a C toolchain (MSVC
# Build Tools). Skip it if no compiler is available.
.\.venv\Scripts\python.exe -m pip install "python-lzf"
```

Verify each opted-in extension imports inside the venv before freezing:

```powershell
.\.venv\Scripts\python.exe -c "import openaraw; print('openaraw OK')"
.\.venv\Scripts\python.exe -c "import rainbow; print('rainbow OK')"
.\.venv\Scripts\python.exe -c "import lzf; print('lzf OK')"
```

Platform wheel/compiler limits are recorded in `docs/PLATFORMS.md`.

## Optional installer (Inno Setup 6)

1. Complete the `build.ps1` step above **with the default onedir layout** (do
   not pass `-OneFile`). The installer wraps `dist\windows\UniConvert\`; a
   onefile build produces `dist\windows\UniConvert.exe` instead and has no
   directory for the installer to package, so compilation fails on a missing
   source.
2. Open `installer.iss` in Inno Setup 6 and compile.
3. The setup package is written to `packaging\windows\output\`.

The installer is unsigned; expect a SmartScreen warning on first run.
Authenticode signing is required before public distribution and is out of
scope here.

## Files

| File | Purpose |
| --- | --- |
| `run.ps1` | Bootstrap a local venv, install `.[ui]`, launch GUI; `-Cli` for explicit CLI |
| `build.ps1` | PyInstaller freeze on Windows (windowed GUI default; `-Cli` for console CLI) |
| `launcher_gui.py` | Thin GUI entry wrapper used as the PyInstaller entry point |
| `installer.iss` | Optional Inno Setup 6 wrapper around the frozen directory |
