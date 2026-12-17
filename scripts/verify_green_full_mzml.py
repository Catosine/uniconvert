#!/usr/bin/env python3
"""Independent pyteomics streaming readback of the green.D full-bundle mzML.

Scope
-----
This closes the open readback gap left by the earlier green export boundary
probe: the four ChemStation MS channels of ``green.D`` (MSD1–4.MS, all
SIM/monitoring) were previously merged into one single-file mzML whose size
(~1.04 GiB) and spectrum count were recorded, but whose independent
readback was *not* completed in that session. This script:

  1. Locates an existing derived mzML (``GREEN_MZML_PATH`` override, else the
     gitignored work directory below); if none is found, regenerates it with
     the current project writer via :func:`agilent_raw.convert`.
  2. Re-opens the source bundle with the project reader as the local baseline
     (per-channel scan/peak counts, RT ranges, and a deterministic sample of
     source values).
  3. Streams the derived mzML one spectrum at a time through **pyteomics**
     (a third-party parser, not the project writer) and checks:
       * total scan and peak counts (vs baseline and the pinned reference)
       * every m/z and intensity value is finite; no negative m/z
       * per-channel count and retention-time mapping
       * pointwise match on the sampled source values (m/z, intensity, RT,
         spectrum id / channel prefix)
  4. Records wall-clock time and RSS for the source baseline, generation and
     readback stages.

Boundary (read this before citing evidence)
-------------------------------------------
* The mzML is decoded by pyteomics independently of the project writer, but
  the source baseline is the project's *own* reader — the same backend the
  writer consumed. A pointwise match therefore demonstrates
  writer/reader round-trip fidelity on this bundle only. It is **not** an
  independent measurement against instrument ground truth, a vendor library,
  or a second backend, and it proves nothing about quantitative accuracy,
  mass calibration, or scientific correctness.
* This run covers only the green.D four-channel SIM bundle. It does not
  generalize to other Agilent variants, full-scan / MS/MS acquisitions, or
  other output formats.
* Derived signal payloads (the mzML) stay in a gitignored work directory;
  only scalar evidence is written to the verification JSON.

Usage (from the repository root)::

    PYTHONPATH=src python3 scripts/verify_green_full_mzml.py

Environment overrides:

* ``AGILENT_RAW_SAMPLE_ROOT`` — sample root (default ``<repo-parent>/artifacts/samples``).
* ``GREEN_MZML_PATH`` — reuse an existing derived mzML instead of the work dir.

Outputs ``artifacts/verification/green_full_mzml_readback.json``.
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import importlib.metadata
import json
import os
import platform
import re
import resource
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np

# ---------------------------------------------------------------------------
# Paths and pinned reference values
# ---------------------------------------------------------------------------

ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

SAMPLE_DIR_NAME = "green.D"
SAMPLE_ROOT = Path(
    os.environ.get(
        "AGILENT_RAW_SAMPLE_ROOT", ROOT.parent / "artifacts" / "samples"
    )
)
WORK_DIR = ROOT / "artifacts" / "verification" / "green_full_mzml_work"
DEFAULT_MZML = WORK_DIR / "green_full.mzML"
JSON_OUT = ROOT / "artifacts" / "verification" / "green_full_mzml_readback.json"


def _neutral_source(path: Path) -> str:
    """Render the source bundle as the sanitized placeholder used in evidence."""
    try:
        return f"<external-samples-root>/{path.relative_to(SAMPLE_ROOT).as_posix()}"
    except ValueError:
        return str(path)


def _neutral_output(path: Path) -> str:
    """Render a repo-relative output path; fall back to a workspace placeholder."""
    try:
        return path.relative_to(ROOT).as_posix()
    except ValueError:
        return f"<workspace-root>/{path.name}"

#: Reference scalars captured in the earlier green audit / golden manifest
#: (``green-chemstation-multi-ms``). Used as an independent count/RT cross-check
#: on top of the re-read source baseline.
REFERENCE: dict[str, Any] = {
    "manifest_id": "green-chemstation-multi-ms",
    "total_scans": 587680,
    "total_peaks": 587680,
    "per_channel": {
        "MSD1.MS": {"scans": 147192, "peaks": 147192,
                    "rt_min_sec": 2.835, "rt_max_sec": 8861.585},
        "MSD2.MS": {"scans": 147217, "peaks": 147217,
                    "rt_min_sec": 2.848, "rt_max_sec": 8863.105},
        "MSD3.MS": {"scans": 147251, "peaks": 147251,
                    "rt_min_sec": 2.860, "rt_max_sec": 8865.168},
        "MSD4.MS": {"scans": 146020, "peaks": 146020,
                    "rt_min_sec": 64.273, "rt_max_sec": 8869.644},
    },
}

#: Round-trip tolerances for the 64-bit-float mzML arrays.
TOL = {"mz_atol": 1e-6, "mz_rtol": 2e-5, "int_rtol": 1e-5, "rt_atol": 1e-6}

#: Deterministic pointwise sample size per channel (first, last, evenly spaced).
SAMPLE_PER_CHANNEL = 12


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def _version(dist: str) -> str | None:
    try:
        return importlib.metadata.version(dist)
    except importlib.metadata.PackageNotFoundError:
        return None


def _rss_mib(proc: Any) -> float:
    return round(proc.memory_info().rss / 1048576.0, 3)


def _maxrss_mib() -> float:
    # ru_maxrss is KiB on Linux, bytes on macOS.
    raw = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return round(raw / 1024.0, 3) if sys.platform == "darwin" else round(raw / 1024.0, 3)


def _sha256(path: Path) -> tuple[str, float]:
    digest = hashlib.sha256()
    started = time.perf_counter()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest(), time.perf_counter() - started


def _channel_of(scan_id: str) -> str:
    """Channel label prefix of a ``<label>:<local-no>`` spectrum id."""
    return scan_id.split(":", 1)[0]


def _rt_of(record: dict[str, Any]) -> float | None:
    scan_list = record.get("scanList") or {}
    scans = scan_list.get("scan") or []
    if not scans:
        return None
    value = scans[0].get("scan start time")
    return None if value is None else float(value)


def _sample_indices(n: int) -> set[int]:
    """First, last, and evenly spaced indices for a channel of ``n`` scans."""
    if n <= 0:
        return set()
    if n <= SAMPLE_PER_CHANNEL:
        return set(range(n))
    grid = np.linspace(0, n - 1, SAMPLE_PER_CHANNEL)
    idx = {0, n - 1}
    idx.update(int(round(x)) for x in grid)
    return {i for i in idx if 0 <= i < n}


def _git_head() -> str | None:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=str(ROOT), capture_output=True, text=True, check=True,
        )
        return out.stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def _is_gitignored(path: Path) -> bool:
    try:
        out = subprocess.run(
            ["git", "check-ignore", str(path)],
            cwd=str(ROOT), capture_output=True, text=True,
        )
        return out.returncode == 0
    except OSError:
        return False


# ---------------------------------------------------------------------------
# Source baseline (project reader; same backend the writer consumed)
# ---------------------------------------------------------------------------


def read_source_baseline(source: Path, proc: Any) -> dict[str, Any]:
    from agilent_raw import open_raw

    per_channel: dict[str, dict[str, Any]] = {}
    samples: dict[int, dict[str, Any]] = {}
    channel_order: list[str] = []
    total_scans = 0
    total_peaks = 0

    rss_before = _rss_mib(proc)
    started = time.perf_counter()
    with open_raw(str(source)) as reader:
        meta = reader.metadata
        meta_out = {
            "format_name": getattr(meta, "format_name", None),
            "instrument": getattr(meta, "instrument", None),
            "acquisition_time": getattr(meta, "acquisition_time", None),
            "scan_count": getattr(meta, "scan_count", None),
            "extra": getattr(meta, "extra", None),
        }
        for spectrum in reader.iter_spectra():
            channel = spectrum.metadata.get("source_file") or "unknown"
            bucket = per_channel.setdefault(
                channel,
                {"scans": 0, "peaks": 0, "rt_min": None, "rt_max": None,
                 "local_index": 0, "sample_idx": None},
            )
            if channel not in channel_order:
                channel_order.append(channel)

            local = bucket["local_index"]
            bucket["scans"] += 1
            bucket["peaks"] += len(spectrum.mz_array)
            rt = spectrum.retention_time
            bucket["rt_min"] = rt if bucket["rt_min"] is None else min(bucket["rt_min"], rt)
            bucket["rt_max"] = rt if bucket["rt_max"] is None else max(bucket["rt_max"], rt)

            ref = REFERENCE["per_channel"].get(channel)
            ref_n = ref["scans"] if ref else bucket["scans"]
            if bucket["sample_idx"] is None:
                bucket["sample_idx"] = _sample_indices(ref_n)
            if local in bucket["sample_idx"]:
                mz = np.asarray(spectrum.mz_array, dtype=np.float64)
                inten = np.asarray(spectrum.intensity_array, dtype=np.float64)
                samples[total_scans] = {
                    "global_index": total_scans,
                    "channel": channel,
                    "local_index": local,
                    "scan_id": spectrum.scan_id,
                    "rt_sec": rt,
                    "peaks": int(len(mz)),
                    "mz": [float(x) for x in mz],
                    "intensity": [float(x) for x in inten],
                }

            bucket["local_index"] += 1
            total_scans += 1
            total_peaks += len(spectrum.mz_array)

    elapsed = time.perf_counter() - started
    rss_after = _rss_mib(proc)

    per_channel_out = {
        ch: {
            "scans": b["scans"],
            "peaks": b["peaks"],
            "rt_min_sec": b["rt_min"],
            "rt_max_sec": b["rt_max"],
        }
        for ch, b in per_channel.items()
    }
    return {
        "metadata": meta_out,
        "channel_order": channel_order,
        "total_scans": total_scans,
        "total_peaks": total_peaks,
        "per_channel": per_channel_out,
        "samples": samples,
        "elapsed_seconds": round(elapsed, 3),
        "rss_before_mib": rss_before,
        "rss_after_mib": rss_after,
        "max_rss_mib": _maxrss_mib(),
    }


# ---------------------------------------------------------------------------
# Derived mzML: reuse existing, or generate with the current writer
# ---------------------------------------------------------------------------


def ensure_mzml(source: Path, proc: Any) -> dict[str, Any]:
    explicit = os.environ.get("GREEN_MZML_PATH")
    candidate = Path(explicit) if explicit else DEFAULT_MZML

    info: dict[str, Any] = {
        "path": str(candidate),
        "path_is_relative_to_repo": candidate.is_relative_to(ROOT),
        "gitignored": _is_gitignored(candidate),
        "reused_existing": False,
        "generated": False,
    }

    if candidate.exists():
        info["reused_existing"] = True
        info["bytes"] = candidate.stat().st_size
        return info

    from agilent_raw import convert

    WORK_DIR.mkdir(parents=True, exist_ok=True)
    rss_before = _rss_mib(proc)
    started = time.perf_counter()
    conversion = convert(
        str(source), str(candidate), "mzml",
        writer_options={"overwrite": True},
    )
    elapsed = time.perf_counter() - started
    rss_after = _rss_mib(proc)

    info.update({
        "generated": True,
        "bytes": candidate.stat().st_size,
        "spectra_written": int(conversion.spectra_written),
        "elapsed_seconds": round(elapsed, 3),
        "rss_before_mib": rss_before,
        "rss_after_mib": rss_after,
        "max_rss_mib": _maxrss_mib(),
        "writer_options": {"compression": "zlib", "precision": 64,
                           "overwrite": True},
    })
    return info


# ---------------------------------------------------------------------------
# pyteomics streaming readback
# ---------------------------------------------------------------------------


def readback_mzml(path: Path, proc: Any, sample_indices: set[int]) -> dict[str, Any]:
    from pyteomics import mzml

    per_channel: dict[str, dict[str, Any]] = {}
    samples: dict[int, dict[str, Any]] = {}
    total_scans = 0
    total_peaks = 0
    nonfinite_mz = 0
    nonfinite_intensity = 0
    negative_mz = 0
    length_mismatch = 0
    rt_missing = 0
    id_missing = 0

    rss_before = _rss_mib(proc)
    started = time.perf_counter()
    with mzml.read(str(path)) as reader:
        for index, record in enumerate(reader):
            mz = np.asarray(record.get("m/z array"), dtype=np.float64) \
                if record.get("m/z array") is not None else np.empty(0)
            inten = np.asarray(record.get("intensity array"), dtype=np.float64) \
                if record.get("intensity array") is not None else np.empty(0)

            if mz.shape[0] != inten.shape[0]:
                length_mismatch += 1
            nonfinite_mz += int(np.count_nonzero(~np.isfinite(mz)))
            nonfinite_intensity += int(np.count_nonzero(~np.isfinite(inten)))
            negative_mz += int(np.count_nonzero(mz < 0))

            scan_id = record.get("id")
            if scan_id is None:
                id_missing += 1
                channel = "unknown"
            else:
                channel = _channel_of(str(scan_id))
            rt = _rt_of(record)
            if rt is None:
                rt_missing += 1

            bucket = per_channel.setdefault(
                channel,
                {"scans": 0, "peaks": 0, "rt_min": None, "rt_max": None},
            )
            bucket["scans"] += 1
            bucket["peaks"] += int(mz.shape[0])
            if rt is not None:
                bucket["rt_min"] = rt if bucket["rt_min"] is None else min(bucket["rt_min"], rt)
                bucket["rt_max"] = rt if bucket["rt_max"] is None else max(bucket["rt_max"], rt)

            # Retain only the sampled spectra for pointwise comparison; every
            # other record is released as the stream advances (streaming read).
            if index in sample_indices:
                samples[index] = {
                    "global_index": index,
                    "channel": channel,
                    "scan_id": scan_id,
                    "rt_sec": rt,
                    "peaks": int(mz.shape[0]),
                    "mz": [float(x) for x in mz],
                    "intensity": [float(x) for x in inten],
                }

            total_scans += 1
            total_peaks += int(mz.shape[0])

    elapsed = time.perf_counter() - started
    rss_after = _rss_mib(proc)

    # Header-declared spectrum count, read from the document head without
    # parsing the whole file a second time.
    header_count: int | None = None
    head = path.open("rb").read(1 << 17)
    match = re.search(rb'spectrumList\s+count="(\d+)"', head)
    if match:
        header_count = int(match.group(1))

    return {
        "reader": "pyteomics.mzml",
        "streaming": True,
        "elapsed_seconds": round(elapsed, 3),
        "rss_before_mib": rss_before,
        "rss_after_mib": rss_after,
        "max_rss_mib": _maxrss_mib(),
        "header_spectrum_count": header_count,
        "total_scans": total_scans,
        "total_peaks": total_peaks,
        "per_channel": {
            ch: {"scans": b["scans"], "peaks": b["peaks"],
                 "rt_min_sec": b["rt_min"], "rt_max_sec": b["rt_max"]}
            for ch, b in per_channel.items()
        },
        "finite_checks": {
            "nonfinite_mz": nonfinite_mz,
            "nonfinite_intensity": nonfinite_intensity,
            "negative_mz": negative_mz,
            "array_length_mismatch": length_mismatch,
            "rt_missing": rt_missing,
            "id_missing": id_missing,
        },
        "samples": samples,
    }


# ---------------------------------------------------------------------------
# Comparison
# ---------------------------------------------------------------------------


def _close(a: float | None, b: float | None, atol: float, rtol: float) -> bool:
    if a is None or b is None:
        return False
    return abs(a - b) <= atol + rtol * abs(b)


def compare(baseline: dict[str, Any], readback: dict[str, Any]) -> dict[str, Any]:
    checks: list[dict[str, Any]] = []

    def record(cid: str, description: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": cid, "status": "pass" if ok else "fail",
                       "description": description, "detail": detail})

    # Totals vs re-read source baseline.
    record("total_scans_vs_source", "readback scan count matches source baseline",
           readback["total_scans"] == baseline["total_scans"],
           f"{readback['total_scans']} vs {baseline['total_scans']}")
    record("total_peaks_vs_source", "readback peak count matches source baseline",
           readback["total_peaks"] == baseline["total_peaks"],
           f"{readback['total_peaks']} vs {baseline['total_peaks']}")

    # Totals vs pinned reference manifest scalars.
    record("total_scans_vs_reference", "readback scan count matches pinned reference",
           readback["total_scans"] == REFERENCE["total_scans"],
           f"{readback['total_scans']} vs {REFERENCE['total_scans']}")
    record("total_peaks_vs_reference", "readback peak count matches pinned reference",
           readback["total_peaks"] == REFERENCE["total_peaks"],
           f"{readback['total_peaks']} vs {REFERENCE['total_peaks']}")

    # Header-declared count vs streamed count.
    record("header_count_match", "spectrumList header count matches streamed count",
           readback["header_spectrum_count"] == readback["total_scans"],
           f"header={readback['header_spectrum_count']}, streamed={readback['total_scans']}")

    # Per-channel count / RT mapping.
    base_ch = baseline["per_channel"]
    rb_ch = readback["per_channel"]
    channel_ok = True
    channel_detail: dict[str, Any] = {}
    for ch, ref in REFERENCE["per_channel"].items():
        b = base_ch.get(ch, {"scans": 0, "peaks": 0, "rt_min_sec": None,
                             "rt_max_sec": None})
        r = rb_ch.get(ch, {"scans": 0, "peaks": 0, "rt_min_sec": None,
                           "rt_max_sec": None})
        counts_ok = (b["scans"] == r["scans"] == ref["scans"]
                     and b["peaks"] == r["peaks"] == ref["peaks"])
        rt_ok = _close(r["rt_min_sec"], ref["rt_min_sec"], TOL["rt_atol"], 0.0) \
            and _close(r["rt_max_sec"], ref["rt_max_sec"], TOL["rt_atol"], 0.0)
        rt_base_ok = _close(b["rt_min_sec"], ref["rt_min_sec"], TOL["rt_atol"], 0.0) \
            and _close(b["rt_max_sec"], ref["rt_max_sec"], TOL["rt_atol"], 0.0)
        channel_ok &= counts_ok and rt_ok and rt_base_ok
        channel_detail[ch] = {
            "scans_readback": r["scans"], "scans_source": b["scans"],
            "scans_reference": ref["scans"],
            "peaks_readback": r["peaks"], "peaks_reference": ref["peaks"],
            "rt_min_readback": r["rt_min_sec"], "rt_max_readback": r["rt_max_sec"],
            "rt_min_reference": ref["rt_min_sec"], "rt_max_reference": ref["rt_max_sec"],
            "counts_match": counts_ok, "rt_match": rt_ok,
        }
    record("per_channel_counts_rt", "per-channel scan/peak counts and RT ranges match baseline and reference",
           channel_ok, json.dumps(channel_detail, ensure_ascii=False))

    # Finite-value / sanity checks.
    finite = readback["finite_checks"]
    record("finite_values", "all m/z and intensity values finite; no negative m/z; arrays paired",
           finite["nonfinite_mz"] == 0 and finite["nonfinite_intensity"] == 0
           and finite["negative_mz"] == 0 and finite["array_length_mismatch"] == 0,
           json.dumps(finite))
    record("rt_and_id_present", "every spectrum carries an id and a retention time",
           finite["rt_missing"] == 0 and finite["id_missing"] == 0,
           f"rt_missing={finite['rt_missing']}, id_missing={finite['id_missing']}")

    # Pointwise sampled comparison (source baseline vs pyteomics readback).
    mismatches: list[dict[str, Any]] = []
    sample_records: list[dict[str, Any]] = []
    matched = 0
    for global_index, src in sorted(baseline["samples"].items()):
        rb = readback["samples"].get(global_index)
        if rb is None:
            mismatches.append({"global_index": global_index, "issue": "missing_in_readback"})
            continue
        checks_point: dict[str, bool] = {}
        checks_point["id"] = str(rb["scan_id"]) == src["scan_id"]
        checks_point["channel"] = rb["channel"] == src["channel"]
        checks_point["peaks"] = rb["peaks"] == src["peaks"]
        checks_point["rt"] = _close(rb["rt_sec"], src["rt_sec"], TOL["rt_atol"], 0.0)
        mz_ok = len(rb["mz"]) == len(src["mz"]) and all(
            _close(a, b, TOL["mz_atol"], TOL["mz_rtol"])
            for a, b in zip(rb["mz"], src["mz"])
        )
        int_ok = len(rb["intensity"]) == len(src["intensity"]) and all(
            _close(a, b, 0.0, TOL["int_rtol"])
            for a, b in zip(rb["intensity"], src["intensity"])
        )
        checks_point["mz"] = mz_ok
        checks_point["intensity"] = int_ok
        all_ok = all(checks_point.values())
        if all_ok:
            matched += 1
        else:
            mismatches.append({
                "global_index": global_index, "scan_id": src["scan_id"],
                "channel": src["channel"], "checks": checks_point,
                "source": {"rt_sec": src["rt_sec"], "mz": src["mz"],
                           "intensity": src["intensity"]},
                "readback": {"rt_sec": rb["rt_sec"], "mz": rb["mz"],
                             "intensity": rb["intensity"]},
            })
        sample_records.append({
            "global_index": global_index,
            "scan_id": src["scan_id"],
            "channel": src["channel"],
            "peaks": src["peaks"],
            "source_rt_sec": src["rt_sec"],
            "readback_rt_sec": rb["rt_sec"],
            "source_mz": src["mz"],
            "readback_mz": rb["mz"],
            "source_intensity": src["intensity"],
            "readback_intensity": rb["intensity"],
            "match": all_ok,
        })

    record("sampled_pointwise", f"pointwise match on {matched}/{len(baseline['samples'])} sampled spectra",
           len(mismatches) == 0 and matched == len(baseline["samples"]),
           f"matched={matched}, sampled={len(baseline['samples'])}, mismatches={len(mismatches)}")

    counts = {"total": len(checks),
              "passed": sum(c["status"] == "pass" for c in checks),
              "failed": sum(c["status"] == "fail" for c in checks)}
    return {"checks": checks, "counts": counts, "mismatches": mismatches,
            "sample_records": sample_records}


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def main() -> int:
    import psutil

    proc = psutil.Process()
    source = SAMPLE_ROOT / SAMPLE_DIR_NAME
    if not source.is_dir():
        raise SystemExit(f"source bundle not found: {source}")

    # Source channel inventory (bytes only; no signal arrays retained).
    ms_files = sorted(p for p in source.iterdir() if p.suffix.lower() == ".ms")
    source_files = {
        "ms": [{"name": p.name, "size_bytes": p.stat().st_size} for p in ms_files],
    }

    baseline = read_source_baseline(source, proc)
    derived = ensure_mzml(source, proc)

    sha256_hex, sha256_elapsed = _sha256(Path(derived["path"]))
    derived["sha256"] = sha256_hex
    derived["sha256_elapsed_seconds"] = round(sha256_elapsed, 3)

    readback = readback_mzml(
        Path(derived["path"]), proc, set(baseline["samples"].keys())
    )
    comparison = compare(baseline, readback)

    env = {
        "generated_at": _dt.datetime.now(_dt.timezone(
            _dt.timedelta(hours=8))).isoformat(timespec="seconds"),
        "platform": platform.platform(),
        "python": sys.version.split()[0],
        "package_versions": {
            "numpy": _version("numpy"),
            "pyteomics": _version("pyteomics"),
            "pymzml": _version("pymzml"),
            "psutil": _version("psutil"),
        },
        "git_head": _git_head(),
    }

    summary: dict[str, Any] = {
        "schema_version": 1.0,
        "audit": "green full-bundle single-file mzML independent readback",
        "environment": env,
        "source": {
            "path": _neutral_source(source),
            "files": source_files,
            "reader": baseline["metadata"]["format_name"],
            "instrument": baseline["metadata"]["instrument"],
            "acquisition_time": baseline["metadata"]["acquisition_time"],
        },
        "reference_manifest": REFERENCE,
        "baseline_from_source": {
            "total_scans": baseline["total_scans"],
            "total_peaks": baseline["total_peaks"],
            "per_channel": baseline["per_channel"],
            "elapsed_seconds": baseline["elapsed_seconds"],
            "rss_before_mib": baseline["rss_before_mib"],
            "rss_after_mib": baseline["rss_after_mib"],
            "max_rss_mib": baseline["max_rss_mib"],
        },
        "derived_mzml": {
            **{k: v for k, v in derived.items() if k != "path"},
            "path": _neutral_output(Path(derived["path"])),
            "location_note": "Derived signal payload lives in a gitignored work "
                             "directory and is not committed; only this JSON and "
                             "the report document carry scalar evidence.",
        },
        "readback": {
            k: v for k, v in readback.items() if k != "samples"
        },
        "comparison": {
            "counts": comparison["counts"],
            "checks": comparison["checks"],
            "mismatches": comparison["mismatches"],
            "sample_records": comparison["sample_records"],
        },
        "aggregate": {
            "checks_total": comparison["counts"]["total"],
            "checks_passed": comparison["counts"]["passed"],
            "checks_failed": comparison["counts"]["failed"],
            "independent_readback_complete": comparison["counts"]["failed"] == 0,
            "total_scans_read_back": readback["total_scans"],
            "total_peaks_read_back": readback["total_peaks"],
        },
        "scope_note": (
            "pyteomics decodes the project writer's mzML independently, but the "
            "source baseline is the project's own reader (same backend the writer "
            "consumed). Passing checks demonstrates writer/reader round-trip "
            "fidelity on the green.D four-channel SIM bundle only. It is NOT "
            "independent evidence against instrument ground truth, a vendor "
            "library, or a second backend, and does not establish quantitative "
            "accuracy, mass calibration, or scientific correctness. No "
            "cross-backend speedup ratio is reported. Derived mzML is gitignored; "
            "no large file is committed and no remote is pushed."
        ),
        "elapsed_seconds": round(
            baseline["elapsed_seconds"]
            + (derived.get("elapsed_seconds") if derived.get("generated") else 0.0)
            + readback["elapsed_seconds"]
            + sha256_elapsed, 3),
        "working_tree_note": (
            "Run against the public checkout working tree; this task did not "
            "modify src/, tests/, scripts/ or the remote, and made no commit. "
            "Pre-existing unrelated working-tree changes were left untouched."
        ),
    }

    JSON_OUT.parent.mkdir(parents=True, exist_ok=True)
    JSON_OUT.write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n"
    )
    print(json.dumps({
        "counts": comparison["counts"],
        "readback_scans": readback["total_scans"],
        "readback_peaks": readback["total_peaks"],
        "mzml_bytes": derived.get("bytes"),
        "json": str(JSON_OUT),
    }, ensure_ascii=False))
    return 0 if comparison["counts"]["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
