# Platforms: installation, launch, and verification status

This document is the user-facing platform guide for UniConvert. It separates
**what has been verified** from **what is planned or untested**, and lists the
platform limits of the optional backends. Read it before claiming any platform
or backend works.

## Status at a glance

- **Contract targets:** Linux and macOS. Windows is an experimental packaging
  path and is outside the current interface contract; including it as a
  supported target is a separate scope decision.
- **No prebuilt distribution is shipped from this repository yet.** There are
  no published `.app`, `.dmg`, `.exe`, `.msi`, `.deb`, or `.AppImage`
  downloads. The scripts under `packaging/` build locally on the matching
  operating system; PyInstaller is not a cross-compiler.
- The desktop GUI entry (`uniconvert.ui.app`) and the `ui` extra are provided
  by the desktop interface package. If the UI is missing, the launch/build scripts fail
  loudly with a `pip install '.[ui]'` repair hint; they do **not** silently
  start the CLI. The command line is available only through the explicit
  `--cli` / `-Cli` flag.
- The core path (legacy ChemStation decoder, mzML/text/ABF writers) depends on
  NumPy only; optional backends are imported lazily. A missing optional
  backend raises a `DependencyError` and never breaks `import uniconvert`.

## Install and run from a source checkout

All paths below assume a fresh checkout and Python 3.10 or newer.

### macOS (priority target)

```bash
git clone <repository-url>
cd uniconvert
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install '.[ui]'
```

Launch:

```bash
uniconvert-ui            # desktop GUI
uniconvert formats       # explicit CLI entry
# or: python -m uniconvert
```

macOS `.app` / `.dmg` packaging is handled by the macOS packaging tooling,
not by the scripts in this directory.

### Linux

```bash
git clone <repository-url>
cd uniconvert
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install '.[ui]'
```

One-step bootstrap and launch:

```bash
./packaging/linux/run.sh
./packaging/linux/run.sh --cli formats
```

Headless GUI check without a desktop session:

```bash
UNICONVERT_OFFSCREEN=1 ./packaging/linux/run.sh
```

### Windows (experimental, untested)

```powershell
powershell -ExecutionPolicy Bypass -File .\packaging\windows\run.ps1
powershell -ExecutionPolicy Bypass -File .\packaging\windows\run.ps1 -Cli formats
```

Windows is not covered by the current contract. The PowerShell scripts have
not been executed on a real Windows machine; treat any Windows result as
provisional until verified on Windows.

## Freeze and package locally

| Platform | Frozen artifact | Build helper | Must build on |
| --- | --- | --- | --- |
| macOS | `.app`, then `.dmg` (macOS packaging) | macOS spec/tooling, outside this directory | macOS |
| Windows | `.exe` (onedir or onefile), optional Inno Setup installer | `packaging/windows/build.ps1`, `packaging/windows/installer.iss` | Windows |
| Linux | onedir bundle, optional `.AppImage` | `packaging/linux/build_pyinstaller.sh`, `packaging/linux/build_appimage.sh` | Linux |

Notes:

- onedir is the default frozen layout; onefile is opt-in. onedir is easier to
  sign, inspect, and support.
- Unsigned packages trigger platform gatekeeping: macOS Gatekeeper
  (unidentified developer) and Windows SmartScreen. Authenticode / Developer ID
  signing and macOS notarization are required before public distribution and
  are not provisioned in this packaging setup.
- The frozen bundle keeps `LICENSE` and `NOTICE.md` next to the executable.
  Real `.D` acquisitions, converted outputs, and local logs are never bundled.

## Verification matrix

Status legend: ✅ verified in this environment · ⚠ partial / entry-dependent ·
⬜ not executed · 🚫 no prebuilt artifact.

| Environment | Source import | CLI smoke | GUI launch | Frozen bundle | Real-acquisition decode |
| --- | --- | --- | --- | --- | --- |
| Linux x86_64 | ✅ | ✅ `--help`, `formats` | ✅ real main window launched offscreen | 🚫 none built here | ⚠ backend imports verified; real `.D` decode runs only with authorized fixtures |
| macOS arm64 | ⬜ pending | ⬜ pending | ⬜ pending | 🚫 none built here | ⬜ pending |
| macOS x86_64 | ⬜ pending | ⬜ pending | ⬜ pending | 🚫 none built here | ⬜ pending; Rainbow has no x86_64 wheel |
| Windows amd64 | ⬜ pending | ⬜ pending | ⬜ pending | 🚫 none built here | ⬜ pending |

Evidence behind the Linux row: Linux x86_64, Python 3.12.11; `import
uniconvert` (0.2.0rc1), `python -m uniconvert --help`, `python -m uniconvert
formats`, an offscreen Qt run of the real main window
(`QT_QPA_PLATFORM=offscreen`, instantiate `MainWindow`, `uniconvert.ui.app
--smoke-seconds 0`, exit 0), backend imports (`openaraw 2.0.0`,
`rainbow-api 1.10.0`, `python-lzf 0.2.6`, `numpy 1.26.4`), and the static
packaging suite. These checks prove the source/CLI path and the offscreen main
window on Linux x86_64 only. They do **not** verify a frozen bundle, or any
macOS/Windows runtime behavior.

## Optional backend availability by platform

The table below records published wheel tags checked against PyPI. A wheel
being listed means a prebuilt artifact exists for that label; it is **not**
proof that the backend was verified running on that platform. Entries without
a wheel can sometimes build from sdist, but that path is untested here.

| Component | Linux x86_64 | Linux aarch64 | macOS arm64 | macOS x86_64 | Windows amd64 | Notes |
| --- | --- | --- | --- | --- | --- | --- |
| `openaraw` 2.0.0 | wheel | wheel | wheel | wheel | wheel | Rust extension, cp310-abi3; thin per-arch wheels, no universal2 wheel |
| `rainbow-api` 1.10.0 | wheel | no wheel | arm64 wheel only | no wheel | wheel | C extension; `python_version >= '3.11'` marker; LGPL-3.0-or-later; sdist available |
| `python-lzf` 0.2.6 | sdist only | sdist only | sdist only | sdist only | sdist only | C extension; the build machine needs a C compiler; ABI tracks the Python minor version |
| `numpy` (project pin `<3`) | wheel | wheel | thin wheel | thin wheel | wheel | no universal2 wheel |

Additional constraints:

- **Rainbow is excluded on Python 3.10** by its environment marker
  (`python_version >= '3.11'`); the core legacy path still supports 3.10.
- **macOS universal2 is not feasible for v1.** Rainbow has no macOS x86_64
  slice, numpy/openaraw ship thin wheels, and `python-lzf` is sdist-only. v1
  macOS packaging is arm64-only; an Intel Mac relies on Rosetta 2 for the
  OpenARaw path, and Rainbow on Intel is unsupported.
- **Linux aarch64 has no Rainbow wheel.** Rainbow on that architecture would
  require an untested sdist build.
- Backend missing at runtime: the reader raises `DependencyError`; the core
  installation and other backends remain usable.

## Compatibility boundaries

- The repository contract names Linux and macOS; Windows behavior depends on
  cross-platform compatibility that is not yet in place. Do not describe Windows
  as supported until that compatibility is resolved and Windows is tested.
- Do not claim Rainbow, OpenARaw, or LZF are cross-platform: their availability
  follows the wheel/arch matrix above.
- No Agilent vendor DLL, SDK, executable, or proprietary binary blob is
  bundled. Measurement fixtures are opt-in, stay out of every distribution
  archive, and require redistribution review before any public release.
- Rainbow is LGPL-3.0-or-later: copyright and license notices are preserved in
  `NOTICE.md`; dynamic-linking and source-offer obligations must be reviewed
  before public redistribution.

## Related documentation

- [Format support and scientific boundaries](FORMAT_SUPPORT.md)
- [Architecture and backend selection](ARCHITECTURE.md)
- [Troubleshooting](TROUBLESHOOTING.md)
- [Interface contract](../INTERFACE_CONTRACT.md)
- Windows helpers: [`packaging/windows/README.md`](../packaging/windows/README.md)
- Linux helpers: [`packaging/linux/README.md`](../packaging/linux/README.md)
