# Performance measurement protocol

This document describes the reproducible comparison methodology between
UniConvert and MSConvert (ProteoWizard `msconvert`) implemented by
`tools/compare_performance.py`. The tool only collects numbers under the same
protocol; whether a conclusion holds depends on whether the samples, hardware,
and environment match this protocol.

`tools/compare_performance.py` is a developer benchmark tool under `tools/`.
It is carried in the sdist source archive but is not packaged into the wheel and
not exposed as a console command; run it from a source checkout or an unpacked
sdist (the examples below set `PYTHONPATH=src`), not from an installed package.

## Goals

- Compare the two tools on the **same machine, same batch of input samples,
  same output format**; currently only the commonly supported **mzML** is
  compared; other formats are not included.
- Fix the same set of **precision and compression** (32/64-bit float,
  zlib/none) and forward them to each tool; the full command line for every
  round is recorded in the report so flag equivalence can be checked.
- Measure **read-only decoding** (open acquisition, stream spectra, write no
  file) and **read+write conversion** (produce the full mzML) separately, so
  write cost is not mixed into decode cost.
- Repeat each round multiple times and report the **median** elapsed time,
  spectra/second, points/second; concurrency is recorded as an explicit
  parameter, and a single-threaded implementation is not dressed up as
  parallel.
- Run **correctness checks** before trusting speed: return code, output
  existence, mzML parseability, spectrum count match against source. Any round
  that skips writing or loses spectra is marked invalid and excluded from the
  median; data integrity is not lowered for speed.

## Measurement methodology

| Item | Methodology |
| --- | --- |
| Input | Acquisition directory or file given on the command line; input byte count summed recursively |
| Output format | mzML only; both tools write the same format |
| Precision | `--precision 32\|64`, forwarded to the UniConvert writer option and MSConvert `--32/--64` |
| Compression | `--compression zlib\|none`, forwarded to the UniConvert writer option and MSConvert `--zlib/--nocompress` |
| Concurrency | `--concurrency N`; the UniConvert core path is single-process single-threaded, and the recorded value does not represent parallelism; MSConvert maps to `--threads N` |
| Rounds | `--rounds N` (default 3); metrics take the median over valid rounds |
| Mode | `read-write` (default), `read-only`, `both` |
| Timing | Each round wraps one independent process invocation in `time.perf_counter()` |
| Points | Sum of spectra `defaultArrayLength`; structural count, base64 arrays are not decoded for numeric checking |

### Recorded environment and run conditions

The report's `environment` / `protocol` sections record fixed: Python version
and interpreter path, OS and platform, machine architecture, CPU count,
physical memory (`null` if unreadable), UniConvert version, input bytes, output
bytes, concurrency, rounds, precision, compression, cache label, per-round
command line. Results are grouped by input sample; each sample carries its
own `read_only` / `read_write` summary and a `comparison` block for that
sample; ratios are attached to the corresponding sample only and are not merged
across samples.

## Cache labels (honesty constraint)

Cache state may only be labeled according to **operations actually performed**;
an incomplete drop of caches must not be written as a cold cache:

| Label | Meaning |
| --- | --- |
| `warm-page-cache` | Rounds run back-to-back; the OS page cache is likely warm; caches are not cleared actively |
| `cold-process` | Every round is a fresh OS process (interpreter startup, imports, address-space cold start counted), but the **page cache was not cleared** |
| `cold-page-cache` | Used only when dropping caches actually succeeds; on Linux, write `3` to `/proc/sys/vm/drop_caches`, requiring root / `CAP_SYS_ADMIN` |

If `--drop-caches` requests clearing caches but fails (insufficient
privileges, non-Linux, procfs not writable), the label **downgrades to
`cold-process`**, and the attempt and failure reason are recorded in the
`drop_caches` record; the report will not contain the `cold-page-cache` label.

## Correctness checks

Each round records a `correctness` block:

- Return code; timeout or startup failure marked explicitly.
- Output existence and output byte count.
- Whether the mzML is parseable by the standard-library XML parser.
- Output spectrum count and point count.
- Whether source and output spectrum counts match (`spectra_match`).

`read-only` rounds write no output; they check the return code and parsed
spectrum/point counts. Their counts also serve as the input inventory run once
outside timing for source/output comparison in write rounds.

## No-comparison rule

If any of the following occurs, the report's `comparison.status` is
`no-comparison` and **no ratio or "faster" conclusion is emitted**:

- `--msconvert` not provided;
- Path does not exist, is not executable, or the probe cannot start;
- One side has no valid rounds;
- No valid throughput number is available for a ratio.

When a comparison does hold, the ratio is still only a descriptive median
under the recorded inputs and environment (e.g.,
`elapsed_msconvert_over_uniconvert`,
`spectra_per_second_uniconvert_over_msconvert`), not a general speed claim.

## Output and data safety

- By default **no report file is generated**; only a summary is printed to the
  terminal; use `--output PATH` to persist it.
- The tool **does not read historical reports**; each run produces only that
  run's results.
- Temporary outputs go to the system temp directory or the location specified
  by `--workdir`; if the report path or temp directory resolves inside this
  repository checkout, the tool refuses to write. The repository `artifacts/`
  directory is not used by this tool.
- Result JSON should be saved outside the repository; do not commit benchmark
  results into version control.

## Usage examples

Run the UniConvert baseline alone (no MSConvert, `no-comparison`):

```bash
PYTHONPATH=src python tools/compare_performance.py tests/fixtures/copper.D \
  --rounds 3 --mode both --precision 64 --compression zlib \
  --output /tmp/uniconvert-baseline.json
```

Provide MSConvert for same-machine comparison:

```bash
PYTHONPATH=src python tools/compare_performance.py /path/to/sample.d \
  --msconvert /path/to/msconvert --concurrency 4 \
  --precision 64 --compression zlib --rounds 5 \
  --output /tmp/perf-compare.json
```

## Unresolved boundaries

- This repository **does not ship any measured MSConvert comparison numbers**;
  there is no historical benchmark harness or report in the repository to read.
  Any claim that "UniConvert is faster/slower than MSConvert" must come from a
  comparison report run under this protocol in the same environment.
- The equivalence between MSConvert command-line flags (precision, compression,
  threads) and UniConvert writer options is a best-effort mapping; the full
  command line is retained in the report, and flag semantics take precedence
  over the command line.
- Point counts are structural counts of `defaultArrayLength`, not per-point
  numeric checking of peak intensity/m/z; numeric-level consistency belongs
  to the independent verification layer, outside this performance protocol.
- `read-only` mode produces no mzML, so there is no output byte count or write
  cost.
- Numbers across different hardware, OS, Python versions, and sample scales
  cannot be compared directly; cross-environment comparison must be read
  together with the `environment` section.
- Hardware fields such as physical memory and CPU are recorded `null` when
  unreadable, not guessed.
- The tool uses only the Python standard library; it does not depend on
  reference parsers such as pymzML/pyteomics.
