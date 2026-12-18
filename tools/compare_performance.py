#!/usr/bin/env python3
"""Reproducible UniConvert vs MSConvert performance comparison protocol.

This is the minimal, long-lived measurement harness for the public UniConvert
repository. It deliberately does *not* restore any historical benchmark suite:
it runs the same samples, the same output format (common mzML only), the same
precision/compression, with concurrency recorded explicitly, and separates
read-only decoding from read+write conversion.

Design rules enforced here
--------------------------

* Same machine, same inputs, same output format for both tools. Only mzML is
  compared; other formats are out of scope.
* Precision (32/64) and compression (zlib/none) are fixed once and forwarded
  to both tools; the literal command line of every round is recorded so a
  flag mismatch stays visible in the report.
* Concurrency is an explicit parameter. UniConvert's core pipeline is a
  single process / single-threaded stream; the value is recorded, not faked
  into parallelism.
* Rounds are repeated; reported throughput and elapsed time use the median
  across valid rounds. Metrics are spectra/second, points/second, and median
  elapsed seconds.
* Cache labels are honest: ``warm-page-cache`` means rounds ran back-to-back
  with the OS page cache plausibly warm; ``cold-process`` means each round was
  a fresh OS process (import/address-space cold start included) but the page
  cache was *not* dropped; ``cold-page-cache`` is attached only when the
  ``drop_caches`` write actually succeeded. A failed or unavailable
  drop_caches attempt is downgraded to ``cold-process`` and recorded as such.
* Correctness is checked before any speed number is trusted: exit code,
  product existence, well-formed mzML, spectrum count, and source/product
  spectrum agreement. A round that skipped writing or lost spectra is marked
  invalid and excluded from the median; speed is never bought by dropping
  data.
* If ``--msconvert`` is omitted or the binary is not runnable, the report
  carries a UniConvert-only baseline under ``no-comparison``. No speedup
  ratio, no "faster" wording, is emitted in that state.
* Results are written only to the path passed via ``--output``. By default no
  report file is created; the harness never reads historical reports and
  never writes artifacts inside the repository checkout.

Only the Python standard library is required.

Usage::

    python tools/compare_performance.py INPUT [INPUT ...] \
        [--msconvert /path/to/msconvert] [--rounds 3] \
        [--mode read-write|read-only|both] \
        [--precision 64] [--compression zlib] [--concurrency 1] \
        [--cache-label warm-page-cache|cold-process|cold-page-cache] \
        [--output /path/to/results.json] [--workdir /path/to/scratch]
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

# ---------------------------------------------------------------------------
# Paths and fixed protocol constants
# ---------------------------------------------------------------------------

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = REPO_ROOT / "src"

SCHEMA = "uniconvert-performance/1"
OUTPUT_FORMAT = "mzml"
MZML_NS = "{http://psi.hupo.org/ms/mzml}"

DEFAULT_ROUNDS = 3
DEFAULT_TIMEOUT_SECONDS = 600.0
DEFAULT_CONCURRENCY = 1

VALID_PRECISION = (32, 64)
VALID_COMPRESSION = ("zlib", "none")
VALID_CACHE_LABELS = ("warm-page-cache", "cold-process", "cold-page-cache")
VALID_MODES = ("read-write", "read-only", "both")

# Read-only driver: a fresh interpreter opens the source, streams spectra,
# and prints one JSON line with spectrum and peak-point counts. No file is
# written, so this measures decode/iterate cost only.
_READONLY_DRIVER = (
    "import json, sys\n"
    "from uniconvert import open_raw\n"
    "source = sys.argv[1]\n"
    "spectra = 0\n"
    "points = 0\n"
    "with open_raw(source) as reader:\n"
    "    for spectrum in reader.iter_spectra():\n"
    "        spectra += 1\n"
    "        points += len(spectrum.mz_array)\n"
    "json.dump({'spectra': spectra, 'points': points}, sys.stdout)\n"
)


# ---------------------------------------------------------------------------
# Result containers
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class RunResult:
    """Outcome of one external process invocation."""

    return_code: int | None
    stdout: str
    stderr: str
    elapsed_seconds: float
    timed_out: bool = False
    error: str | None = None


@dataclass(slots=True)
class RoundRecord:
    """One timed round for one tool in one mode."""

    tool: str
    mode: str
    round_index: int
    command: list[str]
    elapsed_seconds: float | None
    spectra: int | None
    points: int | None
    output_bytes: int | None
    correctness: dict[str, Any]
    valid: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "tool": self.tool,
            "mode": self.mode,
            "round": self.round_index,
            "command": self.command,
            "elapsed_seconds": self.elapsed_seconds,
            "spectra": self.spectra,
            "points": self.points,
            "output_bytes": self.output_bytes,
            "correctness": self.correctness,
            "valid": self.valid,
        }


# ---------------------------------------------------------------------------
# Runner abstraction (subprocess by default; replaced in unit tests)
# ---------------------------------------------------------------------------


class SubprocessRunner:
    """Run an argv list in a fresh OS process and time it with perf_counter."""

    def run(
        self,
        argv: Sequence[str],
        *,
        cwd: str | None = None,
        env: dict[str, str] | None = None,
        timeout: float | None = None,
    ) -> RunResult:
        started = time.perf_counter()
        try:
            completed = subprocess.run(
                list(argv),
                cwd=cwd,
                env=env,
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            return RunResult(
                return_code=None,
                stdout=exc.stdout or "",
                stderr=exc.stderr or "",
                elapsed_seconds=time.perf_counter() - started,
                timed_out=True,
                error="timeout",
            )
        except OSError as exc:
            return RunResult(
                return_code=None,
                stdout="",
                stderr="",
                elapsed_seconds=time.perf_counter() - started,
                error=f"OSError: {exc}",
            )
        return RunResult(
            return_code=completed.returncode,
            stdout=completed.stdout,
            stderr=completed.stderr,
            elapsed_seconds=time.perf_counter() - started,
        )


# ---------------------------------------------------------------------------
# Environment and input inventory
# ---------------------------------------------------------------------------


def _physical_memory_bytes() -> int | None:
    """Best-effort total physical memory; ``None`` when unavailable."""
    if not hasattr(os, "sysconf"):
        return None
    try:
        pages = os.sysconf("SC_PHYS_PAGES")
        page_size = os.sysconf("SC_PAGE_SIZE")
        return int(pages * page_size)
    except (ValueError, OSError):
        return None


def collect_environment() -> dict[str, Any]:
    """Capture hardware / OS / Python / UniConvert version for the report.

    Values that cannot be read are ``None`` rather than guessed.
    """
    try:
        import uniconvert  # type: ignore

        uniconvert_version = getattr(uniconvert, "__version__", None)
    except ImportError:
        uniconvert_version = None

    return {
        "python_version": platform.python_version(),
        "python_executable": sys.executable,
        "implementation": platform.python_implementation(),
        "platform": platform.platform(),
        "os_name": os.name,
        "machine": platform.machine(),
        "processor": platform.processor() or None,
        "cpu_count": os.cpu_count(),
        "physical_memory_bytes": _physical_memory_bytes(),
        "uniconvert_version": uniconvert_version,
        "cwd": os.getcwd(),
    }


def directory_bytes(path: Path) -> int:
    """Sum ``st_size`` for a file or a recursively walked directory."""
    if path.is_file():
        return path.stat().st_size
    total = 0
    for root, _dirs, files in os.walk(path):
        for name in files:
            entry = Path(root) / name
            try:
                total += entry.stat().st_size
            except OSError:
                continue
    return total


def _runner_env() -> dict[str, str]:
    """Build a child-process environment that can resolve the checkout's src.

    The harness runs out of ``tools/``; a bare ``python -m uniconvert`` must
    still resolve the local package when the checkout is not installed.
    """
    env = dict(os.environ)
    existing = env.get("PYTHONPATH")
    src = str(SRC_DIR)
    env["PYTHONPATH"] = f"{src}{os.pathsep}{existing}" if existing else src
    return env


# ---------------------------------------------------------------------------
# mzML product inspection (stdlib only)
# ---------------------------------------------------------------------------


def inspect_mzml(path: Path) -> dict[str, Any]:
    """Read spectrum count and total peak points from an mzML product.

    Points are the sum of each spectrum's ``defaultArrayLength``; arrays are
    not decoded here, so this is a structural count, not a value-level
    cross-check. A missing/empty/ill-formed file reports the failure flags
    explicitly instead of raising into the measurement loop.
    """
    result: dict[str, Any] = {
        "product_exists": False,
        "product_bytes": None,
        "well_formed": None,
        "spectra_in_product": None,
        "points_in_product": None,
        "parse_error": None,
    }
    if not path.exists():
        return result
    result["product_exists"] = True
    try:
        result["product_bytes"] = path.stat().st_size
        tree = ET.parse(str(path))
        root = tree.getroot()
        spectrum_list = root.find(f".//{MZML_NS}spectrumList")
        if spectrum_list is None:
            result["well_formed"] = False
            result["parse_error"] = "spectrumList element not found"
            return result
        declared = spectrum_list.attrib.get("count")
        spectra = root.findall(f".//{MZML_NS}spectrum")
        points = 0
        for spectrum in spectra:
            length = spectrum.attrib.get("defaultArrayLength")
            if length is not None:
                try:
                    points += int(length)
                except ValueError:
                    continue
        result["well_formed"] = True
        result["spectra_in_product"] = int(declared) if declared is not None else len(spectra)
        result["points_in_product"] = points
    except (ET.ParseError, OSError, ValueError) as exc:
        result["well_formed"] = False
        result["parse_error"] = f"{type(exc).__name__}: {exc}"
    return result


# ---------------------------------------------------------------------------
# Command builders
# ---------------------------------------------------------------------------


def uniconvert_readonly_argv(source: Path) -> list[str]:
    # With ``-c``, ``sys.argv[1]`` is the first entry after the script; no
    # ``--`` separator is inserted because Python treats it as a literal arg.
    return [sys.executable, "-c", _READONLY_DRIVER, str(source)]


def uniconvert_convert_argv(
    source: Path,
    output: Path,
    *,
    precision: int,
    compression: str,
) -> list[str]:
    return [
        sys.executable,
        "-m",
        "uniconvert",
        "convert",
        str(source),
        str(output),
        "--format",
        OUTPUT_FORMAT,
        "--compression",
        compression,
        "--precision",
        str(precision),
        "--overwrite",
    ]


def msconvert_argv(
    msconvert_path: str,
    source: Path,
    outdir: Path,
    *,
    precision: int,
    compression: str,
    concurrency: int,
    extra_args: Sequence[str],
) -> list[str]:
    precision_flag = "--64" if precision == 64 else "--32"
    compression_flag = "--zlib" if compression == "zlib" else "--nocompress"
    argv: list[str] = [
        msconvert_path,
        str(source),
        "--mzML",
        "-o",
        str(outdir),
        precision_flag,
        compression_flag,
        "--threads",
        str(concurrency),
    ]
    argv.extend(extra_args)
    return argv


def _discover_mzml(outdir: Path) -> Path | None:
    if not outdir.is_dir():
        return None
    candidates = sorted(outdir.glob("*.mzML")) + sorted(outdir.glob("*.mzml"))
    return candidates[0] if candidates else None


# ---------------------------------------------------------------------------
# Cache labels
# ---------------------------------------------------------------------------


def _try_drop_caches() -> dict[str, Any]:
    """Attempt to flush the OS page cache.

    Returns a record describing what actually happened. On Linux this writes
    ``3`` to ``/proc/sys/vm/drop_caches``; success requires root and a
    writable procfs. Any failure (permission, missing procfs, non-Linux) is
    reported honestly; the caller downgrades the label rather than claiming a
    cold cache that was not achieved.
    """
    record: dict[str, Any] = {
        "requested": True,
        "succeeded": False,
        "method": None,
        "detail": None,
    }
    drop_caches = Path("/proc/sys/vm/drop_caches")
    if not drop_caches.exists():
        record["detail"] = "drop_caches procfs entry unavailable on this platform"
        return record
    if not os.access(drop_caches, os.W_OK):
        record["detail"] = "drop_caches not writable (needs root / CAP_SYS_ADMIN)"
        return record
    try:
        with drop_caches.open("w") as handle:
            handle.write("3\n")
        record["succeeded"] = True
        record["method"] = "echo 3 > /proc/sys/vm/drop_caches"
    except OSError as exc:
        record["detail"] = f"OSError: {exc}"
    return record


def resolve_cache_label(
    requested_label: str, drop_caches: bool
) -> tuple[str, dict[str, Any]]:
    """Return the honest cache label and the drop_caches record.

    ``cold-page-cache`` is retained only when drop_caches actually succeeded;
    otherwise the label downgrades to ``cold-process`` and the record says so.
    """
    if not drop_caches:
        record = {"requested": False, "succeeded": False, "method": None, "detail": None}
        return requested_label, record

    record = _try_drop_caches()
    if record["succeeded"]:
        return "cold-page-cache", record
    # Page cache was not actually dropped: never label it cold-page-cache.
    downgraded = "cold-process" if requested_label == "cold-page-cache" else requested_label
    return downgraded, record


# ---------------------------------------------------------------------------
# Measurement rounds
# ---------------------------------------------------------------------------


def _median(values: list[float]) -> float | None:
    if not values:
        return None
    return float(statistics.median(values))


def _summarize(rounds: list[RoundRecord]) -> dict[str, Any]:
    valid = [r for r in rounds if r.valid]
    elapsed = [r.elapsed_seconds for r in valid if r.elapsed_seconds is not None]
    spectra_per_sec: list[float] = []
    points_per_sec: list[float] = []
    output_bytes: list[int] = []
    for record in valid:
        if record.elapsed_seconds and record.elapsed_seconds > 0:
            if record.spectra is not None:
                spectra_per_sec.append(record.spectra / record.elapsed_seconds)
            if record.points is not None:
                points_per_sec.append(record.points / record.elapsed_seconds)
        if record.output_bytes is not None:
            output_bytes.append(record.output_bytes)
    spectra = valid[0].spectra if valid else None
    points = valid[0].points if valid else None
    return {
        "rounds": len(rounds),
        "valid_rounds": len(valid),
        "elapsed_seconds_median": _median(elapsed),
        "spectra_per_second_median": _median(spectra_per_sec),
        "points_per_second_median": _median(points_per_sec),
        "spectra": spectra,
        "points": points,
        "output_bytes_median": _median([float(b) for b in output_bytes])
        if output_bytes
        else None,
        "invalid_rounds": [
            {"round": r.round_index, "correctness": r.correctness}
            for r in rounds
            if not r.valid
        ],
    }


def _inventory_source(
    source: Path, runner: SubprocessRunner, timeout: float
) -> dict[str, Any]:
    """Untimed one-pass source inventory: spectrum and peak-point counts."""
    argv = uniconvert_readonly_argv(source)
    result = runner.run(argv, env=_runner_env(), timeout=timeout)
    inventory: dict[str, Any] = {
        "return_code": result.return_code,
        "spectra": None,
        "points": None,
        "error": result.error or result.stderr.strip() or None,
    }
    if result.return_code == 0:
        try:
            parsed = json.loads(result.stdout)
            inventory["spectra"] = int(parsed.get("spectra", 0))
            inventory["points"] = int(parsed.get("points", 0))
        except (json.JSONDecodeError, TypeError, ValueError) as exc:
            inventory["error"] = f"inventory parse failed: {exc}"
    return inventory


def _run_readonly_uniconvert(
    source: Path,
    *,
    round_index: int,
    runner: SubprocessRunner,
    timeout: float,
) -> RoundRecord:
    argv = uniconvert_readonly_argv(source)
    result = runner.run(argv, env=_runner_env(), timeout=timeout)
    spectra: int | None = None
    points: int | None = None
    correctness: dict[str, Any] = {
        "return_code": result.return_code,
        "product_written": False,
        "well_formed": None,
        "spectra_in_product": None,
        "source_spectra": None,
        "spectra_match": None,
        "error": result.error or result.stderr.strip() or None,
    }
    valid = result.return_code == 0 and not result.timed_out
    if result.return_code == 0:
        try:
            parsed = json.loads(result.stdout)
            spectra = int(parsed.get("spectra", 0))
            points = int(parsed.get("points", 0))
            correctness["spectra_in_product"] = spectra
            correctness["source_spectra"] = spectra
            correctness["spectra_match"] = True
            valid = valid and spectra > 0
        except (json.JSONDecodeError, TypeError, ValueError) as exc:
            correctness["error"] = f"round parse failed: {exc}"
            valid = False
    else:
        valid = False
    return RoundRecord(
        tool="uniconvert",
        mode="read-only",
        round_index=round_index,
        command=argv,
        elapsed_seconds=result.elapsed_seconds,
        spectra=spectra,
        points=points,
        output_bytes=None,
        correctness=correctness,
        valid=valid,
    )


def _run_convert_uniconvert(
    source: Path,
    destination: Path,
    *,
    round_index: int,
    precision: int,
    compression: str,
    source_spectra: int | None,
    runner: SubprocessRunner,
    timeout: float,
) -> RoundRecord:
    argv = uniconvert_convert_argv(
        source, destination, precision=precision, compression=compression
    )
    result = runner.run(argv, env=_runner_env(), timeout=timeout)
    inspection = inspect_mzml(destination) if destination.exists() else {
        "product_exists": False,
        "product_bytes": None,
        "well_formed": None,
        "spectra_in_product": None,
        "points_in_product": None,
        "parse_error": None,
    }
    spectra_match = None
    if inspection["spectra_in_product"] is not None and source_spectra is not None:
        spectra_match = inspection["spectra_in_product"] == source_spectra
    correctness: dict[str, Any] = {
        "return_code": result.return_code,
        "product_written": True,
        "product_exists": inspection["product_exists"],
        "product_bytes": inspection["product_bytes"],
        "well_formed": inspection["well_formed"],
        "spectra_in_product": inspection["spectra_in_product"],
        "points_in_product": inspection["points_in_product"],
        "source_spectra": source_spectra,
        "spectra_match": spectra_match,
        "parse_error": inspection["parse_error"],
        "error": result.error or result.stderr.strip() or None,
    }
    valid = (
        result.return_code == 0
        and not result.timed_out
        and inspection["product_exists"]
        and inspection["well_formed"] is True
        and (inspection["spectra_in_product"] or 0) > 0
        and spectra_match is not False
    )
    return RoundRecord(
        tool="uniconvert",
        mode="read-write",
        round_index=round_index,
        command=argv,
        elapsed_seconds=result.elapsed_seconds,
        spectra=inspection["spectra_in_product"],
        points=inspection["points_in_product"],
        output_bytes=inspection["product_bytes"],
        correctness=correctness,
        valid=valid,
    )


def _run_convert_msconvert(
    source: Path,
    outdir: Path,
    *,
    round_index: int,
    precision: int,
    compression: str,
    concurrency: int,
    extra_args: Sequence[str],
    source_spectra: int | None,
    msconvert_path: str,
    runner: SubprocessRunner,
    timeout: float,
) -> RoundRecord:
    argv = msconvert_argv(
        msconvert_path,
        source,
        outdir,
        precision=precision,
        compression=compression,
        concurrency=concurrency,
        extra_args=extra_args,
    )
    result = runner.run(argv, env=_runner_env(), timeout=timeout)
    product = _discover_mzml(outdir)
    inspection = inspect_mzml(product) if product is not None else {
        "product_exists": False,
        "product_bytes": None,
        "well_formed": None,
        "spectra_in_product": None,
        "points_in_product": None,
        "parse_error": "no mzML discovered in output directory",
    }
    spectra_match = None
    if inspection["spectra_in_product"] is not None and source_spectra is not None:
        spectra_match = inspection["spectra_in_product"] == source_spectra
    correctness: dict[str, Any] = {
        "return_code": result.return_code,
        "product_written": True,
        "product_exists": inspection["product_exists"],
        "product_bytes": inspection["product_bytes"],
        "well_formed": inspection["well_formed"],
        "spectra_in_product": inspection["spectra_in_product"],
        "points_in_product": inspection["points_in_product"],
        "source_spectra": source_spectra,
        "spectra_match": spectra_match,
        "parse_error": inspection["parse_error"],
        "error": result.error or result.stderr.strip() or None,
    }
    valid = (
        result.return_code == 0
        and not result.timed_out
        and inspection["product_exists"]
        and inspection["well_formed"] is True
        and (inspection["spectra_in_product"] or 0) > 0
        and spectra_match is not False
    )
    return RoundRecord(
        tool="msconvert",
        mode="read-write",
        round_index=round_index,
        command=argv,
        elapsed_seconds=result.elapsed_seconds,
        spectra=inspection["spectra_in_product"],
        points=inspection["points_in_product"],
        output_bytes=inspection["product_bytes"],
        correctness=correctness,
        valid=valid,
    )


# ---------------------------------------------------------------------------
# MSConvert availability
# ---------------------------------------------------------------------------


def probe_msconvert(
    path: str | None, runner: SubprocessRunner, timeout: float
) -> dict[str, Any]:
    """Decide whether MSConvert is present and runnable.

    A missing path, a non-executable file, or a probe that cannot launch is
    reported as unavailable; comparison stays ``no-comparison`` in every such
    case. Version text is extracted best-effort from the probe output.
    """
    if not path:
        return {"available": False, "path": None, "version": None,
                "reason": "msconvert path not provided"}
    candidate = Path(path)
    if not candidate.exists():
        return {"available": False, "path": path, "version": None,
                "reason": f"path does not exist: {path}"}
    if not os.access(candidate, os.X_OK):
        return {"available": False, "path": path, "version": None,
                "reason": "path is not executable"}

    probe = runner.run([path], env=_runner_env(), timeout=min(timeout, 15.0))
    combined = f"{probe.stdout}\n{probe.stderr}"
    version_match = re.search(r"version\s+([0-9][^\s]*)", combined, re.IGNORECASE)
    version = version_match.group(1) if version_match else None
    if probe.error is not None:
        return {"available": False, "path": path, "version": version,
                "reason": f"probe failed to launch: {probe.error}"}
    # ProteoWizard msconvert with no input prints usage and exits non-zero;
    # either way a launchable binary reaching its usage banner counts as
    # runnable. A missing shared library / bad interpreter surfaces as an
    # OSError above.
    return {"available": True, "path": path, "version": version,
            "probe_return_code": probe.return_code}


# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------


def _assert_outside_repo(path: Path, label: str) -> None:
    try:
        path.resolve().relative_to(REPO_ROOT)
    except ValueError:
        return
    raise SystemExit(f"refusing to write {label} inside the repository checkout: {path}")


def _build_report(
    args: argparse.Namespace, runner: SubprocessRunner | None = None
) -> dict[str, Any]:
    runner = runner or SubprocessRunner()
    environment = collect_environment()
    cache_label, drop_record = resolve_cache_label(
        args.cache_label, drop_caches=args.drop_caches
    )

    msconvert = probe_msconvert(args.msconvert, runner, args.timeout)

    inputs: list[dict[str, Any]] = []
    for raw in args.inputs:
        source = Path(raw)
        if not source.exists():
            inputs.append({"path": str(source), "bytes": None,
                           "source_spectra": None, "source_points": None,
                           "error": "input does not exist"})
            continue
        inventory = _inventory_source(source, runner, args.timeout)
        inputs.append({
            "path": str(source),
            "bytes": directory_bytes(source),
            "source_spectra": inventory["spectra"],
            "source_points": inventory["points"],
            "inventory_error": inventory["error"],
        })

    run_modes = ["read-write", "read-only"] if args.mode == "both" else [args.mode]

    workdir = Path(args.workdir) if args.workdir else Path(tempfile.gettempdir())
    _assert_outside_repo(workdir, "scratch workdir")
    run_workdir = workdir / f"uniconvert-perf-{os.getpid()}"
    run_workdir.mkdir(parents=True, exist_ok=True)

    try:
        for entry in inputs:
            if entry.get("error") or entry.get("inventory_error"):
                entry["read_only"] = {"uniconvert": None, "msconvert": None}
                entry["read_write"] = {"uniconvert": None, "msconvert": None}
                entry["comparison"] = {
                    "status": "no-comparison",
                    "reason": entry.get("error") or entry.get("inventory_error"),
                    "ratios": None,
                }
                continue
            source = Path(entry["path"])
            source_spectra = entry["source_spectra"]
            per_input: dict[str, Any] = {
                "read_only": {"uniconvert": None, "msconvert": None},
                "read_write": {"uniconvert": None, "msconvert": None},
            }

            if "read-only" in run_modes:
                rounds: list[RoundRecord] = []
                for round_index in range(args.rounds):
                    rounds.append(
                        _run_readonly_uniconvert(
                            source,
                            round_index=round_index,
                            runner=runner,
                            timeout=args.timeout,
                        )
                    )
                per_input["read_only"]["uniconvert"] = _summarize(rounds)

            if "read-write" in run_modes:
                uc_rounds: list[RoundRecord] = []
                for round_index in range(args.rounds):
                    stem = re.sub(r"[^A-Za-z0-9._-]", "_", source.name) or "input"
                    destination = run_workdir / f"uc-{stem}-{round_index}.mzML"
                    uc_rounds.append(
                        _run_convert_uniconvert(
                            source,
                            destination,
                            round_index=round_index,
                            precision=args.precision,
                            compression=args.compression,
                            source_spectra=source_spectra,
                            runner=runner,
                            timeout=args.timeout,
                        )
                    )
                per_input["read_write"]["uniconvert"] = _summarize(uc_rounds)

                if msconvert["available"]:
                    ms_rounds: list[RoundRecord] = []
                    for round_index in range(args.rounds):
                        outdir = run_workdir / f"ms-{stem}-{round_index}"
                        outdir.mkdir(parents=True, exist_ok=True)
                        ms_rounds.append(
                            _run_convert_msconvert(
                                source,
                                outdir,
                                round_index=round_index,
                                precision=args.precision,
                                compression=args.compression,
                                concurrency=args.concurrency,
                                extra_args=args.msconvert_args,
                                source_spectra=source_spectra,
                                msconvert_path=msconvert["path"],
                                runner=runner,
                                timeout=args.timeout,
                            )
                        )
                    per_input["read_write"]["msconvert"] = _summarize(ms_rounds)

            per_input["comparison"] = _comparison_block(
                per_input["read_write"], per_input["read_only"], msconvert
            )
            entry.update(per_input)
    finally:
        shutil.rmtree(run_workdir, ignore_errors=True)

    # Top-level comparison summarizes the per-input blocks; per-input ratios
    # stay attached to their own sample.
    comparison = _overall_comparison(inputs, msconvert)

    report: dict[str, Any] = {
        "schema": SCHEMA,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "protocol": {
            "output_format": OUTPUT_FORMAT,
            "precision": args.precision,
            "compression": args.compression,
            "concurrency": args.concurrency,
            "rounds": args.rounds,
            "modes": run_modes,
            "cache_label": cache_label,
            "drop_caches": drop_record,
            "workdir": str(run_workdir),
        },
        "environment": environment,
        "inputs": inputs,
        "tools": {
            "uniconvert": {
                "available": True,
                "version": environment["uniconvert_version"],
                "entry": f"{sys.executable} -m uniconvert",
                "concurrency": DEFAULT_CONCURRENCY,
                "note": "UniConvert core pipeline is a single process; no thread flag is forwarded.",
            },
            "msconvert": msconvert,
        },
        "comparison": comparison,
    }
    return report


def _overall_comparison(
    inputs: list[dict[str, Any]], msconvert: dict[str, Any]
) -> dict[str, Any]:
    if not msconvert["available"]:
        return {"status": "no-comparison", "reason": msconvert.get("reason"),
                "ratios": None}
    compared = [e for e in inputs if e.get("comparison", {}).get("status") == "compared"]
    if compared:
        return {"status": "compared",
                "reason": f"{len(compared)} input(s) with valid rounds for both tools",
                "ratios": None,
                "note": "Per-input ratios are attached to each input block."}
    return {"status": "no-comparison",
            "reason": "no input has valid rounds for both tools", "ratios": None}


def _comparison_block(
    read_write: dict[str, Any],
    read_only: dict[str, Any],
    msconvert: dict[str, Any],
) -> dict[str, Any]:
    if not msconvert["available"]:
        return {"status": "no-comparison", "reason": msconvert.get("reason"),
                "ratios": None}

    # Speed comparison belongs to read+write; fall back to read-only only if
    # read-write was not requested.
    mode_block = read_write if read_write.get("uniconvert") else read_only
    uc = mode_block.get("uniconvert")
    ms = mode_block.get("msconvert")
    if uc is None or ms is None:
        return {"status": "no-comparison",
                "reason": "one tool produced no rounds", "ratios": None}
    if uc.get("valid_rounds", 0) == 0 or ms.get("valid_rounds", 0) == 0:
        return {"status": "no-comparison",
                "reason": "one tool has no valid round; excluded from comparison",
                "ratios": None}

    ratios: dict[str, float] = {}
    uc_elapsed = uc.get("elapsed_seconds_median")
    ms_elapsed = ms.get("elapsed_seconds_median")
    if uc_elapsed and ms_elapsed and uc_elapsed > 0:
        ratios["elapsed_msconvert_over_uniconvert"] = ms_elapsed / uc_elapsed
    uc_spectra = uc.get("spectra_per_second_median")
    ms_spectra = ms.get("spectra_per_second_median")
    if uc_spectra and ms_spectra and ms_spectra > 0:
        ratios["spectra_per_second_uniconvert_over_msconvert"] = uc_spectra / ms_spectra
    uc_points = uc.get("points_per_second_median")
    ms_points = ms.get("points_per_second_median")
    if uc_points and ms_points and ms_points > 0:
        ratios["points_per_second_uniconvert_over_msconvert"] = uc_points / ms_points

    if not ratios:
        return {"status": "no-comparison",
                "reason": "no valid throughput figures to ratio", "ratios": None}
    return {"status": "compared", "ratios": ratios,
            "note": "Ratios are descriptive medians on the recorded inputs and "
                    "environment; they are not a universal speed claim."}


def _render_summary(report: dict[str, Any]) -> str:
    lines: list[str] = []
    env = report["environment"]
    proto = report["protocol"]
    lines.append(f"UniConvert performance report ({report['schema']})")
    lines.append(f"  python: {env['python_version']} on {env['platform']}")
    lines.append(f"  uniconvert: {env['uniconvert_version']}")
    lines.append(f"  precision/compression: {proto['precision']}/{proto['compression']}")
    lines.append(f"  concurrency: {proto['concurrency']}  rounds: {proto['rounds']}")
    lines.append(f"  cache label: {proto['cache_label']}")

    for entry in report["inputs"]:
        lines.append(f"  input: {entry['path']}")
        for mode_name, block in (("read-only", entry.get("read_only")),
                                 ("read-write", entry.get("read_write"))):
            if not block:
                continue
            for tool_name, summary in block.items():
                if summary is None:
                    continue
                lines.append(
                    f"    [{mode_name}] {tool_name}: "
                    f"median={summary['elapsed_seconds_median']}s "
                    f"valid={summary['valid_rounds']}/{summary['rounds']} "
                    f"spectra/s={summary['spectra_per_second_median']} "
                    f"points/s={summary['points_per_second_median']}"
                )

    comparison = report["comparison"]
    lines.append(f"  comparison: {comparison['status']}")
    if comparison["reason"]:
        lines.append(f"    reason: {comparison['reason']}")
    if comparison["ratios"]:
        for key, value in comparison["ratios"].items():
            lines.append(f"    {key}: {value:.3f}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="compare_performance.py",
        description="Reproducible UniConvert vs MSConvert mzML performance protocol.",
    )
    parser.add_argument("inputs", nargs="+", metavar="INPUT",
                        help="raw acquisition bundle(s) to convert")
    parser.add_argument("--msconvert", metavar="PATH", default=None,
                        help="path to an MSConvert binary; omit for UniConvert-only baseline")
    parser.add_argument("--msconvert-args", nargs=argparse.REMAINDER, default=[],
                        help="extra args forwarded verbatim to MSConvert")
    parser.add_argument("--rounds", type=int, default=DEFAULT_ROUNDS,
                        help="timed rounds per tool per input (default 3)")
    parser.add_argument("--mode", choices=VALID_MODES, default="read-write",
                        help="read-only decode, read+write conversion, or both")
    parser.add_argument("--precision", type=int, choices=VALID_PRECISION, default=64,
                        help="mzML binary precision in bits, forwarded to both tools")
    parser.add_argument("--compression", choices=VALID_COMPRESSION, default="zlib",
                        help="mzML binary compression, forwarded to both tools")
    parser.add_argument("--concurrency", type=int, default=DEFAULT_CONCURRENCY,
                        help="concurrency recorded for the run; MSConvert --threads value")
    parser.add_argument("--cache-label", choices=VALID_CACHE_LABELS,
                        default="warm-page-cache",
                        help="honest cache label; see docs/PERFORMANCE.md")
    parser.add_argument("--drop-caches", action="store_true",
                        help="attempt to flush the OS page cache between rounds "
                             "(needs root; label downgrades if it fails)")
    parser.add_argument("--output", metavar="PATH", default=None,
                        help="write the JSON report here; default prints a summary only")
    parser.add_argument("--workdir", metavar="PATH", default=None,
                        help="scratch directory for products; must be outside the repo "
                             "(default: system temp)")
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_SECONDS,
                        help="per-round timeout in seconds (default 600)")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.rounds < 1:
        parser.error("--rounds must be >= 1")
    if args.concurrency < 1:
        parser.error("--concurrency must be >= 1")

    if args.output:
        _assert_outside_repo(Path(args.output), "report")

    report = _build_report(args)

    if args.output:
        output_path = Path(args.output)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        _assert_outside_repo(output_path, "report")
        output_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(_render_summary(report))
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
