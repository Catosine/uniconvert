# Real Agilent test fixtures

These unmodified fixtures come from the public `rainbow-api` test corpus:

- Upstream repository: https://github.com/evanyeyeye/rainbow
- Upstream tree: https://github.com/evanyeyeye/rainbow/tree/main/tests/inputs
- Upstream version under test: rainbow-api 1.10.0
- Upstream source-code license: LGPL-3.0-or-later; see https://github.com/evanyeyeye/rainbow/blob/main/COPYING and https://github.com/evanyeyeye/rainbow/blob/main/COPYING.LESSER
- Fixture-data license: **no separate data license or redistribution grant was found in the upstream corpus**. The data license must not be inferred automatically from the source-code license. These local validation copies require a redistribution review before a public release; downstream release automation should replace them with explicitly open fixtures or fetch them from upstream with provenance checking.

| Fixture | Shape | Why included |
|---|---|---|
| `orange.D` | ChemStation LC-MS, `MSD1.MS` | Legacy big-endian `.ms` decoder and mzML end-to-end test |
| `copper.D` | MassHunter `AcqData`, `MSScan.bin`/`MSPeak.bin`/`MSProfile.bin` | Centroid spectra with per-scan m/z labels |
| `gold.D` | MassHunter `AcqData`, `MSScan.bin`/`MSPeak.bin`/`MSProfile.bin` | Second independent per-scan centroid layout test |
| `amber.D` | MassHunter `AcqData`, `MSProfile.bin` | Profile/LZF fallback and regression test |

The upstream source code is LGPL-3.0-or-later; the fixture **data** have no separately stated data license. This distinction must remain in all release documentation. No Agilent proprietary DLL, SDK, executable, or vendor binary blob is included.
