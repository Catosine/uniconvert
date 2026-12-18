# Validation guide

UniConvert uses separate validation layers for deterministic software behavior,
real acquisition compatibility, and independent output readback. A passing test
is evidence only for the inputs, backends, and code revision actually exercised.

## Test layers

| Layer | What it checks | Data requirement |
| --- | --- | --- |
| Unit and integration | Data models, binary decoders, writers, CLI, error paths, atomic output | Synthetic or small generated inputs |
| Real fixtures | Scan counts, retention time, peak arrays, chromatograms, backend routing | Opt-in authorized acquisitions |
| Independent readback | Exported mzML, text, and ABF files parsed by independent libraries | `validation` extra plus applicable fixtures |
| Notebook | Executable API workflow and documented boundaries | `notebook` extra; synthetic fallback available |
| Packaging | Wheel/sdist contents, isolated installation, import and CLI entry points | Built artifacts and fresh virtual environments |

Synthetic spectra must not be presented as real acquisitions. Real-sample tests
skip with an explicit reason when their inputs or optional backends are absent.

## Setup

```bash
python -m pip install -e ".[dev,validation]"
PYTHONPATH=src python -m pytest tests/ -q
```

Run only the routine CI selection with:

```bash
PYTHONPATH=src python -m pytest tests/ -q -m "not external and not slow"
```

Build and smoke-test the distribution using `docs/RELEASE.md`.

## Real acquisitions

Fetch the small, checksum-pinned regression fixtures when authorized:

```bash
python scripts/fetch_rainbow_fixtures.py --fixtures amber orange copper gold
PYTHONPATH=src python -m pytest tests/ -q
```

An external corpus can be configured without copying data into the repository:

```bash
AGILENT_RAW_SAMPLE_ROOT=/path/to/inputs \
  PYTHONPATH=src python -m pytest tests/test_real_samples.py -v
```

Useful controls:

| Variable | Purpose |
| --- | --- |
| `AGILENT_RAW_SAMPLE_ROOT` | External sample-bundle root |
| `AGILENT_RAW_SAMPLE_<SAMPLE_ID>` | Per-sample path override |
| `AGILENT_RAW_SAMPLE_CACHE` | Download cache outside the source tree |
| `AGILENT_RAW_SAMPLE_INCLUDE_ALL=1` | Enable large or secondary bundles |
| `AGILENT_RAW_RUN_REAL=0` | Disable real-acquisition tests |

The environment-variable prefix is part of the existing fixture interface and
is intentionally unchanged by the UniConvert package rename.

## GC/MS sample validation

`scripts/verify_gcms_user_samples.py` checks the documented ten-bundle GC/MS
layout, compares supported backends, converts representative acquisitions, and
uses independent readers for output readback:

```bash
PYTHONPATH=src python scripts/verify_gcms_user_samples.py \
  --sample-root /path/to/D \
  --output-dir <scratch>/gcms-outputs \
  --report <scratch>/gcms-validation.json \
  --source-head "$(git rev-parse HEAD)"
```

The script requires the applicable MassHunter/OpenARaw and validation extras.
Inputs and generated outputs remain outside source control.

## Scientific boundaries

- Manifest agreement covers the listed acquisitions, not every Agilent instrument,
  firmware version, or layout.
- Agreement between two backends that share a decoding path is not independent
  instrument truth. Record the actual backend used for each result.
- Retention times use seconds in the shared model. Scan and SIM streams are
  distinct acquisition modes and must not be deduplicated as repeated scans.
- Finite negative intensities are preserved unless a documented source rule
  says otherwise; they are not silently clipped or dropped.
- Text peak lists use documented formatting and are not bit-for-bit copies of
  source arrays.
- ABF1 export is lossy chromatographic output with signed 16-bit quantization.
  Spectrum-to-ABF conversion and ABF2 are unsupported.
- No general speed-up, cold-cache, or universal memory claim is made without a
  separately reproducible benchmark.

## Fixture data and generated evidence

The Rainbow upstream source-code license does not establish redistribution
permission for its measurement data. Fixture binaries are excluded from wheel
and sdist builds; see `NOTICE.md` and `docs/RELEASE.md` for blocker B34.

Generated reports, logs, converted signals, caches, and local environment paths
belong under ignored `artifacts/` or `logs/` directories and are not committed.
Public validation claims should record the code revision, environment, enabled
fixtures, pass/fail/skip counts, and any unexecuted platform or backend.
