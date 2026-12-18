# Release notes — `gcms-freeze-20261218`

**Status:** 0.1.0 Alpha engineering freeze, not a stable release, not a PyPI
release, and not yet a GitHub Release. The annotated tag is local until the
repository owner authenticates and the remote history is checked.

## Freeze identity

- Product and test baseline: `1aded19bf0797df36edd1284adf19b532b320f5e`.
- Freeze tag: `gcms-freeze-20261218` (an engineering-freeze name, deliberately
  not a semantic package-version bump).
- Distribution metadata remains `agilent-raw` / `0.1.0`; no decoder, writer,
  packaging-version or public API behavior is changed by the freeze commit.
- The freeze adds this release note, the reproducible GC/MS validation entry
  point `scripts/verify_gcms_user_samples.py`, and the slow-rate pyabf
  compatibility note in `docs/ABF.md`.
- Historical OKR/Moonshot and CI drafts left in the working tree by an old,
  unresponsive coordinator are deliberately excluded. They refer to superseded
  HEADs and are not release evidence.

## What is newly evidenced

Ten user-supplied GC/MS acquisitions (1, 2, 5, 10 and 20 ppb, two replicates
per level) were read through both the self-built ChemStation `data.ms` decoder
and the MassHunter/OpenARaw path. Every bundle includes a vendor-exported
`tic_front.csv`, enabling an independent RT/TIC comparison instead of a
writer/readback-only claim.

- 4,486 MS1 spectra per acquisition; **44,860 spectra** in total.
- **2,833,007 peaks per backend**; zero MS2 spectra in this data set.
- Vendor RT text versus decoded RT: maximum absolute difference
  **0.000200000000177 s**.
- Worst single-acquisition TIC absolute difference: **755 counts** through
  ChemStation and **2.6116180419921875 counts** through OpenARaw.
- Minimum TIC correlation: **0.9999999982727573** (ChemStation) and
  **0.9999999999929167** (OpenARaw).
- The two representations have equal spectrum/peak counts but are not claimed
  bit-identical: maximum pairwise m/z difference 0.05001220703127274 and
  intensity difference 501.5.
- Protected source files, AcqData binaries, XSD and vendor CSV have identical
  SHA-256 values before and after validation; `source_unchanged=true`.

Three representative conversions cover `1ppb-1.D` through both readers and
`20ppb-2.D` through OpenARaw:

| Output | Independent acceptance |
| --- | --- |
| mzML | pyteomics readback; spectrum/peak counts match and m/z/intensity array maximum differences are 0 in all three cases |
| MS1 / MGF / MSP | Independent parsers; ChemStation numeric differences are 0; OpenARaw text rounding is explicitly measured (m/z ≤ 4.931640660288394e-7, intensity ≤ 0.5 or 4.875) |
| CSV | Standard-library parser; peak rows match, with the declared text rounding and RT difference about 2.27e-13 s |
| MS2 | Correctly rejected for all three MS1-only inputs; no `.ms2` output left behind |
| strict ABF | Correctly rejected for the non-uniform source TIC grid; no strict ABF output left behind |
| resampled ABF1 | Explicit `resample=True`, 4,486 target points, int16 quantization and sidecar; pyabf independent intensity readback plus numerical error/correlation assertions |

The three resampled ABF1 files have correlations **> 0.99999993** to their
expected native/derived TIC, maximum absolute errors of **156–159 counts**, and
sidecar-declared maximum quantization errors of about **152.5 counts**. ABF1 is
lossy in both strict and resampled modes; it is not a raw-intensity container.

### pyabf slow-rate compatibility boundary

pyabf 2.3.8 exposes convenience `dataRate` / `sweepX` values using an integer-Hz
rate. At the real GC/MS rate of approximately 3.4459 Hz, `sweepX` is rounded to
3 Hz. Comparing against that rounded axis produces a spurious near-zero
correlation. The validation therefore uses the ABF1 float
`fADCSampleInterval` at byte offset 122 for exact timing while using pyabf for
independent channel/intensity readback. This limitation is documented; input or
output data were not altered to hide it.

## Freeze verification

A detached clean worktree at the product/test baseline, with the external
corpus root and all four locally authorized opt-in fixture bundles mounted,
completed the full suite with **1498 passed / 0 failed / 0 errors / 5 skipped /
0 xfailed / 0 xpassed** in 451.47 s. The five skips are one explicitly
non-default large performance combination and four non-default green large-
sample cases; they are not counted as passes. JUnit and the raw log are
included in the external acceptance evidence.

A separate clean-worktree run without the four opt-in fixture bundles completed
with **1374 passed / 0 failed / 118 skipped** in 114.42 s. That stratified run
is recorded for transparency but is not substituted for the full real-fixture
result above. The freeze commit changes no file under `src/` or `tests/`, and
does not change `pyproject.toml`, so the baseline test evidence applies to the
same product and test code addressed by the tag.

The repository version of the GC/MS script was then executed end to end. It
completed with exit code 0 and `status=passed`; its JSON is byte-identical to
the previously reviewed scientific result (SHA-256
`b81fd15be5f7df59aca5fe84a2a5a7110c71c6b50403a0973e97bdb7f9526f93`).
The original ten acquisitions were not modified.

Wall-clock durations in these logs are environmental test durations, not
performance benchmarks. No 100×, cold-cache, msconvert or general speed-up
claim is made.

## Reproduce

The GC/MS script requires the optional MassHunter/OpenARaw backend and the
`validation` extras. The ten bundles must use the documented names and contain
both reader payloads plus `tic_front.csv`; raw acquisitions are not committed.

```bash
PYTHONPATH=src python scripts/verify_gcms_user_samples.py \
  --sample-root /path/to/user_gcms/D \
  --output-dir /tmp/gcms-outputs \
  --report /tmp/gcms-validation.json \
  --source-head "$(git rev-parse HEAD)"
```

Full project regression, with locally authorized opt-in fixtures installed as
described in `tests/fixtures/README.md` and an external corpus root:

```bash
PYTHONPATH=src AGILENT_RAW_SAMPLE_ROOT=/path/to/external/samples \
  python -m pytest tests/ -q
```

## Explicit non-claims and release blockers

- This data set is MS1-only. It does not validate fragmentation MS/MS,
  precursor/isolation semantics, UV, FLD or FID.
- Ten compatible bundles do not establish arbitrary Agilent GC/MS or arbitrary
  `.D` layout support.
- Linux x86_64 / Python 3.12.11 is the execution platform for this freeze.
  macOS and GitHub Actions have no new execution evidence.
- No official pCLAMP/ClampFit or `abffio.dll` validation was performed.
- Measurement data and the uploaded user samples are not added to Git.
- Unresolved fixture-data redistribution rights remain a public stable-release
  blocker; the engineering freeze does not authorize redistribution.
- GitHub authentication, remote fetch/push, Actions execution and GitHub
  Release creation are pending owner authorization. Before any push, fetch and
  compare remote refs; do not force-push or overwrite an unseen branch.

## Local publishing checklist (after authorization)

1. Authenticate with a repository-scoped credential; never paste tokens into
   release notes, Git history, logs or chat.
2. `git fetch origin` and inspect `main` plus the tag namespace for conflicts.
3. Push `main` and `gcms-freeze-20261218` only after the remote comparison is
   reviewed.
4. Create a **prerelease** using this document as notes; attach only artifacts
   whose SHA-256 and isolated-install checks are recorded in the external CEO
   acceptance report.
5. Trigger and review Linux/macOS CI. YAML configuration alone is not platform
   acceptance.
