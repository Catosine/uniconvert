# Red-team report: auxiliary UV/CH/FLD/FID reader

Independent attack review of the Agilent auxiliary chromatogram reader
(`src/agilent_raw/readers/auxiliary.py`). The reviewer is separated from the
implementer: this report and the regression suite
(`tests/test_redteam_auxiliary.py`) are the only owned deliverables; no
implementation file under `src/` was modified.

## Environment

- Python 3.12, NumPy 1.26.4, pytest 9.2.0
- Backend: `rainbow-api` 1.10.0
- Review date: 2026-12-17
- Reader under test: `AgilentChromatographyReader` (alias
  `AuxiliaryAgilentReader`), registered as reader key `auxiliary`.

## Corpus

Sample root: `/tmp/agilent-rainbow-verify/tests/inputs` (override with
`AGILENT_RAW_SAMPLE_ROOT`). The checked-in repo copy lives under
`tests/fixtures/orange.D`.

| Bundle | Detectors (rainbow native) | Files | Status vs. reader |
| --- | --- | --- | --- |
| `brown.D` | UV (DAD cube + 5 fixed-wavelength `.ch`) | `dad1.uv` (1344 × 211); 5 × `dad1?.ch` (1351 × 1) | Passes: 216 traces, point-by-point match |
| `pink.D` | UV (DAD cube + 6 fixed-wavelength `.ch`) | `DAD1.uv` (9000 × 106); 6 × `DAD1?.ch` (9000 × 1) | Passes: 112 traces, point-by-point match |
| `orange.D` | ELSD + MS | `ADC1A.CH` (1787 × 1, y-label `''`); `MSD1.MS` (469 × 851) | **G1: crashes on the ELSD channel** |
| `yellow.D` (public, large) | FID + MS + SIM-MS | `FID1A.ch` (10197 × 1, y-label `''`, pA); `data.ms` (1307 × 199); `dataSim.ms` (1309 × 2) | **G1: crashes on the FID channel** |

## Findings

### G1 (blocking regression) — non-optical channels with an empty y-label crash with a bare `ValueError`

**Symptom.** Opening `orange.D` or `yellow.D` through the auxiliary reader
raises, while iterating chromatograms:

```
ValueError: could not convert string to float: ''
```

The exception is a built-in `ValueError`, not an `AgilentRawError` subclass,
and it aborts the whole bundle: remaining channels (and the MS-skip logic) are
not reached.

**Root cause.** `rainbow` resolves the y-axis label per channel. For a channel
with no wavelength — FID, ELSD, CAD, RID, or a bare analog input — it returns
a string array `np.array([''])` rather than a numeric axis
(`rainbow/agilent/chemstation.py`, `_ylabel_array`; documented in the chemstation
API reference, see evidence URLs below). The reader unconditionally coerces the
y-label axis to `float64`:

```python
# src/agilent_raw/readers/auxiliary.py:309
ylabels = np.atleast_1d(np.asarray(ylabels_raw, dtype=np.float64))
```

`np.asarray([''], dtype=np.float64)` raises `ValueError` before the channel is
classified, so the empty label is never treated as "no wavelength".

**Real reproductions** (tracebacks captured in
`docs/evidence/redteam_auxiliary_probe_20261217.log`):

- `orange.D/ADC1A.CH` — rainbow detector `ELSD`, signal `ADC1 CHANNEL A`,
  unit `mAU`, y-label `''`.
- `yellow.D/FID1A.ch` — rainbow detector `FID`, signal `Front Signal`,
  unit `pA`, y-label `''`.
- Repo fixture `tests/fixtures/orange.D/ADC1A.CH` — same ELSD trace.

**Expected contract (pinned by the regression tests).** A non-optical channel
has no wavelength: its empty/non-numeric label must be tolerated, the trace
emitted with `wavelength=None`, and the vendor detector label preserved in
`metadata`. A genuinely unreadable file may raise a classified
`FormatError`/`AgilentRawError`; a bare `ValueError` leaking outside the
exception hierarchy is not acceptable. The reader must not invent a
wavelength from the empty label.

**Regression tests** (currently failing, retained as evidence):

- `test_regression_non_numeric_empty_ylabel_channel_decodes` (injected fake)
- `test_repo_orange_fixture_elds_channel_regression` (checked-in ELSD fixture)
- `test_public_yellow_fid_channel_regression` (public FID bundle, `external`)

**Suggested fix direction (not implemented here).** Decode y-labels as
objects first; treat a missing/empty/non-numeric label as "no axis value" for
non-optical detectors, keep the numeric coercion only where a wavelength is
expected (UV), and wrap any residual parse failure in `FormatError`.

### O1 (observation) — mixed MS + auxiliary bundles are not routed to this reader

`open_raw`/`detect_reader` routes by container shape:

- `brown.D`, `pink.D` → `auxiliary` (no `.ms`, no `AcqData/`, `.ch` present).
- `orange.D` → `chemstation_ms` (`MSD1.MS` present before the `.ch` check).
- `yellow.D` → `masshunter_openaraw` (`AcqData/` directory present; it also
  carries `FID1.cd`/`FID1.cg` beside `FID1A.ch`).

Consequently the auxiliary channels in mixed bundles are not reachable through
`open_raw`; the red-team tests construct `AgilentChromatographyReader` directly
to isolate the reader contract. Whether the registry should expose auxiliary
channels alongside an MS reader is an integrator/registry decision outside this
reader's scope.

A loose standalone `.ch` file is **not** classified `auxiliary`: the auxiliary
reader decodes channels inside a `.d` bundle only, and neither the reader
constructor nor the rainbow backend opens a single channel outside a bundle.
The registry raises `UnsupportedFormatError` (an `AgilentRawError`) in the
routing layer before any reader is constructed; this is pinned by
`test_standalone_ch_file_rejected_at_routing_layer` and
`test_detect_standalone_ch_file_rejected_at_routing`.

### O2 (coverage limitation) — no real FLD bundle in the corpus

None of the available checked-in or public bundles carries an FLD channel. The
FLD Ex/Em contract is therefore pinned against the rainbow metadata key names
(`excitation_wavelength`, `emission_wavelength`) with an injected fake backend
(`test_fld_keeps_ex_em_in_metadata_and_leaves_scalar_wavelength_unset`). Real
FLD decoding — including OpenLab FLD signal strings and emission-labelled
ylabels — remains unverified until an FLD bundle is added to the corpus.

## Verified invariants (passing)

The following were checked against the independent rainbow reader and/or
injected fakes; all pass in `tests/test_redteam_auxiliary.py` (30 passed,
3 failed on G1 at review time).

| Invariant | Test |
| --- | --- |
| Reader is a concrete `RawReader` subclass; abstract methods implemented | `test_reader_concrete_raw_reader_subclass` |
| Legacy alias `AuxiliaryAgilentReader` is identical to the main class | `test_backwards_compatible_alias_is_identical` |
| `RunMetadata` fields: source, format name, instrument, acquisition time, detectors, evidence URLs; `scan_count` unset for auxiliary runs | `test_run_metadata_contract_fields` |
| Context manager opens and closes; `__enter__` returns self | `test_context_manager_opens_and_closes` |
| Reads after close raise `FormatError` (`metadata`, spectra, chromatograms) | `test_reads_after_close_fail_loudly` |
| `close()` is idempotent | `test_close_is_idempotent` |
| Backend failure surfaces eagerly in the constructor, not at iteration | `test_backend_is_opened_eagerly_in_constructor` |
| Auxiliary reader never yields spectra; `__iter__` aliases `iter_spectra`; no m/z array is fabricated for UV/FLD/FID traces | `test_iter_spectra_empty_and_iterable_alias_emit_no_spectrum` |
| UV single channel: minutes → seconds (×60), float64, intensity and unit/signal metadata preserved | `test_uv_single_channel_times_in_seconds_and_intensities_match_native` |
| DAD cube: one trace per wavelength, column order preserved, wavelengths and per-column intensities match | `test_uv_cube_emits_one_chromatogram_per_wavelength_in_order` |
| FLD: Ex/Em kept in metadata; scalar `wavelength` left unset | `test_fld_keeps_ex_em_in_metadata_and_leaves_scalar_wavelength_unset` |
| FID maps to `FID`, no wavelength | `test_fid_channel_maps_to_fid_without_wavelength` |
| CAD/ELSD/RID map to `other`, vendor label preserved in metadata | `test_non_specific_detectors_map_to_other_with_label_preserved` |
| Detector allowlist is case-insensitive; lowercase vendor labels normalize | `test_detector_allowlist_is_case_insensitive` |
| Unstated (`None`) detector skipped by default; `include_unstated=True` emits an `other` trace with `detector=None` | `test_unstated_detector_skipped_by_default_and_included_on_opt_in` |
| MS datafiles are skipped; auxiliary channels still emitted | `test_ms_datafiles_are_skipped_auxiliary_channels_are_not` |
| Missing `rainbow-api` raises `DependencyError` (also an `ImportError`), eager at construction, with install hint and PyPI URL | `test_missing_backend_raises_classified_dependency_error` |
| Non-directory path raises `UnsupportedFormatError` | `test_non_directory_path_raises_unsupported_format` |
| Non-finite (NaN/Inf) signal rejected by the model | `test_non_finite_signal_is_rejected` |
| Time/row length mismatch rejected | `test_time_row_length_mismatch_is_rejected` |
| Y-label/column mismatch rejected | `test_yaxis_column_mismatch_is_rejected` |
| Non-1D retention-time axis rejected | `test_retention_time_axis_must_be_one_dimensional` |
| Backend exception wrapped as `FormatError` | `test_backend_decode_failure_is_wrapped_as_format_error` |
| Backend returning no data directory raises `FormatError` | `test_backend_returning_no_datadir_is_format_error` |
| Missing `datafiles` attribute yields an empty iterator, not an error | `test_datafiles_missing_attribute_yields_empty_iterator_not_error` |
| `brown.D`: every native auxiliary file/column matches rainbow natively — times exact (minutes×60), intensities within 1e-12, float64, finite, UV wavelengths match | `test_brown_d_matches_rainbow_native` |
| `pink.D`: same point-by-point agreement | `test_pink_d_matches_rainbow_native` |

### Point-by-point agreement summary

From `docs/evidence/redteam_auxiliary_probe_20261217.log`:

- `brown.D`: 6 native auxiliary files, 216 reader traces, 216 channels checked,
  zero mismatches.
- `pink.D`: 7 native auxiliary files, 112 reader traces, 112 channels checked,
  zero mismatches.
- `orange.D`: 1 ELSD auxiliary + 1 MS; reader crashes on the ELSD channel
  (G1).
- `yellow.D`: 1 FID auxiliary + 2 MS; reader crashes on the FID channel (G1).

Time-axis note: in `brown.D` the fixed-wavelength `.ch` files carry 1351
points while the DAD cube carries 1344; each trace keeps its own native axis,
as rainbow reports it.

## Evidence

- `docs/evidence/redteam_auxiliary_probe_20261217.log` — independent probe
  comparing reader output to rainbow native for all four bundles, including
  the G1 tracebacks.
- `docs/evidence/redteam_auxiliary_suite_20261217.log` — verbose pytest run of
  the regression suite: `3 failed, 30 passed` (the 3 failures are G1).

## Reproduction

```bash
cd agilent-raw
# Full auxiliary red-team suite (skips absent/large samples)
python3 -m pytest tests/test_redteam_auxiliary.py -v

# Implementer auxiliary unit tests, kept separate
python3 -m pytest tests/test_auxiliary.py -q
```

Sample bundles resolve against `/tmp/agilent-rainbow-verify/tests/inputs` by
default; set `AGILENT_RAW_SAMPLE_ROOT` to override. The `yellow.D` test is
marked `external` and `real`; missing samples or a missing backend skip
cleanly rather than synthesizing data.

## Evidence URLs (binary/API behavior)

- rainbow-api on PyPI: https://pypi.org/project/rainbow-api/
- DataFile: https://rainbow-api.readthedocs.io/en/latest/api/rainbow.datafile.DataFile.html
- DataDirectory: https://rainbow-api.readthedocs.io/en/latest/api/rainbow.datadirectory.DataDirectory.html
- ChemStation `.ch` detector/y-label resolution: https://rainbow-api.readthedocs.io/en/latest/api/rainbow.agilent.chemstation.html
- rainbow source: https://github.com/evanyeyeye/rainbow
