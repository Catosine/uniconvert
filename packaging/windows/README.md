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
  by the UI workstream. If the UI is missing, the scripts fail loudly with a
  `pip install '.[ui]'` repair hint; they do **not** silently launch the CLI.
  The CLI is available only via the explicit `-Cli` switch.
- Optional MassHunter backends (`openaraw`, `rainbow-api`, `python-lzf`) are
  platform-limited; wheel availability is not proof of a verified runtime. The
  matrix is in `docs/PLATFORMS.md`.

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

## Optional installer (Inno Setup 6)

1. Complete the `build.ps1` step above.
2. Open `installer.iss` in Inno Setup 6 and compile.
3. The setup package is written to `packaging\windows\output\`.

The installer is unsigned; expect a SmartScreen warning on first run.
Authenticate signing is required before public distribution and is out of
scope here.

## Files

| File | Purpose |
| --- | --- |
| `run.ps1` | Bootstrap a local venv, install `.[ui]`, launch GUI; `-Cli` for explicit CLI |
| `build.ps1` | PyInstaller freeze on Windows (windowed GUI default; `-Cli` for console CLI) |
| `launcher_gui.py` | Thin GUI entry wrapper used as the PyInstaller entry point |
| `installer.iss` | Optional Inno Setup 6 wrapper around the frozen directory |
