# agilent-raw benchmarks

Decoding- and writing-stage benchmarks for the Agilent raw reader/writer
stack. This directory owns exactly three implementation files plus its test
module:

| File | Purpose |
|---|---|
| `bench_decode.py` | Pure-decode fairness benchmark (open / decode / e2e) |
| `bench_write.py` | mzML write benchmark — **gated off while the writer is under repair** |
| `tests/test_benchmarks.py` | Smoke tests, FD-leak check, read-back and guard tests |
| `tests/test_benchmark_repair.py` | Regression locks for the fairness repairs (source bytes, delegate backend, RSS provenance, cold-cache labeling, zero-scan guard, cross-basis comparison) |

> **Current status (2026-12-17):** the mzML writer in this checkout has
> reported mismatched-tag failures: the spectrum count / offset backfill
> seeks over the placeholder slot and overwrites following XML tag bytes.
> Per the performance acceptance rules, **no write throughput is published
> against a writer that has not passed an independent read-back round-trip**.
> `bench_write.py` records every write backend as `blocked` with that reason;
> no output file is created on the suspended path. Decode benchmarks are
> unaffected and are the only performance numbers reported below.

## 1. Hard rules (no fake speed-up)

1. **No scan or peak is dropped for timing.** Every yielded spectrum is
   validated (equal array lengths, finite values, m/z ≥ 0) and counted; a
   mismatch between metadata scan count and iterated spectra is raised as an
   integrity error.
2. **No precision is lowered for the benchmark.** Arrays stay `float64`;
   writer precision/compression are recorded in the report and kept identical
   across compared backends.
3. **No validation is skipped.** The same integrity checks run on the timing
   pass and the equivalence pass.
4. **Same data, same hardware, equivalent output.** One report runs all
   backends against the same fixture on the same machine; comparisons only
   use comparable representations.
5. **Synthetic and real results are reported in separate sections.**
   Synthetic numbers measure harness plumbing only, are flagged
   `provisional: true`, and must never be quoted as vendor-file throughput.
6. **Blocked/infeasible backends carry a human reason.** Missing metrics are
   `null`; they are never imputed.

## 2. Metrics

| Metric | Definition |
|---|---|
| `open_s` | Container construction: header parse / index build, before the first spectrum. Backends that decode during open report `stage_separable: false`. |
| `decode_s` | Iteration and array materialisation for all spectra (median over `--runs`). |
| `e2e_s` | `open_s + decode_s` (decode bench) or write stage (write bench). |
| `scans` / `peaks` | Decoded spectrum count and declared peak count. `peak_basis` distinguishes `raw-pairs` from `binned-grid-nonzero`; peak counts and peak rates are **not** comparable across bases. |
| `delegate_backend` | Backend that actually served the `agilent` contract reader (`openaraw` / `rainbow` / `chemstation` / `auxiliary`); peer runners mirror their own backend name here. The comparator matches the wrapper delegate against the peer backend name, so an agilent wrapper over rainbow/chemstation is not raced against that delegate. |
| `spectra_per_s` / `peaks_per_s` | Rates over `decode_s`; `*_e2e` variants divide by `e2e_s` so non-separable backends are not flattered. Cross-basis peak/payload rates are withheld both at entry level (non-reference basis: `peaks_per_s`, `peaks_per_s_e2e`, `payload_mb_per_s`, `payload_mb_per_s_e2e` are `null`, flagged `basis_rates_withheld`) and in the `comparisons` section; scan/s rates are retained. |
| `payload_mb_per_s` | Decoded payload proxy: `peaks × 16 B` (f64 m/z + f64 intensity) over elapsed time. |
| `source_bytes` / `source_mb_per_s` | MS-bearing source bytes, recursively counted: legacy `*.ms`; AcqData `MSProfile.bin`, `MSPeak.bin`, `MSScan.bin` (scan index), `MSMassCal.bin`. Metadata XML/XSD are excluded. `source_mb_per_s` divides source bytes by elapsed time (disk-read proxy, not decoded payload). |
| `rss_sample_mb` / `rss_source` / `rss_note` | RSS sample and its provenance. `rss_source` is `peak_rss` (real high-water mark), `current-rss-sample` (instantaneous RSS; the platform exposes no high-water source) or `ru_maxrss`. The current backend's decoded arrays are released before the RSS sample, but RSS remains a **whole-process** figure accumulated across the synthetic pass and earlier backends/repeats; it cannot be attributed to one backend. The legacy `peak_rss_mb` alias is populated only when `rss_source == "peak_rss"`; otherwise it is `null`, so an instantaneous sample cannot be read as a peak high-water mark. |
| `cold_cache_invalidated` / `cache_note` | `cold_cache_invalidated: true` only when page caches were actually dropped before timing. Without root `drop_caches` the run is recorded `cache: "unsupported"`, timing metrics are `null`, and `cache_note` explains why; no `cold` label is echoed over a warm timing. |
| `output_bytes` / `compression_ratio` | Write stage only: output size and `output_bytes / payload_bytes`. |
| `readback` | Write stage only: independent pyteomics re-parse. Counts are checked first, then m/z, intensity and RT are compared pointwise within tolerances. `mode: pointwise` + `status: match` supports a lossless claim (`fidelity_status: verified`); `status: mismatch` downgrades the entry to `error`; `mode: count-only` blocks any fidelity claim even when counts match. |

Cache note: default runs are **warm** (in-process repeats). A true cold-cache
run needs root to drop page caches (`/proc/sys/vm/drop_caches`); the bench
records `cache: "warm"` and does not claim cold numbers without that step.
`--cache cold` without drop capability is marked `unsupported`/warm with
`decode_s: null`, never a fabricated cold measurement.

## 3. Reproduction

```bash
# Synthetic smoke only (no vendor file)
python benchmarks/bench_decode.py --no-fixture --runs 3

# Real fixture, all available backends, JSON report
python benchmarks/bench_decode.py \
    --fixture tests/fixtures/orange.D --runs 3 \
    --json-out bench_decode_orange.json

# Write bench: suspended by default; records blocked reasons only
python benchmarks/bench_write.py --no-fixture --json-out bench_write.json

# Developer-only opt-in (results stay provisional; do not publish)
python benchmarks/bench_write.py --allow-experimental-writer
```

Run the tests:

```bash
PYTHONPATH=src python -m pytest tests/test_benchmarks.py -q
```

## 4. Measured results

Environment (recorded in each JSON report under `environment`):

- Python 3.12.11, NumPy 1.26.4, Linux x86_64 (glibc 2.35), 2 vCPU
- `--runs 3`, median reported; warm cache

### 4.1 Real fixture: `tests/fixtures/orange.D` (ChemStation LC-MS)

Source: `MSD1.MS` 1,150,174 bytes (plus two 4,741-byte `ACQ.MS` partials).
469 scans. Upstream fixture provenance: rainbow-api test corpus,
https://github.com/evanyeyeye/rainbow (LGPL-3.0-or-later; see
`tests/fixtures/README.md`).

| Backend | Peak basis | Scans | Peaks | open s | decode s | e2e s | peaks/s (decode) | peaks/s (e2e) | src MB/s (e2e) | RSS sample MB (`rss_source`) |
|---|---|---|---|---|---|---|---|---|---|---|
| agilent (contract reader) | raw-pairs | 469 | 282,512 | 0.083 | 0.149 | 0.232 | 1.90M | 1.22M | 4.77 | 30.0 (`current-rss-sample`) |
| rainbow-api 1.10.0 | binned-grid-nonzero | 469 | 248,409 | 0.613 | 0.015 | 0.627 | 17.14M | 0.396M | 1.76 | 33.8 (`current-rss-sample`) |
| openaraw wheel 2.0.0 | — | blocked: `RuntimeError: parse error: AcqData directory not found` |

**Fairness reading (do not overstate):**

- The two readers use different peak bases (raw pairs vs 1-Da binned
  nonzero), so the report `comparisons` section marks this pair
  `not_comparable` and publishes **no** peak-rate multiplier and no e2e
  speedup between them. Scan count and RT range are the only cross-checked
  quantities here.
- Rainbow's `decode_s` (0.015 s / 17.14M peaks/s) **is not comparable**:
  `rb.read()` already decoded the bundle into a dense `(scan × m/z grid)`
  matrix; the stage-separable flag is `false` for that backend. Quoting its
  decode-only rate as a speed advantage would be misleading.
- openaraw targets the modern `AcqData` layout; orange.D is a legacy
  ChemStation bundle, so its blockage is a format-scope mismatch, not a
  performance result. The blocked entry keeps the human-readable reason and
  null scan/peak/throughput fields.
- RSS figures above are whole-process instantaneous samples
  (`current-rss-sample` on this Linux; no `peak_rss` high-water source), not
  per-backend high-water marks.
- This is one small fixture (sub-second), warm cache, few repeats. No 100×
  claim follows from it; the 100× figure is a stretch goal only, to be
  evaluated on corpus-sized acquisitions with the same fairness controls.

### 4.2 AcqData regression fixtures (synthetic checkout fixtures, not vendor runs)

| Fixture | agilent delegate | agilent scans / peaks | rainbow scans / peaks | openaraw status |
|---|---|---|---|---|
| `copper.D` | rainbow | 4 / 112 | 4 / 112 | blocked: `Cannot determine record stride for payload len 1024` |
| `gold.D` | rainbow | 3 / 112 | 3 / 112 | blocked: `Cannot determine record stride for payload len 768` |
| `amber.D` | rainbow | 500 / 103,000 | 500 / 103,000 | blocked: `Cannot determine record stride for payload len 96000` |

The rainbow runner reads these bundles with `hrms=True, centroid=True` and
walks each scan through `scan(i)` / `mass_labels(i)` (per-scan m/z axis), the
same accessor the internal adapter uses; a bundle that decodes to zero scans
is recorded `error`/`blocked`, not `ok`. The agilent entries record
`delegate_backend` so the openaraw→rainbow fallback is visible.

These fixtures exercise our own reader's layout handling; openaraw cannot
parse the synthetic record geometry. They are regression coverage, **not**
performance benchmarks. Peak counts on copper/gold remain subject to the
open correctness blockers B02/B03 and must not be used as a throughput base.

### 4.3 Synthetic smoke (provisional, plumbing only)

120 scans, 12,598 generated peaks (fixed seed 20261217). Median decode
0.0087 s, ≈ 1.45M peaks/s, whole-process RSS sample ≈ 19.9 MB
(`current-rss-sample` unless the platform exposes a high-water source).
Run-to-run timing varies widely (0.0011–0.0156 s) because the workload is
tiny; treat these as a harness smoke signal, not a throughput measurement.

## 5. Blocked / infeasible items and reasons

| Item | Status | Reason |
|---|---|---|
| agilent-mzml write benchmark | blocked (suspended) | Writer under repair: mismatched-tag failures; count/offset backfill overwrites XML tag bytes. Enable only after CI read-back round-trip passes. |
| msconvert comparison | blocked | `msconvert` not on PATH; the contract forbids downloading vendor binaries. msconvert also converts whole files, not in-memory iterators, so it belongs to the corpus-stage harness. |
| openaraw on ChemStation fixtures | blocked | Format scope: openaraw reads `AcqData/`, not legacy `.ms` bundles. |
| openaraw on synthetic AcqData fixtures | blocked | Synthetic record geometry does not match real vendor stride; record-stride parse error. |
| Cold-cache timing | not measured | Needs root `drop_caches`; without it `--cache cold` is marked `unsupported`/warm, timings are null and `cache_note` explains. Current runs are warm-cache only. |

## 6. Enabling write benchmarks later

Checklist before flipping `WRITER_SUSPENDED = False` in `bench_write.py`:

1. Writer fixes the count/offset backfill so placeholder padding never
   overwrites tag bytes; the 16 mismatched-tag failures are gone.
2. CI runs the independent pyteomics read-back round-trip: scan count and peak
   count match the input on every fixture.
3. Write benchmark records identical compression/precision across backends,
   and `readback.status == "match"` before any write metric is reported.
4. Any provisional/experimental result is kept out of published summaries.

## 7. Reference evidence

- rainbow-api: https://pypi.org/project/rainbow-api/ ·
  https://github.com/evanyeyeye/rainbow ·
  https://rainbow-api.readthedocs.io/
- OpenARaw: https://pypi.org/project/openaraw/ ·
  https://github.com/Sigilweaver/OpenARaw ·
  https://sigilweaver.app/openaraw/docs/
- ProteoWizard msconvert: https://proteowizard.sourceforge.io/tools/msconvert.html
- pyteomics (independent read-back parser):
  https://github.com/levitsky/pyteomics ·
  https://pyteomics.readthedocs.io/
- PSI mzML 1.1: https://www.psidev.info/mzML
- Contract: `INTERFACE_CONTRACT.md` v0.1 in the repository root.
