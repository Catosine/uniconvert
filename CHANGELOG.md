# Changelog

All notable changes to UniConvert are documented here. The project is in
Alpha; APIs and format coverage may change between commits.

## [Unreleased]

- Unified the project, Python distribution, import package, and command-line
  executable under the UniConvert / `uniconvert` name.
- Renamed the public exception base class to `UniConvertError`.
- Reduced the public documentation to maintained user, developer, packaging,
  and troubleshooting guides; internal planning and point-in-time evidence
  remain outside the public source tree.

## [0.2.0rc1] - 2026-12-18

Release candidate 1; the corresponding Git tag is `v0.2.0-rc.1`.

### Added

- Redesigned the native Qt desktop interface as a batch studio with a primary
  task queue, pending-input staging, multi-format chips, contextual details,
  batch actions, and diagnostic feedback.
- Added sample-by-format batch expansion, per-format output directories,
  deterministic same-stem naming, conflict preflight, partial-batch status,
  batch cancellation, failed-item retry, and result location.
- Extended redacted feedback archives with batch summaries and UI state.
- Added UI, multi-format integration, accessibility-contrast, feedback-safety,
  and packaging regression coverage.

### Changed

- Standardized public documentation and repository working text in English and
  removed internal acceptance and process material.
- Updated Linux, macOS, and Windows packaging checks and developer runbooks.
- Preserved independent reader/writer instances for each subtask; this release
  does not claim a same-machine performance advantage over MSConvert.

## [0.1.0] - 2026-12-18

Initial Alpha engineering snapshot.

### Added

- ChemStation legacy MS reading and MassHunter AcqData adapters with optional
  OpenARaw and Rainbow backends.
- Streaming spectrum, chromatogram, metadata, and conversion APIs.
- mzML, MS1, MS2, MGF, MSP, and CSV writers.
- Explicitly lossy ABF1 chromatographic export with quantization metadata and
  optional, explicit time-grid resampling.
- Auxiliary chromatographic channel readers for supported layouts.
- CLI inspection, format discovery, and conversion commands.
- Synthetic tests, opt-in real-sample tests, independent readback checks, an
  executable quickstart notebook, and Linux/macOS CI configuration.
- src-layout packaging with wheel and source-distribution builds.

### Boundaries

UniConvert does not claim universal Agilent format coverage, ABF2 support,
lossless spectrum-to-ABF conversion, or instrument-independent scientific
truth. See `docs/FORMAT_SUPPORT.md` for the supported layouts and unresolved
data-redistribution boundaries.
