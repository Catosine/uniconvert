# Wheel Real-Output Audit — amber.D

## Scope

Wheel built from the public archive, installed into a fresh virtualenv, and exercised against the real MassHunter profile fixture `tests/fixtures/amber.D`. The exported mzML is read back independently with `pyteomics.mzml`; pymzml provides a count-only cross-check. This wheel-isolation check does **not** repeat the repository's twelve-item `real_output` readback suite.

## Result

- Status: **passed**
- Source scans: 500 (reference 500)
- Source peaks: 103000 (reference 103000)
- Matches reference counts: True
- pyteomics roundtrip all match: True
- Backend: rainbow

## Environment

- Platform: Linux-6.6.95.bck.4-rc5-amd64-x86_64-with-glibc2.35
- Python: 3.12.11 (`<workspace-root>/wheel_audit/venv/bin/python`)
- Package version: 0.1.0
- Build source: `uniconvert-alpha-source.tar.gz` (sha256 `69cc7bff7b9c35a2cf01fa1cbfe674e6f981f2101b391304f119720963d259cd`), extracted root `uniconvert/`
- Wheel: `agilent_raw-0.1.0-py3-none-any.whl` (79932 bytes, sha256 `b6091462ad6c26fca975979f4c0297cd6c4ee7f56e409b2924b95ba63b6f8548`)
- Installed from site-packages: `<workspace-root>/wheel_audit/venv/lib/python3.12/site-packages/agilent_raw/__init__.py`
- Repo `src/` on sys.path: False

### Installed distributions

| Distribution | Version |
| --- | --- |
| agilent-raw | 0.1.0 |
| numpy | 2.5.5 |
| pyteomics | 5.0.2 |
| pymzml | 2.6.1 |
| pyabf | 2.3.8 |
| psims | 1.4.0 |
| rainbow-api | 1.10.0 |
| openaraw | 2.0.0 |
| python-lzf | 0.2.6 |

## Packaging notes

The wheel `validation` extra declares: pymzml>=2.6, pyteomics>=5.0, pyabf>=2.3

- Manually installed `psims==1.4.0`: pyteomics 5.0.2 raises 'Parsing PSI formats requires psims' on mzml.read(); psims is a transitive dependency of the pyteomics PSI reader but is not declared in the wheel `validation` extra. Installed manually in the audit venv so the independent pyteomics readback could run.
- Backend extras installed to decode the MassHunter profile fixture: masshunter, rainbow, lzf

## Conversion

- Output: `<workspace-root>/wheel_audit/output/amber.wheel.mzML`
- Spectra written: 500
- Bytes: 2184384
- sha256: `5aed44a1e8599b6d7ecaa90b8f75d8423e729a92a98df84ccf96dd170f3230ab`
- Elapsed (convert): 0.2526895240000613

## pyteomics readback

- Spectra read back: 500
- Peaks read back: 103000
- RT first/last (s): 2.452 / 252.154
- Count match: True
- Peak match: True
- RT match: True
- Array match: True
- Mismatches: 0

## Secondary reader (count only)

- pymzml: 500

## Source metadata

- Format: agilent-masshunter-acqdata
- Instrument: None
- Acquisition time: None
- MS levels: [1]
- Polarities: ['negative']
- Negative intensity points: 0

## Scope note

This check proves the wheel-installed package converts the amber fixture and that the exported mzML round-trips losslessly through an independent parser. It does not prove vendor-instrument scientific accuracy for every Agilent variant, and it covers one fixture and one format only.
