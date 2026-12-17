# Red-team report: mzML / text / ABF writers

Independent writer red-team review, kept separate from the implementer. The
reviewer owns only:

- `tests/test_redteam_writers.py` — independent regression suite;
- `docs/RED_TEAM_WRITERS.md` — this report;
- `scripts/verify_variant_evidence_redteam.py` — per-variant independent
  read-back evidence (does **not** modify `scripts/verify_amber_evidence.py`
  or `artifacts/verification/amber_evidence.json`).

No file under `src/agilent_raw/` was modified. Closed writer findings are
tracked in `docs/BLOCKERS.md`; the B33 convert sidecar gap described below is
fixed and covered by plain regression tests. No open writer gap is hidden
behind a skipped test.

## Environment

- Review date: 2026-12-17
- Python 3.12.11, NumPy 1.26.4, pytest 9.2.0, lxml 6.1.3
- Independent readers: **pyteomics 5.0.2** (`mzml`, `ms1`, `mgf`),
  **pymzML 2.6.1**, **pyabf 2.3.8**; source backend rainbow-api 1.10.0
- Suite result: **56 passed, 0 xfailed, 0 xpassed**
  (`python -m pytest tests/test_redteam_writers.py -q`)
- Suite log: `docs/evidence/redteam_writers_suite_20261217.log`
- Variant evidence: `artifacts/verification/redteam_variant_evidence.json`,
  per-variant payloads under `artifacts/verification/redteam_work/`

## Method

For every writer a round trip is built without reusing any writer formatting
helper. The source spectra/chromatograms are handed to the writer, the
on-disk file is re-parsed by an independent third-party reader, and the two
sides are compared record-by-record and point-by-point. Checked invariants:

- scan/channel count and acquisition order;
- retention time in **seconds** (`UO:0000010`), no minute/60 conversion;
- m/z and intensity arrays point-by-point;
- MS level, polarity (`MS:1000130`/`MS:1000129`), profile/centroid
  (`MS:1000128`/`MS:1000127`);
- precursor m/z and charge for MS2 (synthetic round-trip fixtures; no real-variant scan in the corpus carries a precursor);
- 32/64-bit float precision, zlib/none compression, little-endian layout;
- count backfill on `BytesIO` and path output; caller-owned stream lifecycle;
- loud rejection of NaN/Inf, negative m/z, length mismatch, non-1-D arrays;
- ABF spectrum-disguise rejection, grid/channel/non-finite/single-point guards,
  resample opt-in and sidecar provenance;
- dialect separation between MS1/MS2/MGF text writers.

## mzML writer — verified invariants

The following hold in the current implementation and are locked in as plain
regression tests:

- **RT unit:** scan start time emitted in seconds (`UO:0000010`); read back
  RT matches source within `1e-6 s`.
- **Polarity / representation:** positive/negative and profile/centroid CV
  terms are emitted on the spectrum and read back by both readers; the
  opposite term is absent.
- **Precision / compression / endianness:** 32-bit (`MS:1000521`) and
  64-bit (`MS:1000523`) float, zlib (`MS:1000574`) and none (`MS:1000576`),
  little-endian IEEE 754. A big-endian decode of the same bytes does not
  match the source arrays.
- **Count backfill:** the `spectrumList count` slot is rewritten with digits
  only; the neighboring `defaultDataProcessingRef` attribute is untouched,
  on both `BytesIO` and path output. An empty iterable writes a zero-count
  shell. A non-seekable sink reports the correct count.
- **Stream ownership:** a caller-owned binary stream is written to but never
  closed.
- **Guards:** mismatched array lengths, two-dimensional arrays, unsupported
  compression/precision, non-finite values and negative m/z are rejected with
  the classified error; duck-typed objects (bypassing the `Spectrum` model)
  reach the writer-level guard.
- **Combination term:** `scanList` carries `MS:1000795` (no combination).
- **MS2 precursor:** precursor m/z (`MS:1000744`) and charge
  (`MS:1000041`) survive both readers' read-back. This round-trip is
  exercised on synthetic fixtures only; the real-variant bundle contains no
  precursor-bearing MS/MS scan.

### Resolved red-team findings (kept as ordinary passing tests)

These gaps were recorded as xfail during the earlier pass; each fix has
landed and the marker has been removed. The tests remain as regression
coverage.

| ID | Earlier gap | Current regression |
|---|---|---|
| F1 | mzML writer did not reject NaN/Inf/negative m/z on duck-typed input | `test_mzml_rejects_nonfinite_and_negative_mz` |
| F2 | Non-seekable sink left the count slot at zero | `test_mzml_non_seekable_stream_reports_correct_count` |
| F3 | `scanList` lacked `MS:1000795` | `test_mzml_scan_list_carries_combination_term` |
| F4 | Empty spectrum emitted two empty binary arrays | `test_mzml_empty_spectrum_omits_binary_arrays` |
| F5 | MS2 wrote an empty `<activation/>` element | `test_mzml_ms2_activation_is_not_empty` |
| F6 | Strict ABF single-point trace leaked a numpy `ValueError` instead of `FormatError` | `test_abf_rejects_single_point_trace` |

### Open blockers — mzML (B32)

Two residual schema/contract issues are still open and are tracked in
`docs/BLOCKERS.md` B32:

1. **Empty / non-numeric array schema.** A 0-peak spectrum omits
   `binaryDataArrayList`. The two independent readers then diverge: pymzML
   returns empty arrays, while pyteomics omits the `m/z array` /
   `intensity array` keys from the record. Reproduced on `copper.D` scan 3
   (`defaultArrayLength=0`): the pyteomics record has no array key. The
   read-back contract for empty arrays should be explicit and covered by both
   readers; non-numeric array dtypes are not guarded at the writer boundary.
2. **MS2 activation CV semantics.** When no concrete dissociation method is
   supplied, the activation block emits the parent term `MS:1000044`
   ("dissociation method") with an empty value. A supplied concrete
   accession is still labeled the generic "dissociation method" name rather
   than its CV name (observed: `MS:1000422`/`MS:1000133` resolve to the same
   generic key in pyteomics). The installed pyteomics 5.0.2 and pymzML 2.6.1
   tolerate the block; a strict mzML validator has not been run. The fix
   should carry a concrete child accession (or omit the block with a
   documented flag) and must not crash an independent reader on edge
   activation input.

The mapping rule `precursor_activation_must` (`ms-mapping.xml`, scope
`/precursor/activation/cvParam/@accession`, MUST, `allowChildren=true` for
`MS:1000044`) accepts a child accession; emitting the parent node itself with
an empty value is not a named method.

## Text writers — verified invariants

- **MS1** (`write_ms1`) is read back through pyteomics `ms1`: m/z, intensity,
  `RTimeSec`, `Polarity`, `Representation` match source. MS2 scans are
  rejected; MS1 scans are rejected by the MS2 writer.
- **MGF** precursor m/z and charge, and RT in seconds, read back through
  pyteomics `mgf`.
- Non-finite values and negative m/z are rejected by both MS1 and MGF paths;
  a caller-owned text stream is not closed.
- Formatting precision (declared in `text.py`): m/z six decimals, intensity
  six significant digits (`{:.6g}`), RT six decimals. Variant read-back
  tolerances reflect that declared precision; they are not treated as
  lossless float round-trip.

## ABF writer — strict contract and resample opt-in

### Strict default (int16 quantized; lossy, not raw)

`resample=False` is the default: every channel must already share one uniform
grid, and no interpolation happens. Strict means *no resampling* only — traces
are still quantized to signed int16, so the export is lossy and not raw; the
sidecar marks `lossy=true`, `raw_intensities=false`.

Verified through pyabf:

- ABF1 magic (`b"ABF "`, fourth byte `0x20`; not ABF2); explicit little-endian
  struct formats; channel count, per-channel names and units; negative
  samples round-trip within int16 quantization.
- A spectrum payload (any `mz_array`-bearing object, including a duck-typed
  impostor) is rejected loudly as `UnsupportedFormatError`; ABF is never used
  as a lossless mass-spectrum container.
- Rejected with `FormatError`: empty input, mismatched channel lengths,
  non-finite intensities/times, single-point trace, more than 16 channels,
  non-uniform grid, channels on different grids, `sampling_rate` inconsistent
  with the derived grid.
- Native chromatograms are used when present; otherwise the writer derives a
  TIC from the spectra. In this fixture set every variant has zero native
  chromatograms, so ABF carries the derived TIC.

### Explicit resample (lossy linear interpolation)

`resample=False` is the default and rejects any non-uniform or mismatched
grid; no interpolation happens silently. `resample=True` is the explicit,
lossy opt-in. Verified:

- Target common grid from `num_points` (linspace) and/or `sampling_rate`; the
  two must agree, otherwise `FormatError`. Neither given → `FormatError`;
  non-integer or boolean `num_points` → `FormatError`.
- Two channels on different source grids are interpolated onto the same common
  target grid and share the target point count.
- Interpolated values match `np.interp` on the target grid; pyabf read-back
  confirms channel count, data rate, sweep length and trace values.
- Non-finite source values are rejected even in resample mode; a spectrum
  impostor is still rejected.
- Direct-path sidecar (`<output>.json`) records `resampled`,
  `interpolation="linear"`, `lossy`, `raw_intensities`, target grid, and
  per-channel `source_points`, `source_start/end`, `source_dt_median`,
  `target_points`, `edge_hold`, `oversampled`,
  `max_abs_quantization_error`, `near_zero_rounding_count`. Both modes mark
  `lossy=true`, `raw_intensities=false` (signed-int16 quantization); strict
  mode sets `interpolation=null` and keeps the source grid.
- Edge-hold (target extends beyond a channel's source span) and oversampling
  (target step smaller than source median dt) are flagged in the channel
  metadata rather than hidden.

### Closed — convert sidecar pairing (B33)

- **Sidecar pairs with the primary output under `convert()` (B33, closed).**
  The pipeline hands the writer the final `<abf>.json` path so the report and
  header comment name the delivered sidecar rather than a staged `.partial`
  name; a committed sidecar is rolled back if the ABF cannot be promoted,
  leaving no `.partial*` orphan. Current plain regressions:
  `test_convert_error_contract.py::test_abf_sidecar_receives_final_path_and_lands_beside_abf`,
  `test_abf_writer_failure_removes_committed_sidecar`,
  `test_abf_missing_staged_file_leaves_no_committed_sidecar`,
  `test_explicit_sidecar_option_is_passed_through`,
  `test_real_resample_sidecar_lands_next_to_final_abf`, and
  `test_notebook_acceptance.py::test_convert_resample_sidecar_lands_next_to_final_abf`.
  BLOCKERS B33 evidence: convert contract 16 passed, Notebook dual-mode 14
  passed, no `.partial*` orphan.
- **High-count derived TIC exceeds int16 quantization (ABF1 format limit).**
  `silver.D` (ICP-MS, TIC up to ~1.75e8) read back through pyabf stays within
  coarse int16 bins; near-zero/negative source samples (the three `-1`
  background values tracked under B14) round to zero. This is an ABF1
  container limitation, not writer corruption. The sidecar now discloses the
  loss per channel: `clipped_samples`, `max_abs_quantization_error` and
  `near_zero_rounding_count`.

## Per-variant independent read-back evidence

Source: `scripts/verify_variant_evidence_redteam.py`; report:
`artifacts/verification/redteam_variant_evidence.json`. Each variant is
assessed on its own; no amber result is extrapolated to the other fixtures,
and reader/decoder agreement is not claimed as vendor-instrument accuracy.

| Variant | Source | Scans / peaks | Level / polarity / representation | mzML pyteomics | mzML pymzML | MS1 (pyteomics) | ABF (pyabf) |
|---|---|---|---|---|---|---|---|
| amber | `tests/fixtures/amber.D` | 500 / 103 000 | MS1 / negative / profile | match | match | match | rejected_non_uniform (strict default) |
| copper | `tests/fixtures/copper.D` | 4 / 112 | MS1 / positive / centroid | match | match | match | rejected_non_uniform (strict default) |
| gold | `tests/fixtures/gold.D` | 3 / 112 | MS1 / positive / centroid | match | match | match | match (derived TIC) |
| orange | `tests/fixtures/orange.D` | — | — | reader error | reader error | reader error | reader error |
| cyan | `artifacts/samples/cyan.D` | 3 / 315 456 | MS1 / negative / profile | match | match | match | match (derived TIC) |
| magenta | `artifacts/samples/magenta.D` | 3 / 382 848 | MS1 / negative / profile | match | match | match | match (derived TIC) |
| silver | `artifacts/samples/silver.D` | 1 861 / 3 722 | level=2 (ICP-MS monitoring label) / positive / profile | match | match | rejected_ms2 (expected) | error: int16 quantization / `-1` background |

Aggregate: 7 variants, 6 source reads OK, 1 reader error; mzML dual-reader
match 6/6 readable variants; MS1 match 5, MS2 rejection 1; ABF match 3,
non-uniform strict rejection 2, quantization error 1.

- **orange.D** does not parse through the rainbow path:
  `TypeError: ChemStationMSReader.__init__() got an unexpected keyword
  argument 'backend'`. This is a reader/option integration defect, not a
  writer result; it is recorded as blocked and excluded from the MS
  read-back conclusions.
- **silver.D** is the only variant carrying a vendor `MSLevel=2` label, but
  it is an Agilent 8900 ICP-MS two-channel monitoring acquisition, not a
  fragmentation MS/MS run. Its adapter mapping reports `precursor_mz=None`
  and `precursor_charge=None` for all 1 861 scans, with no isolation window
  or collision-energy record, so no precursor fidelity or MS/MS support
  claim is made for silver. The mzML precursor round-trip check only runs
  where a source precursor is present; existing precursor round-trip evidence
  is synthetic-fixture based.
- **copper.D** scan 3 is a 0-peak scan; see B32.

## Amber evidence audit

`scripts/verify_amber_evidence.py` and `artifacts/verification/amber_evidence.json`
were reviewed, not modified. Recorded amber figures: 500 scans, 103 000
peaks; mzML read-back through **pyteomics only**;
`mzml_roundtrip_equals_source_for_every_point=true`; mzML SHA-256
`f848b57a…c7e186d`, 2 184 378 bytes, 500/500 scans and 103 000/103 000
peaks read back; Python 3.12.11.

Audit observations (why the amber result cannot be extrapolated):

1. mzML read-back uses pyteomics only; there is no pymzML second reader.
2. No MS1 text or ABF independent read-back is performed.
3. Checks cover m/z, intensity and RT but not MS level, polarity,
   profile/centroid representation, or precursor m/z/charge.
4. Only `MSScan.bin` is hashed; other `AcqData` payloads are not pinned.
5. Writer/reader/dependency versions and writer options are not recorded in
   the report.

The amber script's own scope note already limits the claim to fixture
identity, adapter transparency and lossless mzML conversion; this red-team
review keeps that boundary.

## Reader / integration semantics recorded for the writer contract

- `open_raw(path, **options)` passes options through to the reader
  constructor. The ChemStation MS reader does not accept a `backend` keyword
  (orange defect above); the rainbow MassHunter reader does.
- The auxiliary reader is `AgilentChromatographyReader`; the backend is opened
  eagerly in the constructor, and after `close()` every read access raises.
  `include_unstated` defaults to `False`.
- `convert()` writes atomically through a `.partial` file and `os.replace`;
  overwrite requires `writer_options={"overwrite": True}`. The ABF sidecar is
  committed beside the final ABF and rolled back on promotion failure (B33,
  closed; see `test_convert_error_contract.py`).

## Dependency license evidence

Validation-only readers are not core runtime dependencies.

- **pymzML 2.6.1 — MIT.** Local installed metadata
  (`pymzml-2.6.1.dist-info/METADATA`): `License: The MIT license` with the
  OSI Approved MIT classifier; bundled `LICENSE.txt` begins
  `The MIT License (MIT) Copyright (c) 2019 pymzML`. `NOTICE.md` lists pymzML
  as MIT (current upstream, validation only); `README.md`,
  `docs/CEO_ACCEPTANCE.md` and `docs/DOCUMENTATION_AUDIT.md` agree. No GPL
  remnant for pymzML was found in the current tree.
- Historical timeline (upstream, for context): MIT ≥ 2.4.4; GPL-3.0 for
  `[2.0.0, 2.4.4)`; LGPL-3.0 for `[0.7.4, 2.0.0)`. An older NOTICE draft
  that labeled pymzML GPL v3 reflected the superseded version and must not be
  carried forward.
- pyteomics 5.0.2 — Apache-2.0; pyabf 2.3.8 — MIT; NumPy 1.26.4 —
  BSD-3-Clause; lxml 6.1.3 — BSD-3-Clause.

## Regression commands

```
python -m pytest tests/test_redteam_writers.py -q
python scripts/verify_variant_evidence_redteam.py
```

First command: 56 passed, 0 xfailed, 0 xpassed. Second command refreshes
`artifacts/verification/redteam_variant_evidence.json` and the per-variant
payloads under `redteam_work/`.

## Limits and unknowns

- No strict mzML schema/CV validator (e.g. psims) is installed; B32 activation
  and empty-array findings are based on reader behavior and the local
  `mzML1.1.1.xsd` / `ms-mapping.xml` / `psi-ms.obo` references.
- ABF1 int16 quantization is lossy for high-count traces; per-channel
  `clipped_samples`, `max_abs_quantization_error` and
  `near_zero_rounding_count` are recorded in the sidecar (B33 follow-up
  closed).
- Vendor-instrument scientific accuracy is out of scope for this writer
  review; decoder/writer/reader agreement does not establish measurement
  correctness.
