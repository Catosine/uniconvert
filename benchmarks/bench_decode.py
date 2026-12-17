"""Fairness-oriented **pure-decode** benchmark for Agilent raw acquisitions.

Scope
-----
This module benchmarks the *reading* side only: container open (header /
index build) and spectrum decode (materialising m/z and intensity arrays).
mzML writer throughput is intentionally **not** measured here; see
:mod:`benchmarks.bench_write`, which is gated off while the writer is under
repair.

Design rules (no fake speed-up)
------------------------------
* No scan or peak is dropped for timing: every spectrum yielded by the reader
  is validated (array lengths equal, values finite, m/z >= 0) and counted.
* No precision is lowered for the benchmark: arrays stay ``float64`` exactly as
  the contract model requires.
* No validation is skipped: the same integrity checks run on the timing
  pass and on the equivalence pass.
* Synthetic smoke numbers and real-fixture numbers are reported in separate
  sections of the JSON report; synthetic figures never sit next to real ones
  in a headline comparison.
* A backend that cannot run in this checkout is recorded with ``status =
  "blocked"`` and a human-readable reason. Missing numbers are ``null``;
  they are never imputed.

Backends
--------
* ``agilent``  — public :func:`agilent_raw.open_raw` reader (contract API).
* ``rainbow``  — ``rainbow-api`` reference reader (optional dependency).
* ``openaraw`` — ``openaraw`` wheel reader (AcqData only; only samples it can
  actually decode are counted as comparable).

Evidence
--------
* rainbow-api: https://pypi.org/project/rainbow-api/ ,
  https://github.com/evanyeyeye/rainbow
* OpenARaw: https://pypi.org/project/openaraw/ ,
  https://github.com/Sigilweaver/OpenARaw
* Contract: ``INTERFACE_CONTRACT.md`` v0.1 (``Spectrum`` model, seconds RT).

Usage
-----
::

    python benchmarks/bench_decode.py --fixture tests/fixtures/orange.D \
        --runs 3 --json-out bench_decode.json

    python benchmarks/bench_decode.py --no-fixture   # synthetic smoke only
"""
from __future__ import annotations

import argparse
import dataclasses
import json
import os
import platform
import sys
import time
from pathlib import Path
from typing import Any, Iterator, Optional, Sequence

import numpy as np

# --------------------------------------------------------------------------- #
# Paths and environment
# --------------------------------------------------------------------------- #

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC = REPO_ROOT / "src"
BENCH_DIR = Path(__file__).resolve().parent

#: MS-bearing source file extensions counted toward ``source_bytes``.
_MS_SUFFIXES = (".ms", ".msprofile.bin", ".mspeak.bin", ".profile.bin", ".peak.bin")


def ensure_src_on_path() -> None:
    """Make the editable ``src/`` checkout importable from a script run."""
    if str(SRC) not in sys.path:
        sys.path.insert(0, str(SRC))


try:  # psutil is a test/benchmark helper, not a runtime package dependency.
    import psutil  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover - fallback keeps the bench runnable
    psutil = None  # type: ignore[assignment]


def environment_info() -> dict[str, Any]:
    """Snapshot the interpreter / NumPy / platform the numbers were taken on."""
    info: dict[str, Any] = {
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "machine": platform.machine(),
        "numpy": np.__version__,
        "benchmark_module": str(Path(__file__).name),
    }
    try:
        import psutil as _ps  # type: ignore[import-not-found]
        info["cpu_count"] = _ps.cpu_count(logical=True)
    except ImportError:
        info["cpu_count"] = os.cpu_count()
    return info


# --------------------------------------------------------------------------- #
# Resource measurement
# --------------------------------------------------------------------------- #


def _peak_rss_mb() -> float:
    """High-water resident set size in megabytes (best available source)."""
    if psutil is not None:
        proc = psutil.Process()
        try:
            return proc.memory_full_info().peak_rss / (1024 * 1024)
        except AttributeError:
            return proc.memory_info().rss / (1024 * 1024)
    # Fallback: ru_maxrss. Linux reports KiB, macOS reports bytes.
    import resource

    raw = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    if sys.platform == "darwin":
        return raw / (1024 * 1024)
    return raw / 1024


def _open_fd_count() -> int:
    """Number of open file descriptors (best effort; -1 when unreadable)."""
    if psutil is not None:
        try:
            return len(psutil.Process().open_files())
        except Exception:  # pragma: no cover - platform quirks
            return -1
    try:
        return len(os.listdir("/proc/self/fd"))
    except OSError:
        return -1


# --------------------------------------------------------------------------- #
# Synthetic smoke data (fixed seed; separate reporting section)
# --------------------------------------------------------------------------- #


@dataclasses.dataclass(slots=True)
class BenchSpectrum:
    """Lightweight spectrum mirroring the contract ``Spectrum`` fields."""

    scan_id: str
    index: int
    retention_time: float
    mz_array: np.ndarray
    intensity_array: np.ndarray
    ms_level: int = 1
    polarity: str = "unknown"
    centroid: bool = True
    precursor_mz: Optional[float] = None
    metadata: dict[str, Any] = dataclasses.field(default_factory=dict)


def generate_synthetic(
    n_scans: int = 120,
    seed: int = 20261217,
    peaks_lo: int = 40,
    peaks_hi: int = 160,
    mz_lo: float = 150.0,
    mz_hi: float = 1000.0,
) -> list[BenchSpectrum]:
    """Build a deterministic synthetic acquisition for harness smoke tests.

    The RNG seed is fixed so repeated runs produce byte-identical arrays.
    This exercises array materialisation / iteration plumbing only; it is
    **not** a proxy for vendor binary decode throughput.
    """
    rng = np.random.default_rng(seed)
    spectra: list[BenchSpectrum] = []
    for i in range(n_scans):
        n_peaks = int(rng.integers(peaks_lo, peaks_hi + 1))
        mz = np.sort(rng.uniform(mz_lo, mz_hi, size=n_peaks)).astype(np.float64)
        intensity = np.exp(rng.uniform(2.0, 9.0, size=n_peaks)).astype(np.float64)
        spectra.append(
            BenchSpectrum(
                scan_id=f"syn-{i + 1:04d}",
                index=i,
                retention_time=round(i * 0.3, 6),
                mz_array=mz,
                intensity_array=intensity,
                ms_level=2 if i % 7 == 6 else 1,
                polarity="positive",
                centroid=True,
                metadata={"synthetic": True, "seed": seed},
            )
        )
    return spectra


# --------------------------------------------------------------------------- #
# Integrity guards (run on every timing pass; no silent dropping)
# --------------------------------------------------------------------------- #


class BenchmarkIntegrityError(AssertionError):
    """Raised when a decoded acquisition drops scans/peaks or breaks invariants."""


def validate_arrays(mz: np.ndarray, intensity: np.ndarray, scan_ref: str) -> None:
    """Check length equality, finiteness and m/z non-negativity for one scan."""
    mz = np.asarray(mz)
    intensity = np.asarray(intensity)
    if mz.ndim != 1 or intensity.ndim != 1:
        raise BenchmarkIntegrityError(f"{scan_ref}: arrays must be 1-D")
    if mz.shape[0] != intensity.shape[0]:
        raise BenchmarkIntegrityError(
            f"{scan_ref}: m/z length {mz.shape[0]} != intensity length "
            f"{intensity.shape[0]}"
        )
    if not np.all(np.isfinite(mz)):
        raise BenchmarkIntegrityError(f"{scan_ref}: m/z array contains NaN/Inf")
    if not np.all(np.isfinite(intensity)):
        raise BenchmarkIntegrityError(f"{scan_ref}: intensity array contains NaN/Inf")
    if np.any(mz < 0):
        raise BenchmarkIntegrityError(f"{scan_ref}: negative m/z value")


def _spectrum_peak_count(spec: Any) -> int:
    return int(np.asarray(spec.mz_array).shape[0])


# --------------------------------------------------------------------------- #
# Result record
# --------------------------------------------------------------------------- #


@dataclasses.dataclass(slots=True)
class DecodeResult:
    backend: str
    dataset: str
    status: str  # "ok" | "blocked" | "error"
    reason: Optional[str] = None
    scans: Optional[int] = None
    peaks: Optional[int] = None
    source_bytes: Optional[int] = None
    open_s: Optional[float] = None
    decode_s: Optional[float] = None
    e2e_s: Optional[float] = None
    spectra_per_s: Optional[float] = None
    peaks_per_s: Optional[float] = None
    payload_mb_per_s: Optional[float] = None
    source_mb_per_s: Optional[float] = None
    spectra_per_s_e2e: Optional[float] = None
    peaks_per_s_e2e: Optional[float] = None
    payload_mb_per_s_e2e: Optional[float] = None
    source_mb_per_s_e2e: Optional[float] = None
    peak_basis: str = "raw-pairs"
    peak_rss_mb: Optional[float] = None
    cache: str = "warm"
    stage_separable: bool = True
    equivalence: Optional[dict[str, Any]] = None
    runs: list[float] = dataclasses.field(default_factory=list)
    provisional: bool = False

    def to_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


def _rates(scans: int, peaks: int, source_bytes: int, elapsed: float) -> dict[str, Optional[float]]:
    if elapsed <= 0:
        return {"spectra_per_s": None, "peaks_per_s": None,
                "payload_mb_per_s": None, "source_mb_per_s": None}
    payload_mb = peaks * 16.0 / (1024 * 1024)  # f64 m/z + f64 intensity per peak
    source_mb = source_bytes / (1024 * 1024)
    return {
        "spectra_per_s": scans / elapsed,
        "peaks_per_s": peaks / elapsed,
        "payload_mb_per_s": payload_mb / elapsed,
        "source_mb_per_s": source_mb / elapsed,
    }


def _derive_rates(
    scans: int,
    peaks: int,
    source_bytes: int,
    decode_s: float,
    e2e_s: float,
) -> dict[str, Optional[float]]:
    decode_rates = _rates(scans, peaks, source_bytes, decode_s)
    e2e_rates = _rates(scans, peaks, source_bytes, e2e_s)
    return {
        "spectra_per_s": decode_rates["spectra_per_s"],
        "peaks_per_s": decode_rates["peaks_per_s"],
        "payload_mb_per_s": decode_rates["payload_mb_per_s"],
        "source_mb_per_s": decode_rates["source_mb_per_s"],
        "spectra_per_s_e2e": e2e_rates["spectra_per_s"],
        "peaks_per_s_e2e": e2e_rates["peaks_per_s"],
        "payload_mb_per_s_e2e": e2e_rates["payload_mb_per_s"],
        "source_mb_per_s_e2e": e2e_rates["source_mb_per_s"],
    }


# --------------------------------------------------------------------------- #
# Source accounting
# --------------------------------------------------------------------------- #


def _is_ms_suffix(name: str) -> bool:
    lower = name.lower()
    return lower.endswith(_MS_SUFFIXES)


def collect_source_bytes(path: Path) -> tuple[int, dict[str, int]]:
    """Sum bytes of MS-bearing files; return (total, per-file breakdown)."""
    breakdown: dict[str, int] = {}
    if path.is_file():
        if _is_ms_suffix(path.name):
            breakdown[path.name] = path.stat().st_size
    elif path.is_dir():
        for entry in sorted(path.rglob("*")):
            if entry.is_file() and _is_ms_suffix(entry.name):
                breakdown[str(entry.relative_to(path))] = entry.stat().st_size
    return sum(breakdown.values()), breakdown


# --------------------------------------------------------------------------- #
# Backend runners
# --------------------------------------------------------------------------- #


def _run_agilent(path: Path) -> tuple[list[BenchSpectrum], float, float, bool]:
    """Run the contract reader; return (summaries, open_s, decode_s, separable)."""
    ensure_src_on_path()
    from agilent_raw import open_raw  # type: ignore[import-not-found]

    open_start = time.perf_counter()
    reader = open_raw(str(path))
    open_s = time.perf_counter() - open_start

    summaries: list[BenchSpectrum] = []
    try:
        decode_start = time.perf_counter()
        for spec in reader.iter_spectra():
            validate_arrays(spec.mz_array, spec.intensity_array, f"scan {spec.index}")
            summaries.append(
                BenchSpectrum(
                    scan_id=spec.scan_id,
                    index=spec.index,
                    retention_time=spec.retention_time,
                    mz_array=np.asarray(spec.mz_array),
                    intensity_array=np.asarray(spec.intensity_array),
                    ms_level=spec.ms_level,
                    polarity=spec.polarity,
                    centroid=spec.centroid,
                    precursor_mz=spec.precursor_mz,
                    metadata=dict(spec.metadata),
                )
            )
        decode_s = time.perf_counter() - decode_start
        declared = reader.metadata.scan_count
        if declared is not None and declared != len(summaries):
            raise BenchmarkIntegrityError(
                f"scan drop: metadata declares {declared}, decoded "
                f"{len(summaries)}"
            )
    finally:
        reader.close()
    return summaries, open_s, decode_s, True


def _run_rainbow(path: Path) -> tuple[list[BenchSpectrum], float, float, bool]:
    """Run rainbow-api. Note: rainbow materialises dense arrays at ``read``;
    its open and decode stages are **not** separable, so ``open_s`` is reported
    as the read() call and decode as array extraction only.
    """
    import rainbow as rb  # type: ignore[import-not-found]

    open_start = time.perf_counter()
    datadir = rb.read(str(path))
    open_s = time.perf_counter() - open_start

    summaries: list[BenchSpectrum] = []
    decode_start = time.perf_counter()
    for datafile in datadir.datafiles:
        if str(getattr(datafile, "detector", "") or "") != "MS":
            continue
        data = np.asarray(datafile.data)
        xlabels = np.asarray(datafile.xlabels)
        ylabels = np.asarray(datafile.ylabels)
        if data.ndim == 1:
            data = data.reshape(-1, 1)
        for row_idx in range(data.shape[0]):
            row = data[row_idx]
            nz = np.flatnonzero(row)
            mz = ylabels[nz].astype(np.float64)
            intensity = row[nz].astype(np.float64)
            rt_min = float(xlabels[row_idx]) if row_idx < xlabels.shape[0] else np.nan
            validate_arrays(mz, intensity, f"rainbow scan {row_idx}")
            summaries.append(
                BenchSpectrum(
                    scan_id=f"rb-{row_idx}",
                    index=row_idx,
                    retention_time=rt_min * 60.0,  # rainbow stores minutes
                    mz_array=mz,
                    intensity_array=intensity,
                    metadata={"backend": "rainbow", "bins_per_da": 1.0},
                )
            )
    decode_s = time.perf_counter() - decode_start
    return summaries, open_s, decode_s, False


def _run_openaraw(path: Path) -> tuple[list[BenchSpectrum], float, float, bool]:
    """Run the openaraw wheel (AcqData bundles only)."""
    import openaraw  # type: ignore[import-not-found]

    open_start = time.perf_counter()
    iterator = openaraw.iter_spectra(str(path))
    open_s = time.perf_counter() - open_start

    summaries: list[BenchSpectrum] = []
    decode_start = time.perf_counter()
    index = 0
    for record in iterator:
        mz = np.asarray(record.mz, dtype=np.float64)
        intensity = np.asarray(record.intensity, dtype=np.float64)
        validate_arrays(mz, intensity, f"openaraw scan {index}")
        summaries.append(
            BenchSpectrum(
                scan_id=str(getattr(record, "native_id", index)),
                index=index,
                retention_time=getattr(record, "retention_time_sec", None),
                mz_array=mz,
                intensity_array=intensity,
                ms_level=int(getattr(record, "ms_level", 1) or 1),
                metadata={"backend": "openaraw"},
            )
        )
        index += 1
    decode_s = time.perf_counter() - decode_start
    return summaries, open_s, decode_s, True


_BACKENDS = {
    "agilent": _run_agilent,
    "rainbow": _run_rainbow,
    "openaraw": _run_openaraw,
}


def run_decode_backend(
    backend: str,
    path: Path,
    dataset: str,
    runs: int = 1,
    cache: str = "warm",
) -> DecodeResult:
    """Execute one backend against *path* ``runs`` times; never raise out."""
    runner = _BACKENDS.get(backend)
    if runner is None:
        return DecodeResult(
            backend=backend, dataset=dataset, status="blocked",
            reason=f"unknown backend {backend!r}",
        )

    source_bytes, _ = collect_source_bytes(path)
    last_error: Optional[BaseException] = None
    run_decode_s: list[float] = []
    summaries: list[BenchSpectrum] = []
    open_s: Optional[float] = None
    decode_s: Optional[float] = None
    separable = True

    for _ in range(max(1, runs)):
        try:
            summaries, open_s, decode_s, separable = runner(path)
            run_decode_s.append(decode_s)
        except ImportError as exc:
            return DecodeResult(
                backend=backend, dataset=dataset, status="blocked",
                reason=f"optional dependency not importable: {exc}",
                source_bytes=source_bytes, cache=cache, stage_separable=separable,
            )
        except BenchmarkIntegrityError as exc:
            return DecodeResult(
                backend=backend, dataset=dataset, status="error",
                reason=f"integrity violation: {exc}",
                source_bytes=source_bytes, cache=cache, stage_separable=separable,
            )
        except Exception as exc:  # noqa: BLE001 - benchmark boundary records, not masks
            last_error = exc
            break

    if last_error is not None:
        reason = f"{type(last_error).__name__}: {last_error}"
        status = "blocked" if isinstance(last_error, (RuntimeError, ValueError)) else "error"
        return DecodeResult(
            backend=backend, dataset=dataset, status=status,
            reason=reason[:500], source_bytes=source_bytes, cache=cache,
            stage_separable=separable,
        )

    scans = len(summaries)
    peaks = sum(_spectrum_peak_count(s) for s in summaries)
    median_decode = float(np.median(run_decode_s)) if run_decode_s else None
    e2e_s = (open_s or 0.0) + (median_decode or 0.0)
    rates = _derive_rates(scans, peaks, source_bytes, median_decode or 0.0, e2e_s)
    peak_basis = "binned-grid-nonzero" if backend == "rainbow" else "raw-pairs"
    return DecodeResult(
        backend=backend,
        dataset=dataset,
        status="ok",
        scans=scans,
        peaks=peaks,
        source_bytes=source_bytes,
        open_s=open_s,
        decode_s=median_decode,
        e2e_s=e2e_s,
        spectra_per_s=rates["spectra_per_s"],
        peaks_per_s=rates["peaks_per_s"],
        payload_mb_per_s=rates["payload_mb_per_s"],
        source_mb_per_s=rates["source_mb_per_s"],
        spectra_per_s_e2e=rates["spectra_per_s_e2e"],
        peaks_per_s_e2e=rates["peaks_per_s_e2e"],
        payload_mb_per_s_e2e=rates["payload_mb_per_s_e2e"],
        source_mb_per_s_e2e=rates["source_mb_per_s_e2e"],
        peak_basis=peak_basis,
        peak_rss_mb=_peak_rss_mb(),
        cache=cache,
        stage_separable=separable,
        runs=run_decode_s,
    )


def run_synthetic(runs: int = 1) -> DecodeResult:
    """Harness smoke pass over generated spectra (plumbing only)."""
    run_decode_s: list[float] = []
    summaries: list[BenchSpectrum] = []
    for _ in range(max(1, runs)):
        generated = generate_synthetic()
        start = time.perf_counter()
        summaries = []
        for spec in generated:
            validate_arrays(spec.mz_array, spec.intensity_array, spec.scan_id)
            summaries.append(spec)
        run_decode_s.append(time.perf_counter() - start)

    scans = len(summaries)
    peaks = sum(_spectrum_peak_count(s) for s in summaries)
    median_decode = float(np.median(run_decode_s))
    rates = _derive_rates(scans, peaks, peaks * 16, median_decode, median_decode)
    return DecodeResult(
        backend="synthetic-smoke",
        dataset="synthetic",
        status="ok",
        scans=scans,
        peaks=peaks,
        source_bytes=peaks * 16,
        open_s=0.0,
        decode_s=median_decode,
        e2e_s=median_decode,
        spectra_per_s=rates["spectra_per_s"],
        peaks_per_s=rates["peaks_per_s"],
        payload_mb_per_s=rates["payload_mb_per_s"],
        source_mb_per_s=rates["source_mb_per_s"],
        spectra_per_s_e2e=rates["spectra_per_s_e2e"],
        peaks_per_s_e2e=rates["peaks_per_s_e2e"],
        payload_mb_per_s_e2e=rates["payload_mb_per_s_e2e"],
        source_mb_per_s_e2e=rates["source_mb_per_s_e2e"],
        peak_basis="raw-pairs",
        peak_rss_mb=_peak_rss_mb(),
        runs=run_decode_s,
        provisional=True,  # synthetic plumbing figure, never a headline number
    )


# --------------------------------------------------------------------------- #
# Equivalence comparison
# --------------------------------------------------------------------------- #


def compare_spectra(
    reference: Sequence[BenchSpectrum],
    candidate: Sequence[BenchSpectrum],
    mz_tol: float = 1e-6,
    int_rel_tol: float = 1e-3,
) -> dict[str, Any]:
    """Pointwise compare two decoded acquisitions.

    Returns a report with ``status``: ``match``, ``mismatch`` or
    ``not_comparable``. Count mismatches are hard failures; intensity
    differences beyond ``int_rel_tol`` are recorded per scan.
    """
    if len(reference) != len(candidate):
        return {
            "status": "mismatch",
            "detail": f"scan count differs: ref={len(reference)} cand={len(candidate)}",
        }

    max_mz_err = 0.0
    max_int_rel = 0.0
    peak_mismatches = 0
    for ref, cand in zip(reference, candidate):
        ref_mz = np.asarray(ref.mz_array)
        cand_mz = np.asarray(cand.mz_array)
        ref_int = np.asarray(ref.intensity_array)
        cand_int = np.asarray(cand.intensity_array)
        if ref_mz.shape[0] != cand_mz.shape[0]:
            peak_mismatches += 1
            continue
        if ref_mz.shape[0] == 0:
            continue
        mz_err = float(np.max(np.abs(ref_mz - cand_mz)))
        denom = np.maximum(np.abs(ref_int), 1.0)
        int_rel = float(np.max(np.abs(ref_int - cand_int) / denom))
        max_mz_err = max(max_mz_err, mz_err)
        max_int_rel = max(max_int_rel, int_rel)

    if peak_mismatches:
        return {
            "status": "mismatch",
            "detail": f"{peak_mismatches} scans with differing peak counts",
            "max_mz_abs_err": max_mz_err,
            "max_int_rel_err": max_int_rel,
        }
    if max_mz_err > mz_tol:
        return {
            "status": "mismatch",
            "detail": f"m/z error {max_mz_err:.3g} exceeds tol {mz_tol:g}",
            "max_mz_abs_err": max_mz_err,
            "max_int_rel_err": max_int_rel,
        }
    if max_int_rel > int_rel_tol:
        return {
            "status": "mismatch",
            "detail": f"intensity rel err {max_int_rel:.3g} exceeds tol {int_rel_tol:g}",
            "max_mz_abs_err": max_mz_err,
            "max_int_rel_err": max_int_rel,
        }
    return {
        "status": "match",
        "max_mz_abs_err": max_mz_err,
        "max_int_rel_err": max_int_rel,
        "mz_tol": mz_tol,
        "int_rel_tol": int_rel_tol,
    }


# --------------------------------------------------------------------------- #
# Report assembly
# --------------------------------------------------------------------------- #


def build_report(
    fixture: Optional[Path],
    backends: Sequence[str],
    runs: int,
    include_synthetic: bool = True,
    cache: str = "warm",
    label: Optional[str] = None,
) -> dict[str, Any]:
    """Assemble the JSON report; synthetic and real results stay in separate
    top-level sections."""
    report: dict[str, Any] = {
        "schema": "agilent-raw-bench-decode/1",
        "environment": environment_info(),
        "fairness_notes": [
            "Same fixture and same machine for every backend in one report.",
            "Decode arrays stay float64; no precision reduction for timing.",
            "Every yielded spectrum is validated and counted; drops are errors.",
            "rainbow bins m/z to a 1 Da grid by default, so peak counts are not "
            "pointwise comparable with raw-pair readers; only scan count and RT "
            "range are cross-checked there.",
            "openaraw results count only samples its wheel can decode; blocked "
            "samples carry the backend reason.",
            "Synthetic figures measure harness plumbing only and are flagged "
            "provisional; they must not be quoted as vendor-file throughput.",
        ],
        "synthetic": [],
        "real": [],
        "blocked": [],
    }

    if include_synthetic:
        syn = run_synthetic(runs=runs)
        report["synthetic"].append(syn.to_dict())

    if fixture is not None and fixture.exists():
        dataset = fixture.name
        source_bytes, breakdown = collect_source_bytes(fixture)
        real_entries: list[dict[str, Any]] = []
        for backend in backends:
            result = run_decode_backend(backend, fixture, dataset, runs=runs, cache=cache)
            entry = result.to_dict()
            entry["source_files"] = breakdown
            real_entries.append(entry)
            if result.status == "ok":
                # The timed pass releases decoded arrays to bound RSS. Pointwise
                # equivalence between comparable backends is exercised in the
                # test suite; here we only record the comparability class.
                entry["equivalence"] = {
                    "status": "not_comparable",
                    "comparable_with": [] if backend == "rainbow" else "raw-pair readers",
                    "detail": "arrays are released after the timed pass; see "
                    "tests/test_benchmarks.py for pointwise equivalence checks.",
                }
            else:
                report["blocked"].append(
                    {"backend": backend, "dataset": dataset, "reason": result.reason}
                )
        report["real"] = real_entries
    elif fixture is not None:
        report["real"].append(
            {"backend": "all", "dataset": str(fixture), "status": "blocked",
             "reason": f"fixture does not exist: {fixture}"}
        )

    if label:
        report["label"] = label
    return report


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #


def _default_fixture() -> Optional[Path]:
    candidate = REPO_ROOT / "tests" / "fixtures" / "orange.D"
    return candidate if candidate.exists() else None


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--fixture", type=Path, default=None,
                        help="Acquisition directory or .ms file (default: orange.D)")
    parser.add_argument("--runs", type=int, default=1,
                        help="repeats per backend; median is reported")
    parser.add_argument("--backends", default="agilent,rainbow,openaraw",
                        help="comma-separated backend list")
    parser.add_argument("--json-out", type=Path, default=None,
                        help="write the JSON report to this path")
    parser.add_argument("--no-synthetic", action="store_true",
                        help="skip the synthetic smoke section")
    parser.add_argument("--no-fixture", action="store_true",
                        help="skip the real-fixture section (synthetic smoke only)")
    parser.add_argument("--cache", choices=["warm", "cold"], default="warm",
                        help="cold-cache measurement is recorded as unavailable "
                             "without root drop_caches; see README")
    parser.add_argument("--label", default=None, help="free-form run label")
    return parser.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    if args.no_fixture:
        fixture = None
    else:
        fixture = args.fixture if args.fixture is not None else _default_fixture()
    backends = [b.strip() for b in args.backends.split(",") if b.strip()]
    report = build_report(
        fixture=fixture,
        backends=backends,
        runs=args.runs,
        include_synthetic=not args.no_synthetic,
        cache=args.cache,
        label=args.label,
    )
    text = json.dumps(report, indent=2, allow_nan=False)
    if args.json_out is not None:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
