# UniConvert packaging and release guide

This document describes how to build, inspect, validate, and publish UniConvert.
The Python distribution, import package, console script, and module entry point
all use the name `uniconvert`.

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
sdist must include both `LICENSE` and `NOTICE.md`.

## Distribution contents and data boundary

The wheel contains the `uniconvert` package and its distribution metadata. The
sdist additionally contains documentation, the quickstart notebook, tests, and
fixture provenance notes.

Raw fixture binaries, local validation outputs, caches, virtual environments,
vendor DLLs, SDKs, and proprietary executables must not be bundled. External
sample corpora remain opt-in and are located through the environment variables
documented in `tests/fixtures/README.md` and `docs/VALIDATION.md`.

### Fixture data provenance (blocker B34)

The rainbow upstream *source code* is LGPL-3.0-or-later, but no separate
license grant for the fixture *data* was found; data redistribution permission
must not be inferred from the source license. The fixture binaries stay out of
every wheel and sdist. Downstream validation is opt-in: external acquisitions
are located at runtime through `AGILENT_RAW_SAMPLE_ROOT` and the per-sample and
cache overrides in `tests/golden_manifest.json`. Redistribution authorization
for the fixture measurement data remains unresolved and requires redistribution
review before any public release ships those samples.

## Build

Run from a clean repository checkout:

```bash
python -m pip install --upgrade build
python -m build
```

The expected artifacts are:

```text
dist/uniconvert-0.1.0-py3-none-any.whl
dist/uniconvert-0.1.0.tar.gz
```

Inspect both archives before publishing. The wheel should contain only the
package and dist-info metadata; the sdist must not contain raw acquisitions or
local evidence directories.

## Isolated installation smoke tests

Use fresh virtual environments rather than the contributor's editable install:

```bash
python -m venv .venv-wheel
.venv-wheel/bin/python -m pip install dist/uniconvert-0.1.0-py3-none-any.whl
.venv-wheel/bin/python -c "import uniconvert; print(uniconvert.__version__)"
.venv-wheel/bin/uniconvert --help
.venv-wheel/bin/python -m uniconvert formats

python -m venv .venv-sdist
.venv-sdist/bin/python -m pip install dist/uniconvert-0.1.0.tar.gz
.venv-sdist/bin/python -c "import uniconvert; print(uniconvert.__version__)"
```

Confirm that `uniconvert.__file__` points into the isolated environment's
`site-packages`, not the source checkout.

## Validation

Run the default suite and packaging checks:

```bash
python -m pip install -e ".[dev,validation]"
PYTHONPATH=src python -m pytest -q
PYTHONPATH=src python -m pytest tests/test_packaging.py -q
```

When an authorized external corpus is available, run the opt-in real-fixture
suite using the sample-root configuration in `docs/VALIDATION.md`. Real-sample
results must identify the corpus, enabled optional backends, skips, and code
commit; an earlier run must not be presented as evidence for a later commit.

The GitHub Actions workflow builds the package and runs its configured matrix.
A pushed commit is not evidence that hosted CI or a GitHub Release succeeded;
verify those states separately.

## Release checklist

1. Confirm the working tree contains only intended changes.
2. Run the complete applicable test suite and record passes, failures, and skips.
3. Build wheel and sdist; inspect their contents and hashes.
4. Install both artifacts in isolated environments and run import and CLI smoke tests.
5. Review scientific boundaries, third-party notices, and fixture-data exclusions.
6. Commit with a clear author and release message, then verify the pushed commit.
7. Create an annotated tag only for the exact validated commit.
8. Publish GitHub Release notes and artifacts separately; do not infer Release or
   PyPI publication from a Git push.

## Historical freeze evidence

`gcms-freeze-20261218` and its accompanying GC/MS documents describe the
pre-rename engineering freeze. They remain historical evidence for that exact
tag and are not current UniConvert installation instructions. Current package
and CLI commands must use `uniconvert`.
