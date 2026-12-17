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
import gc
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

#: MS-bearing source file **basenames** (case-insensitive) counted toward
# ``source_bytes``. AcqData binaries are named ``MSProfile.bin`` /
# ``MSScan.bin`` / ``MSPeak.bin`` / ``MSMassCal.bin`` with no word stem before
# the extension, so a dotted-suffix ``endswith`` check misses them (audit
# FF-16); the scan index ``MSScan.bin`` is part of the source accounting.
_MS_BASENAMES = {
    "msprofile.bin",
    "msscan.bin",
    "mspeak.bin",
    "msmasscal.bin",
}
#: Legacy ChemStation / other dotted-suffix MS payload files.
_MS_SUFFIXES = (".ms", ".profile.bin", ".peak.bin")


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


_RSS_NOTE_WHOLE_PROCESS = (
    "RSS is a whole-process figure: it accumulates the synthetic smoke pass, "
    "earlier backends and repeats still resident in this process. The current "
    "backend's decoded arrays are released before the RSS sample, but the "
    "sample cannot be attributed to one backend."
)


def _rss_sample_mb() -> tuple[float, str, str]:
    """Sample resident set size honestly, reporting where the number comes from.

    Returns ``(mb, source, note)``. ``source`` is one of:

    * ``"peak_rss"`` — a real high-water mark exposed by the platform
      (``memory_full_info().peak_rss``);
    * ``"current-rss-sample"`` — instantaneous ``memory_info().rss`` sampled at
      the end of the pass. The platform exposes no high-water source, so this
      must **not** be labelled a peak;
    * ``"ru_maxrss"`` — ``resource`` high-water fallback.

    On platforms without ``peak_rss`` (this Linux checkout), the bench records
    the instantaneous sample under ``rss_sample_mb`` and flags
    ``rss_source="current-rss-sample"``; the legacy ``peak_rss_mb`` alias is
    kept only for backwards compatibility and must not be read as a high-water
    claim (audit FF-10).
    """
    if psutil is not None:
        proc = psutil.Process()
        try:
            full = proc.memory_full_info()
            if hasattr(full, "peak_rss") and full.peak_rss is not None:
                return full.peak_rss / (1024 * 1024), "peak_rss", _RSS_NOTE_WHOLE_PROCESS
            return (
                proc.memory_info().rss / (1024 * 1024),
                "current-rss-sample",
                _RSS_NOTE_WHOLE_PROCESS,
            )
        except AttributeError:
            return (
                proc.memory_info().rss / (1024 * 1024),
                "current-rss-sample",
                _RSS_NOTE_WHOLE_PROCESS,
            )
    # Fallback: ru_maxrss. Linux reports KiB, macOS reports bytes.
    import resource

    raw = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    if sys.platform == "darwin":
        return raw / (1024 * 1024), "ru_maxrss", _RSS_NOTE_WHOLE_PROCESS
    return raw / 1024, "ru_maxrss", _RSS_NOTE_WHOLE_PROCESS


def _peak_rss_mb() -> float:
    """Deprecated alias for the RSS sample in megabytes.

    Prefer :func:`_rss_sample_mb`, which also reports whether the number is a
    real high-water mark or an instantaneous sample.
    """
    return _rss_sample_mb()[0]


def _try_drop_caches() -> tuple[bool, str]:
    """Attempt to drop page caches before a cold-cache timing run.

    Returns ``(invalidated, note)``. Requires root write access to
    ``/proc/sys/vm/drop_caches``. Without that the bench must record the run
    as warm/unsupported instead of echoing a ``cold`` label over a warm-cache
    timing (audit FF-04).
    """
    drop_caches = Path("/proc/sys/vm/drop_caches")
    if sys.platform != "linux":
        return False, f"cold-cache drop_caches unsupported on {sys.platform}"
    if not drop_caches.exists():
        return False, "/proc/sys/vm/drop_caches not present"
    if os.geteuid() != 0 or not os.access(drop_caches, os.W_OK):
        return False, (
            "not root and /proc/sys/vm/drop_caches is not writable; page "
            "caches were NOT dropped, so this is a warm-cache pass."
        )
    try:
        drop_caches.write_text("3\n")
        return True, "page caches dropped via /proc/sys/vm/drop_caches (value 3)"
    except OSError as exc:
        return False, f"drop_caches write failed: {exc}"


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
                precursor_mz=float(mz[n_peaks // 2]) if i % 7 == 6 else None,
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
    #: Deprecated RSS alias. When ``rss_source != "peak_rss"`` this is an
    #: instantaneous whole-process sample, not a high-water mark.
    peak_rss_mb: Optional[float] = None
    #: Honest RSS sample plus its provenance and whole-process attribution note.
    rss_sample_mb: Optional[float] = None
    rss_source: Optional[str] = None
    rss_note: Optional[str] = None
    #: Which backend actually served the ``agilent`` contract reader. The
    #: ``auto`` registry may fall back openaraw -> rainbow; recording this
    #: prevents an agilent-vs-rainbow self-comparison over the same delegate.
    delegate_backend: Optional[str] = None
    cache: str = "warm"
    #: ``True`` only when page caches were actually dropped before timing.
    cold_cache_invalidated: bool = False
    cache_note: Optional[str] = None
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


def _is_ms_file(path: Path) -> bool:
    """Match MS-bearing files by basename **or** dotted suffix.

    AcqData binaries (``MSProfile.bin``, ``MSScan.bin``, ...) carry no word
    stem before the extension, so ``endswith(".msprofile.bin")`` misses them;
    matching on the lowercased basename fixes the ``source_bytes = 0`` gap
    (audit FF-16), and the ``MSScan.bin`` scan index is counted too.
    """
    lower = path.name.lower()
    if lower in _MS_BASENAMES:
        return True
    return lower.endswith(_MS_SUFFIXES)


def collect_source_bytes(path: Path) -> tuple[int, dict[str, int]]:
    """Recursively sum bytes of MS-bearing files; return (total, breakdown)."""
    breakdown: dict[str, int] = {}
    if path.is_file():
        if _is_ms_file(path):
            breakdown[path.name] = path.stat().st_size
    elif path.is_dir():
        for entry in sorted(path.rglob("*")):
            if entry.is_file() and _is_ms_file(entry):
                breakdown[str(entry.relative_to(path))] = entry.stat().st_size
    return sum(breakdown.values()), breakdown


# --------------------------------------------------------------------------- #
# Backend runners
# --------------------------------------------------------------------------- #


def _agilent_delegate(reader: Any) -> str:
    """Identify the backend actually serving the contract reader.

    The MassHunter composite reader exposes ``backend_name`` once the
    openaraw -> rainbow fallback has resolved; the legacy ChemStation and
    auxiliary readers are mapped from their contract ``format_name`` so the
    bench can detect an agilent-vs-rainbow same-backend self-comparison.
    """
    delegate = getattr(reader, "backend_name", None)
    if delegate:
        return _normalize_identity(delegate)
    format_name = str(getattr(getattr(reader, "metadata", None), "format_name", ""))
    if "chemstation" in format_name:
        return "chemstation"
    if "auxiliary" in format_name:
        return "auxiliary"
    return "agilent"


def _normalize_identity(name: Any) -> Optional[str]:
    """Canonicalize a backend identity for equality comparison.

    Strip surrounding whitespace and fold case so a delegate reported as
    ``Rainbow``, `` openaraw `` or ``OPENARAW`` still matches the peer
    backend name. Returns ``None`` for an empty/absent name.
    """
    if name is None:
        return None
    text = str(name).strip().casefold()
    return text or None


def _run_agilent(path: Path) -> tuple[list[BenchSpectrum], float, float, bool]:
    """Run the contract reader; return (summaries, open_s, decode_s, separable).

    The delegate backend is mirrored onto every summary's metadata so
    :func:`run_decode_backend` can record it on the result.
    """
    ensure_src_on_path()
    from agilent_raw import open_raw  # type: ignore[import-not-found]

    open_start = time.perf_counter()
    reader = open_raw(str(path))
    open_s = time.perf_counter() - open_start
    delegate = _agilent_delegate(reader)

    summaries: list[BenchSpectrum] = []
    try:
        decode_start = time.perf_counter()
        for spec in reader.iter_spectra():
            validate_arrays(spec.mz_array, spec.intensity_array, f"scan {spec.index}")
            meta = dict(spec.metadata)
            meta["delegate_backend"] = delegate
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
                    metadata=meta,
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


def _rainbow_channel_kind(datafile: Any) -> str:
    """Classify a rainbow MS file as ``centroid``, ``profile`` or ``grid``.

    Per-scan-axis files (``ProfileDataFile`` / ``CentroidDataFile``) expose
    ``scan(i)`` / ``mass_labels(i)``; the legacy shared-grid ``DataFile`` falls
    back to ``ylabels`` plus a ``data[i]`` row.
    """
    if not hasattr(datafile, "scan"):
        return "grid"
    class_name = type(datafile).__name__
    if class_name == "CentroidDataFile":
        return "centroid"
    if class_name == "ProfileDataFile":
        return "profile"
    name = str(getattr(datafile, "name", "")).lower()
    return "centroid" if "peak" in name else "profile"


def _rainbow_scan_pair(datafile: Any, index: int) -> tuple[np.ndarray, np.ndarray]:
    """Return ``(mz, intensity)`` for one scan, per-scan axis where present."""
    if hasattr(datafile, "scan"):
        mz, intensity = datafile.scan(index)
    else:
        mz = datafile.ylabels
        intensity = np.asarray(datafile.data[index])
    return np.asarray(mz, dtype=np.float64), np.asarray(intensity, dtype=np.float64)


def _run_rainbow(path: Path) -> tuple[list[BenchSpectrum], float, float, bool]:
    """Run rainbow-api against the same layout flags the internal adapter uses.

    ``read(path, hrms=True, centroid=True)`` so AcqData profile / centroid
    channels are parsed; per-scan-axis files are read through ``scan(i)`` (or
    ``mass_labels(i)``), never through a shared ``ylabels`` that raises on these
    layouts. The legacy shared-grid ``DataFile`` keeps the binned-nonzero basis.

    Note: rainbow materialises its arrays at ``read``; open and decode stages
    are **not** separable, so ``open_s`` is the ``read()`` call and decode is
    array extraction only.
    """
    import rainbow as rb  # type: ignore[import-not-found]

    open_start = time.perf_counter()
    datadir = rb.read(str(path), hrms=True, centroid=True)
    open_s = time.perf_counter() - open_start

    ms_files = [
        datafile
        for datafile in getattr(datadir, "datafiles", []) or []
        if str(getattr(datafile, "detector", "") or "").upper() == "MS"
    ]
    centroid_files = [f for f in ms_files if _rainbow_channel_kind(f) == "centroid"]
    profile_files = [f for f in ms_files if _rainbow_channel_kind(f) == "profile"]
    grid_files = [f for f in ms_files if _rainbow_channel_kind(f) == "grid"]
    # Mirror the adapter channel priority: centroid wins, profile is kept when
    # no centroid channel decoded, legacy grid files are handled separately.
    selected = centroid_files or profile_files or grid_files

    summaries: list[BenchSpectrum] = []
    # Per-scan profile/centroid peak lists are raw pairs; only the legacy
    # shared-grid file bins m/z onto a 1-Da grid and counts nonzero cells.
    basis = "raw-pairs" if (centroid_files or profile_files) else "binned-grid-nonzero"
    decode_start = time.perf_counter()
    global_index = 0
    for file_index, datafile in enumerate(selected):
        kind = _rainbow_channel_kind(datafile)
        xlabels = getattr(datafile, "xlabels", None)
        try:
            scan_count = len(xlabels)
        except TypeError:
            scan_count = 0
        native_file = str(getattr(datafile, "name", f"ms-{file_index}"))
        for scan_index in range(scan_count):
            mz, intensity = _rainbow_scan_pair(datafile, scan_index)
            if kind == "grid":
                row = intensity
                nz = np.flatnonzero(row)
                mz = mz[nz]
                intensity = row[nz]
            try:
                rt_min = float(xlabels[scan_index])
            except (TypeError, ValueError, IndexError):
                rt_min = float("nan")
            validate_arrays(mz, intensity, f"rainbow {native_file}:{scan_index}")
            summaries.append(
                BenchSpectrum(
                    scan_id=f"rb-{native_file}:{scan_index}",
                    index=global_index,
                    retention_time=rt_min * 60.0 if np.isfinite(rt_min) else None,
                    mz_array=mz,
                    intensity_array=intensity,
                    metadata={
                        "backend": "rainbow",
                        "native_file": native_file,
                        "channel": kind,
                        "peak_basis": basis,
                        "bins_per_da": 1.0 if kind == "grid" else None,
                    },
                )
            )
            global_index += 1

    if not summaries:
        # An MS-bearing bundle that decodes to zero scans is a decode failure,
        # not an empty-by-design acquisition (audit FF-05).
        raise BenchmarkIntegrityError(
            f"rainbow decoded 0 MS scans from {path}; the bundle carries MS "
            "payloads but no spectra were produced (check hrms/centroid flags "
            "and the per-scan m/z axis accessor)."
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
    if not summaries:
        raise BenchmarkIntegrityError(
            f"openaraw decoded 0 MS scans from {path}; empty result is a "
            "decode failure, not an empty acquisition"
        )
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

    # Cold-cache guard (audit FF-04): without a real drop_caches step the run
    # stays warm. Do not time it under a ``cold`` label; record the cache state
    # as unsupported/warm and leave all timing metrics null.
    cold_cache_invalidated = False
    cache_note: Optional[str] = None
    effective_cache = cache
    if cache == "cold":
        cold_cache_invalidated, cache_note = _try_drop_caches()
        if not cold_cache_invalidated:
            effective_cache = "unsupported"
            return DecodeResult(
                backend=backend, dataset=dataset, status="blocked",
                reason=f"cold-cache measurement unavailable: {cache_note}",
                source_bytes=source_bytes, cache=effective_cache,
                cold_cache_invalidated=False, cache_note=cache_note,
            )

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
                source_bytes=source_bytes, cache=effective_cache,
                cold_cache_invalidated=cold_cache_invalidated,
                cache_note=cache_note, stage_separable=separable,
            )
        except BenchmarkIntegrityError as exc:
            return DecodeResult(
                backend=backend, dataset=dataset, status="error",
                reason=f"integrity violation: {exc}",
                source_bytes=source_bytes, cache=effective_cache,
                cold_cache_invalidated=cold_cache_invalidated,
                cache_note=cache_note, stage_separable=separable,
            )
        except Exception as exc:  # noqa: BLE001 - benchmark boundary records, not masks
            last_error = exc
            break

    if last_error is not None:
        reason = f"{type(last_error).__name__}: {last_error}"
        status = "blocked" if isinstance(last_error, (RuntimeError, ValueError)) else "error"
        return DecodeResult(
            backend=backend, dataset=dataset, status=status,
            reason=reason[:500], source_bytes=source_bytes, cache=effective_cache,
            cold_cache_invalidated=cold_cache_invalidated, cache_note=cache_note,
            stage_separable=separable,
        )

    scans = len(summaries)
    if scans == 0:
        # An MS-bearing bundle decoded to zero scans is a failure, not an empty
        # acquisition (audit FF-05).
        return DecodeResult(
            backend=backend, dataset=dataset, status="error",
            reason="decoded 0 MS scans from an MS-bearing bundle; empty result "
            "is treated as a decode failure",
            source_bytes=source_bytes, cache=effective_cache,
            cold_cache_invalidated=cold_cache_invalidated, cache_note=cache_note,
            stage_separable=separable,
        )

    peaks = sum(_spectrum_peak_count(s) for s in summaries)
    median_decode = float(np.median(run_decode_s)) if run_decode_s else None
    e2e_s = (open_s or 0.0) + (median_decode or 0.0)
    rates = _derive_rates(scans, peaks, source_bytes, median_decode or 0.0, e2e_s)
    delegate = summaries[0].metadata.get("delegate_backend") or backend
    peak_basis = summaries[0].metadata.get("peak_basis", "raw-pairs")
    # Release this backend's decoded arrays before sampling RSS; only scalar
    # counts, delegate and basis are retained below. RSS stays a
    # whole-process figure (earlier passes remain resident in the process).
    del summaries
    gc.collect()
    rss_mb, rss_source, rss_note = _rss_sample_mb()
    # The legacy peak alias is only filled when the platform actually exposes
    # a high-water source; an instantaneous whole-process sample must not be
    # published under a peak name (audit FF-10 residual).
    peak_alias = rss_mb if rss_source == "peak_rss" else None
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
        peak_rss_mb=peak_alias,
        rss_sample_mb=rss_mb,
        rss_source=rss_source,
        rss_note=rss_note,
        delegate_backend=delegate,
        cache=effective_cache,
        cold_cache_invalidated=cold_cache_invalidated,
        cache_note=cache_note,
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
    del summaries
    gc.collect()
    rss_mb, rss_source, rss_note = _rss_sample_mb()
    peak_alias = rss_mb if rss_source == "peak_rss" else None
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
        peak_rss_mb=peak_alias,
        rss_sample_mb=rss_mb,
        rss_source=rss_source,
        rss_note=rss_note,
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
# Fair-comparability view (no cross-basis multiplier)
# --------------------------------------------------------------------------- #


def _entry_backend_identity(entry: dict[str, Any]) -> Optional[str]:
    """Normalize which backend actually served an entry.

    The ``agilent`` contract entry records its resolved ``delegate_backend``;
    a peer runner entry (``rainbow`` / ``openaraw``) has no wrapper delegate,
    so its own ``backend`` name stands in. Matching the wrapper delegate
    against the peer backend name is what detects an agilent-over-rainbow
    wrapper raced against rainbow itself (audit FF-07b).
    """
    delegate = entry.get("delegate_backend")
    if delegate:
        return _normalize_identity(delegate)
    backend = entry.get("backend")
    return _normalize_identity(backend)


def comparable_pair(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    """Decide whether two real entries may be compared head-to-head.

    Rules (audit FF-02 / FF-07 / FF-07b):
    * both ``ok`` and on the same dataset;
    * same ``peak_basis`` — raw-pairs vs binned-grid-nonzero peak counts are
      not the same workload, so no peak-rate or throughput multiplier is
      published across bases;
    * the two entries must not resolve to the same backend: an ``agilent``
      wrapper over the rainbow delegate compared against rainbow itself (or
      a chemstation wrapper against the chemstation peer) is a same-backend
      self-comparison.

    The returned ``e2e_speedup_a_over_b`` / ``peak_rate_ratio`` stay ``None``
    whenever the pair is not comparable.
    """
    pair: dict[str, Any] = {
        "a": a.get("backend"),
        "b": b.get("backend"),
        "status": "not_comparable",
        "reason": None,
        "e2e_speedup_a_over_b": None,
        "peak_rate_ratio": None,
    }
    if a.get("status") != "ok" or b.get("status") != "ok":
        pair["reason"] = "one or both backends did not decode successfully"
        return pair
    if a.get("dataset") != b.get("dataset"):
        pair["reason"] = "datasets differ"
        return pair
    if a.get("peak_basis") != b.get("peak_basis"):
        pair["reason"] = (
            f"peak basis differs: {a.get('peak_basis')} vs "
            f"{b.get('peak_basis')}; peak counts and peak rates are not "
            "comparable across bases"
        )
        return pair
    identity_a = _entry_backend_identity(a)
    identity_b = _entry_backend_identity(b)
    if identity_a and identity_a == identity_b:
        pair["reason"] = (
            f"both entries resolve to the same backend ({identity_a}); the "
            "wrapper delegate matches the peer backend, so this is a "
            "same-backend self-comparison, not a backend race"
        )
        return pair

    pair["status"] = "comparable"
    pair["peak_basis"] = a.get("peak_basis")
    pair["resolved_backends"] = [identity_a, identity_b]
    e2e_a, e2e_b = a.get("e2e_s"), b.get("e2e_s")
    if e2e_a is not None and e2e_b is not None and e2e_b > 0:
        pair["e2e_speedup_a_over_b"] = e2e_a / e2e_b
    peaks_a, peaks_b = a.get("peaks_per_s"), b.get("peaks_per_s")
    if peaks_a and peaks_b:
        pair["peak_rate_ratio"] = peaks_a / peaks_b
    pair["note"] = (
        "same dataset and peak basis; scan-set parity is still checked "
        "separately before any pointwise claim"
    )
    return pair


def _withhold_non_reference_basis_rates(
    entries: list[dict[str, Any]],
) -> None:
    """Withhold peak/payload rates on entries outside the reference basis.

    Pair-level rules already refuse cross-basis ratios; this applies the same
    guard at entry level so a non-reference-basis entry does not publish a
    peak/s or payload MB/s figure that could be mixed with the reference
    workload. Scan/s rates are retained because scan-set parity is checked
    separately.
    """
    ok_entries = [e for e in entries if e.get("status") == "ok"]
    wrapper = next((e for e in ok_entries if e.get("backend") == "agilent"), None)
    anchor = wrapper or (ok_entries[0] if ok_entries else None)
    reference_basis = anchor.get("peak_basis") if anchor else None
    if reference_basis is None:
        return
    for e in entries:
        if e.get("status") != "ok" or e.get("peak_basis") == reference_basis:
            continue
        for field in ("peaks_per_s", "peaks_per_s_e2e",
                      "payload_mb_per_s", "payload_mb_per_s_e2e"):
            e[field] = None
        e["basis_rates_withheld"] = True
        e["basis_rate_note"] = (
            f"peak basis {e.get('peak_basis')} differs from reference "
            f"{reference_basis}; peak/payload rates withheld at entry level. "
            "Scan rates are kept; no cross-basis ratio is published."
        )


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
            "Peak bases differ between raw-pair readers and the 1-Da binned "
            "grid; peak counts and peak rates are never turned into a "
            "cross-basis multiplier (see comparisons section).",
            "Each agilent entry records its delegate backend; an agilent "
            "wrapper over the same delegate is not raced against that delegate.",
            "RSS is a whole-process sample: see rss_source / rss_note; it is "
            "only a high-water mark when rss_source == 'peak_rss'.",
            "source_bytes recursively counts MS payloads and the MSScan.bin "
            "scan index in AcqData bundles; metadata XML/XSD are excluded.",
            "openaraw results count only samples its wheel can decode; blocked "
            "samples carry the backend reason.",
            "A requested cold-cache run is recorded unsupported/warm unless "
            "page caches were actually dropped (cold_cache_invalidated).",
            "Synthetic figures measure harness plumbing only and are flagged "
            "provisional; they must not be quoted as vendor-file throughput.",
        ],
        "synthetic": [],
        "real": [],
        "blocked": [],
        "comparisons": [],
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
                # Decoded arrays are released before the RSS sample; RSS
                # remains a whole-process figure. Pointwise equivalence
                # between comparable backends is exercised in the test
                # suite; here we only record the comparability class.
                same_basis = [
                    e["backend"] for e in real_entries
                    if e.get("status") == "ok"
                    and e.get("peak_basis") == entry.get("peak_basis")
                ]
                entry["equivalence"] = {
                    "status": "not_comparable",
                    "peak_basis": entry.get("peak_basis"),
                    "comparable_with": same_basis,
                    "delegate_backend": entry.get("delegate_backend"),
                    "detail": "arrays are released before the RSS sample; RSS "
                    "is still whole-process. See tests/test_benchmarks.py for "
                    "pointwise equivalence checks.",
                }
            else:
                report["blocked"].append(
                    {"backend": backend, "dataset": dataset, "reason": result.reason}
                )
        report["real"] = real_entries
        _withhold_non_reference_basis_rates(real_entries)
        report["comparisons"] = [
            comparable_pair(real_entries[i], real_entries[j])
            for i in range(len(real_entries))
            for j in range(i + 1, len(real_entries))
        ]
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
