# UniConvert

[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://github.com/Catosine/uniconvert/blob/main/pyproject.toml)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](https://github.com/Catosine/uniconvert/blob/main/LICENSE)
[![Status: Alpha](https://img.shields.io/badge/status-alpha-orange.svg)](https://github.com/Catosine/uniconvert)

**Agilent `.D` decoding and format conversion for Python.**

Read ChemStation and MassHunter acquisitions, and convert supported data to
mzML, common peak-list formats, CSV, or explicitly lossy ABF1 chromatographic
channels. The Python distribution, import package, and command-line executable
share one name: `uniconvert`.

> **Project status:** Alpha. The public API and format coverage may change.
> This is a focused reader/converter, not a universal converter for every
> Agilent instrument, firmware version, or acquisition layout.

## Supported data and formats

| Input | Typical files | Output paths |
| --- | --- | --- |
| ChemStation legacy GC/LC-MSD | `data.ms`, `MSD1.MS` | mzML, MS1, MS2, MGF, MSP, CSV; derived TIC to ABF1 when the time grid is compatible |
| MassHunter AcqData | `AcqData/MSScan.bin` with `MSProfile.bin` or `MSPeak.bin` | mzML, MS1, MS2, MGF, MSP, CSV; native chromatograms or derived TIC to ABF1 |
| Auxiliary chromatographic channels | Supported `.CH`, `.UV`, and DAD-only AcqData layouts | ABF1 chromatographic channels |

MS2 output is available only when the acquisition contains decoded MS/MS
spectra. Text peak-list formats use documented decimal formatting and should
not be treated as bit-for-bit copies of the source arrays.

**ABF1 is a lossy chromatographic export, not a mass-spectrum container.**
ABF export uses signed 16-bit quantization, requires compatible time grids,
and only resamples when explicitly requested. ABF2 is not supported.

See the [format support matrix](docs/FORMAT_SUPPORT.md) for backend selection,
decoded fields, output semantics, and known limitations.

## Installation

UniConvert requires **Python 3.10 or newer** and targets Linux and macOS.

Install from a source checkout:

```bash
git clone https://github.com/Catosine/uniconvert.git
cd uniconvert
python -m pip install .
```

The core installation requires NumPy. Install the optional MassHunter
backends when needed:

```bash
python -m pip install ".[masshunter]"
```

The desktop interface is an optional extra; a core-only install does not pull
in Qt:

```bash
python -m pip install ".[ui]"
```

For development and independent readback tools:

```bash
python -m pip install -e ".[dev,validation]"
```

## Quick start

### Command line

Inspect an acquisition and list the formats available in the current
installation:

```bash
uniconvert info path/to/sample.D
uniconvert formats
```

Convert spectra to mzML or MGF:

```bash
uniconvert convert path/to/sample.D sample.mzml --progress
uniconvert convert path/to/sample.D sample.mgf
```

The output format is inferred from the filename extension. It can also be set
explicitly with `--format`; run `uniconvert convert --help` for writer-specific
options.

### Desktop interface

With the `ui` extra installed, launch the local desktop window:

```bash
uniconvert-ui            # or: python -m uniconvert.ui.app
```

Samples are staged in a pending list; on start they expand into independent
subtasks for each selected output format (multi-select), with per-format
`by_format` output directories, conflict precheck, and batch status
(including a `partial` result when some subtasks fail). The interface shows
progress and results and exports a local diagnostic feedback ZIP. Conversion
runs on the machine; no sample or output is uploaded. The operation flow,
settings, log and feedback contents, and redaction limits are documented in
[docs/UI.md](docs/UI.md).

### Python

```python
from uniconvert import convert, open_raw

# Stream spectra without loading the full acquisition into memory.
with open_raw("path/to/sample.D") as reader:
    for spectrum in reader:
        print(
            spectrum.scan_id,
            spectrum.ms_level,
            spectrum.retention_time,
            spectrum.mz_array.shape,
        )
        break

# Convert through the same reader and writer registry used by the CLI.
result = convert(
    "path/to/sample.D",
    "sample.mzml",
    output_format="mzml",
)

print(result.spectra_written, result.chromatograms_written)
```

Spectrum arrays are NumPy arrays, and retention times are expressed in seconds
in the shared data model. The full data model and error surface are described
in [INTERFACE_CONTRACT.md](INTERFACE_CONTRACT.md).

### Quickstart notebook

`notebooks/quickstart.ipynb` walks the public reader and conversion APIs with a
built-in deterministic synthetic sample, so a clean clone runs offline.
Install the notebook extras to execute it:

```bash
python -m pip install -e ".[notebook]"
```

## Development and testing

```bash
python -m pip install -e ".[dev,validation]"
PYTHONPATH=src python -m pytest tests/ -q
```

Real measurement data are not bundled with the source distributions. Tests
that require optional acquisitions skip cleanly when those files are absent.
For an authorized local fixture setup:

```bash
python scripts/fetch_rainbow_fixtures.py --fixtures amber orange copper gold
PYTHONPATH=src python -m pytest tests/ -q
```

`scripts/fetch_rainbow_fixtures.py` is a contributor/CI helper. It is carried
in the sdist source archive but is not packaged into the wheel and is not
exposed as a console command; run it from a source checkout or an unpacked
sdist, not from an installed package.

See [CONTRIBUTING.md](CONTRIBUTING.md) for development setup, data-safety
rules, and the real-sample environment variables.

## Documentation

- [Format support and scientific boundaries](docs/FORMAT_SUPPORT.md)
- [Architecture and backend selection](docs/ARCHITECTURE.md)
- [Desktop interface: features, logs, feedback and setup](docs/UI.md)
- [ABF1 export, quantization, and compatibility](docs/ABF.md)
- [Troubleshooting](docs/TROUBLESHOOTING.md)
- [Quickstart notebook](notebooks/quickstart.ipynb)
- [Changelog](CHANGELOG.md)

## License and notices

The original project source code is released under the
[MIT License](LICENSE).

Optional backends and validation tools retain their own licenses; see
[NOTICE.md](NOTICE.md) for attribution and licensing details. Measurement
data are not covered by the source-code license and are not redistributed with
the package.
