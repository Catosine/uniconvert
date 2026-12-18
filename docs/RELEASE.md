# Packaging and release guide

This document describes how to build, inspect, and publish UniConvert. The
Python distribution, import package, console script, and module entry point all
use the name `uniconvert`.

## Package layout

- Distribution: `uniconvert`
- Import package: `src/uniconvert`
- Console script: `uniconvert = uniconvert.cli:main`
- Module entry point: `python -m uniconvert`
- Version: `0.1.0` (Alpha)
- Python: 3.10 or newer
- Core runtime dependency: `numpy>=1.26,<3`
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
| `dev` | Pytest test runner |
| `all` | Runtime, validation, and notebook extras; contributor-only `dev` is separate |

Third-party provenance and licenses are recorded in `NOTICE.md`. The wheel and
sdist include both `LICENSE` and `NOTICE.md`.

## Distribution contents and data boundary

The wheel contains the `uniconvert` package and its distribution metadata. The
sdist additionally contains documentation, the quickstart notebook, tests, and
fixture provenance notes. The `notebook` extra ships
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
