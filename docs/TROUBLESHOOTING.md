# Troubleshooting

Start by checking whether UniConvert recognizes the acquisition and which
optional backend is being used:

```bash
uniconvert info path/to/sample.D
uniconvert formats
```

Record the command, Python version, operating system, backend, and complete
error text when reporting a problem. Do not attach restricted raw acquisitions.

## Common errors

| Symptom | Likely cause | Action |
| --- | --- | --- |
| `DependencyError` for OpenARaw or Rainbow | Optional MassHunter backend is absent | Install `.[masshunter]` from the source checkout |
| `DependencyError` for LZF | Profile data require the LZF codec | Install `.[lzf]` or a backend extra that provides it |
| `UnsupportedFormatError` | The container/layout is not supported | Compare the files with `docs/FORMAT_SUPPORT.md`; do not rename an unknown layout to force detection |
| `FormatError` for truncation or inconsistent arrays | The acquisition is corrupt or an unsupported variant | Re-export the source and retain the complete error for diagnosis |
| ABF rejects a time grid | ABF1 requires compatible uniform grids | Use mzML/CSV, or explicitly request the documented linear-resampling option if appropriate |
| Spectrum-to-ABF conversion is rejected | ABF1 is not an m/z spectrum container | Export spectra to mzML, MGF, MSP, MS1/MS2, or CSV |
| Exit code 3 | Output already exists | Use `--overwrite` only when replacement is intended |
| Exit code 4 | Output extension or input format is unsupported | Set `--format` explicitly for a supported writer |
| Exit code 7 | Input path is missing | Check the path and mounted data location |

## Platform status

Linux and macOS are the supported targets; Windows is outside the current
contract. The macOS runners are covered by the CI matrix and static workflow
checks in this repository, not by a local Linux development run. A CI matrix
entry is not proof that a platform passed for a particular commit: check the
repository's actual Actions result before claiming hosted macOS validation.

## Real-sample tests

Missing optional acquisitions produce explicit skips, not synthetic passes.
The `AGILENT_RAW_SAMPLE_ROOT` and per-sample / cache overrides are documented
in [CONTRIBUTING.md](../CONTRIBUTING.md).

## Data safety and licensing

Raw fixtures, converted signals, credentials, local paths, and generated logs
must not be committed. The upstream source-code license does not grant
redistribution rights for measurement data; see [NOTICE.md](../NOTICE.md).

For architecture and scientific limits, use
[ARCHITECTURE.md](ARCHITECTURE.md),
[FORMAT_SUPPORT.md](FORMAT_SUPPORT.md), and
[INTERFACE_CONTRACT.md](../INTERFACE_CONTRACT.md).
