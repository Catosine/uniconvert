# agilent-raw

`agilent-raw` reads Agilent MassHunter (`.d/AcqData`) and legacy ChemStation
(`.ms` / `.ch`) raw acquisitions and converts them to mzML, plain-text peak
lists (ms1/ms2/MGF/MSP/CSV) or ABF chromatogram channels. The core reader and
writer path depends only on NumPy; vendor-format backends and validation tools
are installed through optional extras.

This document is the packaging and release note for the distribution. It is
owned by the packaging/release worker together with `pyproject.toml`,
`MANIFEST.in` and `tests/test_packaging.py`.

## 1. Layout and supported environments

- Source layout: package lives under `src/agilent_raw`; setuptools discovers it
  via `[tool.setuptools.packages.find]`.
- Python floor: **>=3.10** (core legacy ChemStation self-built decoder, data
  model, text/mzML/ABF writers, CLI). Linux and macOS are the contract /
  static-check scope only; no Windows-only stdlib module is imported. macOS has
  no local runner execution evidence yet (see section 8 and `docs/MACOS_EXECUTION.md`).
- Runtime core dependency: `numpy>=1.26,<3`.
- Console script: `agilent-raw = agilent_raw.cli:main`; `python -m agilent_raw`
  works as the module entry point.

## 2. Optional extras

| Extra | Installs | Backend / purpose | Python boundary | Upstream license |
| --- | --- | --- | --- | --- |
| `masshunter` | `openaraw>=2.0`, plus `rainbow-api>=1.10` on 3.11+ | MassHunter `AcqData` acceleration wheel; rainbow fallback included for the generic install hint | openaraw: >=3.10; rainbow excluded on 3.10 by marker | Apache-2.0 (openaraw); LGPL-3.0-or-later (rainbow-api source code) |
| `rainbow` | `rainbow-api>=1.10` | rainbow-api MassHunter/auxiliary reader (import name `rainbow`) | **>=3.11** via environment marker; rainbow-api 1.10 itself declares `Requires-Python: >=3.11` | LGPL-3.0-or-later (rainbow-api source code) |
| `lzf` | `python-lzf` | LZF-compressed `MSProfile.bin` segments for the rainbow profile decoder | pairs with the `rainbow` extra | upstream `python-lzf` license |
| `validation` | `pymzml>=2.6`, `pyteomics>=5.0`, `pyabf>=2.3` | Independent reference parsers for round-trip validation only; not required by the core API | >=3.10 | MIT (pymzml, pyabf); Apache-2.0 (pyteomics) |
| `notebook` | `agilent-raw[validation]`, `jupyter>=1.0`, `nbconvert>=7.0`, `matplotlib>=3.6` | Runs/renders the checked-in `notebooks/quickstart.ipynb`; pulls the validation reference parsers and plotting | >=3.10 | Jupyter BSD stack; member licenses per `validation` row |
| `all` | aggregates `masshunter,rainbow,lzf,validation,notebook` | convenience install | markers inherited from members | per member |

Notes:

- Optional backends are imported lazily. Missing optional dependencies raise
  `DependencyError` at the point of use; `import agilent_raw` never requires
  them.
- The `rainbow` extra must not be resolved on Python 3.10: its marker
  `python_version >= '3.11'` keeps pip from selecting a wheel that declares a
  higher floor. The core legacy self-built path remains 3.10-compatible.
- `validation` is development/validation tooling, not a runtime dependency of
  the reader API.

## 3. What the built distribution contains

- Wheel: the `agilent_raw` Python package, the `agilent-raw` console script,
  and `LICENSE` / `NOTICE.md` in the wheel dist-info (`license-files`).
- sdist: package source, `pyproject.toml`, `MANIFEST.in`, documentation under
  `docs/`, the `notebooks/quickstart.ipynb` example, the test harness
  (`tests/*.py`, `tests/golden_manifest.json`) and `tests/fixtures/README.md`
  provenance note. The wheel does not carry tests or notebooks.

## 4. What is excluded from built artifacts

- `.research/` — local clones of upstream repositories, never packaged
  (`prune .research` in `MANIFEST.in`).
- `tests/data/` — downloaded external acquisitions; gitignored.
- Fixture binary payloads under `tests/fixtures/` (slices of the public rainbow
  corpus): gitignored locally, only `tests/fixtures/README.md` provenance is
  tracked, and every binary is stripped from sdist/wheel. The rainbow upstream
  *source code* is LGPL-3.0-or-later, but no separate license grant for the
  fixture *data* was found; data redistribution permission must not be
  inferred from the source license. See subsection 4.1 for the provenance audit
  and opt-in scheme.

### 4.1 Fixture data provenance audit (blocker B34)

**Audit result: no evidence of an explicit redistribution grant for the fixture
measurement data was found.** The fixture binaries are Agilent acquisitions
copied from the rainbow public test corpus; their data-license status is
unresolved. They must not be described as LGPL-licensed or as already
authorized.

Evidence checked (2026-12-17):

- Upstream license files are scoped to the library *Program*/source code:
  `COPYING` (GPLv3) and `COPYING.LESSER` (LGPL-3.0-or-later),
  https://github.com/evanyeyeye/rainbow/tree/main
- Upstream README "Contents" states `tests/` holds unit tests; it does not
  assign a license to the bundled sample acquisitions, and no separate
  data-license or third-party data grant statement was located under
  `tests/inputs`.
- Software copyleft does not, by itself, grant redistribution rights for
  bundled measurement data.

Packaging boundary in this tree:

- Built wheel and sdist **exclude** every fixture binary payload
  (`recursive-exclude tests/fixtures *`, README kept). No unresolved-data
  fixture leaves the repository through `dist/`.
- Downstream validation is **opt-in**: external acquisitions are located at
  runtime through environment variables (`AGILENT_RAW_SAMPLE_ROOT`,
  `AGILENT_RAW_SAMPLE_<NAME>`, `AGILENT_RAW_SAMPLE_CACHE`,
  `AGILENT_RAW_TEST_BUNDLE` per `tests/golden_manifest.json` and the CI
  large-corpus job); downloaded bundles land in gitignored `tests/data/`.
  No fixture URL, checksum or credential is committed to the packaging inputs.

History and rights status (B34, split):

- **Local history hygiene — completed.** The baseline fixture binaries were
  removed from the rewritten local history; the archive scan covers 449 history
  object paths with 0 forbidden fixture / derived-signal paths, and the
  sanitized Notebook carries no embedded real PNG. A fresh clean clone was
  retested: 928 passed / 0 failed / 19 skipped
  (`artifacts/verification/public_history_scan.json`,
  `logs/public_clean_clone_suite.log`).
- **Redistribution authorization — still open.** No written grant for the
  fixture measurement data was found, and remote/fork/mirror copies have not
  been checked (origin has not been pushed). This worker does not push or
  force-push.
- A public Alpha or stable release must not ship the unresolved-data fixtures
  until redistribution rights are confirmed or the fixtures are replaced by
  explicitly open, self-generated, or licensed samples.
- `logs/`, `.pytest_cache/`, `__pycache__/`, `*.egg-info/`, `build/`, `dist/`,
  `*.partial` files.
- No Agilent proprietary DLL, SDK, executable, or vendor binary blob is
  included anywhere in the repository or the distribution.

## 5. Reproducible build and smoke checks

Run from the repository root:

```bash
# 1. Build wheel and sdist into dist/
python -m pip install --upgrade build
python -m build

# 2. Isolated wheel install smoke (fresh venv; does not reuse editable install)
python -m venv .venv-smoke
.venv-smoke/bin/python -m pip install --upgrade pip
.venv-smoke/bin/python -m pip install dist/*.whl
.venv-smoke/bin/python -c "import agilent_raw; print(agilent_raw.__version__)"

# 3. Isolated sdist install smoke (second fresh venv)
python -m venv .venv-sdist
.venv-sdist/bin/python -m pip install dist/*.tar.gz
.venv-sdist/bin/python -c "import agilent_raw; print(agilent_raw.__version__)"

# 4. Console entry point smoke
.venv-smoke/bin/agilent-raw --help
.venv-smoke/bin/python -m agilent_raw --help

# 5. Packaging static checks
PYTHONPATH=src python -m pytest tests/test_packaging.py -q
```

Recorded local run (see section 7 for the captured results and environment).

## 6. Third-party notices

`NOTICE.md` records the provenance and license of every optional backend and
validation library, and the fixture corpus. Packaging must keep `NOTICE.md`
alongside `LICENSE` in every built artifact. Optional dependencies are used
through their public Python API; no upstream source is vendored into the MIT
source tree. Note the fixture-data caveat in `NOTICE.md`: the upstream source
code LGPL does not automatically grant redistribution rights for the fixture
data, and the binaries are excluded from built distributions for that reason.

## 7. Local verification evidence

Captured on the packaging worker's machine; commands are listed in section 5.
This is a development snapshot, not a published release.

- Environment: Linux x86_64, Python 3.12.11, pip 26.3.1, `build` 1.6.1,
  setuptools 84.2.1 (build isolation resolves its own backend).
- `python -m build`: succeeded; produced
  `dist/agilent_raw-0.1.0-py3-none-any.whl` and
  `dist/agilent_raw-0.1.0.tar.gz` with no deprecation warnings.
- Wheel install smoke: fresh `.venv-smoke`, `pip install dist/*.whl` resolved
  `agilent-raw 0.1.0` + `numpy 2.5.5` only (no optional backend pulled in);
  `import agilent_raw` reports version `0.1.0` from `site-packages`, not the
  editable source tree.
- sdist install smoke: fresh `.venv-sdist`, `pip install dist/*.tar.gz`
  imports `agilent_raw 0.1.0`; console entry point runs.
- Console entry point: `agilent-raw --help` exits 0;
  `python -m agilent_raw --help` exits 0; `agilent-raw formats` lists the seven
  registered formats (`mzml`, `ms1`, `ms2`, `mgf`, `msp`, `csv`, `abf`).
- `tests/test_packaging.py`: 21 passed (static packaging/metadata/manifest
  checks; does not build artifacts itself).
- sdist/wheel contents check: wheel contains the `agilent_raw` package, the
  `agilent-raw` console script and `LICENSE` / `NOTICE.md` under
  `dist-info/licenses/`; sdist adds docs, the quickstart notebook, tests and
  the fixture provenance README. No `.research/`, `artifacts/`, `benchmarks/`,
  `tests/data/`, fixture binary payload, cache or generated egg-info metadata
  appears in either artifact.
- Full-suite counts are environment-specific; the two recorded runs are:
  development checkout with local fixtures — **942 passed / 0 failed / 5
  skipped** (`logs/acceptance_full_suite_20261217.log`); clean public clone —
  **928 passed / 0 failed / 19 skipped**
  (`logs/public_clean_clone_suite.log`). Earlier parallel-development
  snapshots that recorded failing rows are historical trace only and must not
  be read as the current result. Current open rows, owners and evidence are in
  `docs/BLOCKERS.md` and `docs/CEO_ACCEPTANCE.md`.

## 8. Release status and boundaries

- Version `0.1.0` (**Alpha development snapshot**). This is not a stable or
  published release: no tag, GitHub release, or PyPI upload exists. The
  unresolved fixture-data authorization and unchecked remote/fork/mirror
  copies (the open half of B34) independently block any claim of a
  redistributable stable release; the local history-hygiene half of B34 is
  already closed on the evidence listed in section 4.1.
- Suite status: the recorded development-checkout run is **942 passed / 0
  failed / 5 skipped**, and the clean public clone is **928 passed / 0 failed /
  19 skipped**; environment labels are in section 7. Open decoder, writer,
  red-team, benchmark and legal rows are tracked in `docs/BLOCKERS.md` with
  owners and evidence; plain gaps are not masked as `xfail`. Packaging-owned
  checks (`tests/test_packaging.py`) pass; other modules belong to their
  respective workers and are not claimed fixed here.
- Packaging boundary verified locally: wheel and sdist build and install in
  isolated environments, the console and module entry points run, and optional
  backends stay out of the core install.
- No remote push and no PyPI upload have been performed or configured from
  this worker. Publishing, tagging and GitHub release are separate maintainer
  decisions.
- Version in `pyproject.toml` must stay in sync with
  `src/agilent_raw/__init__.py` `__version__` at release time.
