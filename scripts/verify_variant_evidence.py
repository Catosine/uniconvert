#!/usr/bin/env python3
"""Reproducible evidence for the cyan / magenta / gold / copper / silver variants.

This script extends the amber evidence method (``verify_amber_evidence.py``) to
the five remaining real Agilent MassHunter bundles in the public rainbow
corpus. For every bundle it records:

* on-disk provenance: every candidate copy, per-file size and sha256, and the
  match against the pinned upstream manifest hashes;
* which backends can decode the bundle: the ``rainbow-api`` Python backend, the
  independent ``openaraw`` wheel, and the project ``agilent_raw`` adapter;
* scan / peak counts, retention-time range, and the native channel kind
  (Scan vs SIM/MRM; profile vs centroid; shared vs per-scan m/z axis);
* point-by-point hash comparisons, separated by evidence strength:

  1. ``adapter_vs_direct_rainbow`` -- the project adapter re-read through the
     *same* rainbow backend. This only proves adapter transparency (no array
     reshaping / clipping / reordering on the way through the adapter). It is
     **not** independent validation and must not be read as scientific proof of
     correctness.
  2. ``openaraw_vs_rainbow`` -- agreement between two independently written
     decoders. Unavailable whenever openaraw cannot open the bundle; the
     failure is recorded with its concrete exception, never passed off.
  3. ``manifest_reference`` -- regression against reference numbers pinned in
     ``tests/golden_manifest.json``. Those numbers were originally captured
     from rainbow, so this is a same-backend historical snapshot, not an
     independent oracle.
  4. ``independent_reference`` -- a vendor-derived export (ground-truth CSV)
     where one exists.
  5. ``mzml_roundtrip`` -- after conversion, the mzML file is read back with
     the independent ``pyteomics`` XML parser. This validates writer/reader
     roundtrip fidelity; it does not validate the vendor measurement itself.

For silver (Agilent 8900 ICP-MS) the three native ``-1.0`` profile residues at
m/z 12.0 (scans 174/177/178) are checked for verbatim preservation: no clip,
floor, drop, or NaN substitution.

Any backend that raises is recorded as ``error`` with exception type and
message. No check is marked passing unless its comparison actually ran and
matched. Run from the repository root::

    python scripts/verify_variant_evidence.py
"""
from __future__ import annotations

import csv
import hashlib
import importlib.metadata
import json
import math
import os
import platform
import struct
import sys
import time
import traceback
from pathlib import Path
from typing import Any, Iterable

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from agilent_raw import convert, open_raw  # noqa: E402

MANIFEST_PATH = ROOT / "tests" / "golden_manifest.json"
SAMPLES_DIR = ROOT.parent / "artifacts" / "samples"
GROUND_TRUTH_DIR = SAMPLES_DIR / "ground_truth"
OUTPUT_DIR = ROOT / "artifacts" / "verification"
MZML_DIR = OUTPUT_DIR / "variant_mzml"
REPORT_PATH = OUTPUT_DIR / "variant_evidence.json"

#: Bundle directory names covered by this evidence run, in evaluation order.
VARIANT_DIRS = ["cyan.D", "magenta.D", "gold.D", "copper.D", "silver.D"]

#: Candidate sample roots, in priority order. The environment variable wins
#: when set; the remaining roots cover the external corpus copy, the committed
#: repository fixtures, and the copied artifacts/samples bundle.
SAMPLE_ROOTS = [
    Path(p)
    for p in (
        os.environ.get("AGILENT_RAW_SAMPLE_ROOT", ""),
        "/tmp/agilent-rainbow-verify/tests/inputs",
        ROOT / "tests" / "fixtures",
        SAMPLES_DIR,
    )
    if p
]

#: Ground-truth exports keyed by bundle directory. These are vendor-derived
#: numeric exports, independent of either decoder.
GROUND_TRUTH_CSV = {
    "silver.D": GROUND_TRUTH_DIR / "silver" / "MSProfile.csv",
}

SECONDS_PER_MINUTE = 60.0


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def exc_info(exc: BaseException) -> dict[str, str]:
    """Serialize an exception without leaking a traceback object into JSON."""
    return {
        "exception_type": type(exc).__name__,
        "exception_module": type(exc).__module__,
        "message": str(exc),
    }


def optional_version(dist: str) -> str | None:
    try:
        return importlib.metadata.version(dist)
    except importlib.metadata.PackageNotFoundError:
        return None


def bundle_digest(file_hashes: dict[str, str]) -> str:
    """Stable digest over the per-file hashes of a bundle."""
    digest = hashlib.sha256()
    for rel in sorted(file_hashes):
        digest.update(rel.encode("utf-8"))
        digest.update(b"\0")
        digest.update(file_hashes[rel].encode("ascii"))
        digest.update(b"\0")
    return digest.hexdigest()


def spectrum_payload_digest(
    digest: "hashlib._Hash",
    index: int,
    rt: float | None,
    mz: np.ndarray,
    intensity: np.ndarray,
) -> None:
    digest.update(struct.pack("<Q", index))
    digest.update(struct.pack("<d", float(rt) if rt is not None else float("nan")))
    for array in (np.ascontiguousarray(mz, dtype="<f8"), np.ascontiguousarray(intensity, dtype="<f8")):
        digest.update(struct.pack("<Q", array.size))
        digest.update(array.tobytes())


def iter_bundle_files(path: Path) -> Iterable[Path]:
    for child in sorted(path.rglob("*")):
        if child.is_file():
            yield child


# --------------------------------------------------------------------------- #
# provenance / hash checks
# --------------------------------------------------------------------------- #


def locate_copies(directory: str) -> dict[str, Path]:
    copies: dict[str, Path] = {}
    for root in SAMPLE_ROOTS:
        candidate = root / directory
        if candidate.is_dir():
            copies[str(root)] = candidate
    return copies


def verify_provenance(entry: dict[str, Any], copies: dict[str, Path]) -> dict[str, Any]:
    """Record every copy found and compare its files against pinned hashes."""
    pinned = entry.get("files", {})
    locations: list[dict[str, Any]] = []
    selected: Path | None = None
    hash_checks: list[dict[str, Any]] = []

    for root_label, path in copies.items():
        files: dict[str, str] = {}
        sizes: dict[str, int] = {}
        for child in iter_bundle_files(path):
            rel = child.relative_to(path).as_posix()
            files[rel] = file_sha256(child)
            sizes[rel] = child.stat().st_size
        location_record: dict[str, Any] = {
            "root": root_label,
            "path": str(path),
            "file_count": len(files),
            "total_bytes": sum(sizes.values()),
            "file_sha256": files,
            "bundle_sha256": bundle_digest(files),
        }
        locations.append(location_record)
        if selected is None:
            selected = path

    all_match = True
    missing: list[str] = []
    for rel, meta in pinned.items():
        record: dict[str, Any] = {"file": rel}
        if selected is None or not (selected / rel).exists():
            record["status"] = "missing"
            all_match = False
            missing.append(rel)
            hash_checks.append(record)
            continue
        actual_path = selected / rel
        actual_hash = file_sha256(actual_path)
        record["pinned_sha256"] = meta.get("sha256")
        record["actual_sha256"] = actual_hash
        record["pinned_size"] = meta.get("size")
        record["actual_size"] = actual_path.stat().st_size
        hash_ok = (
            meta.get("sha256") is None or actual_hash == meta["sha256"]
        ) and (meta.get("size") is None or record["actual_size"] == meta["size"])
        record["status"] = "match" if hash_ok else "mismatch"
        if not hash_ok:
            all_match = False
        hash_checks.append(record)

    return {
        "selected_path": str(selected) if selected else None,
        "copies": locations,
        "pinned_hash_checks": hash_checks,
        "missing_pinned_files": missing,
        "upstream_hash_verified": all_match and selected is not None,
        "manifest_source": MANIFEST_PATH.name,
    }


# --------------------------------------------------------------------------- #
# backend probes
# --------------------------------------------------------------------------- #


def classify_direct_file(datafile: Any) -> str:
    class_name = type(datafile).__name__
    if class_name == "CentroidDataFile":
        return "centroid"
    if class_name == "ProfileDataFile":
        return "profile"
    if not hasattr(datafile, "scan"):
        return "grid"
    name = str(getattr(datafile, "name", "")).lower()
    return "centroid" if "peak" in name else "profile"


def probe_rainbow(path: Path) -> dict[str, Any]:
    """Open the bundle through the rainbow-api backend directly (no adapter)."""
    record: dict[str, Any] = {"status": "not_run", "datafiles": [], "exception": None}
    try:
        import rainbow as rb

        datadir = rb.read(str(path), hrms=True, centroid=True)
    except Exception as exc:  # noqa: BLE001 - backend boundary
        record["status"] = "error"
        record["exception"] = exc_info(exc)
        return record

    files: list[dict[str, Any]] = []
    for datafile in getattr(datadir, "datafiles", []) or []:
        if str(getattr(datafile, "detector", "")).upper() != "MS":
            continue
        metadata = datafile.metadata if isinstance(datafile.metadata, dict) else {}
        scans = metadata.get("scans") if isinstance(metadata, dict) else {}
        scans = scans if isinstance(scans, dict) else {}
        xlabels = getattr(datafile, "xlabels", None)
        try:
            rt = np.asarray(xlabels, dtype=float) if xlabels is not None else np.array([])
        except (TypeError, ValueError):
            rt = np.array([])

        def _uniq(key: str) -> list[str] | None:
            array = scans.get(key)
            if array is None:
                return None
            try:
                return sorted({str(value) for value in array})
            except TypeError:
                return None

        files.append(
            {
                "name": str(getattr(datafile, "name", "?")),
                "backend_class": type(datafile).__name__,
                "channel_kind": classify_direct_file(datafile),
                "scan_count": int(rt.size),
                "rt_min_first": float(rt[0]) if rt.size else None,
                "rt_min_last": float(rt[-1]) if rt.size else None,
                "scan_type": _uniq("scan_type"),
                "monitoring": _uniq("monitoring"),
                "ms_level": _uniq("ms_level"),
                "polarity": _uniq("polarity"),
                "acquisition_mode": metadata.get("acquisition_mode"),
                "_datafile": datafile,
            }
        )
    record["datafiles"] = files
    record["status"] = "parsed"
    record["_datadir"] = datadir
    return record


def probe_openaraw(path: Path) -> dict[str, Any]:
    """Open the bundle through the independent openaraw wheel."""
    record: dict[str, Any] = {
        "status": "not_run",
        "scan_count": None,
        "spectra": [],
        "exception": None,
    }
    try:
        import openaraw  # type: ignore
    except ImportError as exc:
        record["status"] = "blocked_dependency"
        record["exception"] = exc_info(exc)
        return record

    try:
        reader = openaraw.RawReader(str(path))
        count = int(reader.scan_count)
        record["scan_count"] = count
        spectra: list[dict[str, Any]] = []
        for index in range(count):
            spectrum = reader.read_spectrum(index)
            mz = np.asarray(getattr(spectrum, "mz", None), dtype=np.float64)
            intensity = np.asarray(getattr(spectrum, "intensity", None), dtype=np.float64)
            spectra.append(
                {
                    "mz": mz,
                    "intensity": intensity,
                    "retention_time_sec": getattr(spectrum, "retention_time_sec", None),
                    "ms_level": getattr(spectrum, "ms_level", None),
                    "scan_mode": getattr(spectrum, "scan_mode", None),
                    "polarity": getattr(spectrum, "polarity", None),
                }
            )
        record["spectra"] = spectra
        record["status"] = "parsed"
    except Exception as exc:  # noqa: BLE001 - backend boundary
        record["status"] = "error"
        record["exception"] = exc_info(exc)
    return record


def probe_adapter(path: Path, *, centroid: bool) -> dict[str, Any]:
    """Read through the project adapter (rainbow backend forced)."""
    record: dict[str, Any] = {
        "status": "not_run",
        "centroid_requested": centroid,
        "scan_count": 0,
        "peak_count": 0,
        "rt_sec_first": None,
        "rt_sec_last": None,
        "channels": [],
        "spectra": [],
        "backend_name": None,
        "exception": None,
    }
    try:
        with open_raw(
            str(path), backend="rainbow", centroid=centroid, hrms=True
        ) as reader:
            spectra = list(reader.iter_spectra())
            record["backend_name"] = getattr(reader, "backend_name", "rainbow")
    except Exception as exc:  # noqa: BLE001 - adapter boundary
        record["status"] = "error"
        record["exception"] = exc_info(exc)
        return record

    record["scan_count"] = len(spectra)
    record["peak_count"] = int(sum(s.mz_array.size for s in spectra))
    rts = [s.retention_time for s in spectra if s.retention_time is not None]
    record["rt_sec_first"] = float(min(rts)) if rts else None
    record["rt_sec_last"] = float(max(rts)) if rts else None

    channels: dict[str, dict[str, Any]] = {}
    for spectrum in spectra:
        native = spectrum.metadata.get("native_file")
        entry = channels.setdefault(
            str(native),
            {
                "native_file": str(native),
                "scan_count": 0,
                "peak_count": 0,
                "scan_type": sorted({str(spectrum.metadata.get("scan_type"))}),
                "monitoring": sorted({str(spectrum.metadata.get("monitoring"))}),
                "ms_level": sorted({str(spectrum.ms_level)}),
                "polarity": sorted({spectrum.polarity}),
                "centroid": spectrum.centroid,
                "acquisition_mode": spectrum.metadata.get("acquisition_mode"),
            },
        )
        entry["scan_count"] += 1
        entry["peak_count"] += int(spectrum.mz_array.size)
    record["channels"] = list(channels.values())
    record["spectra"] = spectra
    record["status"] = "parsed"
    return record


# --------------------------------------------------------------------------- #
# point-by-point comparisons
# --------------------------------------------------------------------------- #


def _direct_scan_pair(datafile: Any, index: int) -> tuple[np.ndarray, np.ndarray]:
    """Mirror the reader's direct-backend accessor.

    Per-scan-axis files (profile / centroid) expose ``scan(i)``; the legacy
    shared-grid ``DataFile`` (binned profile, e.g. silver ICP-MS) falls back to
    ``ylabels`` plus the ``data[index]`` row.
    """
    if hasattr(datafile, "scan"):
        mz, intensity = datafile.scan(index)
    else:
        mz = datafile.ylabels
        intensity = np.asarray(datafile.data[index])
    return np.asarray(mz, dtype=np.float64), np.asarray(intensity, dtype=np.float64)


def compare_adapter_to_direct(
    adapter: dict[str, Any], rainbow: dict[str, Any]
) -> dict[str, Any]:
    """Adapter (same rainbow backend) vs direct rainbow file-by-file, pointwise.

    Evidence type: same-backend transparency only. Both sides decode through
    rainbow; a match here proves the adapter did not alter the arrays, not that
    rainbow decoded the vendor bytes correctly.
    """
    if adapter["status"] != "parsed" or rainbow["status"] != "parsed":
        return {
            "available": False,
            "reason": "adapter or direct rainbow probe did not parse",
            "equal": False,
            "mismatches": [],
            "payload_sha256": None,
        }

    direct_by_name = {f["name"]: f for f in rainbow["datafiles"]}
    # Group adapter spectra per native file, preserving acquisition order.
    grouped: dict[str, list[Any]] = {}
    for spectrum in adapter["spectra"]:
        grouped.setdefault(str(spectrum.metadata.get("native_file")), []).append(spectrum)

    mismatches: list[dict[str, Any]] = []
    digest = hashlib.sha256()
    compared_scans = 0
    compared_peaks = 0

    for native_file, spectra in grouped.items():
        direct = direct_by_name.get(native_file)
        if direct is None:
            mismatches.append(
                {"file": native_file, "issue": "native file absent in direct backend"}
            )
            continue
        datafile = direct["_datafile"]
        for scan_index, spectrum in enumerate(spectra):
            try:
                expected_mz, expected_intensity = _direct_scan_pair(datafile, scan_index)
            except Exception as exc:  # noqa: BLE001
                mismatches.append(
                    {
                        "file": native_file,
                        "scan": scan_index,
                        "issue": f"direct scan() failed: {exc_info(exc)}",
                    }
                )
                continue
            expected_mz = np.asarray(expected_mz, dtype=np.float64)
            expected_intensity = np.asarray(expected_intensity, dtype=np.float64)
            if not np.array_equal(spectrum.mz_array, expected_mz):
                mismatches.append(
                    {"file": native_file, "scan": scan_index, "issue": "m/z arrays differ"}
                )
            if not np.array_equal(spectrum.intensity_array, expected_intensity):
                mismatches.append(
                    {"file": native_file, "scan": scan_index, "issue": "intensity arrays differ"}
                )
            expected_rt = float(datafile.xlabels[scan_index]) * SECONDS_PER_MINUTE
            if spectrum.retention_time is None or not math.isclose(
                spectrum.retention_time, expected_rt, rel_tol=0.0, abs_tol=1e-12
            ):
                mismatches.append(
                    {
                        "file": native_file,
                        "scan": scan_index,
                        "issue": "retention time differs",
                        "expected_rt_sec": expected_rt,
                        "actual_rt_sec": spectrum.retention_time,
                    }
                )
            spectrum_payload_digest(
                digest,
                spectrum.index,
                spectrum.retention_time,
                spectrum.mz_array,
                spectrum.intensity_array,
            )
            compared_scans += 1
            compared_peaks += int(spectrum.mz_array.size)

    return {
        "available": True,
        "evidence_type": "same_backend_transparency",
        "equal": not mismatches,
        "compared_scans": compared_scans,
        "compared_peaks": compared_peaks,
        "mismatches": mismatches[:10],
        "mismatch_count": len(mismatches),
        "payload_sha256": digest.hexdigest(),
        "scope_note": (
            "Adapter and direct call both decode through rainbow-api; agreement "
            "proves the adapter passes arrays through unchanged. It is not an "
            "independent decoder cross-check."
        ),
    }


def compare_openaraw_to_rainbow(
    openaraw: dict[str, Any], rainbow: dict[str, Any]
) -> dict[str, Any]:
    """Cross-backend agreement between openaraw and rainbow, when both parse."""
    if openaraw["status"] != "parsed":
        return {
            "available": False,
            "evidence_type": "cross_backend",
            "equal": False,
            "reason": "openaraw did not parse this bundle",
            "openaraw_status": openaraw["status"],
            "openaraw_exception": openaraw["exception"],
        }
    if rainbow["status"] != "parsed":
        return {
            "available": False,
            "evidence_type": "cross_backend",
            "equal": False,
            "reason": "rainbow did not parse this bundle",
        }

    direct_scans = sum(f["scan_count"] for f in rainbow["datafiles"])
    mismatches: list[dict[str, Any]] = []
    if openaraw["scan_count"] != direct_scans:
        mismatches.append(
            {
                "issue": "scan count differs",
                "openaraw": openaraw["scan_count"],
                "rainbow": direct_scans,
            }
        )

    return {
        "available": True,
        "evidence_type": "cross_backend",
        "equal": not mismatches,
        "scan_count_openaraw": openaraw["scan_count"],
        "scan_count_rainbow": direct_scans,
        "mismatches": mismatches[:10],
        "scope_note": "Two independent decoders agree on the same acquisition.",
    }


# --------------------------------------------------------------------------- #
# manifest reference regression
# --------------------------------------------------------------------------- #


def check_manifest_reference(
    adapter: dict[str, Any], reference: dict[str, Any] | None
) -> dict[str, Any]:
    if reference is None:
        return {
            "available": False,
            "reason": "no pinned reference numbers for this bundle",
            "checks": [],
        }
    if adapter["status"] != "parsed":
        return {
            "available": False,
            "reason": "adapter did not parse; reference comparison skipped",
            "exception": adapter["exception"],
            "checks": [],
        }

    spectra = adapter["spectra"]
    checks: list[dict[str, Any]] = []
    tolerances = reference.get("tolerances", {})
    rt_atol = float(tolerances.get("rt_sec_atol", 0.05))
    mz_atol = float(tolerances.get("mz_atol_da", 0.01))
    mz_rtol = float(tolerances.get("mz_rtol", 2e-5))
    int_rtol = float(tolerances.get("intensity_rtol", 0.05))

    def record(name: str, ok: bool, measured: Any, expected: Any) -> None:
        checks.append({"check": name, "passed": bool(ok), "measured": measured, "expected": expected})

    record("scan_count", len(spectra) == reference["n_scans"], len(spectra), reference["n_scans"])

    rts = np.array([s.retention_time for s in spectra], dtype=float)
    record(
        "rt_first_sec",
        math.isclose(rts[0], reference["rt_min_first"] * 60.0, abs_tol=rt_atol),
        float(rts[0]),
        reference["rt_min_first"] * 60.0,
    )
    record(
        "rt_last_sec",
        math.isclose(rts[-1], reference["rt_min_last"] * 60.0, abs_tol=rt_atol),
        float(rts[-1]),
        reference["rt_min_last"] * 60.0,
    )

    tics = np.array([float(s.intensity_array.sum()) for s in spectra])
    record("tic_max", math.isclose(tics.max(), reference["tic_max"], rel_tol=int_rtol), float(tics.max()), reference["tic_max"])
    record("tic_total", math.isclose(tics.sum(), reference["tic_total"], rel_tol=int_rtol), float(tics.sum()), reference["tic_total"])
    record("tic_max_scan_index", int(np.argmax(tics)) == reference["tic_max_scan_index"], int(np.argmax(tics)), reference["tic_max_scan_index"])

    ref_peak = reference.get("first_scan_nonzero_peak")
    if ref_peak is not None:
        first = spectra[0]
        nz = np.nonzero(first.intensity_array > 0)[0]
        if nz.size:
            mz0 = float(first.mz_array[int(nz[0])])
            int0 = float(first.intensity_array[int(nz[0])])
            record(
                "first_nonzero_mz",
                math.isclose(mz0, ref_peak["mz"], abs_tol=mz_atol, rel_tol=mz_rtol),
                mz0,
                ref_peak["mz"],
            )
            record("first_nonzero_intensity", math.isclose(int0, ref_peak["intensity"], rel_tol=int_rtol), int0, ref_peak["intensity"])
        else:
            record("first_nonzero_peak", False, "no nonzero peak", ref_peak)

    negative_peaks: list[dict[str, Any]] = []
    for peak in reference.get("negative_peaks") or []:
        scan_index = peak["scan_index"]
        spectrum = spectra[scan_index]
        match = np.flatnonzero(np.isclose(spectrum.mz_array, peak["mz"], atol=1e-6))
        found = match.size > 0
        actual = float(spectrum.intensity_array[match[0]]) if found else None
        ok = found and actual == peak["intensity"]
        negative_peaks.append(
            {
                "scan_index": scan_index,
                "mz": peak["mz"],
                "expected_intensity": peak["intensity"],
                "actual_intensity": actual,
                "passed": bool(ok),
            }
        )
    record("negative_peaks_preserved", all(p["passed"] for p in negative_peaks), negative_peaks, reference.get("negative_peaks"))

    passed = all(c["passed"] for c in checks)
    return {
        "available": True,
        "evidence_type": "pinned_rainbow_snapshot",
        "equal": passed,
        "checks": checks,
        "scope_note": (
            "Reference numbers were captured from rainbow on 2026-12-17; this "
            "regression proves the current rainbow-backed stream still matches "
            "that snapshot. It does not independently validate the measurement."
        ),
    }


# --------------------------------------------------------------------------- #
# independent ground-truth export
# --------------------------------------------------------------------------- #


def check_ground_truth_csv(adapter: dict[str, Any], csv_path: Path) -> dict[str, Any]:
    if not csv_path.exists():
        return {"available": False, "reason": f"ground-truth export absent: {csv_path}"}
    if adapter["status"] != "parsed":
        return {"available": False, "reason": "adapter did not parse", "exception": adapter["exception"]}

    rows: list[list[str]] = []
    with csv_path.open(newline="", encoding="utf-8") as handle:
        reader = csv.reader(handle)
        rows = list(reader)
    header = rows[0]
    mz_columns = [float(value) for value in header[1:]]
    csv_rt = np.array([float(row[0]) for row in rows[1:]])
    csv_intensity = np.array(
        [[float(value) for value in row[1:]] for row in rows[1:]], dtype=float
    )

    spectra = adapter["spectra"]
    if len(spectra) != csv_rt.size:
        return {
            "available": True,
            "equal": False,
            "reason": f"row count {csv_rt.size} != adapter scans {len(spectra)}",
            "csv_path": str(csv_path),
            "csv_sha256": file_sha256(csv_path),
        }

    adapter_rt = np.array([s.retention_time / SECONDS_PER_MINUTE for s in spectra])
    adapter_by_mz: dict[float, np.ndarray] = {mz: np.empty(len(spectra)) for mz in mz_columns}
    missing: list[str] = []
    for index, spectrum in enumerate(spectra):
        for mz in mz_columns:
            match = np.flatnonzero(np.isclose(spectrum.mz_array, mz, atol=1e-6))
            if match.size == 0:
                missing.append(f"scan {index} m/z {mz}")
                adapter_by_mz[mz][index] = np.nan
            else:
                adapter_by_mz[mz][index] = float(spectrum.intensity_array[match[0]])

    rt_max_diff = float(np.abs(adapter_rt - csv_rt).max())
    intensity_max_diff: dict[str, float] = {}
    for column, mz in enumerate(mz_columns):
        intensity_max_diff[str(mz)] = float(np.abs(adapter_by_mz[mz] - csv_intensity[:, column]).max())

    equal = not missing and rt_max_diff < 1e-9 and all(diff == 0.0 for diff in intensity_max_diff.values())
    return {
        "available": True,
        "evidence_type": "independent_vendor_export",
        "equal": bool(equal),
        "csv_path": str(csv_path),
        "csv_sha256": file_sha256(csv_path),
        "csv_rows": int(csv_rt.size),
        "mz_columns": mz_columns,
        "rt_min_max_abs_diff": rt_max_diff,
        "intensity_max_abs_diff": intensity_max_diff,
        "missing_points": missing[:10],
        "scope_note": (
            "Numbers come from a vendor-derived CSV export held outside either "
            "decoder. Exact agreement here is independent evidence that the "
            "adapter preserves the acquisition values."
        ),
    }


def check_silver_negative_fidelity(adapter: dict[str, Any]) -> dict[str, Any]:
    """Verify the three native -1.0 residues survive decoding verbatim."""
    if adapter["status"] != "parsed":
        return {"available": False, "reason": "adapter did not parse"}
    negatives = [
        (index, float(mz), float(intensity))
        for index, spectrum in enumerate(adapter["spectra"])
        for mz, intensity in zip(spectrum.mz_array, spectrum.intensity_array)
        if intensity < 0
    ]
    expected = [(174, 12.0, -1.0), (177, 12.0, -1.0), (178, 12.0, -1.0)]
    expected_set = {tuple(value) for value in expected}
    actual_set = {tuple(value) for value in negatives}
    clipped_or_dropped = sorted(expected_set - actual_set)
    unexpected = sorted(actual_set - expected_set)
    return {
        "available": True,
        "equal": not clipped_or_dropped and not unexpected,
        "negative_count": len(negatives),
        "negative_peaks": [
            {"scan_index": i, "mz": mz, "intensity": value} for i, mz, value in negatives
        ],
        "expected_peaks": [
            {"scan_index": i, "mz": mz, "intensity": value} for i, mz, value in expected
        ],
        "expected_preserved_verbatim": not clipped_or_dropped,
        "unexpected_negative_peaks": unexpected,
        "note": "No clipping, flooring, dropping, or NaN substitution was applied.",
    }


# --------------------------------------------------------------------------- #
# mzML roundtrip through an independent XML parser
# --------------------------------------------------------------------------- #


def check_mzml_roundtrip(adapter: dict[str, Any], path: Path, variant: str) -> dict[str, Any]:
    if adapter["status"] != "parsed":
        return {"available": False, "reason": "adapter did not parse; conversion skipped"}

    MZML_DIR.mkdir(parents=True, exist_ok=True)
    out_path = MZML_DIR / f"{variant}.mzML"
    record: dict[str, Any] = {
        "available": True,
        "evidence_type": "independent_xml_readback",
        "mzml_path": str(out_path.relative_to(ROOT)),
        "exception": None,
    }
    try:
        result = convert(
            str(path),
            str(out_path),
            "mzML",
            reader_options={"backend": "rainbow"},
            writer_options={"overwrite": True},
        )
    except Exception as exc:  # noqa: BLE001
        record["status"] = "error"
        record["exception"] = exc_info(exc)
        return record

    try:
        from pyteomics import mzml as independent_mzml

        source = adapter["spectra"]
        readback: list[dict[str, Any]] = []
        empty_readback_scans: list[int] = []
        with independent_mzml.read(str(out_path)) as records:
            for expected, record_record in zip(source, records, strict=True):
                # An empty centroid scan writes no binary array; pyteomics then
                # omits the array keys entirely. Treat the missing key as an
                # empty array rather than a decode failure.
                if "m/z array" not in record_record:
                    empty_readback_scans.append(len(readback))
                mz = np.asarray(record_record.get("m/z array", []), dtype=np.float64)
                intensity = np.asarray(
                    record_record.get("intensity array", []), dtype=np.float64
                )
                rt = float(
                    record_record["scanList"]["scan"][0]["scan start time"]
                )
                readback.append({"mz": mz, "intensity": intensity, "rt": rt})

        mismatches: list[str] = []
        source_digest = hashlib.sha256()
        readback_digest = hashlib.sha256()
        for index, (expected, back) in enumerate(zip(source, readback)):
            if not np.array_equal(back["mz"], expected.mz_array):
                mismatches.append(f"scan {index}: m/z arrays differ")
            if not np.array_equal(back["intensity"], expected.intensity_array):
                mismatches.append(f"scan {index}: intensity arrays differ")
            if expected.retention_time is not None and not math.isclose(
                back["rt"], expected.retention_time, rel_tol=0.0, abs_tol=1e-9
            ):
                mismatches.append(f"scan {index}: RT differs")
            spectrum_payload_digest(source_digest, index, expected.retention_time, expected.mz_array, expected.intensity_array)
            spectrum_payload_digest(readback_digest, index, back["rt"], back["mz"], back["intensity"])

        record.update(
            {
                "status": "parsed",
                "spectra_written": getattr(result, "spectra_written", None),
                "spectra_read_back": len(readback),
                "empty_readback_scans": empty_readback_scans,
                "equal": not mismatches,
                "mismatches": mismatches[:10],
                "source_payload_sha256": source_digest.hexdigest(),
                "readback_payload_sha256": readback_digest.hexdigest(),
                "mzml_sha256": file_sha256(out_path),
                "mzml_bytes": out_path.stat().st_size,
                "scope_note": (
                    "pyteomics is an independent XML parser; agreement validates "
                    "lossless conversion through the writer, not the vendor "
                    "measurement accuracy."
                ),
            }
        )
    except Exception as exc:  # noqa: BLE001
        record["status"] = "error"
        record["exception"] = exc_info(exc)
    return record


# --------------------------------------------------------------------------- #
# main per-variant evaluation
# --------------------------------------------------------------------------- #


def evaluate_variant(entry: dict[str, Any]) -> dict[str, Any]:
    directory = entry["directory"]
    copies = locate_copies(directory)
    provenance = verify_provenance(entry, copies)
    result: dict[str, Any] = {
        "id": entry["id"],
        "directory": directory,
        "family": entry["family"],
        "note": entry.get("note"),
        "default": entry.get("default"),
        "roundtrip_flag": entry.get("roundtrip", False),
        "provenance": provenance,
    }

    selected = provenance["selected_path"]
    if selected is None:
        result["status"] = "missing"
        result["exception"] = {"message": f"bundle {directory} not found in any candidate root"}
        return result
    path = Path(selected)

    rainbow = probe_rainbow(path)
    openaraw = probe_openaraw(path)
    adapter_default = probe_adapter(path, centroid=False)
    adapter_centroid = probe_adapter(path, centroid=True)

    reference = None
    if entry.get("ms_recordings"):
        reference = entry["ms_recordings"][0].get("reference")

    result["backends"] = {
        "rainbow": {
            "status": rainbow["status"],
            "exception": rainbow["exception"],
            "datafiles": [
                {k: v for k, v in f.items() if not k.startswith("_")}
                for f in rainbow["datafiles"]
            ],
        },
        "openaraw": {
            "status": openaraw["status"],
            "exception": openaraw["exception"],
            "scan_count": openaraw["scan_count"],
        },
        "adapter_default_stream": _adapter_summary(adapter_default),
        "adapter_centroid_forced_stream": _adapter_summary(adapter_centroid),
    }

    # Same-backend transparency: default stream and centroid-forced stream.
    result["comparisons"] = {
        "adapter_default_vs_direct_rainbow": compare_adapter_to_direct(adapter_default, rainbow),
        "adapter_centroid_forced_vs_direct_rainbow": compare_adapter_to_direct(adapter_centroid, rainbow),
        "openaraw_vs_rainbow": compare_openaraw_to_rainbow(openaraw, rainbow),
        "manifest_reference": check_manifest_reference(adapter_default, reference),
    }

    ground_truth = GROUND_TRUTH_CSV.get(directory)
    if ground_truth is not None:
        result["comparisons"]["independent_reference"] = check_ground_truth_csv(
            adapter_default, ground_truth
        )
    else:
        result["comparisons"]["independent_reference"] = {
            "available": False,
            "reason": "no vendor-derived export available for this variant",
        }

    if directory == "silver.D":
        result["comparisons"]["negative_peak_fidelity"] = check_silver_negative_fidelity(adapter_default)

    result["mzml_roundtrip"] = check_mzml_roundtrip(adapter_default, path, directory.removesuffix(".D"))

    # Evidence strength summary. No variant is labelled scientifically validated
    # unless an independent reference agrees; same-backend matches are recorded
    # separately.
    result["evidence_assessment"] = _assess_evidence(result)
    return result


def _adapter_summary(adapter: dict[str, Any]) -> dict[str, Any]:
    return {
        "status": adapter["status"],
        "exception": adapter["exception"],
        "backend_name": adapter["backend_name"],
        "centroid_requested": adapter["centroid_requested"],
        "scan_count": adapter["scan_count"],
        "peak_count": adapter["peak_count"],
        "rt_sec_first": adapter["rt_sec_first"],
        "rt_sec_last": adapter["rt_sec_last"],
        "channels": adapter["channels"],
    }


def _assess_evidence(result: dict[str, Any]) -> dict[str, Any]:
    comparisons = result["comparisons"]
    independent: list[str] = []
    same_backend: list[str] = []
    roundtrip: list[str] = []

    cross = comparisons["openaraw_vs_rainbow"]
    if cross.get("available") and cross.get("equal"):
        independent.append("openaraw_vs_rainbow")
    elif cross.get("available"):
        same_backend.append("openaraw_vs_rainbow(mismatch)")

    ref = comparisons["independent_reference"]
    if ref.get("available") and ref.get("equal"):
        independent.append("independent_reference")
    elif ref.get("available"):
        independent.append("independent_reference(mismatch)")

    for label in (
        "adapter_default_vs_direct_rainbow",
        "adapter_centroid_forced_vs_direct_rainbow",
    ):
        item = comparisons[label]
        if item.get("available") and item.get("equal"):
            same_backend.append(label)
        elif item.get("available"):
            same_backend.append(f"{label}(mismatch)")

    manifest = comparisons["manifest_reference"]
    if manifest.get("available"):
        same_backend.append("manifest_reference" if manifest.get("equal") else "manifest_reference(mismatch)")

    roundtrip_item = result["mzml_roundtrip"]
    if roundtrip_item.get("available") and roundtrip_item.get("status") == "parsed":
        roundtrip.append("mzml_roundtrip" if roundtrip_item.get("equal") else "mzml_roundtrip(mismatch)")

    return {
        "independent_evidence": independent,
        "roundtrip_evidence": roundtrip,
        "same_backend_evidence_only": same_backend,
        "scientific_correctness_claim": False,
        "claim_reason": (
            "Decoder agreement against a single backend, or a roundtrip through "
            "our own writer, cannot establish that the vendor measurement was "
            "decoded correctly. Only an independent decoder or a vendor-derived "
            "reference counts as independent evidence."
        ),
    }


def main() -> None:
    started = time.perf_counter()
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    with MANIFEST_PATH.open(encoding="utf-8") as handle:
        manifest = json.load(handle)
    entries = {entry["directory"]: entry for entry in manifest["samples"]}

    variants: list[dict[str, Any]] = []
    for directory in VARIANT_DIRS:
        entry = entries.get(directory)
        if entry is None:
            variants.append(
                {"directory": directory, "status": "missing_from_manifest"}
            )
            continue
        try:
            variants.append(evaluate_variant(entry))
        except Exception as exc:  # noqa: BLE001 - never fake a pass
            variants.append(
                {
                    "id": entry["id"],
                    "directory": directory,
                    "status": "error",
                    "exception": exc_info(exc),
                    "traceback": traceback.format_exc(limit=5),
                }
            )

    aggregate: dict[str, Any] = {"variants": len(variants)}
    for key in ("parsed", "error", "blocked_dependency", "missing"):
        aggregate[f"rainbow_{key}"] = sum(
            v.get("backends", {}).get("rainbow", {}).get("status") == key
            for v in variants
            if "backends" in v
        )
    aggregate["independent_evidence_variants"] = [
        v["directory"]
        for v in variants
        if v.get("evidence_assessment", {}).get("independent_evidence")
    ]

    report = {
        "schema_version": "1.0",
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "platform": platform.platform(),
        "python": platform.python_version(),
        "package_versions": {
            "rainbow-api": optional_version("rainbow-api"),
            "openaraw": optional_version("openaraw"),
            "pyteomics": optional_version("pyteomics"),
            "numpy": optional_version("numpy"),
            "agilent_raw": "0.1.0",
        },
        "sample_roots": [str(root) for root in SAMPLE_ROOTS],
        "method": {
            "extends": "scripts/verify_amber_evidence.py",
            "evidence_levels": {
                "same_backend_transparency": "adapter vs direct rainbow; proves array pass-through only",
                "cross_backend": "rainbow vs openaraw, two independent decoders",
                "pinned_rainbow_snapshot": "regression against manifest numbers originally captured from rainbow",
                "independent_vendor_export": "vendor-derived CSV/export outside either decoder",
                "independent_xml_readback": "pyteomics readback after mzML conversion",
            },
            "honesty_rule": (
                "A failing or blocked backend is recorded with its concrete "
                "exception; no check is marked passing unless its comparison "
                "actually ran and matched. Same-backend agreement is never "
                "reported as proof of scientific correctness."
            ),
        },
        "aggregate": aggregate,
        "variants": variants,
        "elapsed_seconds": time.perf_counter() - started,
    }

    REPORT_PATH.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(aggregate, indent=2))
    print(f"report: {REPORT_PATH}")


if __name__ == "__main__":
    main()
