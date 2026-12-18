# Architecture guide

This guide is written for readers who need to judge capability boundaries,
and for engineers who need to reproduce or extend the system. Code facts
follow `src/uniconvert/`; this document makes no promises beyond the
implementation.

## Layer overview

```
CLI (cli.py)  ──►  Python API (__init__.py: open_raw / convert)
                         ▲
                         │
Desktop UI (ui/app.py)  │
  MainWindow ─► TaskManager (tasks.py, Qt-independent)
                    │  pending samples × selected formats expanded into subtasks
                    │  on_event immutable snapshot, marshalled to main thread via Qt Signal
                    ▼
              worker.py  adapter: metadata pre-check, progress/stage, cooperative cancel, error categorization
                         │
                         ▼
              convert.py  streaming orchestration: read one at a time, count, time, atomic write
                         │
                         ▼
              registry.py  open_raw → detect_reader → load_reader_class
                         │            (readers lazily imported)
        ┌────────────────┼────────────────────────────┐
        ▼                ▼                            ▼
 readers/              models.py                   writers/
  chemstation_ms       Spectrum                    mzml
  masshunter_          Chromatogram                 text: ms1 / ms2 / mgf / msp / csv
    openaraw           RunMetadata                 abf
  masshunter_          ConversionResult
    rainbow
  auxiliary
        └────────────────┼───────────────────────────┘
                          ▼
                   exceptions.py
        UniConvertError ─┬─ UnsupportedFormatError
                         ├─ FormatError
                         └─ DependencyError (also inherits ImportError)
```

## Reader pipeline

1. `open_raw(path, **options)` first checks path existence, then `detect_reader`
   selects a reader based on container layout only; backends are not imported
   early.
2. `load_reader_class` lazily imports the corresponding module through the
   registry; a missing optional backend raises `DependencyError` rather than
   silently returning an empty acquisition.
3. Readers implement the `RawReader` interface: `metadata`,
   `iter_spectra()`, `iter_chromatograms()`, `close()`; context-manager
   supported, `__iter__` is equivalent to `iter_spectra()`.
4. The iterator yields `Spectrum` / `Chromatogram` one at a time; the reader
   side does not buffer whole batches.

### Container detection order

`detect_reader` looks only at container layout and decides by evidence
priority:

1. Legacy `*.ms` at the top level (`data.ms` / `MSD1.MS` / `dataSim.ms` …)
   → `chemstation_ms`; legacy evidence takes precedence over a coexisting
   `AcqData/` copy directory in the same bundle.
2. Only `AcqData/` directory, no legacy `*.ms` → `masshunter_openaraw`.
3. Only `*.ch` chromatographic channels → `auxiliary`.

For mixed bundles (legacy `.ms` and `AcqData/` coexisting), the legacy layout
is read by default: `.ms` is the instrument's natively written acquisition,
while `AcqData/` may be a re-export copy with its own stride / compression
variants. To force MassHunter on a mixed bundle, use
`open_raw(path, reader="masshunter_openaraw")` to name the registry key. Note
that `reader` (container reader level) and the MassHunter reader's own `backend`
(`auto` / `openaraw` / `rainbow` engine level) are two different parameters;
the latter is passed through as an ordinary reader option.

### MassHunter backend selection

`MassHunterReader` (registry key `masshunter_openaraw`) has three modes:

| `backend` value | Behavior |
| --- | --- |
| `auto` (default) | Try OpenARaw first; if it fails before producing spectra, fall back to rainbow |
| `openaraw` | OpenARaw only; failures raise directly, no silent switch |
| `rainbow` | rainbow-api only |

The fallback has one explicit constraint: if OpenARaw has already produced
spectra and fails midway, it will not restart on rainbow, to avoid duplicate
scans. OpenARaw does not cover every profile stride / LZF variant, which is why
rainbow is retained as a fallback.

## Shared data model

All readers and writers exchange only the four data classes in `models.py`:

| Model | Key fields | Validation rules |
| --- | --- | --- |
| `Spectrum` | `scan_id`, `index`, `retention_time`, `mz_array`, `intensity_array`, `ms_level`, `polarity`, `centroid`, `precursor_mz`, `precursor_charge`, `parent_scan_id`, optional isolation/CE/activation fields, `metadata` | m/z and intensity equal length, 1-D float64, finite values, m/z non-negative; polarity ∈ positive / negative / unknown; parent link allowed only for MS2+ |
| `Chromatogram` | `id`, `times`, `intensities`, `kind`, `wavelength`, `metadata` | times and intensities equal length, 1-D float64, finite values; kind ∈ TIC / BPC / UV / FLD / FID / XIC / other |
| `RunMetadata` | `source`, `format_name`, `instrument`, `acquisition_time`, `scan_count`, `extra` | Field type and non-empty checks |
| `ConversionResult` | `input_path`, `output_path`, `output_format`, `spectra_written`, `chromatograms_written`, `elapsed_seconds` | Counts non-negative, elapsed finite and non-negative |

**Time unit is uniformly seconds** (not minutes). Minute values from the
rainbow backend are converted to seconds at the reader side.

`precursor_mz` / `precursor_charge` / `parent_scan_id`, isolation window,
collision energy, and activation are first-class optional model fields; they
stay `None` without native evidence. Full semantics and general boundaries are
in [FORMAT_SUPPORT.md](FORMAT_SUPPORT.md).

## Conversion and writing

`convert()` orchestrates one conversion:

- **Streaming**: spectra are handed to the writer one at a time through a
  generator; the writer appends one at a time, keeping the whole acquisition
  out of memory.
- **Atomic write**: first write to `.{name}.{pid}.partial`, then `os.replace`
  to the target on success; any exception removes the temp file, leaving no
  half-written output.
- **Empty acquisition rejected**: spectrum output that writes no spectra raises
  `FormatError`; ABF raises `FormatError` when there are neither native
  chromatograms nor a derivable TIC.
- **ABF split**: ABF receives chromatographic channels only; without native
  channels a TIC is derived from the spectrum stream. Spectra themselves
  never enter ABF.
- If the output already exists and overwrite is not declared,
  `FileExistsError` is raised (CLI exit code 3).

## Desktop interface layer (UI)

`src/uniconvert/ui/` is the optional Qt Widgets desktop interface, split into
a "Qt-independent backend" and a "Qt frontend":

- **`tasks.py` (Qt-independent)**: pending staging, task/batch state machine,
  `ThreadPoolExecutor` pool, heartbeat/unresponsive monitoring, rate and ETA
  derivation, output naming and conflict precheck, batch summary (including
  `partial`), immutable snapshot events, rotating persistent log, and shutdown
  drain. Events are frozen dataclass copies; worker/monitor threads never
  touch widgets directly. Samples are expanded into independent subtasks as
  *pending sample × selected format* only when the batch is started; the
  conflict precheck marks a subtask skipped without submitting it to a worker
  thread or touching an existing output.
- **`worker.py` (Qt-independent)**: adaptation layer between the interface and
  the core, calling only the public core API (`open_raw` / `convert`). Each
  subtask opens its own reader; reader objects are never shared across
  subtasks. It handles the metadata pre-check to obtain the scan count as the
  progress denominator, forwards progress and stage, polls the cooperative
  cancellation predicate, categorizes errors, and provides local
  open/reveal platform helpers.
- **`feedback.py` (Qt-independent)**: diagnostic snapshot collection,
  redaction, manifest, and atomic ZIP packaging; contains no samples,
  outputs, or source code. `feedback_dialog.py` is its Qt frontend.
- **`main_window.py` / `widgets.py` / `theme.py`**: main window, settings
  controls, drop area, format multi-select chips, queue list model and role
  data, theme tokens and QSS. Snapshots produced by worker threads are
  delivered to the main thread via Qt Signal for refresh.

Threading and cancellation boundaries: conversion runs in a worker thread;
cancellation is cooperative (the core polls at spectrum boundaries,
before/after ABF materialization, and before output commit); in-flight native
decode blocks cannot be force-killed and are released only at the next Python
boundary. Slow tasks are not automatically killed by the monitor thread. The
interface does not reimplement decoding or writing; all data still exchanges
through `models.py`.

The manager layer exposes batch-level `cancel_batch` (cancel every subtask in
a batch), `retry_failed` (re-queue only retryable failed/cancelled subtasks),
and `remove_batch` (drop a settled batch record and its subtasks; refuses
while any subtask runs). These are wired to the batch toolbar; per-subtask
cancel/retry/remove remain available on the selected subtask. Interface
features, log and feedback entries, redaction limits, and development launch
are in [UI.md](UI.md).

## Module loading and dependency boundaries

- Readers and writers are not loaded on first package import; these modules are
  lazily imported on first call, and the core API remains importable when
  optional backends are missing.
- Core runtime dependencies: NumPy ≥ 1.26, filelock (cross-platform advisory
  lock, used for atomic output commit). Optional dependencies are split into
  extras (see `pyproject.toml`):
  - `masshunter`: OpenARaw wheel; rainbow-api resolves only on Python ≥ 3.11.
  - `rainbow`: rainbow-api (≥ 3.11).
  - `lzf`: python-lzf, to decompress LZF-compressed `MSProfile.bin`.
  - `validation`: pymzML / pyteomics / pyabf, used only for independent
    verification of exported outputs, not a runtime dependency.
  - `ui`: PySide6-Essentials (Qt Widgets binding), needed only by the desktop
    interface; a core install pulls in no Qt, and UI modules are lazily
    imported.
- Backend peak tables are accessed through their public Python API; the code
  never calls downloaded vendor binaries.

## Exception hierarchy

| Exception | Trigger |
| --- | --- |
| `UniConvertError` | Base class for all errors of this tool; catchable uniformly |
| `UnsupportedFormatError` | Unrecognized container layout / suffix, or output format has no corresponding writer |
| `FormatError` | Truncation, mismatched array lengths, non-finite values, empty acquisition, non-compliant ABF grid, etc. |
| `DependencyError` | Optional backend or its compression dependency missing; also an `ImportError` |

The CLI maps exceptions to explicit exit codes: 0 success, 2 usage error, 3
output already exists, 4 unsupported format, 5 missing dependency, 6 format
error, 7 input missing, 130 interrupted.

## Explicitly out of scope for this architecture

- No spectral deconvolution, peak detection, or qualitative/quantitative
  analytical-layer processing.
- No implicit resampling of the chromatographic time axis; ABF rejects
  non-uniformly sampled grids by default, and performs linear interpolation
  only with explicit `resample=True`, recording it.
- No Windows platform adaptation; the contract platforms are Linux and macOS.

Test organization, real-sample environment variables, and data-safety rules
are in [CONTRIBUTING.md](../CONTRIBUTING.md).
