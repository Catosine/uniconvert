# ABF writer notes

`src/agilent_raw/writers/abf.py` exports equally sampled chromatographic
channels to **ABF1** files. ABF is the Axon Binary Format, the Molecular
Devices pCLAMP electrophysiology container; this writer reuses its fixed-offset
ABF1 layout as a generic multi-channel time-series carrier for TIC/BPC/UV/
FLD/FID/XIC traces.

## What is supported

- One ABF1 file per
  `write_abf(chromatograms, output, *, sampling_rate=None, resample=False,
  num_points=None, sidecar=None)` call; each chromatogram becomes one ADC
  channel.
- Gap-free (`nOperationMode = 3`) continuous acquisition, one episode.
- 16-bit signed integer (`nDataFormat = 0`) multiplexed data; channels share
  one acquisition clock.
- At most 16 channels (the ABF1 per-channel header arrays hold 0–15).
- Physical units and channel labels are written per channel:
  - Default units by kind: `TIC/BPC/XIC/FLD/other → counts`, `UV → mAU`,
    `FID → pA`.
  - `metadata["unit"]` overrides the default; the label comes from
    `Chromatogram.id`. Both are ASCII-truncated to the header field width
    (name 10 bytes, unit 8 bytes).
- Per-channel instrument scale factor chosen so the channel peak fits the
  signed int16 range; gain/offset fields are populated with neutral values
  (signal gain 1, programmable gain 1, offsets 0).
- All `struct` codes pack explicit little-endian (`<`); ABF1 is a
  little-endian pCLAMP container and the writer makes no host-endian
  assumption.
- Accepts a path or an open binary stream; a caller-owned stream is written
  to but never closed. Returns the number of channels written.

### Strict mode (default, `resample=False`)

Every channel must already share the same strictly increasing, uniformly
spaced time grid; intensities are kept on their source grid with no
interpolation. Any grid mismatch raises `FormatError`; data is never
silently altered. Strict means **no resampling**, not lossless: traces are
still quantized to signed int16, so the report marks `lossy: true`,
`raw_intensities: false` in this mode too.

### Resample mode (`resample=True`)

Channels may sit on different grids. A common equally spaced target grid is
built from the union of source spans and each channel is linearly
interpolated (`np.interp`) onto it. The target is defined by
`num_points` (linspace) and/or `sampling_rate` (step); if both are given
they must agree on the span.

Both modes are **lossy**: `raw_intensities: false`, `lossy: true`.
Resample mode additionally records `interpolation: "linear"`. A sidecar
JSON (default `<output>.json`, overridable via `sidecar`) records:

- `sidecar`: sidecar file name carried back into the report.
- `quantization`: `format` (`signed 16-bit integer (int16)`) and a
  description of the scale → round → clip step. Per-channel metrics are
  reported under `channels[]`.
- `target_grid`: `t_start`, `t_end`, `num_points`, `delta_t`,
  `sample_rate_hz`.
- Per `channels[]`: `source_points`, `source_start`, `source_end`,
  `source_dt_median`, `target_points`, `edge_hold` (samples outside the
  source span are endpoint-held and flagged), `oversampled` (target step
  smaller than source median step), `id`, `kind`, `unit`,
  `max_abs_quantization_error` (largest |physical − reconstructed| in
  channel units), `near_zero_rounding_count` (samples that round to integer
  zero and collapse), and `clipped_samples`.
- `scaling`: `adc_range`, `adc_resolution`, per-channel
  `instrument_scale_factor`, and `clipped_samples` per channel.

### Atomicity and self-describing output

For a path destination the main ABF and sidecar are committed as a paired
transaction: both are first written to hidden `.tmp.<pid>` siblings, the
sidecar is renamed into place, then the main file is renamed. If the main
commit fails the sidecar is rolled back and every temporary file is
removed; a failed export leaves neither an orphan ABF nor an orphan
sidecar. A caller-owned binary stream has no rename stage, so its sidecar
(only written when `sidecar` names a path) is not paired atomically.

The ABF header comment fields (legacy 56-byte at offset 310, extended
128-byte at offset 5154) carry the mode marker and the sidecar file name:

- Resample: `agilent-raw: resampled linear interpolation; int16 quantized;
  lossy, not raw; sidecar=<name>.json`.
- Strict: `agilent-raw: int16 quantized; lossy, not raw; no resampling;
  sidecar=<name>.json`.

A standalone ABF therefore cannot be mistaken for a raw-intensity export,
even if the sidecar is separated from it.

Non-finite source values, single-point traces, and non-monotonic grids are
rejected even in resample mode; the writer never fills or guesses missing
values.

## What is rejected

| Case | Error | Rationale |
| --- | --- | --- |
| A spectrum object (`mz_array`-bearing) is passed | `UnsupportedFormatError` | ABF has no variable-length m/z–intensity representation. Lossless spectrum export must use mzML (`agilent_raw.writers.mzml.write_mzml`). |
| Empty channel list | `FormatError` | No silent empty acquisitions. |
| Mismatched times/intensities length, non-finite values, non-1-D arrays | `FormatError` | Corrupt channel data. |
| Non-uniform or non-increasing time grid, single-point trace | `FormatError` | ABF1 stores one fixed sample interval per channel. |
| Channels on different grids/point counts (strict mode) | `FormatError` | Multiplexed ABF1 channels share one time grid; pass `resample=True` to interpolate. |
| `sampling_rate` inconsistent with the derived grid | `FormatError` | Override must agree with the data. |
| Resample target not specified (`num_points`/`sampling_rate` both absent) | `FormatError` | The common grid cannot be defined. |
| `sampling_rate` and `num_points` disagree on the span | `FormatError` | Target parameters must be consistent. |
| More than 16 channels | `FormatError` | ABF1 header channel capacity. |

The high-level `agilent_raw.convert` route never hands spectra to this
writer: ABF receives native chromatograms, or a TIC derived from summed
spectra only when no chromatograms exist.

## ABF1 layout used

Header is 12 × 512-byte blocks (6144 B), zero-padded; the data section
starts at block 12. Key offsets:

| Offset | Field | Type | Value / meaning |
| --- | --- | --- | --- |
| 0 | `lFileSignature` | 4s | `b"ABF "` (4th byte `0x20`) |
| 4 | `fFileVersionNumber` | f | 1.65 |
| 36 | `nFileType` | h | 1 = ABF file |
| 8 | `nOperationMode` | h | 3 = gap-free |
| 10 | `lActualAcqLength` | i | Aggregate ADC samples (channels × points) |
| 16 | `lActualEpisodes` | i | 1 |
| 40 | `lDataSectionPtr` | i | Data section block number (12) |
| 100 | `nDataFormat` | h | 0 = int16 |
| 102 | `nSimultaneousScan` | h | 0 = multiplexed |
| 120 | `nADCNumChannels` | h | Channel count |
| 122 | `fADCSampleInterval` | f | µs per multiplexed sample = `1e6 / (rate × channels)` |
| 138 | `lNumSamplesPerEpisode` | i | Points per channel |
| 244 | `fADCRange` | f | 10.0 |
| 252 | `lADCResolution` | i | 32768 (2¹⁵) |
| 378 | `nADCPtoLChannelMap` | 16h | Physical → logical, identity, `-1` padding |
| 410 | `nADCSamplingSeq` | 16h | Logical → physical, identity, `-1` padding |
| 442 | `sADCChannelName` | 16 × 10s | Channel labels |
| 602 | `sADCUnits` | 16 × 8s | Channel units |
| 730 | `fADCProgrammableGain` | 16f | 1.0 |
| 922 | `fInstrumentScaleFactor` | 16f | Per-channel fit-to-range factor |
| 1050 | `fSignalGain` | 16f | 1.0 |
| 310 | `sFileCommentOld` | 56s | Mode marker (truncated) |
| 5154 | `sFileCommentNew` | 128s | Mode marker + sidecar file name |

Data are interleaved by time point: `[ch0_t0, ch1_t0, …, chN-1_t0,
ch0_t1, …]`, little-endian int16. Read-back scaling matches the pyabf
convention:

```
physical = int16 × fADCRange / (lADCResolution × fInstrumentScaleFactor
                                × fSignalGain × fADCProgrammableGain)
           + fInstrumentOffset − fSignalOffset
```

## ABF2 is deliberately not written

ABF2 (pCLAMP 10, 2006) uses a variable-length, section-based header
pointed to by block numbers. The Molecular Devices ABF 2.0.6 guide states
third-party programs should rely only on the documented `ABFFileHeader.h`
fields and the closed-source `abffio.dll` rather than fixed byte offsets.
Writing a compliant ABF2 outside that DLL is out of scope; this writer
targets ABF1 only.

## Verification status

- `tests/test_abf_writer.py`: 29 focused tests covering magic bytes, file
  length, aggregate point count, channel count, sample-rate encoding,
  name/unit mapping, explicit little-endian header bytes, stream
  passthrough (no close), strict-mode rejection, resample alignment /
  sidecar metadata / edge-hold / oversampling / clipping, per-channel
  quantization error and near-zero collapse reporting, paired commit
  and main-commit failure rollback (no orphan main or sidecar, no temp
  leftovers), and every rejection path above.
- Roundtrip: when `pyabf` 2.3.8 is installed, the strict and resample
  roundtrip tests reopen the file and check channel count, per-channel
  rate, labels, units, trace shape, and finiteness; strict-mode traces are
  compared within int16 quantization tolerance. The tests skip cleanly if
  pyabf is absent; the writer itself has no runtime third-party dependency
  beyond NumPy.
- **Slow, non-integer sample-rate compatibility:** pyabf 2.3.8 exposes its
  convenience `dataRate` / `sweepX` through an integer-Hz rate. A real GC/MS
  ABF1 written at about 3.4459 Hz is therefore shown by pyabf as 3 Hz and its
  `sweepX` uses `1/3 s`; using that rounded axis for scientific comparison can
  make an otherwise correct trace appear unrelated. For exact timing, read the
  ABF1 float `fADCSampleInterval` at byte offset 122 (or use the sidecar
  `target_grid`). pyabf's `sweepY` intensity readback remains valid. The
  ten-sample GC/MS validation script below asserts both the raw header interval
  and the quantized intensity error; it does not treat a file-open success as
  numerical acceptance.
- Not verified: official pCLAMP/ClampFit or the Windows `abffio.dll`
  parser; no vendor reference ABF1 chromatogram file is in the test
  corpus. Units are advisory labels carried in the header, not
  instrument-calibrated physical quantities.
- Known loss: int16 quantization, in **both** modes. Each channel is fit
  to range per channel, so relative resolution depends on the per-channel
  peak; a peak still outside the signed 16-bit range after scaling is
  clipped to ±32767, and sub-LSB signals may round to zero. The sidecar
  reports `max_abs_quantization_error` and `near_zero_rounding_count` per
  channel alongside `clipped_samples`. For lossless intensity preservation
  use mzML/CSV instead of ABF.

## Evidence references

- PRONOM `fmt/2014` — Axon Binary Format, magic `ABF\x20`:
  https://pronom.nationalarchives.gov.uk/fmt/2014
- Unofficial ABF1 fixed-offset guide (reverse-engineered from the ABF1
  SDK header `abfheadr.h`): https://swharden.com/pyabf/abf1-file-format/
- ABF2 format overview and reader/writer context:
  https://swharden.com/pyabf/abf2-file-format/
- pyabf source (ABF1 offset table cross-check, scaling convention):
  https://github.com/swharden/pyabf
- Molecular Devices, *Axon Binary File (ABF) Format Version 2.0.6 User
  Guide*:
  https://www.moleculardevices.com/sites/default/files/en/assets/user-guide/dd/cns/axon-binary-file-format-v2-0-6.pdf
