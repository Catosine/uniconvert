# Format support and scientific boundaries

UniConvert is a focused Agilent reader/converter, not a universal instrument
format exchange. Support is limited to the layouts and transformations listed
here and in the API documentation.

## Inputs

| Input family | Typical payload | Backend and coverage |
| --- | --- | --- |
| ChemStation legacy GC/LC-MSD | `data.ms`, `MSD1.MS`, related legacy `.ms` files | Python/NumPy decoder for supported Scan/SIM peak lists, retention time, and TIC |
| MassHunter AcqData | `AcqData/MSScan.bin` with `MSProfile.bin` or `MSPeak.bin` | Optional OpenARaw and Rainbow backends for supported centroid/profile layouts and native metadata |
| Auxiliary chromatographic channels | Supported `.CH`, `.UV`, and DAD-only AcqData layouts | UV/DAD, FLD, FID, CAD, ELSD, RID, and related channels through the applicable backend |

Container detection prefers documented legacy evidence when both legacy and
AcqData payloads are present. Unsupported strides, compression variants, or
inconsistent records raise explicit errors; UniConvert does not guess a layout
or return a silent empty acquisition.

## Outputs

| Output | Data | Boundary |
| --- | --- | --- |
| mzML | Spectra and applicable precursor metadata | PSI-MS output with configurable precision/compression |
| MS1, MS2 | Text peak tables | Documented decimal formatting and format-specific metadata limits |
| MGF | MS/MS peak lists | Only fields supported by the shared model and MGF dialect |
| MSP | Spectrum-library text | Not a lossless copy of all native metadata |
| CSV | Long-format peak table | One row per peak with explicit retention-time units |
| ABF1 | Chromatographic channels or derived TIC | Signed-int16, lossy, uniform-grid contract; ABF2 unsupported |

## MS/MS metadata

Precursor m/z, charge, parent-scan links, isolation fields, collision energy,
and activation are optional model fields. They are emitted only when supported
by decoded source evidence. A narrow validated acquisition layout must not be
generalized to all Q-TOF or AutoMS2 variants.

An `ms_level=2` label alone is not evidence of a true MS/MS acquisition. Missing
precursor or activation evidence remains unknown rather than being inferred from
an unrelated export.

## Scientific and validation limits

- Retention times are seconds in the shared model; native minute values are
  converted at the reader boundary.
- Scan and SIM streams remain distinct and are not deduplicated as repeated scans.
- Finite negative intensities are preserved unless a documented source rule
  defines them as missing values.
- Text exports use documented formatting and are not bit-for-bit source arrays.
- ABF quantization and optional linear resampling are disclosed transformations,
  not raw or lossless intensities.
- Fixture and backend agreement covers only the tested acquisitions. It is not
  universal format coverage or independent instrument truth.

See [ARCHITECTURE.md](ARCHITECTURE.md) for reader routing and the shared data
model, [ABF.md](ABF.md) for ABF1 quantization and resampling details, and
[TROUBLESHOOTING.md](TROUBLESHOOTING.md) for unsupported layouts and dependency
errors.
