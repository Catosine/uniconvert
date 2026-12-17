# Continuous integration

CI configuration lives in `.github/workflows/ci.yml`. It covers the platforms
and Python versions declared in `INTERFACE_CONTRACT.md` (Python 3.10+, Linux
and macOS).

## Routine matrix

The `test` job runs on every push to `main` and every pull request, with a
fail-fast-disabled matrix:

| Runner            | Python versions       |
| ----------------- | --------------------- |
| `ubuntu-latest`   | 3.10, 3.12, 3.13      |
| `macos-latest`    | 3.10, 3.12, 3.13      |

`macos-latest` is a real matrix entry that feeds `runs-on: ${{ matrix.os }}`;
it is not described only in documentation.

## Routine pipeline steps

Each matrix entry runs, in order:

1. **Install build and test tooling** — `pip install pytest pyyaml psutil
   build`; `psutil` backs the platform compatibility checks, `pyyaml` backs
   the workflow static checks. Project runtime dependencies are installed
   with the package itself.
2. **Editable install** — `pip install -e .` against the `src/` layout.
3. **pytest** — `pytest tests/ -m "not external and not slow"`: the suite
   runs with only checked-in fixtures; tests marked `external` or `slow`
   (large external datasets) are deselected here and run only in the manual
   corpus job. The workflow static checks in
   `tests/test_ci_workflow.py` are part of this run.
4. **Build** — `python -m build` produces the wheel and sdist under `dist/`.
5. **Wheel install smoke** — a fresh virtual environment installs
   `dist/*.whl` (not the editable install) and imports `agilent_raw`, so a
   broken packaged wheel cannot be masked by the development environment.
6. **CLI smoke** — invokes the shipped entry point (`python -m agilent_raw
   --help`, falling back to the `agilent-raw` console script) inside the wheel
   smoke environment; the step fails loudly if no entry works.

Routine CI downloads no vendor sample and references no repository secrets.

## Real Agilent fixtures on Linux and macOS

`.github/workflows/real-fixtures.yml` adds a separate `real-fixtures` matrix for
`ubuntu-latest` and `macos-latest` on Python 3.12. It runs on push, pull request
and manual dispatch, and requires no repository secrets. Each runner:

1. installs the portable `rainbow`, `lzf` and independent `validation` extras,
   and explicitly verifies the `lzf` codec imports before decoding;
2. runs `scripts/download_public_samples.py --fixtures amber orange copper gold`,
   which retrieves a pinned upstream revision and verifies every extracted file
   against its expected SHA-256;
3. hard-asserts the amber profile channel (`MSProfile.bin`), 500 scans and
   103000 peaks, then executes real MassHunter/ChemStation decoding,
   registry/integration, standalone-channel and independent mzML/text read-back
   tests with `-m "not external and not slow"`; and
4. adjudicates the tee'd pytest log with the F-01 skip guard, and uploads the
   actual pytest log and audit evidence with `actions/upload-artifact`, even on
   failure.

The fixture-only Linux rehearsal (runner provisions only the four public
bundles; unsupplied external corpus cases are deselected by the marker)
completed with **54 passed / 4 skipped / 6 deselected**; the four skips are the
explicitly opt-in large `green.D` cases. The verbatim output is retained in
`logs/real_fixture_ci_rehearsal.log`. This is local Linux rehearsal evidence
only, **not evidence that a hosted macOS runner has executed**.
B36 closes only when the corresponding GitHub Actions macOS job has run and its
uploaded log has been inspected.

## Optional large-corpus validation

The `large-corpus` job validates against a real acquisition bundle. It is
**manual only**:

- It triggers solely via `workflow_dispatch` (GitHub Actions → *Run workflow*);
  it never runs on push or pull request.
- Both the bundle URL and its SHA-256 checksum are required at run time
  from repository secrets (`CORPUS_FIXTURE_URL`, `CORPUS_FIXTURE_SHA256`); the
  on-disk bundle directory comes from a repository variable
  (`CORPUS_FIXTURE_DIR`). An empty URL or checksum fails before download, and
  the downloaded bundle is checksum-verified unconditionally before any test
  runs. No URL, token, or checksum is committed to the workflow file.
- Downloaded fixtures land under `tests/data/`, which is gitignored; the job
  runs the full suite (including `external`/`slow` tests) with
  `REQUIRE_CORPUS=1` so a missing fixture fails instead of silently skipping.

If a private fixture source requires credentials, configure them in the
repository's Secrets and variables settings. Never commit tokens, private
keys, or authenticated URLs to the workflow or tests.

## Static verification boundary

This repository's local development environment cannot start a macOS runner,
so macOS coverage is verified **statically** here, not by executing the macOS
job:

- `tests/test_ci_workflow.py` parses `ci.yml` with PyYAML and asserts the
  operating-system matrix contains both `ubuntu-latest` and `macos-latest`,
  the Python matrix contains exactly 3.10 / 3.12 / 3.13, the required
  install/test/build/wheel/CLI steps are present, and no credentials or
  fixture downloads leak into routine CI.
- Actual cross-platform execution (including the macOS runners) happens on
  GitHub Actions when the workflow runs.

Run the static checks locally without a CI runner:

```bash
python -m pytest tests/test_ci_workflow.py -q
```

To reproduce the wheel smoke locally:

```bash
python -m pip install build
python -m build
python -m venv .venv-smoke
.venv-smoke/bin/python -m pip install dist/*.whl
.venv-smoke/bin/python -c "import agilent_raw"
```

## Assumptions

- Packaging follows PEP 517 via the repository `pyproject.toml` (`src/`
  layout); the editable install and `python -m build` rely on that backend.
- The CLI is exposed as `python -m agilent_raw`; a packaged console script
  `agilent-raw` is accepted as a fallback. If the integrator registers a
  different entry point, update the CLI smoke step and this section together.
