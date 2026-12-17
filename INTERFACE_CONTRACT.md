# agilent-raw integration contract v0.1

Repository root: `/home/user/Doubao/chats/38461044007572994/agilent-raw`

The organizer is the sole integrator. Each worker owns only the files explicitly assigned in its task. Do not edit shared files, another worker's files, or `.research/` sources.

## Public data model (NumPy 1.26+)

`Spectrum` is a mutable/slotted dataclass with:
- `scan_id: str`
- `index: int` (zero-based acquisition order)
- `retention_time: float | None` (**seconds**, not minutes)
- `mz_array: numpy.ndarray` (float64, one-dimensional)
- `intensity_array: numpy.ndarray` (float64, same length)
- `ms_level: int = 1`
- `polarity: str = "unknown"` (`positive`, `negative`, `unknown`)
- `centroid: bool = True`
- `precursor_mz: float | None = None`
- `precursor_charge: int | None = None`
- `metadata: dict[str, Any]` (TIC/BPC and native fields may live here)

`Chromatogram` is a slotted dataclass with `id: str`, `times: ndarray` (float64 seconds), `intensities: ndarray` (float64), `kind: str = "other"` (`TIC`, `BPC`, `UV`, `FLD`, `FID`, `XIC`, `other`), `wavelength: float | None = None`, `metadata: dict = ...`.

`RunMetadata`: `source: Path`, `format_name: str`, `instrument: str|None`, `acquisition_time: str|None`, `scan_count: int|None`, `extra: dict`.

Readers implement context manager and iterable protocol:
- `metadata: RunMetadata`
- `iter_spectra() -> Iterator[Spectrum]`; `__iter__` aliases it
- `iter_chromatograms() -> Iterator[Chromatogram]` (may be empty)
- `close() -> None`

`agilent_raw.open_raw(path: str|Path, **options) -> RawReader` auto-detects a `.d` directory or a supported raw file. `agilent_raw.convert(input_path, output_path, output_format=None, *, reader_options=None, writer_options=None, progress=None) -> ConversionResult` is provided by the integrator. `ConversionResult` has `input_path`, `output_path`, `output_format`, `spectra_written`, `chromatograms_written`, `elapsed_seconds`.

## Writers

- `write_mzml(spectra, output, *, source=None, metadata=None, compression="zlib", precision=64) -> int` returns spectra count. `compression`: `zlib` or `none`; `precision`: 32 or 64. Must stream one spectrum at a time and emit PSI-MS CV terms.
- Text writers use `write_ms1(spectra, output, ...)`, `write_ms2`, `write_mgf`, `write_msp`, `write_csv`, returning spectra count (CSV may return point count if documented).
- `write_abf(chromatograms, output, *, sampling_rate=None) -> int` exports equally sampled chromatographic channels. ABF is not an m/z spectrum container; lossless spectrum-to-ABF conversion must be rejected.
- Writers accept a filesystem path or text/binary file object where practical, never close a caller-owned stream.

## Errors and quality

Use `AgilentRawError`, `UnsupportedFormatError`, `FormatError`, `DependencyError` from `agilent_raw.exceptions` (integrator owns it). Fail loudly on truncation, inconsistent array lengths, unsupported variants, or unmet optional dependencies. No silent empty acquisitions.

All code must support Python 3.10+, Linux and macOS, use only documented/public Python APIs, and include focused tests under a unique assigned test filename. Do not execute downloaded vendor binaries. Add exact evidence URLs in source comments/docs for binary-format behavior. Preserve third-party notices and licenses.
