# Real Agilent test fixtures

These unmodified fixtures come from the public `rainbow-api` test corpus:

- Upstream repository: https://github.com/evanyeyeye/rainbow
- Upstream tree: https://github.com/evanyeyeye/rainbow/tree/main/tests/inputs
- Upstream version under test: rainbow-api 1.10.0
- Upstream license: LGPL-3.0-or-later; see https://github.com/evanyeyeye/rainbow/blob/main/COPYING and https://github.com/evanyeyeye/rainbow/blob/main/COPYING.LESSER

| Fixture | Shape | Why included |
|---|---|---|
| `orange.D` | ChemStation LC-MS, `MSD1.MS` | Legacy big-endian `.ms` decoder and mzML end-to-end test |
| `copper.D` | MassHunter `AcqData`, `MSScan.bin`/`MSPeak.bin`/`MSProfile.bin` | Centroid spectra with per-scan m/z labels |
| `gold.D` | MassHunter `AcqData`, `MSScan.bin`/`MSPeak.bin`/`MSProfile.bin` | Second independent per-scan centroid layout test |
| `amber.D` | MassHunter `AcqData`, `MSProfile.bin` | Profile/LZF fallback and regression test |

The fixture data remain under their upstream license and are not relicensed by this project's own source-code license. Larger public acquisitions are intentionally not committed; external validation scripts should record dataset URL and checksum.
