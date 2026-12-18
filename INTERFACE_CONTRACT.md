# UniConvert interface contract v0.2.0-rc.1

UniConvert supports Python 3.10+. Linux and macOS are the validated target
platforms; the conversion and desktop code also provide a Windows path, but
Windows remains unverified on a real machine. The distribution, import package,
and CLI are named `uniconvert`; the optional desktop entry point is
`uniconvert-ui`. NumPy and filelock are core runtime dependencies; optional
backends and PySide6-Essentials are loaded lazily.

## Data model

`Spectrum` contains `scan_id`, zero-based `index`, `retention_time` in seconds,
one-dimensional float64 `mz_array` and `intensity_array`, `ms_level`, polarity,
centroid state, optional precursor and isolation/collision fields, and native
metadata. m/z and intensity arrays must have equal lengths and finite values.

`Chromatogram` contains an identifier, float64 time and intensity arrays,
channel kind (`TIC`, `BPC`, `UV`, `FLD`, `FID`, `XIC`, or `other`), optional
wavelength, and metadata. Times use seconds.

`RunMetadata` records source, format, instrument, acquisition time, optional
scan count, and native extra fields. `ConversionResult` records input/output
paths, output format, spectrum and chromatogram counts, and elapsed seconds.

## Reader API

Readers implement the context-manager and iterator protocols:

- `metadata: RunMetadata`
- `iter_spectra() -> Iterator[Spectrum]`; `__iter__` aliases this method
- `iter_chromatograms() -> Iterator[Chromatogram]`
- `close() -> None`

`uniconvert.open_raw(path, **options)` detects a supported `.D` layout or raw
file and returns a context-manager reader.

`uniconvert.convert(input_path, output_path, output_format=None, *,
reader_options=None, writer_options=None, progress=None, should_cancel=None)`
streams reader output through the selected writer and returns `ConversionResult`:

- `reader_options` / `writer_options` are per-call option dictionaries passed
  through to the reader and writer.
- `progress(current)` is an optional callback receiving the number of spectra
  or channels written so far.
- `should_cancel` is an optional zero-argument predicate polled at spectrum
  boundaries, before/after ABF materialization, and before the final
  promotion. When it returns true the pipeline raises
  `OperationCancelledError` and rolls back the staged partial and any committed
  sidecar.

Readers and writers must not silently replace an unsupported or corrupt
acquisition with an empty result.

## Writer API

- `write_mzml` streams spectra with PSI-MS terms, selectable precision, and
  optional zlib compression.
- `write_ms1`, `write_ms2`, `write_mgf`, `write_msp`, and `write_csv` provide
  documented text/peak-table exports.
- `write_abf` exports chromatographic channels to ABF1 with signed-int16
  quantization. It is lossy and never accepts spectra as an m/z container.
- Writers accept paths or file objects where documented and never close a
  caller-owned stream.

Output is staged and promoted atomically. Failed conversions must not leave a
partial destination or orphaned ABF sidecar.

## Errors

Public errors derive from `uniconvert.UniConvertError`:

- `UnsupportedFormatError`: unknown container, layout, or output format
- `FormatError`: truncation, inconsistent arrays, invalid grids, or empty output
- `DependencyError`: an optional backend or codec is unavailable; also an
  `ImportError`
- `OperationCancelledError`: cooperative cancellation requested through the
  `should_cancel` predicate; the staged partial output and any committed
  sidecar are rolled back

Callers may catch `UniConvertError` for the complete public failure family.

## Compatibility and evidence

Only documented Python APIs and redistribution-cleared dependencies are used.
Downloaded vendor executables are never run. Changes to binary-format behavior
require focused tests and a clear statement of acquisition layout, units,
quantization, and unsupported variants. Third-party notices must be preserved.
