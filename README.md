# UniConvert

[![CI](https://github.com/Catosine/uniconvert/actions/workflows/ci.yml/badge.svg)](https://github.com/Catosine/uniconvert/actions/workflows/ci.yml)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://github.com/Catosine/uniconvert/blob/main/pyproject.toml)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](https://github.com/Catosine/uniconvert/blob/main/LICENSE)
[![Status: Alpha](https://img.shields.io/badge/status-alpha-orange.svg)](https://github.com/Catosine/uniconvert)

**Agilent .D decoding and format conversion for Python.**

Read ChemStation and MassHunter acquisitions, and convert supported data to mzML, common peak-list formats, CSV, or explicitly lossy ABF1 chromatographic channels.

The Python distribution, import package, and command-line executable share one name: `uniconvert`.

> **Project status:** Alpha. The public API and format coverage may change. This is a focused reader/converter, not a universal converter for every Agilent instrument, firmware version, or acquisition layout.

## Why UniConvert?

- **Python-native core:** a small, NumPy-based data model with no vendor DLL or executable requirement.
- **Multiple input families:** ChemStation legacy MS, MassHunter AcqData, and supported auxiliary chromatographic channels.
- **Streaming API:** process spectra and chromatograms without loading an entire acquisition into memory.
- **CLI and Python API:** use the same conversion paths interactively or in automated workflows.
- **Explicit failure behavior:** unsupported layouts, missing dependencies, invalid time grids, and incompatible data types raise clear errors instead of silently producing empty or misleading output.
- **Reproducible validation:** synthetic tests, opt-in real-sample tests, independent readers, and executable notebooks are part of the development workflow.

## Supported data and formats

| Input | Typical files | Output paths |
| --- | --- | --- |
| ChemStation legacy GC/LC-MSD | `data.ms`, `MSD1.MS` | mzML, MS1, MS2, MGF, MSP, CSV; derived TIC to ABF1 when the time grid is compatible |
| MassHunter AcqData | `AcqData/MSScan.bin` with `MSProfile.bin` or `MSPeak.bin` | mzML, MS1, MS2, MGF, MSP, CSV; native chromatograms or derived TIC to ABF1 |
| Auxiliary chromatographic channels | Supported `.CH`, `.UV`, and DAD-only AcqData layouts | ABF1 chromatographic channels |

MS2 output is available only when the acquisition contains decoded MS/MS spectra. Text peak-list formats use documented decimal formatting and should not be treated as bit-for-bit copies of the source arrays.

**ABF1 is a lossy chromatographic export, not a mass-spectrum container.** ABF export uses signed 16-bit quantization, requires compatible time grids, and only resamples when explicitly requested. ABF2 is not supported.

See the [format support matrix](docs/FORMAT_SUPPORT.md) for backend selection, decoded fields, output semantics, and known limitations.

## Installation

UniConvert requires **Python 3.10 or newer**. Install from a source checkout:

```bash
git clone https://github.com/Catosine/uniconvert.git
cd uniconvert
python -m pip install .
```

The core installation requires NumPy. Install the optional MassHunter backends when needed:

```bash
python -m pip install ".[masshunter]"
```

For development and independent readback tools:

```bash
python -m pip install -e ".[dev,validation]"
```

The project targets Linux and macOS. Refer to the [platform and troubleshooting notes](docs/TROUBLESHOOTING.md) for the current validation status.

## Quick start

### Command line

Inspect an acquisition and list the formats available in the current installation:

```bash
uniconvert info path/to/sample.D
uniconvert formats
```

Convert spectra to mzML or MGF:

```bash
uniconvert convert path/to/sample.D sample.mzml --progress
uniconvert convert path/to/sample.D sample.mgf
```

The output format is inferred from the filename extension. It can also be set explicitly with `--format`; run `uniconvert convert --help` for writer-specific options.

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

Spectrum arrays are NumPy arrays, and retention times are expressed in seconds in the shared data model.

## Documentation

- [Format support and scientific boundaries](docs/FORMAT_SUPPORT.md)
- [Architecture and backend selection](docs/ARCHITECTURE.md)
- [ABF1 export, quantization, and compatibility](docs/ABF.md)
- [CLI and testing guide](docs/CLI_TESTING.md)
- [Troubleshooting](docs/TROUBLESHOOTING.md)
- [Quickstart notebook](notebooks/quickstart.ipynb)
- [Validation layers and real-sample setup](docs/VALIDATION.md)
- [Acceptance summary](docs/ACCEPTANCE.md)
- [Packaging and release guide](docs/RELEASE.md)
- [Changelog](CHANGELOG.md)

## Testing

Run the default test suite from a source checkout:

```bash
python -m pip install -e ".[dev,validation]"
PYTHONPATH=src python -m pytest tests/ -q
```

Real measurement data are not bundled with the source distributions. Tests that require optional acquisitions skip cleanly when those files are absent. For an authorized local fixture setup, use the documented downloader and checksums:

```bash
python scripts/fetch_rainbow_fixtures.py --fixtures amber orange copper gold
PYTHONPATH=src python -m pytest tests/ -q
```

Independent readback dependencies, real-sample provenance, and the distinction between synthetic and measured-data tests are described in the [validation documentation](docs/VALIDATION.md).

## Contributing

See the [contributing guide](CONTRIBUTING.md) for development setup and data-safety rules. Issues and focused pull requests are welcome. Please include:

- the acquisition family and relevant layout information;
- a minimal reproduction using synthetic or redistribution-cleared data;
- the expected and observed behavior;
- tests for new decoding or conversion behavior.

Do not attach proprietary acquisitions, credentials, vendor binaries, or other restricted material to public issues or pull requests.

## Citation

If UniConvert contributes to your research, cite the repository and the exact release tag or commit used in your analysis so that the decoding and conversion behavior can be reproduced.

## License and notices

The original project source code is released under the [MIT License](LICENSE).

Optional backends and validation tools retain their own licenses; see [NOTICE.md](NOTICE.md) for attribution and licensing details. Measurement data are not covered by the source-code license and are not redistributed with the package.
