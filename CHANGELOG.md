# Changelog

All notable changes to `agilent-raw` are recorded here. The project follows
Semantic Versioning; entries are grouped as Added / Changed / Known gaps.

## [Unreleased] — 0.1.0 Alpha development snapshot (2026-12-17)

**Status: pre-release development snapshot.** No tag, GitHub release, or
package-index upload exists. The routine test suite is **not all green**; open
decoder, red-team and documentation gaps are tracked in
[`docs/BLOCKERS.md`](docs/BLOCKERS.md) and are not claimed as fixed here.

### Added

- PEP 517 build configuration (`pyproject.toml`) with a `src/` layout and
  setuptools backend; package discovered under `src/agilent_raw`.
- Core runtime dependency: `numpy>=1.26,<3`. Python floor: `>=3.10` for the
  core legacy ChemStation self-built path, data model, writers and CLI.
- Optional extras:
  - `masshunter`: `openaraw>=2.0` (Apache-2.0 wheel), plus `rainbow-api>=1.10`
    on Python 3.11+ only.
  - `rainbow`: `rainbow-api>=1.10`, conditional on
    `python_version >= "3.11"` (upstream rainbow-api 1.10 itself requires
    Python 3.11; the core package remains installable on 3.10).
  - `lzf`: `python-lzf` for LZF-compressed `MSProfile.bin` profile segments.
  - `validation`: `pymzml>=2.6`, `pyteomics>=5.0`, `pyabf>=2.3` — reference
    parsers for round-trip validation only, not core runtime dependencies.
  - `notebook`: the `validation` extras plus `jupyter>=1.0`,
    `nbconvert>=7.0`, `matplotlib>=3.6` for `notebooks/quickstart.ipynb`.
  - `all`: convenience aggregate of the extras above.
- Console script `agilent-raw = agilent_raw.cli:main`; equivalent module
  entry `python -m agilent_raw`.
- `LICENSE` and `NOTICE.md` carried into wheel dist-info and sdist; the
  `tests/fixtures/README.md` provenance note ships in the sdist.
- Distribution exclusions: `.research/`, `tests/data/`, generated
  `artifacts/`, `benchmarks/`, logs, caches, generated egg-info metadata and
  fixture binary payloads are not packaged.
- `tests/test_packaging.py`: static checks for metadata, Python floor,
  optional-dependency markers, entry point, notice files and manifest
  exclusions.

### Changed

- Release note (`docs/RELEASE.md`) reconciled with the checked-in notebook:
  the quickstart notebook is included in the sdist and the `notebook` extra
  installs its runtime and validation stack.
- Fixture-data wording aligned with `NOTICE.md`: the rainbow upstream
  *source code* is LGPL-3.0-or-later, but no separate license grant for the
  fixture *data* was found; data redistribution must not be inferred from the
  source license, and the fixture binaries are excluded from built
  distributions pending redistribution review.
- Provenance audit (B34, 2026-12-17): reviewed the rainbow upstream license
  files (`COPYING` GPLv3, `COPYING.LESSER` LGPL-3.0) and README; they scope to
  the library source code, and no data-license grant for the bundled Agilent
  acquisitions was located. Wheel/sdist exclude fixture binaries; external
  validation stays opt-in through `AGILENT_RAW_SAMPLE_ROOT` /
  `AGILENT_RAW_TEST_BUNDLE` and the gitignored `tests/data/` directory.

### Resolved in integration commits

The documentation/license, notebook-statement, benchmark-note, release-evidence,
smoke-ignore and auxiliary-channel blockers below closed on the integrated
commits listed in [`docs/BLOCKERS.md`](docs/BLOCKERS.md); they are not open
gaps in this snapshot:

- `B21` README fixture-data wording — closed `68ae480`.
- `B22` NOTICE `python-lzf` entry — closed `68ae480`.
- `B23` notebook shipping statement reconciled — closed `68ae480`.
- `B24` benchmark-directory note corrected — closed `68ae480`.
- `B25` RELEASE verification evidence filled — closed `68ae480`.
- `B26` smoke virtualenvs (`.venv-smoke/`, `.venv-sdist/`) git-ignored —
  closed `68ae480`.
- `B27` bulk source/test/doc/CI/packaging/notebook/benchmark archive landed —
  integrated `68ae480`; a final clean-tree check remains a release gate.
- `B28` auxiliary empty wavelength labels — closed `9a3e248`, `7040708`.

### Currently open

Open decoder, writer, red-team, benchmark and legal rows are tracked in
[`docs/BLOCKERS.md`](docs/BLOCKERS.md) with their owners and evidence; this
changelog does not duplicate that ledger or claim any of them fixed.

- `B34` — fixture measurement-data redistribution rights are unconfirmed.
  Built artifacts exclude the binaries, but the fixtures are already tracked
  in git history; history removal/replacement and any public redistribution
  are main-Agent/CEO decisions. The packaging worker does not rewrite history,
  push, or force-push. Do not describe the fixture data as LGPL or authorized.
- Remaining open engineering rows (`B02`–`B14`, `B16`–`B18`, `B20`, `B29`–`B33`
  and any newer entry) stay with their respective owners; see the ledger for
  current state and failing evidence.

### Verification snapshot

Captured on Linux x86_64, Python 3.12.11. Reproducible commands are in
`docs/RELEASE.md` §5.

- `python -m build`: wheel and sdist built successfully.
- Isolated wheel install smoke: `agilent-raw 0.1.0` + NumPy installed in a
  fresh venv; no optional backend pulled into the core install.
- Isolated sdist install smoke: imports `0.1.0`; console entry point runs.
- `agilent-raw --help` and `python -m agilent_raw --help` both exit 0;
  `agilent-raw formats` lists the seven registered formats.
- `tests/test_packaging.py`: 21 passed (static packaging/metadata/manifest
  checks; does not build artifacts itself).
- Full routine suite (`-m "not external and not slow"`): **not all green** in
  this parallel-development snapshot; counts and the failing set move between
  runs. Current open rows and their evidence are in `docs/BLOCKERS.md`; the
  latest captured full-suite log is referenced from `docs/CEO_ACCEPTANCE.md`.
  Remaining failures are not masked as passes.

### Release boundaries

- No remote push and no PyPI upload were performed from this worker.
- Public release, tagging and any redistribution of fixture data require
  separate maintainer review.
