# Changelog

All notable changes to UniConvert are documented here. The project is currently
in Alpha; APIs and format coverage may change between commits.

## [Unreleased]

### Changed

- Unified the project, Python distribution, import package, and command-line
  executable under the UniConvert / `uniconvert` name.
- Renamed the public exception base class to `UniConvertError` and updated
  writer software metadata, notebooks, validation scripts, and CI accordingly.
- Reduced the public documentation to maintained user, developer, validation,
  and release guides. Internal planning and point-in-time evidence are kept
  outside the public source tree.
- Local validation outputs and conversion artifacts are no longer tracked.

### Fixed

- Replaced concrete scratch paths in shipped documentation with placeholders.
- Made the checked-in Linux `flock` evidence assertions platform-independent.
- Corrected the isolated console-script fallback in the CI smoke test.
- Preserved the fixture-data licensing caveat and opt-in sample contract in the
  release documentation.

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
lossless spectrum-to-ABF conversion, or instrument-independent scientific truth.
See `docs/FORMAT_SUPPORT.md` and `docs/VALIDATION.md` for the supported layouts,
validation layers, and unresolved data-redistribution boundaries.
