# Red-team report: plain-text MS1/MS2/MGF/MSP/CSV writers

Independent reader + semantic adversary review of the plain-text spectrum
exporters (`src/agilent_raw/writers/text.py`: `write_ms1`, `write_ms2`,
`write_mgf`, `write_msp`, `write_csv`). The reviewer is separated from the
implementer: this report and the regression suite
(`tests/test_redteam_text.py`) are the only owned deliverables; no
implementation file under `src/` was modified.

## Environment

- Python 3.12.11, NumPy 1.26.4, pytest 9.2.0
- Independent third-party reader: **pyteomics 5.0.2** (`ms1`, `ms2`, `mgf`);
  MSP has no pyteomics reader, so a small hand-written NIST/MoNA-flavoured
  parser is used; CSV is read back through the stdlib `csv` module.
- Review date: 2026-12-17
- Evidence log: `docs/evidence/redteam_text_suite_20261217.log`
- Suite result: **58 passed, 4 xfailed** (the 4 xfail entries are the findings
  below, retained as failing regressions).

## Method

For every writer a round trip was built without reusing any writer formatting
helper: spectra are handed to the writer, the on-disk text is then re-parsed
by the independent reader, and the two sides are compared record-by-record.
Checked invariants:

- spectrum/scan count and acquisition order;
- retention time in **seconds** (no minute/60 conversion);
- peak arrays point-by-point (m/z and intensity aligned position-wise);
- empty spectra (zero-length arrays, block/header preserved);
- precursor m/z and charge, polarity and charge sign;
- control-character / non-ASCII identifier handling;
- a 5 000-peak streamed generator payload;
- loud rejection of NaN/Inf, negative m/z, length mismatch, non-1-D arrays;
- caller-owned stream lifecycle (text and binary) and path output;
- dialect separation: MGF block keywords never appear in MSP and vice versa.

## Reader schema observed from pyteomics 5.0.2

| Writer | Independent reader | Record fields used |
| --- | --- | --- |
| `write_ms1` | `pyteomics.ms1.read` | `m/z array`, `intensity array`, `params` (`scan` tuple, `ScanId`, `RTimeSec`, `Polarity`, `Representation`) |
| `write_ms2` | `pyteomics.ms2.read` | `m/z array`, `intensity array`, `params` (`precursor m/z`, `charge` list, `neutral mass` list, `RTimeSec`, `Polarity`) |
| `write_mgf` | `pyteomics.mgf.read` | `m/z array`, `intensity array`, `params` (`title`, `scans`, `mslevel`, `rtinseconds`, `pepmass` tuple, `charge` list) |
| `write_msp` | hand parser | blank-line separated entries; `Key: value` headers; two-numeric-token peak rows |
| `write_csv` | `csv.reader` | 9-column long table, one row per peak |

## Verified invariants (passing)

- **Round-trip pointwise.** Multi-scan MS1/MS2/MGF and the MSP hand parser
  match source m/z and intensity within the writer's formatting precision
  (m/z `{:.6f}` → abs ≤ 5e-7; intensity `{:.6g}` → relative ≲ 1e-5). On a
  5 000-point random array the observed maximum relative deviation was
  4.75e-9 (m/z) and 4.87e-6 (intensity).
- **RT is seconds.** 90 s stays `90.000000` in all five outputs; MGF
  `RTINSECONDS` is read back as the numeric value 90.0, not 1.5 minutes.
- **Empty spectra** keep a header/block with zero-length arrays in MS1, MS2,
  MGF and MSP; the MSP `Num Peaks: 0` count matches the empty peak section;
  the CSV empty spectrum contributes no peak row.
- **Precursor round-trip.** MGF `pepmass[0]` and MS2 `precursor m/z` match
  the source; charge parses as `[2]` positive and `[-1]`/`[-3]` negative.
- **Loud failure matrix.** All five writers reject NaN, ±Inf in either array,
  negative m/z, m/z–intensity length mismatch, and 2-D arrays with a
  `FormatError` (subclass of `AgilentRawError`); a non-path non-stream output
  raises `UnsupportedFormatError`.
- **Stream ownership.** Caller-owned text and binary streams are written to
  and flushed but never closed; binary streams accept UTF-8 text.
- **Order preservation.** Unsorted and duplicate m/z peaks keep their input
  row order (the contract does not require sorting; this is pinned as
  preserved-order behaviour).
- **ms_level gating at the writer boundary.** `write_ms1` rejects
  `ms_level != 1`; `write_ms2` rejects `ms_level < 2`; `ms_level = 3` is
  accepted by the MS2 path.
- **MS1 container carries no MS/MS vocabulary.** Even when an MS1 spectrum
  object carries precursor fields, the unified MS1 output has no `Z` line and
  no precursor parameter in the pyteomics record (see F-TEXT-4 for the MGF/MSP
  leak, which is the opposite direction).

## Findings

### F-TEXT-1 — resolved as a false positive; negative intensity is preserved

**Observed.** Duck-typed object with `intensity_array=[-5.0]`: `write_ms1`,
`write_ms2`, `write_mgf`, `write_msp`, `write_csv` all succeed and preserve the
sign. The `Spectrum` model also accepts finite negative intensities.

**Scientific resolution.** Direct rainbow decoding of the real `silver.D`
`MSProfile.bin` proves that scans 174, 177 and 178 each contain one native
`m/z=12, intensity=-1`. There is no vendor evidence that this is a missing-value
sentinel. These values are retained as baseline/noise measurements; clipping,
deleting scans, or imposing a blanket non-negative rule would corrupt the data.
Negative m/z, NaN and infinity remain invalid.

**Regression test (ordinary, passing):**
`test_writers_preserve_negative_intensity` verifies the sign survives every
text writer. The independent real-silver evidence script separately checks the
three native -1 values.

### F-TEXT-2 (minor) — U+007F DEL survives identifier sanitization

**Symptom.** `_clean_text` replaces C0 controls below 0x20 with spaces but
keeps U+007F (DEL), so a DEL byte in a `scan_id` reaches the emitted text.

**Observed.** `scan_id="ctl\x7fDEL"` round-trips through MGF with the DEL
byte intact in the `TITLE=` line.

**Expected contract.** Identifier sanitization should strip all control
characters, including DEL, so a line-based text format cannot carry an
invisible/control token in a record label.

**Regression test (xfail):** `test_clean_text_strips_del_character`.

**Suggested fix.** Treat `ch < " " or ch == "\x7f"` as a space, or use
`unicodedata.category(ch)[0] == "C"` to drop all control categories.

### F-TEXT-3 (moderate, interop) — single-token MS2 `Z` line crashes pyteomics.ms2

**Symptom.** When an MS2 scan has charge but no precursor m/z, the writer
emits a one-token `Z <charge>` line. The 2004 unified MS2 dialect's `Z` line
carries charge **and** parent mass; `pyteomics.ms2` indexes the missing second
field and raises:

```
IndexError: list index out of range
  pyteomics/ms1.py:151  params.setdefault('neutral mass', []).append(float(sline[2]))
```

**Observed.** `precursor_mz=None, precursor_charge=3` → `Z 3` on disk; the
on-disk line itself is well-formed as written, but no dialect reader can parse
the record. The implementer's own suite checks the emitted text only, not a
reader round-trip for this case.

**Expected contract.** Every emitted MS2 record must be parseable by a
compliant reader. If no parent-mass field is available, either omit the `Z`
line entirely (charge-only metadata is then lost on that channel) or emit a
two-token line with an explicit placeholder; do not write a token that leaves
the reader indexing past the line.

**Regression test (xfail):**
`test_ms2_single_token_z_reads_back_with_pyteomics`.

**Suggested fix.** Gate the `Z` line on the same condition used for the mass
field, or write `Z <charge> <precursor_mz>` only when both are present;
document that charge-only MS2 scans lose the charge in unified MS2 output.

### F-TEXT-4 (moderate, semantic leak) — MS1 precursor fields leak into MGF/MSP blocks

**Symptom.** An `ms_level = 1` spectrum that still carries `precursor_mz` /
`precursor_charge` emits an MGF `PEPMASS=`/`CHARGE=` block and MSP
`PrecursorMZ:`/`Charge:` fields. The writer docstring states MS1 scans are
written without a precursor block; emission is not gated on `ms_level`.

**Observed.** `ms_level=1, precursor_mz=534.04, precursor_charge=2` → MGF
`PEPMASS=534.040000` and `CHARGE=2+`; MSP `PrecursorMZ:` and `Charge: 2+`.
The unified MS1 path does not leak these (see verified invariants), so the
gap is specific to MGF/MSP.

**Expected contract.** Precursor m/z and charge are MS/MS semantics. MGF/MSP
writers should populate precursor fields only for `ms_level >= 2`; otherwise
the model should reject precursor fields on MS1 at construction time.

**Regression test (xfail):**
`test_ms1_precursor_fields_do_not_leak_into_mgf_msp`.

**Suggested fix.** Gate `PEPMASS`/`CHARGE` and `PrecursorMZ`/`Charge`
emission on `scan["ms_level"] >= 2`, or validate at the model boundary that
precursor fields are `None` for MS1.

## Dialect limitations pinned down (documented behaviour, not defects)

These are expressiveness limits of the target text formats, recorded so
downstream use does not over-read the output:

- **MS1 does not carry MS2 semantics.** The unified MS1 container has no
  precursor, isolation window, activation method, collision energy, ion
  mobility/CCS, per-peak charge or S/N arrays, and no chromatograms. Those
  fields stay in `metadata` and are not translated.
- **MS2 `Z` second field is the observed precursor m/z, not a neutral mass.**
  The 2004 spec's second `Z` field is the predicted protonated parent mass;
  the contract model only carries the observed precursor m/z, so the second
  field repeats that m/z. pyteomics maps it onto `neutral mass`; a
  SEQUEST-style reader must recompute the neutral parent mass
  (`mz·z − z·proton_mass`). Pinned by
  `test_ms2_second_z_field_is_observed_precursor_mz_not_neutral_mass`.
- **MSP is a loosely defined dialect.** Field names differ between the NIST
  uppercase flavour (`NAME:`, `PRECURSORMZ:`, `INSTRUMENTTYPE:`) and the
  MoNA/mixed-case flavour (`Name:`, `PrecursorMZ:`, `Ion_mode:`,
  `Instrument_type:`) used here; parsers such as Bioconductor `MsBackendMsp`
  rely on explicit field mappings. Charge is emitted as a signed MGF-style
  token (`2+`, `1-`); some MSP libraries write a plain integer charge, and
  parser tolerance for the `+`/`-` suffix varies. `RetentionTime:` is a
  non-standard extension — canonical MSP has no retention-time field; it is
  written in seconds. Evidence:
  - Bioconductor MsBackendMsp vignette (field mappings, entry separation):
    https://bioc.r-universe.dev/MsBackendMsp/doc/MsBackendMsp.html
  - Mascot Parser `ms_spectral_lib_file` (`Num peaks:`, blank line after entry):
    https://www.matrixscience.com/msparser/help/classmatrix__science_1_1ms__spectral__lib__file.html
- **MGF has no canonical polarity parameter.** Polarity is not emitted in the
  MGF block; for negative scans the sign is recoverable only from the
  `CHARGE` token (`1-`), and an unknown/positive scan carries no explicit
  ion-mode field. Precursor intensity is not on the contract model, so
  `PEPMASS` carries m/z only.
- **Profile/centroid is a free-text extension.** The unified formats record it
  on an `I Representation centroid|profile` line; MGF and MSP have no standard
  profile/centroid field for it.
- **Fixed numeric precision.** m/z six decimals; intensity six significant
  digits. Values beyond that (e.g. `1.23456789e20` → `1.23457e+20`) round on
  write; compare round-trips within the tolerances above, not byte-exact.
- **CSV returns peak-row count, not spectrum count.** An empty spectrum
  produces no row; missing RT/precursor/charge fields are empty cells.
- **Run-level metadata** is translated only where the dialect has a slot:
  MS1/MS2 header `H InstrumentType`; MSP `Instrument_type:`; MGF top-level
  `KEY=VALUE` lines (None-valued entries skipped). CSV has no metadata column.

## Deliberate non-findings checked and cleared

- No silent empty acquisition: an empty iterable returns count 0 with a
  header-only shell where the dialect requires one; no phantom peak rows.
- Comma, double quote and embedded newline/tab in a CSV `scan_id` are escaped
  by the `csv` writer; CR/LF/tab are sanitized to spaces before quoting.
- Non-ASCII identifiers (e.g. `hélicoïde α`) survive UTF-8 round-trip.
- MGF and MSP keywords do not cross-leak: MSP output contains no
  `BEGIN IONS`/`PEPMASS=`, MGF output contains no `Num Peaks:`/`PrecursorMZ:`.
- Caller-owned streams are not closed on any path; binary sinks are wrapped
  for UTF-8 str writes.

## Out of scope

- Binary formats (ABF, mzML) are covered by `test_redteam_binary.py` /
  `test_redteam_writers.py`, not this report.
- Real-vendor fixture round trips through these text writers were not
  executed; the adversarial payloads are synthetic spectra and duck-typed
  fakes.
- MSP interop with an actual R/Python MSP parser was not run (pyteomics ships
  no MSP reader); the MSP checks are structural and field-level against the
  Bioconductor mapping documentation above.
