# Packaging and release guide

This document describes how to build, inspect, and publish UniConvert. The
Python distribution, import package, console script, and module entry point all
use the name `uniconvert`.

## Package layout

- Distribution: `uniconvert`
- Import package: `src/uniconvert`
- Console script: `uniconvert = uniconvert.cli:main`
- GUI console script: `uniconvert-ui = uniconvert.ui.app:main` (provided by the `ui` extra)
- Module entry point: `python -m uniconvert`; GUI entry: `python -m uniconvert.ui.app`
- Version: `0.2.0rc1` (release candidate 1; Git tag `v0.2.0-rc.1` after platform acceptance)
- Python: 3.10 or newer
- Core runtime dependency: `numpy>=1.26,<3`, `filelock>=3.16,<5`
- Supported platform targets: Linux and macOS

The public exception base class is `uniconvert.UniConvertError`. Optional reader
backends and validation dependencies are imported lazily; a core installation
does not require vendor libraries or reference parsers.

## Optional extras

| Extra | Purpose |
| --- | --- |
| `masshunter` | OpenARaw and, on Python 3.11+, Rainbow backends for MassHunter AcqData |
| `rainbow` | Rainbow backend for MassHunter and auxiliary chromatographic channels |
| `lzf` | LZF decoding support for profile data |
| `validation` | Independent mzML, text, and ABF readback tools |
| `notebook` | Quickstart notebook execution and rendering, including `validation` |
| `ui` | PySide6-Essentials Qt Widgets binding for the desktop interface; imported lazily, absent from a core-only install |
| `dev` | Pytest test runner |
| `all` | Runtime, validation, notebook, and UI extras; contributor-only `dev` is separate |

Third-party provenance and licenses are recorded in `NOTICE.md`. The wheel and
sdist include both `LICENSE` and `NOTICE.md`.

## Distribution contents and data boundary

The wheel contains the `uniconvert` package and its distribution metadata. The
sdist additionally contains documentation, the quickstart notebook, tests,
fixture provenance notes, and the developer helper scripts under `scripts/`
and `tools/`; those helper scripts are not packaged into the wheel and are not
exposed as console commands. The `notebook` extra ships
`notebooks/quickstart.ipynb`; it executes against built-in synthetic samples by
default.

Raw fixture binaries, local validation outputs, caches, virtual environments,
vendor DLLs, SDKs, and proprietary executables must not be bundled. External
sample corpora remain opt-in and are located at runtime through
`AGILENT_RAW_SAMPLE_ROOT` and the per-sample and cache overrides documented in
`CONTRIBUTING.md`.

### Fixture data provenance

The rainbow upstream *source code* is LGPL-3.0-or-later, but no separate
license grant for the fixture *data* was found; data redistribution permission
must not be inferred from the source license. The fixture binaries stay out of
every wheel and sdist. Redistribution authorization for the fixture measurement
data remains unresolved and requires redistribution review before any public
release ships those samples.

## Desktop freeze (PyInstaller)

- Frozen bundles are produced by the PyInstaller helpers under `packaging/`
  (spec plus per-platform build scripts). PyInstaller is **not a cross-compiler**:
  a macOS `.app`/`.dmg` must be built on macOS, a Windows bundle on Windows, and a
  Linux bundle on Linux.
- No frozen artifact has been built or runtime-verified in the authoring
  environment; the current platform matrix is recorded in
  [PLATFORMS.md](PLATFORMS.md). Do not describe a bundle as verified on a
  platform it was not built and launched on.
- A bundle built with the `ui` extra collects the core reader/writer path,
  NumPy, filelock, and PySide6 Essentials. Optional backends (OpenARaw, Rainbow,
  LZF) are collected only when present in the build environment; a missing
  backend must remain a clean `DependencyError` at runtime. Fixture binaries,
  converted outputs, local logs, reference parsers, and vendor SDKs/binaries
  are never added to the bundle.

### LGPL boundary before redistribution

The distribution's own source is MIT. Two optional components carry
copyleft-license terms (full expressions in [NOTICE.md](../NOTICE.md)):

- **PySide6-Essentials / shiboken6** (Qt for Python binding, `ui` extra):
  `LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only` per wheel metadata.
- **rainbow-api** (`rainbow` / `masshunter` extras): LGPL-3.0-or-later.

Before any public redistribution that ships these components (including a
frozen bundle):

- Retain copyright and license notices; `LICENSE` and `NOTICE.md` stay next to
  the executable, and the bundled `NOTICE.md` entries must not be removed.
- Do not copy, modify, or relabel LGPL sources inside the MIT source tree;
  UniConvert calls their public Python API only.
- Satisfy the LGPL relinking/update provisions for the LGPL components shipped
  to users (re-linkable object files or a written offer, per the applicable
  LGPL version), and preserve the corresponding license text or offer.
- These obligations are distinct from the MIT terms of UniConvert's own code;
  review them with counsel before release. Current third-party provenance is
  recorded in [NOTICE.md](../NOTICE.md).

## Build and smoke tests

Run from a clean repository checkout:

```bash
python -m pip install --upgrade build
python -m build
```

Inspect both archives before publishing. The wheel should contain only the
package and dist-info metadata; the sdist must not contain raw acquisitions or
local evidence directories. Install each artifact in a fresh virtual
environment and verify `import uniconvert`, the distribution metadata,
`python -m uniconvert --help`, and the `uniconvert` console script. Confirm
that `uniconvert.__file__` points into the isolated environment's
`site-packages`, not the source checkout.

## Release checklist

1. Confirm the working tree contains only intended changes.
2. Run the complete applicable test suite and record passes, failures, and
   skips.
3. Build wheel and sdist; inspect their contents and hashes.
4. Install both artifacts in isolated environments and run import and CLI
   smoke tests.
5. Review scientific boundaries, third-party notices, and fixture-data
   exclusions.
6. Commit with a clear author and release message, then verify the pushed
   commit.
7. Create an annotated tag only for the exact validated commit.
8. Publish GitHub Release notes and artifacts separately; do not infer Release
   or PyPI publication from a Git push.
