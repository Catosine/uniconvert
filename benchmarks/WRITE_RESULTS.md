# Writer benchmark results — mzML write stage

> **Status: gate still suspended; figures below are experimental provisional evidence.**
> `WRITER_SUSPENDED = True` in `bench_write.py`. The numbers here were taken
> through the explicit `--allow-experimental-writer` opt-in and are flagged
> `provisional: true` in `artifacts/verification/bench_write_latest.json`.
> They must not be quoted as published vendor-file write throughput until the
> CI read-back gate and the coordinated gated-test updates land.

- Date: 2026-12-17 (Asia/Shanghai)
- Environment: Python 3.12.11, Linux x86_64 (6.6.95 kernel, glibc 2.35),
  NumPy 1.26.4, pyteomics 5.0.2, psutil 7.2.2, 2 logical CPUs
- Options held constant across backends: mzML 1.1.0, zlib compression,
  float64 arrays, warm cache, single run per fixture
- Evidence artifact: `artifacts/verification/bench_write_latest.json`
- Active tests: `tests/test_bench_write_active.py` (7 passed)

## Validation gate (run before any write number was recorded)

No throughput is reported unless the independent read-back round-trip
passes. The read-back parser is **pyteomics.mzml**, separate from the writer.

1. **Count read-back** (in the benchmark, per artifact): scan and peak counts
   from the re-parsed file must equal the input; a mismatch downgrades the
   entry to `error`.
2. **Pointwise array check** (pre-bench equivalence pass): each fixture was
   written through the contract writer and re-parsed with pyteomics; m/z and
   intensity arrays matched per scan with `np.allclose(rtol=1e-9,
   atol=1e-12)`, zero point mismatches.

| Fixture | Input scans | Read-back scans | Input peaks | Read-back peaks | Pointwise |
|---|---:|---:|---:|---:|---|
| `orange.D` (ChemStation MS) | 469 | 469 | 282,512 | 282,512 | match |
| `amber.D` (MassHunter profile) | 500 | 500 | 103,000 | 103,000 | match |

The ABF equivalent check (pyabf independent read-back) belongs to the ABF
writer path and is covered by `tests/test_abf_writer.py::test_pyabf_roundtrip`;
it is not part of this mzML write bench.

## Reported write-stage numbers (warm cache, experimental)

Stages: `open_s` = open stream + construct writer/header; `encode_s` =
isolated zlib + base64 decomposition pass over the input arrays (the body
loop encodes again inside `write_spectrum`); `write_s` = per-spectrum XML +
encode + body write; `close_s` = footer, count/offset backfill, flush;
`e2e_s` = `open_s + write_s + close_s` (write pipeline only). Source decode
time is recorded separately as `fixture_decode_s` and is **not** folded into
the write e2e.

### Synthetic smoke (plumbing only; not a vendor-throughput proxy)

| Backend | Scans | Peaks | Output bytes | write_s | e2e_s | spectra/s | peaks/s | MB/s | peak RSS (MB) | Read-back |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| agilent-mzml | 120 | 12,598 | 508,536 | 0.06264 | 0.06280 | 1,915.9 | 201,133 | 7.74 | 85.02 | match |

### Real fixtures

| Fixture | Backend | Scans | Peaks | Output bytes | open_s | encode_s | write_s | close_s | e2e_s | spectra/s | peaks/s | MB/s | peak RSS (MB) | fixture decode s | Read-back |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| `orange.D` | agilent-mzml | 469 | 282,512 | 2,796,710 | 0.00023 | 0.94785 | 1.43754 | 0.00004 | 1.43782 | 326.3 | 196,525 | 1.86 | 102.39 | 0.242 | match |
| `amber.D` | agilent-mzml | 500 | 103,000 | 2,184,378 | 0.00020 | 0.19897 | 0.42962 | 0.00003 | 0.42985 | 1,163.8 | 239,746 | 4.85 | 106.04 | 0.421 | match |

Compression ratio (output bytes / 16 bytes per peak payload): orange 0.619,
amber 1.325, synthetic 2.523. Amber profile data is incompressible, so zlib
expands it slightly; this is recorded, not “fixed” by lowering precision.

## Blocked / not measured

| Item | Status | Reason |
|---|---|---|
| `msconvert` (ProteoWizard) | **blocked** | `msconvert` is not on `PATH`; the contract forbids downloading vendor binaries. It also converts whole files, not in-memory iterators, so it belongs to the corpus-stage harness. Metrics are null; no number is imputed. |
| Cold-cache timing | **not measured** | No root `drop_caches` step is available in this environment. Every recorded timing is warm-cache; `cold_cache_invalidated` is `false` and no cold-cache figure is published. |
| Repeated-run medians | single run | `runs=1`; the 2-CPU shared host shows noticeable warm-cache variance. A standalone repeat measured orange e2e ≈ 0.420 s / RSS 90.6 MB and amber e2e ≈ 0.261 s / RSS 91.4 MB versus the merged-process figures above; treat throughput as indicative, not a stable baseline. |

## Caveats and boundaries

* RSS in the merged artifact is the process peak across the whole report run
  (synthetic + both fixtures held in the process), not an isolated per-backend
  footprint.
* Write e2e excludes source decode; do not read these as raw-to-mzML pipeline
  numbers. Decode timing lives in `bench_decode.py`.
* Synthetic arrays are random and incompressible; their compression ratio and
  throughput do not represent real acquisitions.
* This bench exercises the mzML writer only. Writer internals are reached for
  stage decomposition; no writer code was modified.

## Before lifting `WRITER_SUSPENDED = False`

1. Independent pyteomics read-back (scan count + peak count + pointwise
   arrays) passes in CI on every fixture, not just locally.
2. Gated test owners update the suspended-default expectations in
   `tests/test_benchmarks.py` and `tests/test_performance_fairness.py`.
3. Compression/precision are identical across compared backends;
   `readback.status == "match"` precedes any published write metric.
4. Experimental/provisional results stay out of published summaries.
