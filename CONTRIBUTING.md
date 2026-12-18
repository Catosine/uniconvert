# Contributing to UniConvert

Issues and focused pull requests are welcome. Keep changes scoped and include
tests for new decoding, conversion, or error-handling behavior.

## Development setup

Use Python 3.10 or newer:

```bash
git clone https://github.com/Catosine/uniconvert.git
cd uniconvert
python -m pip install -e ".[dev,validation]"
PYTHONPATH=src python -m pytest tests/ -q
```

Do not import optional backends at package import time; a missing optional
dependency must fail only when the corresponding feature is used.

## Test layers

| Layer | What it checks | Data requirement |
| --- | --- | --- |
| Unit and integration | Data models, binary decoders, writers, CLI, error paths, atomic output | Synthetic or small generated inputs |
| Real fixtures | Scan counts, retention time, peak arrays, chromatograms, backend routing | Opt-in authorized acquisitions |
| Independent readback | Exported mzML, text, and ABF files parsed by independent libraries | `validation` extra plus applicable fixtures |
| Notebook | Executable API workflow and documented boundaries | `notebook` extra; synthetic fallback available |
| Packaging | Wheel/sdist contents, isolated installation, import and CLI entry points | Built artifacts and fresh virtual environments |

Synthetic spectra must not be presented as real acquisitions. Real-sample
tests skip with an explicit reason when their inputs or optional backends are
absent.

## Desktop UI development

The interface lives in `src/uniconvert/ui/`. The task queue (`tasks.py`),
conversion adapter (`worker.py`) and feedback backend (`feedback.py`) import no
Qt binding; the Qt frontend (`main_window.py`, `widgets.py`,
`feedback_dialog.py`, `theme.py`) depends on the `ui` extra.

```bash
python -m pip install -e ".[dev,ui]"
QT_QPA_PLATFORM=offscreen PYTHONPATH=src python -m pytest \
  tests/test_ui_tasks.py tests/test_ui_multiformat_tasks.py \
  tests/test_ui_widgets.py tests/test_ui_v2_batch_studio.py \
  tests/test_ui_main_window.py tests/test_ui_feedback.py \
  tests/test_ui_feedback_v2.py tests/test_ui_conversion_integration.py \
  tests/test_ui_multiformat_integration.py tests/test_ui_theme_contrast.py -q
```

To run the whole suite instead of the UI subset:

```bash
PYTHONPATH=src python -m pytest tests/ -q
```

Headless launch check:

```bash
QT_QPA_PLATFORM=offscreen PYTHONPATH=src python -m uniconvert.ui.app --smoke-seconds 0
```

- Keep core decoding/writing logic out of the UI layer; the adapter calls only
  the public core API (`open_raw` / `convert`).
- Task events are immutable snapshots delivered to the Qt thread via Signal; do
  not mutate widgets from worker or monitor threads.
- Feedback packages are always local: never commit a feedback ZIP, screenshot,
  log, fixture, or converted output. Redaction boundaries are documented in
  [docs/UI.md](docs/UI.md).
- Screenshots (including any UI verification screenshots) stay outside the
  repository; do not add them to tracked files.

## Real acquisitions

Real measurement data are not bundled. Fetch the small, checksum-pinned
regression fixtures only when authorized:

```bash
python scripts/fetch_rainbow_fixtures.py --fixtures amber orange copper gold
PYTHONPATH=src python -m pytest tests/ -q
```

The fetcher is a helper under `scripts/`, carried in the sdist source archive
but not packaged into the wheel and not exposed as a console command. Run it
from a source checkout or an unpacked sdist.

An external corpus can be configured without copying data into the repository:

```bash
AGILENT_RAW_SAMPLE_ROOT=/path/to/inputs \
  PYTHONPATH=src python -m pytest tests -q
```

| Variable | Purpose |
| --- | --- |
| `AGILENT_RAW_SAMPLE_ROOT` | External sample-bundle root |
| `AGILENT_RAW_SAMPLE_<SAMPLE_ID>` | Per-sample path override |
| `AGILENT_RAW_SAMPLE_CACHE` | Download cache outside the source tree |
| `AGILENT_RAW_SAMPLE_INCLUDE_ALL=1` | Enable large or secondary bundles |
| `AGILENT_RAW_RUN_REAL=0` | Disable real-acquisition tests |

## Before submitting

1. Run the applicable unit and integration tests.
2. Run real-fixture tests only when you are authorized to use the acquisitions.
3. Build wheel and sdist for packaging changes and test them in fresh
   environments.
4. Update user and format-boundary documentation when behavior changes.
5. Keep generated outputs, credentials, local paths, and raw acquisitions out
   of Git.

For a decoder or format issue, include the acquisition family, relevant file
layout, expected and observed behavior, and a minimal synthetic or
redistribution-cleared reproduction. Do not attach proprietary acquisitions,
vendor binaries, credentials, or restricted patient/customer data.

## Scientific changes

Preserve source values unless a documented transformation is requested. State
units, quantization, resampling, backend selection, and known uncertainty
explicitly. Backend agreement alone must not be described as independent
instrument validation.

## Reporting security or sensitive-data issues

Do not post credentials, proprietary acquisitions, or sensitive data in public
issues. Contact the maintainers through the repository owner's private channel
and share only the minimum information needed to reproduce the concern.
