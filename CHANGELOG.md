# Changelog

## [Unreleased] — 0.1.0 Alpha development snapshot (2026-12-17)

**Status:** Alpha development snapshot, not a stable release. Tested code HEAD:
`5e3dff31146e2277a5dd2c5f6418d097f79f3c5a`; final acceptance-log commit:
`737e0ded0531eb2a90d524ad69eead8012d57392`. Suite counts belong to two different
environments and must not be mixed:

- **Development checkout (local fixtures present): 942 passed / 0 failed / 5
  skipped / 0 xfailed / 0 xpassed**; evidence `logs/acceptance_full_suite_20261217.log`.
- **Clean public clone after history rewrite: 928 passed / 0 failed / 19
  skipped**; evidence `logs/public_clean_clone_suite.log` and
  `artifacts/verification/public_history_scan.json`.

Canonical per-environment detail is in `docs/CEO_ACCEPTANCE.md`.

### Added

- Pure Python/NumPy ChemStation legacy MS reader; MassHunter AcqData adapter
  with optional OpenARaw and working rainbow fallback.
- Directory and standalone `.ch`/`.uv` auxiliary-channel reading, including
  exact target-channel selection and DAD-only AcqData routing.
- mzML, MS1, MS2, MGF, MSP and CSV writers; independent pyteomics/pymzML
  readback evidence, native empty-scan preservation and MS-level boundaries.
- ABF1 chromatogram/TIC export with strict uniform-grid validation and explicit
  `resample=True` interpolation. Both modes disclose signed-int16 quantization
  as lossy/non-raw; sidecars carry grid, scaling, clipping and quantization data.
- Executable quickstart Notebook with offline synthetic fallback and opt-in
  real-fixture download; committed outputs contain no embedded real PNG.
- `scripts/fetch_rainbow_fixtures.py`: pinned-commit, SHA-256-verified opt-in
  downloads into gitignored `tests/fixtures/`.
- Public archive guards preventing unresolved raw fixtures, derived signals and
  embedded real plots from entering the public tree.
- `scripts/run_acceptance.sh`: complete-suite temporary log, atomic stable-log
  placement, then independent report/log count verification.
- src-layout/setuptools packaging, console entry point, optional extras,
  Linux/macOS CI configuration and MIT/NOTICE files.

### Changed and fixed

- Preserved ChemStation descending-axis intensities by stable synchronized
  sorting, mixed Scan/SIM streams, per-source channel selection and silver's
  three native `-1` intensities.
- MassHunter centroid/profile selection no longer duplicates scans; corrupt
  native payloads raise classified errors rather than silently changing channel.
- **Default behavior change:** the MassHunter reader's `centroid` option now
  defaults to `True` (was `False`). When the option is omitted, the rainbow
  fallback prefers the centroid (`MSPeak.bin`) channel first, matching the
  rainbow delegate's own default. Callers that need the profile view must pass
  `centroid=False, hrms=True` explicitly; an explicit profile request is never
  served the centroid channel as a substitute. The OpenARaw backend does not
  consume `centroid` — its per-scan profile/centroid flag is derived from the
  backend `scan_mode` record. See `docs/OPENARAW_CENTROID_DEFAULT.md`.
- mzML writer validates public numeric schema, preserves legal empty scans,
  backfills counts on non-seekable streams and emits valid activation metadata.
- Convert classifies failures, closes readers, cleans partials, forwards run
  metadata to text writers and atomically pairs ABF sidecars with final names.
- Decode benchmarks record actual delegate backends and source bytes; invalid
  cold-cache runs have null timings; same-backend and cross-peak-basis ratios
  are not comparable; RSS provenance is explicit.
- Acceptance tests no longer require a permanent failure statement or compare
  current reports with the historical 785/1/9 snapshot.
- B01–B33, B35 and B37 are closed by integrated commits and ordinary passing
  tests; see `docs/BLOCKERS.md` for per-row commits and evidence.

### Verification

- Development-checkout default suite: **942 passed / 0 failed / 5 skipped / 0 xfailed / 0 xpassed** (`logs/acceptance_full_suite_20261217.log`). Clean public clone: **928 passed / 0 failed / 19 skipped** (`logs/public_clean_clone_suite.log`).
- Full real-sample extension with `AGILENT_RAW_SAMPLE_INCLUDE_ALL=1`:
  **15 passed / 0 failed / 0 skipped**, including green's four SIM/monitoring
  channels and 587,680 total records.
- Five-sample real-output evidence: 25 exports ok, 5 expected format boundaries,
  0 blocked, 0 findings.
- Seven-variant audit: 7/7 readers, 7/7 dual-reader mzML matches; MS1 6 matches
  plus one correct MS2 rejection; ABF 4 quantized matches plus 3 strict
  non-uniform rejections, 0 errors.
- Notebook implementation and independent acceptance: 14 passed.
- Benchmark groups: 57 passed, 1 intentional large-bundle skip, 0 xfail/xpass.
- Wheel/sdist build and isolated install/import/CLI smoke passed.

### Open release boundaries

- **B34 (split state):** Local history hygiene is done — the tree and rewritten
  history carry 0 unresolved fixture/derived-signal paths, the sanitized
  Notebook is restored, and the clean clone was retested (928 passed / 0 failed
  / 19 skipped). Still open: no written redistribution grant for the fixture
  measurement data, and remote/fork/mirror copies have not been checked
  (origin not pushed). Wheel/sdist exclusion alone is not closure; a
  redistributable stable release waits on the authorization or a licensed /
  self-generated replacement sample.
- **B36:** no real macOS runner/job evidence. The CI YAML matrix is not a pass.
- OpenARaw did not decode the available MassHunter variants; rainbow is the
  working fallback. Same-backend agreement is not independent instrument truth.
- No 100× or general speed-up claim, no cold-cache measurement and no msconvert
  comparison. ABF2 and spectrum-to-ABF conversion are unsupported.
