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

### Known gaps (open, not fixed in this snapshot)

- `B21` — `README.md` still parenthesizes fixtures as LGPL; wording must
  point at `NOTICE.md` for the unresolved data-license status (documentation
  owner).
- `B22` — `NOTICE.md` does not yet record the `lzf` extra's `python-lzf`
  (notice owner).
- `B23` — notebook shipping statement: addressed in the packaging working-tree
  changes, pending the integrator's grouping commit.
- `B24` — `docs/TROUBLESHOOTING.md` benchmark-directory note is stale
  (documentation owner).
- `B25` — `docs/RELEASE.md` §7 evidence placeholders: filled in the packaging
  working-tree changes, pending the integrator's grouping commit.
- `B26` — `.gitignore` does not yet ignore `.venv-smoke/` (release/integrator).
- `B27` — integration commit pending; implementation, tests, docs, CI,
  packaging, notebooks and benchmarks are still untracked in the working
  tree (integrator).
- Decoder / red-team open items (`B20`, `B28` and related rows) remain under
  their respective owners; see `docs/BLOCKERS.md`.

### Verification snapshot

Captured on Linux x86_64, Python 3.12.11. Reproducible commands are in
`docs/RELEASE.md` §5.

- `python -m build`: wheel and sdist built successfully.
- Isolated wheel install smoke: `agilent-raw 0.1.0` + NumPy installed in a
  fresh venv; no optional backend pulled into the core install.
- Isolated sdist install smoke: imports `0.1.0`; console entry point runs.
- `agilent-raw --help` and `python -m agilent_raw --help` both exit 0;
  `agilent-raw formats` lists the seven registered formats.
- `tests/test_packaging.py`: all checks pass.
- Full routine suite (`-m "not external and not slow"`): see the latest run
  recorded in `docs/RELEASE.md` §7; the tree is under parallel development and
  the failing set moves between runs. Remaining failures are not masked as
  passes.

### Release boundaries

- No remote push and no PyPI upload were performed from this worker.
- Public release, tagging and any redistribution of fixture data require
  separate maintainer review.
