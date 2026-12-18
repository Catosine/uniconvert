# Validation fixtures (opt-in, not redistributed)

This directory holds local copies of real Agilent validation bundles. The
bundles themselves are **never committed** to the repository; only this README
is tracked. They are downloaded on demand from the public `rainbow-api` test
corpus at a pinned upstream commit, and every file is verified by relative
path plus SHA-256 against a manifest embedded in the downloader.

## Fetch command

```
python scripts/fetch_rainbow_fixtures.py --fixtures amber orange copper gold
```

- Default download root: this directory (`tests/fixtures`), which is
  gitignored. Override with `--root <path>`.
- Existing files that match the pinned manifest are skipped; a mismatch
  refuses to overwrite unless `--force` is passed.
- Standard library only; downloads stage in a hidden sidecar directory and are
  moved into place atomically. A failed run leaves no partial target file.
- Run `python scripts/fetch_rainbow_fixtures.py --list` to inspect the pinned
  manifest without downloading.

## Provenance and rights

- Upstream repository: https://github.com/evanyeyeye/rainbow
- Pinned upstream commit: `64d45b034f74b3f004f6419ca54057178a37a2f2`
  (rainbow-api 1.10.0; the pinned per-file SHA-256 manifest is embedded in
  `scripts/fetch_rainbow_fixtures.py`)
- Upstream source-code license: LGPL-3.0-or-later. **No separate data license
  or redistribution grant was found in the upstream corpus.** The data license
  must not be inferred from the source-code license; see the fixture provenance
  note in `NOTICE.md`. These bundles are for
  local development and controlled CI only until rights are resolved or the
  samples are replaced.

| Fixture | Shape | Why included |
|---|---|---|
| `orange.D` | ChemStation LC-MS, `MSD1.MS` | Legacy big-endian `.ms` decoder and mzML end-to-end test |
| `copper.D` | MassHunter `AcqData`, `MSScan.bin`/`MSPeak.bin`/`MSProfile.bin` | Centroid spectra with per-scan m/z labels |
| `gold.D` | MassHunter `AcqData`, `MSScan.bin`/`MSPeak.bin`/`MSProfile.bin` | Second independent per-scan centroid layout test |
| `amber.D` | MassHunter `AcqData`, `MSProfile.bin` | Profile/LZF fallback and regression test |

The upstream source code is LGPL-3.0-or-later; the fixture **data** retain
their original provenance and have no separately stated data license. This
distinction must remain in all release documentation. No Agilent proprietary
DLL, SDK, executable, or vendor binary blob is included.
