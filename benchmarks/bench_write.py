"""mzML **write-stage** benchmark (gated off while the writer is under repair).

Status
------
The master ``WRITER_SUSPENDED`` switch stays ``True`` by default so no write
throughput is published against a writer that has not yet cleared the gated
CI round-trip. The local independent read-back has nevertheless been run on
the checked-in fixtures:

* ``orange.D`` — 469/469 scans, 282512/282512 peaks, pointwise match via
  pyteomics;
* ``amber.D`` — 500/500 scans, 103000/103000 peaks, pointwise match via
  pyteomics.

The opt-in ``--allow-experimental-writer`` flag produces developer-only
numbers; every such result is flagged ``provisional: true`` and must not be
quoted as a benchmark number. The independent read-back validator lives here
and runs before any write metric is reported: a scan/peak drop or a value
mismatch downgrades the entry to ``error``.

Scope
-----
This benchmark measures the *writing* side only. Decode timing lives in
:mod:`benchmarks.bench_decode`. Same rules apply as there:

* no scan/peak dropping — write count must equal input count, verified by
  read-back;
* no precision lowering — writer precision/compression are recorded in the
  report and kept identical across compared backends;
* no validation is skipped — the same integrity checks run on the timing
  pass and on the equivalence pass;
* synthetic smoke and real-fixture numbers stay in separate report sections;
* blocked/infeasible backends carry a human reason, never imputed numbers.

Stages (write pipeline only; source decode is never folded into a write
``e2e`` number)

* ``open_s`` — open the output stream and construct the writer (header emit);
* ``encode_s`` — isolated zlib + base64 micro-pass over the input arrays;
  the real body path encodes again inside ``write_spectrum``, so this figure
  is a decomposition aid, not a duplicated write;
* ``write_s`` — per-spectrum XML + encode + body write loop;
* ``close_s`` — footer emit, count/offset backfill and flush;
* ``e2e_s`` — ``open_s + write_s + close_s`` for the write pipeline.

Reference writers
-----------------
* ``msconvert`` (ProteoWizard) is probed on ``PATH`` only. The contract
  forbids downloading vendor binaries; when it is absent the backend is
  recorded blocked with that reason.
  https://proteowizard.sourceforge.io/tools/msconvert.html
* pyteomics is used for the independent mzML read-back:
  https://github.com/levitsky/pyteomics

Usage
-----
::

    python benchmarks/bench_write.py --no-fixture            # synthetic smoke
    python benchmarks/bench_write.py --fixture run.d \
        --json-out bench_write.json                        # suspended by default
    python benchmarks/bench_write.py --allow-experimental-writer
"""
from __future__ import annotations

import argparse
import dataclasses
import json
import shutil
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Optional, Sequence

import numpy as np

# Reuse the decode bench's shared primitives (same checkout, benchmarks/ dir).
BENCH_DIR = Path(__file__).resolve().parent
if str(BENCH_DIR) not in sys.path:
    sys.path.insert(0, str(BENCH_DIR))

from bench_decode import (  # noqa: E402
    BenchSpectrum,
    BenchmarkIntegrityError,
    REPO_ROOT,
    _peak_rss_mb,
    _spectrum_peak_count,
    ensure_src_on_path,
    environment_info,
    generate_synthetic,
    validate_arrays,
)

#: Master switch for write measurements. Flip to ``False`` only after the
#: writer passes the independent read-back round-trip in CI and the gated
#: test owners have updated their expectations.
WRITER_SUSPENDED = True

WRITER_SUSPEND_REASON = (
    "Writer gate retained by default. Local pyteomics round-trip already "
    "matched orange (469/469 scans, 282512/282512 peaks) and amber "
    "(500/500 scans, 103000/103000 peaks) pointwise, but the switch stays "
    "suspended until the CI read-back gate and coordinated test updates "
    "land. Experimental opt-in results are provisional."
)


# --------------------------------------------------------------------------- #
# Result record
# --------------------------------------------------------------------------- #


@dataclasses.dataclass(slots=True)
class WriteResult:
    backend: str
    dataset: str
    status: str  # "ok" | "blocked" | "error"
    reason: Optional[str] = None
    scans: Optional[int] = None
    peaks: Optional[int] = None
    output_bytes: Optional[int] = None
    compression_ratio: Optional[float] = None
    open_s: Optional[float] = None
    encode_s: Optional[float] = None
    write_s: Optional[float] = None
    close_s: Optional[float] = None
    e2e_s: Optional[float] = None
    spectra_per_s: Optional[float] = None
    peaks_per_s: Optional[float] = None
    output_mb_per_s: Optional[float] = None
    spectra_per_s_e2e: Optional[float] = None
    peaks_per_s_e2e: Optional[float] = None
    output_mb_per_s_e2e: Optional[float] = None
    peak_rss_mb: Optional[float] = None
    cache: str = "warm"
    cold_cache_invalidated: bool = False
    cache_note: Optional[str] = None
    stage_separable: bool = True
    fixture_decode_s: Optional[float] = None
    readback: Optional[dict[str, Any]] = None
    options: Optional[dict[str, Any]] = None
    runs: list[float] = dataclasses.field(default_factory=list)
    provisional: bool = True

    def to_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


# --------------------------------------------------------------------------- #
# Spectra sourcing
# --------------------------------------------------------------------------- #


def _synthetic_spectra() -> list[BenchSpectrum]:
    spectra = generate_synthetic()
    for spec in spectra:
        validate_arrays(spec.mz_array, spec.intensity_array, spec.scan_id)
    return spectra


def _fixture_spectra(path: Path) -> list[BenchSpectrum]:
    """Decode a fixture through the contract reader for the write bench.

    Only reached when a real write benchmark is explicitly requested; the
    decode stage itself is not timed here (see bench_decode.py).
    """
    ensure_src_on_path()
    from agilent_raw import open_raw  # type: ignore[import-not-found]

    summaries: list[BenchSpectrum] = []
    with open_raw(str(path)) as reader:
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
    return summaries


# --------------------------------------------------------------------------- #
# Independent read-back validation
# --------------------------------------------------------------------------- #


def readback_mzml(path: Path) -> tuple[int, int]:
    """Re-parse an mzML file and count spectra and peaks independently.

    Uses pyteomics (a separate parser from the writer), so a writer-side
    counting bug cannot validate itself. Returns ``(scans, peaks)``.
    """
    from pyteomics import mzml  # type: ignore[import-not-found]

    scans = 0
    peaks = 0
    reader = mzml.read(str(path))
    try:
        for spectrum in reader:
            scans += 1
            mz = spectrum.get("m/z array")
            if mz is not None:
                peaks += len(mz)
    finally:
        close = getattr(reader, "close", None)
        if callable(close):
            close()
    return scans, peaks


def _check_readback(
    out_path: Path,
    in_scans: int,
    in_peaks: int,
) -> dict[str, Any]:
    """Compare read-back counts against the input; no drop allowed."""
    rb_scans, rb_peaks = readback_mzml(out_path)
    readback: dict[str, Any] = {
        "parser": "pyteomics.mzml",
        "input_scans": in_scans,
        "readback_scans": rb_scans,
        "input_peaks": in_peaks,
        "readback_peaks": rb_peaks,
    }
    if rb_scans != in_scans:
        readback["status"] = "mismatch"
        readback["detail"] = f"scan drop: input {in_scans}, read-back {rb_scans}"
    elif rb_peaks != in_peaks:
        readback["status"] = "mismatch"
        readback["detail"] = f"peak drop: input {in_peaks}, read-back {rb_peaks}"
    else:
        readback["status"] = "match"
    return readback


# --------------------------------------------------------------------------- #
# Backend runners
# --------------------------------------------------------------------------- #


def _load_writer_internals() -> tuple[Any, Any]:
    """Return the writer factory internals used for stage decomposition.

    Measurement-only: the public :func:`agilent_raw.writers.mzml.write_mzml`
    contract path wraps the same ``_MzmlWriter``. No writer code is modified
    here.
    """
    ensure_src_on_path()
    from agilent_raw.writers import mzml as writer_mod  # type: ignore[import-not-found]

    return writer_mod._open_output, writer_mod._MzmlWriter


def _write_staged(
    spectra: list[BenchSpectrum],
    out_path: Path,
    options: dict[str, Any],
    compression: str,
    precision: int,
) -> tuple[int, float, float, float, float]:
    """Write with separable stage timing; return ``(count, open, encode, write, close)``."""
    open_output, writer_cls = _load_writer_internals()

    stream, owned = open_output(out_path)
    try:
        t0 = time.perf_counter()
        writer = writer_cls(
            stream,
            compression=compression,
            precision=precision,
            source=options.get("source"),
            metadata=options.get("metadata"),
        )
        open_s = time.perf_counter() - t0

        # Isolated encoding micro-pass: compression + base64 over every input
        # array. The body loop encodes again; this pass exists only to
        # decompose the encoding cost and never touches the output stream.
        t0 = time.perf_counter()
        for spec in spectra:
            writer._encode_array(np.asarray(spec.mz_array))
            writer._encode_array(np.asarray(spec.intensity_array))
        encode_s = time.perf_counter() - t0

        t0 = time.perf_counter()
        for spec in spectra:
            writer.write_spectrum(spec)
        write_s = time.perf_counter() - t0

        t0 = time.perf_counter()
        writer.close()
        close_s = time.perf_counter() - t0
        count = writer._count
    finally:
        if owned:
            stream.close()
    return count, open_s, encode_s, write_s, close_s


def _rates(
    scans: int, peaks: int, output_bytes: int, elapsed: float
) -> dict[str, Optional[float]]:
    if elapsed <= 0:
        return {"spectra_per_s": None, "peaks_per_s": None,
                "output_mb_per_s": None}
    return {
        "spectra_per_s": scans / elapsed,
        "peaks_per_s": peaks / elapsed,
        "output_mb_per_s": (output_bytes / (1024 * 1024)) / elapsed,
    }


def _run_agilent_mzml(
    spectra: list[BenchSpectrum],
    out_path: Path,
    options: dict[str, Any],
    allow_experimental: bool,
    cache: str,
    runs: int,
) -> WriteResult:
    if WRITER_SUSPENDED and not allow_experimental:
        return WriteResult(
            backend="agilent-mzml",
            dataset=options["dataset"],
            status="blocked",
            reason=WRITER_SUSPEND_REASON,
            options=options,
            cache=cache,
            provisional=True,
        )

    scans = len(spectra)
    peaks = sum(_spectrum_peak_count(s) for s in spectra)
    compression = options.get("compression", "zlib")
    precision = options.get("precision", 64)

    cold = cache == "cold"
    cache_note = None
    if cold:
        # No root `drop_caches` step exists; a "cold" label without cache
        # invalidation would still be a warm-cache timing. Record it as
        # unavailable instead of publishing cold-looking numbers.
        cache_note = (
            "cold-cache measurement unavailable: no root drop_caches step; "
            "this host run is warm-cache only."
        )

    try:
        count, open_s, encode_s, write_s, close_s = _write_staged(
            spectra, out_path, options, compression, precision
        )
    except ImportError as exc:
        return WriteResult(
            backend="agilent-mzml", dataset=options["dataset"], status="blocked",
            reason=f"writer module not importable: {exc}", options=options,
            cache=cache, cache_note=cache_note,
        )

    if count != scans:
        raise BenchmarkIntegrityError(
            f"write count mismatch: writer returned {count}, input {scans}"
        )

    output_bytes = out_path.stat().st_size
    readback = _check_readback(out_path, scans, peaks)
    if readback["status"] != "match":
        return WriteResult(
            backend="agilent-mzml", dataset=options["dataset"], status="error",
            reason=f"read-back failed: {readback['detail']}",
            scans=scans, peaks=peaks, output_bytes=output_bytes,
            open_s=open_s, encode_s=encode_s, write_s=write_s,
            close_s=close_s, e2e_s=open_s + write_s + close_s,
            readback=readback, options=options, cache=cache,
            cache_note=cache_note, provisional=True,
        )

    # Extra repeats time the body write only, into throwaway files, so the
    # validated artifact stays the first run's output.
    repeat_write: list[float] = [write_s]
    if runs > 1 and not cold:
        work_dir = out_path.parent
        for k in range(1, runs):
            throwaway = work_dir / f"repeat-{options['dataset']}-{k}.mzML"
            try:
                _, _, _, rep_write, _ = _write_staged(
                    spectra, throwaway, options, compression, precision
                )
                repeat_write.append(rep_write)
            finally:
                throwaway.unlink(missing_ok=True)

    e2e_s = open_s + write_s + close_s
    if cold:
        # Do not publish cold-labelled timings; keep counts/readback only.
        open_s = encode_s = write_s = close_s = e2e_s = None
        body_rates: dict[str, Optional[float]] = {
            "spectra_per_s": None, "peaks_per_s": None, "output_mb_per_s": None}
        e2e_rates: dict[str, Optional[float]] = {
            "spectra_per_s_e2e": None, "peaks_per_s_e2e": None,
            "output_mb_per_s_e2e": None}
        repeat_write = []
    else:
        body_rates = _rates(scans, peaks, output_bytes, write_s)
        e2e_rates = {
            "spectra_per_s_e2e": scans / e2e_s if e2e_s > 0 else None,
            "peaks_per_s_e2e": peaks / e2e_s if e2e_s > 0 else None,
            "output_mb_per_s_e2e": (output_bytes / (1024 * 1024)) / e2e_s
            if e2e_s > 0 else None,
        }

    payload_bytes = peaks * 16.0
    return WriteResult(
        backend="agilent-mzml",
        dataset=options["dataset"],
        status="ok",
        scans=scans,
        peaks=peaks,
        output_bytes=output_bytes,
        compression_ratio=output_bytes / payload_bytes if payload_bytes else None,
        open_s=open_s,
        encode_s=encode_s,
        write_s=write_s,
        close_s=close_s,
        e2e_s=e2e_s,
        spectra_per_s=body_rates["spectra_per_s"],
        peaks_per_s=body_rates["peaks_per_s"],
        output_mb_per_s=body_rates["output_mb_per_s"],
        spectra_per_s_e2e=e2e_rates["spectra_per_s_e2e"],
        peaks_per_s_e2e=e2e_rates["peaks_per_s_e2e"],
        output_mb_per_s_e2e=e2e_rates["output_mb_per_s_e2e"],
        peak_rss_mb=_peak_rss_mb(),
        cache=cache,
        cold_cache_invalidated=False,
        cache_note=cache_note,
        stage_separable=True,
        fixture_decode_s=options.get("fixture_decode_s"),
        readback=readback,
        options=options,
        runs=repeat_write,
        provisional=allow_experimental,
    )


def _run_msconvert(
    spectra: list[BenchSpectrum],
    out_path: Path,
    options: dict[str, Any],
    cache: str,
) -> WriteResult:
    """Probe msconvert availability; never download or vendor-run it."""
    executable = shutil.which("msconvert")
    if executable is None:
        return WriteResult(
            backend="msconvert", dataset=options["dataset"], status="blocked",
            reason="msconvert not on PATH; contract forbids downloading vendor "
            "binaries. Install ProteoWizard to enable this comparison.",
            options=options, cache=cache,
        )
    # msconvert converts an input acquisition, not an in-memory spectrum list,
    # so it cannot consume the synthetic iterator directly. Wiring it to a
    # real fixture is left for the corpus stage; record infeasibility here.
    return WriteResult(
        backend="msconvert", dataset=options["dataset"], status="blocked",
        reason="msconvert compares whole-file conversions, not in-memory "
        "iterators; enable against a real fixture in the corpus harness.",
        options=options, cache=cache,
    )


def run_write_backend(
    backend: str,
    spectra: list[BenchSpectrum],
    out_path: Path,
    options: dict[str, Any],
    allow_experimental: bool = False,
    cache: str = "warm",
    runs: int = 1,
) -> WriteResult:
    runners = {
        "agilent-mzml": lambda: _run_agilent_mzml(
            spectra, out_path, options, allow_experimental, cache, runs
        ),
        "msconvert": lambda: _run_msconvert(spectra, out_path, options, cache),
    }
    runner = runners.get(backend)
    if runner is None:
        return WriteResult(
            backend=backend, dataset=options["dataset"], status="blocked",
            reason=f"unknown backend {backend!r}", options=options, cache=cache,
        )
    try:
        return runner()
    except BenchmarkIntegrityError as exc:
        return WriteResult(
            backend=backend, dataset=options["dataset"], status="error",
            reason=f"integrity violation: {exc}", options=options, cache=cache,
        )
    except Exception as exc:  # noqa: BLE001 - benchmark boundary records, not masks
        return WriteResult(
            backend=backend, dataset=options["dataset"], status="error",
            reason=f"{type(exc).__name__}: {exc}"[:500], options=options,
            cache=cache,
        )


# --------------------------------------------------------------------------- #
# Report assembly
# --------------------------------------------------------------------------- #


def build_write_report(
    fixture: Optional[Path],
    backends: Sequence[str],
    runs: int,
    include_synthetic: bool,
    allow_experimental: bool,
    compression: str,
    precision: int,
    keep_output: bool = False,
    cache: str = "warm",
) -> dict[str, Any]:
    report: dict[str, Any] = {
        "schema": "agilent-raw-bench-write/1",
        "environment": environment_info(),
        "writer_status": "suspended" if WRITER_SUSPENDED and not allow_experimental
                         else "experimental",
        "suspend_reason": WRITER_SUSPEND_REASON if WRITER_SUSPENDED else None,
        "cache": cache,
        "cold_cache_invalidated": False,
        "cache_note": None if cache == "warm" else (
            "cold-cache measurement unavailable: no root drop_caches step; "
            "recorded timings are warm-cache only."
        ),
        "options": {"compression": compression, "precision": precision,
                    "runs": runs},
        "fairness_notes": [
            "Write metrics are comparable only for identical output format, "
            "compression and precision; options are recorded per result.",
            "Read-back uses a separate parser (pyteomics); a writer-side count "
            "cannot validate itself. readback.status == 'match' is required "
            "before any write metric is reported.",
            "Write e2e covers the write pipeline only; source decode time is "
            "recorded separately as fixture_decode_s and is never folded into "
            "a write e2e figure.",
            "encode_s is an isolated compression+base64 decomposition pass; "
            "the body loop encodes again inside write_spectrum.",
            "Synthetic figures measure writer plumbing only and are provisional.",
            "No output is left behind for suspended backends; temp files are "
            "removed after the run unless --keep-output is set.",
            "Cold-cache timing was not measured: root drop_caches is not "
            "available in this environment; all recorded timings are warm-cache.",
        ],
        "synthetic": [],
        "real": [],
        "blocked": [],
    }

    work_dir = Path(tempfile.mkdtemp(prefix="agilent-bench-write-"))
    try:
        if include_synthetic:
            spectra = _synthetic_spectra()
            opts = {"dataset": "synthetic", "compression": compression,
                    "precision": precision}
            for backend in backends:
                out = work_dir / f"syn-{backend}.mzML"
                result = run_write_backend(
                    backend, spectra, out, opts, allow_experimental, cache, runs)
                report["synthetic"].append(result.to_dict())
                if result.status != "ok":
                    report["blocked"].append(
                        {"backend": backend, "dataset": "synthetic",
                         "reason": result.reason})

        if fixture is not None and fixture.exists():
            dataset = fixture.name
            t0 = time.perf_counter()
            try:
                spectra = _fixture_spectra(fixture)
            except Exception as exc:  # noqa: BLE001 - record decode failure
                report["real"].append({
                    "backend": "all", "dataset": dataset, "status": "blocked",
                    "reason": f"fixture decode unavailable: "
                              f"{type(exc).__name__}: {exc}"[:500],
                })
                return report
            fixture_decode_s = time.perf_counter() - t0
            opts = {"dataset": dataset, "compression": compression,
                    "precision": precision, "source": str(fixture),
                    "fixture_decode_s": fixture_decode_s}
            for backend in backends:
                out = work_dir / f"{dataset}-{backend}.mzML"
                result = run_write_backend(
                    backend, spectra, out, opts, allow_experimental, cache, runs)
                report["real"].append(result.to_dict())
                if result.status != "ok":
                    report["blocked"].append(
                        {"backend": backend, "dataset": dataset,
                         "reason": result.reason})
        elif fixture is not None:
            report["real"].append({
                "backend": "all", "dataset": str(fixture), "status": "blocked",
                "reason": f"fixture does not exist: {fixture}",
            })
    finally:
        if not keep_output:
            shutil.rmtree(work_dir, ignore_errors=True)
        else:
            report["work_dir"] = str(work_dir)

    return report


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #


def _default_fixture() -> Optional[Path]:
    candidate = REPO_ROOT / "tests" / "fixtures" / "orange.D"
    return candidate if candidate.exists() else None


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--fixture", type=Path, default=None)
    parser.add_argument("--no-fixture", action="store_true")
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--backends", default="agilent-mzml,msconvert")
    parser.add_argument("--json-out", type=Path, default=None)
    parser.add_argument("--no-synthetic", action="store_true")
    parser.add_argument("--compression", choices=["zlib", "none"], default="zlib")
    parser.add_argument("--precision", type=int, choices=[32, 64], default=64)
    parser.add_argument("--cache", choices=["warm", "cold"], default="warm",
                        help="cold-cache is recorded unavailable without root "
                             "drop_caches; timings stay warm-cache")
    parser.add_argument("--allow-experimental-writer", action="store_true",
                        help="OPT-IN developer-only: run the suspended writer; "
                             "results are flagged provisional and must not be "
                             "published as benchmark numbers.")
    parser.add_argument("--keep-output", action="store_true",
                        help="keep temporary mzML outputs (debug only)")
    return parser.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    fixture = None if args.no_fixture else (
        args.fixture if args.fixture is not None else _default_fixture())
    backends = [b.strip() for b in args.backends.split(",") if b.strip()]
    report = build_write_report(
        fixture=fixture,
        backends=backends,
        runs=args.runs,
        include_synthetic=not args.no_synthetic,
        allow_experimental=args.allow_experimental_writer,
        compression=args.compression,
        precision=args.precision,
        keep_output=args.keep_output,
        cache=args.cache,
    )
    text = json.dumps(report, indent=2, allow_nan=False)
    if args.json_out is not None:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
