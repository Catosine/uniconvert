# Red-team report: ABF resample and convert sidecar pairing

Independent second red-team review, kept separate from the implementer. The
reviewer owns only:

- `tests/test_resample_scientific.py` — independent regression suite;
- `docs/RESAMPLE_SCIENTIFIC.md` — this report;
- `docs/evidence/redteam_resample_scientific_suite_20261217.log` — suite log.

No file under `src/agilent_raw/`, `notebooks/`, or any other test file was
modified. The remote repository was not touched.

## Environment

- Review date: 2026-12-17
- Python 3.12.11, NumPy 1.26.4, pytest 9.2.0, pyabf 2.3.8
- Suite result: **43 passed, 0 xfailed** — ordinary regressions, no skipped
  or xfail marker. Re-runnable:
  `python -m pytest tests/test_resample_scientific.py -q`
- B33 (convert sidecar pairing/provenance) is closed by the pipeline fix;
  see "B33 closure" below.

## Method

Synthetic chromatograms are built in memory; the convert pipeline is exercised
through the registry/loader seams with a `_FakeReader` double (same approach
as `tests/test_convert_error_contract.py`), so no vendor backend or checked-in
fixture is required. On-disk ABF bytes are decoded independently from the
multiplexed int16 layout, and pyabf is used as the third-party reader for the
readback bounds checks. The writer's own report helper is not reused to
decide pass/fail; target values are recomputed with `numpy.interp`.

## Verification matrix

| # | Attack invariant | Status | Test |
|---|---|---|---|
| 1 | Strict default rejects a non-uniform grid | Pass | `test_strict_rejects_non_uniform_grid` |
| 2 | Strict default rejects channels on different grids | Pass | `test_strict_rejects_two_channels_on_different_grids` |
| 3 | Strict default rejects a shifted same-length grid | Pass | `test_strict_rejects_shifted_same_length_grid` |
| 4 | Strict default rejects mismatched channel lengths | Pass | `test_strict_rejects_mismatched_channel_lengths` |
| 5 | Single-point trace rejected in both modes | Pass | `test_strict_rejects_single_point_trace` |
| 6 | Duplicated / descending times rejected in both modes | Pass | `test_rejects_duplicated_and_descending_times` |
| 7 | NaN / +Inf / -Inf in intensities or times rejected | Pass | `test_rejects_non_finite_values` |
| 8 | Strict sidecar marks raw; header comment marks raw | Pass | `test_strict_sidecar_marks_raw_and_header_comment_raw` |
| 9 | Explicit `resample=True` aligns different grids to one common target | Pass | `test_resample_aligns_different_grids_to_common_target` |
| 10 | Resampled values match an independent linear interpolation | Pass | `test_resample_values_match_independent_linear_interpolation` |
| 11 | Rate-only target grid covers the full source span | Pass | `test_resample_rate_only_grid_covers_full_span` |
| 12 | `sampling_rate` and `num_points` agree when both given | Pass | `test_resample_rate_and_points_agree` |
| 13 | Rate/point disagreement rejected | Pass | `test_resample_rate_and_points_disagree_rejected` |
| 14 | Target specification mandatory in resample mode | Pass | `test_resample_requires_target_specification` |
| 15 | Non-positive sampling rate rejected | Pass | `test_resample_rejects_non_positive_rate` |
| 16 | Non-integer / boolean / <2 `num_points` rejected | Pass | `test_resample_rejects_invalid_num_points` |
| 17 | Oversampling flag: target step smaller than source → true; decimation → false | Pass | `test_oversampling_flag_set_when_target_step_is_smaller` |
| 18 | Different channel spans: union span, per-channel `edge_hold` | Pass | `test_channels_on_different_spans_flag_edge_hold` |
| 19 | Extreme positive/negative intensities clipped and counted | Pass | `test_extreme_intensities_are_clipped_and_recorded` |
| 20 | All-zero channel needs no clipping | Pass | `test_all_zero_channel_needs_no_clipping` |
| 21 | Resample header: ABF1 magic, lossy/non-raw marker, sidecar name | Pass | `test_resample_header_carries_lossy_marker_and_sidecar_name` |
| 22 | Convert success: final ABF and sidecar JSON paired, no partial leftovers | Pass | `test_convert_resample_pairs_final_abf_and_sidecar` |
| 23 | Convert strict success: paired output, raw marker | Pass | `test_convert_strict_pairs_final_abf_and_sidecar` |
| 24 | Convert FormatError: no destination, no staged main, no staged sidecar, reader closed | Pass | `test_convert_rejects_non_uniform_without_resample_and_leaves_no_orphans` |
| 25 | Main-commit failure after sidecar promotion: sidecar rolled back, no orphan | Pass | `test_convert_main_commit_failure_rolls_back_sidecar` |
| 26 | Writer mid-failure: staged main and staged sidecar cleaned, reader closed | Pass | `test_convert_writer_failure_cleans_staged_main_and_sidecar` |
| 27 | Derived TIC (no native chromatograms) pairs an ABF + sidecar | Pass | `test_convert_derived_tic_pairs_output_when_no_native_chromatogram` |
| 28 | Explicit `sidecar` writer option honored; default sidecar not duplicated | Pass | `test_convert_explicit_sidecar_option_is_honored` |
| 29 | pyabf strict roundtrip: deviation ≤ 3 int16 quantization steps | Pass | `test_pyabf_strict_roundtrip_error_is_bounded` |
| 30 | pyabf resample roundtrip: matches interpolation within bounds | Pass | `test_pyabf_resample_roundtrip_matches_interpolation_within_bounds` |
| 31 | pyabf reads a convert-produced ABF; finite traces, point count matches sidecar | Pass | `test_pyabf_reads_convert_produced_abf` |
| 32 | Promoted sidecar / header comment name the final sidecar file, not the staged partial | Pass | `test_convert_promoted_sidecar_names_final_file_not_staged_partial` |

## B33 closure: paired ABF + sidecar with final provenance names

**Status:** closed by the convert pipeline fix. Invariant 32 is an ordinary
regression with no xfail marker; the full suite for this review passes
plain (`python -m pytest tests/test_resample_scientific.py -q` → 43 passed).

### What the pipeline now guarantees

- `convert()` hands the ABF writer the **final** sidecar path
  (`<destination>.json`), so the report's `sidecar` field and the resample
  header comment name the file that actually sits beside the final ABF. No
  staged `.partial.json` name leaks into the promoted provenance record.
- Main ABF and sidecar commit as a pair. If the main promotion fails after
  the sidecar has been committed, the sidecar is rolled back
  (`_rollback_sidecar`); no orphan report survives a failed export.
- A writer mid-failure cleans the staged main file and staged sidecar, and the
  reader is closed.
- A caller-supplied explicit `sidecar=` path passes through untouched and is
  not duplicated by the default sidecar.

### Evidence

- 43 test items passed (32 invariants, parametrized cases expanded), 0
  xfailed; no `.partial*` leftover in any success or failure case exercised
  by the suite.
- The pre-fix orphan `.abf.<pid>.partial.json` files under
  `artifacts/verification/redteam_work/` have been purged; 0 remain.

## Scientific boundaries preserved

- Every ABF export is **lossy** by contract: `lossy: true`,
  `raw_intensities: false`, because traces are quantized to signed int16.
  Resampling additionally sets `interpolation: "linear"`; strict exports set
  `interpolation: null` and keep the source grid. Nothing is silently
  interpolated unless `resample=True` is explicit.
- Outside the source span, `numpy.interp` endpoint-holds; each such channel
  is flagged `edge_hold: true` with its source span recorded.
- A target step below the source median step is flagged `oversampled: true`.
- int16 clipping is counted per channel (`scaling.clipped_samples`); it is
  not hidden. All-zero peaks take the neutral scale factor and clip nothing.
  Per-channel `max_abs_quantization_error` and `near_zero_rounding_count`
  report the quantization collapse alongside the clipped count.
- Non-monotonic, duplicated, empty, single-point, non-finite or shape-mismatched
  traces are rejected in both modes; resampling does not repair bad source
  grids.
- Readback tolerance: physical deviation from the source/interpolated trace
  stays within 3 quantization steps (`adc_range / (32768 * instrument_scale_factor)`).

## Full-suite context

Current full suite: **939 passed, 5 skipped**, 0 xfailed/xpassed, no failures
(`python -m pytest tests/ -q`). The skips are opt-in large/secondary sample
bundles and one platform RSS measurement, unrelated to this review.

Blocker status: B20 (strict default rejection + explicit resample on
non-uniform RT) is closed; B33 (convert sidecar pairing and provenance) is
closed by the fix recorded above, pending final blocker-row bookkeeping in
`docs/BLOCKERS.md`. Earlier waves noted a docs-keyword false positive, a
`verify_real_outputs.py` syntax error, and three performance-audit xfail
markers; all are resolved in the current tree and do not reproduce here.
