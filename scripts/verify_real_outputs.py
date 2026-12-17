#!/usr/bin/env python3
"""Independent readback audit for real Agilent sample exports.

Scope
-----
Real committed fixtures ``orange.D`` / ``copper.D`` / ``gold.D`` /
``amber.D`` plus the external ``silver.D`` ICP-MS bundle are converted
through the project :func:`agilent_raw.convert` entry point, then every
produced export is read back by **independent** parsers that do not reuse
the project writers:

* ``mzML`` -- `pyteomics.mzml` pointwise comparison, `pymzml` second
  count / retention-time cross-check.
* ``MS2`` -- `pyteomics.ms2` independent reader.
* ``MS1`` / ``MGF`` / ``MSP`` / ``CSV`` -- explicit line-based or
  :mod:`csv` parsers implemented in this module.

Audit dimensions: spectrum count, peak count, per-scan m/z and intensity
values, retention time (seconds), and run/per-scan metadata. Manifest
reference values (captured earlier from the independent rainbow reader)
are compared where they exist.

Rules
-----
* **Negative intensity is not an illegal value.** Profile baseline residues
  can decode to small negative numbers; parsers accept negative intensity
  tokens, the count of negative points is reported, and sign alone never
  fails a check. Only non-finite (NaN/Inf) values and mismatched m/z /
  intensity lengths are rejected.
* **Expected format boundary, not engineering failure.** When the MS2
  writer reasonably rejects an MS1-only input, that is recorded as an
  ``expected_boundary`` (documented format limit), not a blocker. An
  unexpected reader/writer/readback failure is still a blocker.
* **CSV empty-scan sentinel.** An empty spectrum emits one row with empty
  ``mz`` and ``intensity`` fields; the independent parser recognizes the
  paired-empty sentinel, keeps the scan identity, and never coerces the
  empty fields to NaN or drops the row.
* **No mock substitute.** A conversion that fails unexpectedly is recorded
  as a blocker with error type and message; no synthetic spectrum is
  fabricated to fill a missing export.
* **Yellow Scan/SIM retention.** Interleaved Scan and SIM records are both
  kept; selectors split the two modes without dropping either stream.

Run from the repository root::

    PYTHONPATH=src python3 scripts/verify_real_outputs.py

The audit writes ``artifacts/verification/real_output_evidence.json``.
"""
from __future__ import annotations

import csv
import hashlib
import importlib.metadata
import json
import logging
import math
import os
import platform
import re
import sys
import tempfile
import traceback
from pathlib import Path
from typing import Any, Iterable

import numpy as np

# ---------------------------------------------------------------------------
# Paths and scope
# ---------------------------------------------------------------------------

ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = ROOT / "src"
FIXTURE_DIR = ROOT / "tests" / "fixtures"
MANIFEST_PATH = ROOT / "tests" / "golden_manifest.json"
EVIDENCE_PATH = ROOT / "artifacts" / "verification" / "real_output_evidence.json"
#: External sample root (silver.D lives outside the committed fixtures).
EXTERNAL_SAMPLE_DIR = ROOT.parent / "artifacts" / "samples"

if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

#: Samples in this audit's scope, keyed by manifest id.
SCOPE_SAMPLES: list[dict[str, str]] = [
    {"id": "orange-chemstation-ms", "directory": "orange.D"},
    {"id": "copper-masshunter-centroid", "directory": "copper.D"},
    {"id": "gold-masshunter-centroid", "directory": "gold.D"},
    {"id": "amber-masshunter-profile", "directory": "amber.D"},
    {"id": "silver-masshunter-icpms", "directory": "silver.D"},
]

#: Output formats covered by the audit. ``key`` is the convert() format name;
#: ``ext`` is the on-disk suffix; ``reader`` selects the independent parser.
FORMATS: list[dict[str, str]] = [
    {"key": "mzml", "ext": "mzML", "label": "mzML", "reader": "mzml"},
    {"key": "ms1", "ext": "ms1", "label": "MS1", "reader": "unified"},
    {"key": "ms2", "ext": "ms2", "label": "MS2", "reader": "ms2_pyteomics"},
    {"key": "mgf", "ext": "mgf", "label": "MGF", "reader": "mgf"},
    {"key": "msp", "ext": "msp", "label": "MSP", "reader": "msp"},
    {"key": "csv", "ext": "csv", "label": "CSV", "reader": "csv"},
]


def resolve_sample_dir(directory: str) -> tuple[Path | None, str]:
    """Locate a sample bundle: committed fixture, env root, then external dir."""
    committed = FIXTURE_DIR / directory
    if committed.exists():
        return committed, "committed_fixture"
    env_root = os.environ.get("AGILENT_RAW_SAMPLE_ROOT")
    if env_root:
        env_path = Path(env_root) / directory
        if env_path.exists():
            return env_path, "sample_root_env"
    external = EXTERNAL_SAMPLE_DIR / directory
    if external.exists():
        return external, "external_samples"
    return None, "missing"

#: Roundtrip tolerances for writer output versus reader-produced source.
#: mzML keeps 64-bit floats; text formats round m/z to 6 decimals and
#: intensity to 6 significant digits.
_ROUNDTRIP_TOL = {
    "mzml": {"mz_atol": 1e-6, "mz_rtol": 2e-5, "int_rtol": 1e-5, "rt_atol": 1e-6},
    "text": {"mz_atol": 5e-7, "mz_rtol": 2e-5, "int_rtol": 1e-5, "rt_atol": 5e-7},
}

logging.getLogger("pymzml").setLevel(logging.ERROR)


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _version(dist: str) -> str | None:
    try:
        return importlib.metadata.version(dist)
    except importlib.metadata.PackageNotFoundError:
        return None


def _finite_float(value: Any) -> float | None:
    """Coerce to float; return None for empty/None. Non-finite stays flagged."""
    if value is None:
        return None
    text = str(value).strip()
    if text == "":
        return None
    number = float(text)
    return number


def _negative_count(arr: np.ndarray) -> int:
    return int(np.count_nonzero(arr < 0))


def _pepmass(token: str) -> float | None:
    parts = token.split()
    return float(parts[0]) if parts else None


def _charge_token(token: str) -> int | None:
    match = re.match(r"\s*(\d+)\s*[+-]?", token)
    return int(match.group(1)) if match else None


# ---------------------------------------------------------------------------
# Manifest loading
# ---------------------------------------------------------------------------


def load_manifest() -> dict[str, Any]:
    if not MANIFEST_PATH.exists():
        return {"samples": []}
    with MANIFEST_PATH.open(encoding="utf-8") as handle:
        return json.load(handle)


def _manifest_entry(manifest: dict[str, Any], sample_id: str) -> dict[str, Any] | None:
    for entry in manifest.get("samples", []):
        if entry.get("id") == sample_id:
            return entry
    return None


# ---------------------------------------------------------------------------
# Source reading (project reader; used only as the audit baseline)
# ---------------------------------------------------------------------------


def read_source(path: Path) -> dict[str, Any]:
    """Open the real acquisition with the project reader.

    Returns a result dict. On reader failure the error is recorded instead
    of raised, so the audit can list it as a blocker.
    """
    try:
        from agilent_raw import open_raw
    except ImportError as exc:  # pragma: no cover - environment dependent
        return {"status": "blocked", "error": {"type": "ImportError", "message": str(exc)},
                "spectra": [], "metadata": {}, "backend": None}

    try:
        with open_raw(str(path)) as reader:
            spectra = list(reader.iter_spectra())
            chromatograms = list(reader.iter_chromatograms())
            meta = reader.metadata
            metadata = {
                "format_name": getattr(meta, "format_name", None),
                "instrument": getattr(meta, "instrument", None),
                "acquisition_time": getattr(meta, "acquisition_time", None),
                "scan_count": getattr(meta, "scan_count", None),
            }
            backend = getattr(reader, "backend_name", None)
    except Exception as exc:  # noqa: BLE001 - blocker boundary
        return {
            "status": "blocked",
            "error": {"type": type(exc).__name__, "message": str(exc),
                      "traceback": traceback.format_exc(limit=4)},
            "spectra": [],
            "metadata": {},
            "backend": None,
            "chromatograms": 0,
        }

    return {
        "status": "ok",
        "spectra": spectra,
        "metadata": metadata,
        "backend": backend,
        "chromatograms": len(chromatograms),
        "error": None,
    }


def source_summary(spectra: list[Any]) -> dict[str, Any]:
    peak_counts = [int(s.mz_array.size) for s in spectra]
    rts = [None if s.retention_time is None else float(s.retention_time) for s in spectra]
    tics = [float(np.sum(s.intensity_array, dtype=np.float64)) for s in spectra]
    negative = sum(_negative_count(s.intensity_array) for s in spectra)
    finite_intensity = all(
        bool(np.isfinite(s.intensity_array).all()) for s in spectra
    )
    finite_mz = all(bool(np.isfinite(s.mz_array).all()) for s in spectra)

    first_peak: tuple[float, float] | None = None
    for spectrum in spectra:
        nz = np.nonzero(spectrum.intensity_array > 0)[0]
        if nz.size:
            i = int(nz[0])
            first_peak = (float(spectrum.mz_array[i]), float(spectrum.intensity_array[i]))
            break
    rt_arr = np.asarray([rt for rt in rts if rt is not None])
    rt_monotonic = bool(np.all(np.diff(rt_arr) >= -1e-9)) if rt_arr.size else True

    negative_peaks: list[dict[str, Any]] = []
    for scan_index, spectrum in enumerate(spectra):
        for peak_index in np.nonzero(spectrum.intensity_array < 0)[0]:
            negative_peaks.append({
                "scan_index": scan_index,
                "mz": float(spectrum.mz_array[int(peak_index)]),
                "intensity": float(spectrum.intensity_array[int(peak_index)]),
            })

    return {
        "scan_count": len(spectra),
        "peak_count": sum(peak_counts),
        "empty_scan_count": sum(1 for n in peak_counts if n == 0),
        "peaks_per_scan": peak_counts,
        "rt_first_sec": rts[0] if rts else None,
        "rt_last_sec": rts[-1] if rts else None,
        "tic_max": max(tics) if tics else None,
        "tic_max_scan_index": int(np.argmax(tics)) if tics else None,
        "tic_total": sum(tics) if tics else None,
        "negative_intensity_points": negative,
        "negative_peaks": negative_peaks,
        "first_nonzero_peak": list(first_peak) if first_peak else None,
        "rt_monotonic_nondecreasing": rt_monotonic,
        "all_mz_finite": finite_mz,
        "all_intensity_finite": finite_intensity,
        "ms_levels": sorted({int(s.ms_level) for s in spectra}),
        "polarities": sorted({str(s.polarity) for s in spectra}),
    }


# ---------------------------------------------------------------------------
# Independent mzML readers
# ---------------------------------------------------------------------------


def _mzml_scan_rt(scan: dict[str, Any]) -> float | None:
    for cv in scan.get("cvParam", []):
        if cv.get("accession") == "MS:1000016":
            rt = float(cv.get("value"))
            if cv.get("unitAccession") == "UO:0000031":  # minute -> second
                rt *= 60.0
            return rt
    return None


def read_mzml_pyteomics(path: Path) -> list[dict[str, Any]]:
    """Pointwise independent readback with pyteomics."""
    from pyteomics import mzml as pmzml

    out: list[dict[str, Any]] = []
    with pmzml.read(str(path)) as records:
        for rec in records:
            # An empty spectrum writes no binary array data; default to empty
            # arrays instead of assuming every record carries peak lists.
            mz = np.asarray(rec.get("m/z array", []), dtype=np.float64)
            intensity = np.asarray(rec.get("intensity array", []), dtype=np.float64)
            scan = rec["scanList"]["scan"][0]
            polarity = "unknown"
            if "positive scan" in rec:
                polarity = "positive"
            elif "negative scan" in rec:
                polarity = "negative"
            out.append({
                "scan_id": str(rec.get("id", "")),
                "index": int(rec.get("index", len(out))),
                "ms_level": int(rec.get("ms level", 1)),
                "rt": _mzml_scan_rt(scan),
                "polarity": polarity,
                "precursor_mz": None,
                "precursor_charge": None,
                "mz": mz,
                "intensity": intensity,
                "tic": rec.get("total ion current"),
            })
    return out


def read_mzml_pymzml(path: Path) -> list[dict[str, Any]]:
    """Second independent mzML reader: count + RT cross-check only."""
    import pymzml

    out: list[dict[str, Any]] = []
    run = pymzml.run.Reader(str(path))
    for spec in run:
        peaks = spec.peaks("raw")
        rt_value, unit = spec.scan_time
        rt = float(rt_value)
        if str(unit).lower().startswith("minute"):
            rt *= 60.0
        if peaks.size:
            mz = np.asarray(peaks[:, 0], dtype=np.float64)
            intensity = np.asarray(peaks[:, 1], dtype=np.float64)
        else:
            mz = np.zeros(0, dtype=np.float64)
            intensity = np.zeros(0, dtype=np.float64)
        out.append({
            "scan_id": str(spec.ID),
            "index": len(out),
            "ms_level": int(spec.ms_level),
            "rt": rt,
            "polarity": "unknown",
            "mz": mz,
            "intensity": intensity,
        })
    return out


def read_ms2_pyteomics(path: Path) -> list[dict[str, Any]]:
    """Independent MS2 unified-dialect reader via :mod:`pyteomics.ms2`.

    RT and metadata ride in the record ``params`` block; peaks are the
    ``m/z array`` / ``intensity array`` columns. Negative intensity rows
    survive intact (e.g. silver ICP-MS baseline -1.0 points).
    """
    from pyteomics import ms2

    out: list[dict[str, Any]] = []
    with ms2.read(str(path)) as records:
        for rec in records:
            params = rec.get("params", {}) or {}
            scan_token = params.get("scan")
            scan_no: int | None = None
            if isinstance(scan_token, (tuple, list)) and scan_token:
                scan_no = int(scan_token[0])
            elif scan_token is not None:
                scan_no = int(scan_token)
            out.append({
                "scan_id": params.get("ScanId"),
                "index": (scan_no - 1) if scan_no is not None else len(out),
                "ms_level": 2,
                "rt": _finite_float(params.get("RTimeSec")),
                "polarity": params.get("Polarity", "unknown"),
                "precursor_mz": None,
                "precursor_charge": None,
                "mz": np.asarray(rec.get("m/z array", []), dtype=np.float64),
                "intensity": np.asarray(rec.get("intensity array", []), dtype=np.float64),
            })
    return out


# ---------------------------------------------------------------------------
# Explicit text parsers (no project writer code reused)
# ---------------------------------------------------------------------------


def read_unified_text(path: Path, *, ms2: bool) -> list[dict[str, Any]]:
    """McDonald 2004 unified MS1/MS2 dialect parser.

    Header ``H`` lines, ``S`` scan lines, ``I`` metadata lines, ``Z`` charge
    line, and plain ``mz intensity`` peak rows. Negative intensity tokens
    are accepted; only unparsable numeric tokens raise.
    """
    blocks: list[dict[str, Any]] = []
    cur: dict[str, Any] | None = None
    header: dict[str, str] = {}
    with path.open(encoding="utf-8") as handle:
        for raw in handle:
            line = raw.strip()
            if not line:
                continue
            if line.startswith("H "):
                key, _, value = line[2:].partition(" ")
                header[key] = value.strip()
                continue
            if line.startswith("S "):
                if cur is not None:
                    blocks.append(cur)
                parts = line.split()
                cur = {
                    "scan_id": None,
                    "scan_no": int(parts[1]) if len(parts) > 1 else len(blocks) + 1,
                    "ms_level": 2 if ms2 else 1,
                    "rt": None,
                    "polarity": "unknown",
                    "representation": None,
                    "precursor_mz": _pepmass(parts[2]) if len(parts) > 2 else None,
                    "precursor_charge": None,
                    "mz": [],
                    "intensity": [],
                }
                continue
            if cur is None:
                continue
            if line.startswith("I "):
                body = line[2:]
                key, _, value = body.partition(" ")
                value = value.strip()
                if key == "ScanId":
                    cur["scan_id"] = value
                elif key == "RTimeSec":
                    cur["rt"] = float(value)
                elif key == "Polarity":
                    cur["polarity"] = value
                elif key == "Representation":
                    cur["representation"] = value
                continue
            if line.startswith("Z "):
                parts = line.split()
                cur["precursor_charge"] = int(parts[1]) if len(parts) > 1 else None
                continue
            mz_text, _, int_text = line.partition(" ")
            cur["mz"].append(float(mz_text))
            cur["intensity"].append(float(int_text))
    if cur is not None:
        blocks.append(cur)

    for block in blocks:
        block["mz"] = np.asarray(block["mz"], dtype=np.float64)
        block["intensity"] = np.asarray(block["intensity"], dtype=np.float64)
        block["index"] = block["scan_no"] - 1
        block.setdefault("precursor_mz", None)
        block.setdefault("precursor_charge", None)
    return blocks


def read_mgf(path: Path) -> list[dict[str, Any]]:
    blocks: list[dict[str, Any]] = []
    cur: dict[str, Any] | None = None
    with path.open(encoding="utf-8") as handle:
        for raw in handle:
            line = raw.strip()
            if line == "BEGIN IONS":
                cur = {
                    "scan_id": None, "scan_no": None, "ms_level": 1, "rt": None,
                    "polarity": "unknown", "precursor_mz": None, "precursor_charge": None,
                    "mz": [], "intensity": [],
                }
                continue
            if line == "END IONS":
                if cur is not None:
                    blocks.append(cur)
                cur = None
                continue
            if cur is None or not line:
                continue
            if "=" in line:
                key, _, value = line.partition("=")
                key = key.strip()
                if key == "TITLE":
                    cur["scan_id"] = value
                elif key == "SCANS":
                    cur["scan_no"] = int(value)
                elif key == "MSLEVEL":
                    cur["ms_level"] = int(value)
                elif key == "RTINSECONDS":
                    cur["rt"] = float(value)
                elif key == "PEPMASS":
                    cur["precursor_mz"] = _pepmass(value)
                elif key == "CHARGE":
                    cur["precursor_charge"] = _charge_token(value)
                continue
            mz_text, _, int_text = line.partition(" ")
            cur["mz"].append(float(mz_text))
            cur["intensity"].append(float(int_text))
    if cur is not None:
        blocks.append(cur)
    for block in blocks:
        block["mz"] = np.asarray(block["mz"], dtype=np.float64)
        block["intensity"] = np.asarray(block["intensity"], dtype=np.float64)
        block["index"] = (block["scan_no"] - 1) if block["scan_no"] is not None else len(blocks)
    return blocks


def read_msp(path: Path) -> list[dict[str, Any]]:
    blocks: list[dict[str, Any]] = []
    cur: dict[str, Any] | None = None
    with path.open(encoding="utf-8") as handle:
        for raw in handle:
            line = raw.strip()
            if cur is None:
                if line.startswith("Name:"):
                    cur = {
                        "scan_id": line.split(":", 1)[1].strip(), "scan_no": None,
                        "ms_level": None, "rt": None, "polarity": "unknown",
                        "precursor_mz": None, "precursor_charge": None,
                        "num_peaks": None, "mz": [], "intensity": [],
                    }
                continue
            if line == "":
                if cur.get("num_peaks") is not None:
                    blocks.append(cur)
                    cur = None
                continue
            if ":" in line:
                key, _, value = line.partition(":")
                key, value = key.strip(), value.strip()
                if key == "Name":
                    cur["scan_id"] = value
                elif key == "DB#":
                    cur["scan_no"] = int(value)
                elif key == "PrecursorMZ":
                    cur["precursor_mz"] = float(value)
                elif key == "Charge":
                    cur["precursor_charge"] = _charge_token(value)
                elif key == "Ion_mode":
                    cur["polarity"] = "positive" if value.lower() == "positive" else "negative"
                elif key == "RetentionTime":
                    cur["rt"] = float(value)
                elif key == "Num Peaks":
                    cur["num_peaks"] = int(value)
                continue
            mz_text, _, int_text = line.partition(" ")
            cur["mz"].append(float(mz_text))
            cur["intensity"].append(float(int_text))
    if cur is not None:
        blocks.append(cur)
    for block in blocks:
        block["mz"] = np.asarray(block["mz"], dtype=np.float64)
        block["intensity"] = np.asarray(block["intensity"], dtype=np.float64)
        block["index"] = (block["scan_no"] - 1) if block["scan_no"] is not None else len(blocks)
    return blocks


def read_csv(path: Path) -> list[dict[str, Any]]:
    """Independent CSV long-format reader.

    An empty spectrum writes one sentinel row whose ``mz`` and
    ``intensity`` fields are both empty. That row keeps the scan identity
    but contributes no peak; the empty fields are never coerced to NaN and
    the row is never dropped. A normal row carries an ``mz, intensity``
    pair, including negative intensities.
    """
    groups: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    with path.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            scan_id = row["scan_id"].strip() or f"index:{row['index'].strip()}"
            if scan_id not in groups:
                charge_raw = row["precursor_charge"].strip()
                groups[scan_id] = {
                    "scan_id": scan_id,
                    "index": int(row["index"]),
                    "ms_level": int(row["ms_level"]),
                    "rt": _finite_float(row["retention_time_sec"]),
                    "polarity": row["polarity"] or "unknown",
                    "precursor_mz": _finite_float(row["precursor_mz"]),
                    "precursor_charge": _charge_token(charge_raw) if charge_raw else None,
                    "mz": [],
                    "intensity": [],
                    "sentinel": False,
                }
                order.append(scan_id)
            group = groups[scan_id]
            mz_text = row["mz"].strip()
            int_text = row["intensity"].strip()
            if mz_text == "" and int_text == "":
                # Empty-spectrum sentinel: scan metadata kept, no peak row.
                group["sentinel"] = True
                continue
            group["mz"].append(float(mz_text))
            group["intensity"].append(float(int_text))

    blocks = [groups[key] for key in order]
    for block in blocks:
        block["mz"] = np.asarray(block["mz"], dtype=np.float64)
        block["intensity"] = np.asarray(block["intensity"], dtype=np.float64)
    return blocks


READERS = {
    "mzml": read_mzml_pyteomics,
    "ms2_pyteomics": read_ms2_pyteomics,
    "unified": read_unified_text,
    "mgf": read_mgf,
    "msp": read_msp,
    "csv": read_csv,
}


# ---------------------------------------------------------------------------
# Comparison
# ---------------------------------------------------------------------------


def _close(actual: np.ndarray, expected: np.ndarray, atol: float, rtol: float) -> bool:
    if actual.shape != expected.shape:
        return False
    return bool(np.allclose(actual, expected, atol=atol, rtol=rtol, equal_nan=False))


def compare_export(
    readback: list[dict[str, Any]],
    spectra: list[Any],
    tol: dict[str, float],
) -> dict[str, Any]:
    """Compare independent readback against the reader-produced source.

    Negative intensities are preserved: the comparison uses allclose, which
    works for signed values; sign is never treated as a validity failure.
    """
    result: dict[str, Any] = {
        "count_match": len(readback) == len(spectra),
        "peaks_match": True,
        "rt_match": True,
        "ms_level_match": True,
        "polarity_match": True,
        "spectra_read_back": len(readback),
        "peaks_read_back": int(sum(b["mz"].size for b in readback)),
        "empty_readback": sum(1 for b in readback if b["mz"].size == 0),
        "empty_source": sum(1 for s in spectra if s.mz_array.size == 0),
        "negative_intensity_points": sum(_negative_count(b["intensity"]) for b in readback),
        "mismatches": [],
    }
    paired = min(len(readback), len(spectra))
    for i in range(paired):
        back = readback[i]
        source = spectra[i]
        problems: list[str] = []
        if back["mz"].size != source.mz_array.size:
            problems.append(f"peak length {back['mz'].size} != {source.mz_array.size}")
        else:
            if not _close(back["mz"], source.mz_array, tol["mz_atol"], tol["mz_rtol"]):
                problems.append("m/z values differ")
            if not _close(back["intensity"], source.intensity_array, 0.0, tol["int_rtol"]):
                problems.append("intensity values differ")
        if back.get("ms_level") is not None and int(back["ms_level"]) != int(source.ms_level):
            problems.append(f"ms_level {back['ms_level']} != {source.ms_level}")
        if back.get("polarity") not in (None, "unknown") and back["polarity"] != source.polarity:
            problems.append(f"polarity {back['polarity']} != {source.polarity}")
        if source.retention_time is not None and back.get("rt") is not None:
            if not math.isclose(back["rt"], float(source.retention_time),
                                abs_tol=tol["rt_atol"]):
                problems.append(f"RT {back['rt']} != {source.retention_time}")
        if problems:
            result["mismatches"].append({"scan_index": i, "problems": problems[:4]})
            if any("peak length" in p or "m/z" in p or "intensity" in p for p in problems):
                result["peaks_match"] = False
            if any("RT" in p for p in problems):
                result["rt_match"] = False
            if any("ms_level" in p for p in problems):
                result["ms_level_match"] = False
            if any("polarity" in p for p in problems):
                result["polarity_match"] = False
        if len(result["mismatches"]) >= 5:
            break

    result["all_match"] = (
        result["count_match"] and result["peaks_match"] and result["rt_match"]
        and result["ms_level_match"] and result["polarity_match"]
    )
    return result


def compare_manifest_reference(
    summary: dict[str, Any], reference: dict[str, Any]
) -> dict[str, Any]:
    """Compare reader summary against the pinned rainbow reference snapshot."""
    tol = reference.get("tolerances", {})
    checks: dict[str, Any] = {}

    checks["scan_count"] = {
        "expected": reference["n_scans"], "actual": summary["scan_count"],
        "match": summary["scan_count"] == reference["n_scans"],
    }
    rt_atol = tol.get("rt_sec_atol", 0.05)
    checks["rt_first_sec"] = {
        "expected": reference["rt_min_first"] * 60.0, "actual": summary["rt_first_sec"],
        "match": summary["rt_first_sec"] is not None and math.isclose(
            summary["rt_first_sec"], reference["rt_min_first"] * 60.0, abs_tol=rt_atol),
    }
    checks["rt_last_sec"] = {
        "expected": reference["rt_min_last"] * 60.0, "actual": summary["rt_last_sec"],
        "match": summary["rt_last_sec"] is not None and math.isclose(
            summary["rt_last_sec"], reference["rt_min_last"] * 60.0, abs_tol=rt_atol),
    }
    int_rtol = tol.get("intensity_rtol", 0.05)
    checks["tic_max"] = {
        "expected": reference["tic_max"], "actual": summary["tic_max"],
        "match": summary["tic_max"] is not None and math.isclose(
            summary["tic_max"], reference["tic_max"], rel_tol=int_rtol),
    }
    checks["tic_total"] = {
        "expected": reference["tic_total"], "actual": summary["tic_total"],
        "match": summary["tic_total"] is not None and math.isclose(
            summary["tic_total"], reference["tic_total"], rel_tol=int_rtol),
    }
    ref_peak = reference.get("first_scan_nonzero_peak")
    if ref_peak is not None:
        actual_peak = summary.get("first_nonzero_peak")
        mz_tol = tol.get("mz_atol_da", 0.5)
        mz_rtol = tol.get("mz_rtol", 2e-5)
        peak_match = False
        if actual_peak is not None:
            peak_match = math.isclose(actual_peak[0], ref_peak["mz"],
                                     abs_tol=mz_tol, rel_tol=mz_rtol) and \
                math.isclose(actual_peak[1], ref_peak["intensity"],
                             rel_tol=int_rtol)
        checks["first_nonzero_peak"] = {
            "expected": ref_peak, "actual": actual_peak, "match": peak_match,
        }
    ref_neg = reference.get("negative_peaks")
    if ref_neg:
        actual_neg = {(p["scan_index"], round(p["mz"], 6)): p["intensity"]
                      for p in summary.get("negative_peaks", [])}
        neg_details: list[dict[str, Any]] = []
        neg_match = True
        for entry in ref_neg:
            key = (entry["scan_index"], round(entry["mz"], 6))
            actual_intensity = actual_neg.get(key)
            point_match = actual_intensity is not None and math.isclose(
                actual_intensity, entry["intensity"], rel_tol=int_rtol, abs_tol=1e-9)
            neg_details.append({"expected": entry, "actual_intensity": actual_intensity,
                                "match": point_match})
            neg_match = neg_match and point_match
        checks["negative_peaks"] = {"match": neg_match, "details": neg_details}

    checks["rt_monotonic"] = {"match": summary.get("rt_monotonic_nondecreasing", True)}
    checks["all_match"] = all(v["match"] for k, v in checks.items()
                               if isinstance(v, dict) and "match" in v)
    return checks


# ---------------------------------------------------------------------------
# Per-format export + readback
# ---------------------------------------------------------------------------


def _read_export(format_spec: dict[str, str], path: Path) -> list[dict[str, Any]]:
    reader = READERS[format_spec["reader"]]
    if format_spec["reader"] == "unified":
        return reader(path, ms2=format_spec["key"] == "ms2")
    return reader(path)


_CSV_EXPECTED_COLUMNS = [
    "scan_id", "index", "ms_level", "retention_time_sec", "polarity",
    "precursor_mz", "precursor_charge", "mz", "intensity",
]


def extract_metadata(format_spec: dict[str, str], path: Path) -> dict[str, Any]:
    """Independently read run-level / header metadata from an export."""
    reader = format_spec["reader"]
    meta: dict[str, Any] = {"format": format_spec["label"]}

    if reader == "mzml":
        import xml.etree.ElementTree as ET

        ns = "{http://psi.hupo.org/ms/mzml}"
        root = ET.parse(str(path)).getroot()
        source = root.find(f".//{ns}sourceFile")
        meta["source_file"] = source.get("name") if source is not None else None
        software = root.find(f".//{ns}software")
        meta["software_version"] = software.get("version") if software is not None else None
        model = root.find(f".//{ns}cvParam[@accession='MS:1000031']")
        meta["instrument_model"] = model.get("value") if model is not None else None

    elif reader == "unified":
        headers: dict[str, str] = {}
        with path.open(encoding="utf-8") as handle:
            for raw in handle:
                line = raw.strip()
                if line.startswith("S "):
                    break
                if line.startswith("H "):
                    key, _, value = line[2:].partition(" ")
                    headers[key] = value.strip()
        meta["headers"] = headers

    elif reader == "mgf":
        preamble: dict[str, str] = {}
        with path.open(encoding="utf-8") as handle:
            for raw in handle:
                line = raw.strip()
                if line == "BEGIN IONS":
                    break
                if "=" in line:
                    key, _, value = line.partition("=")
                    preamble[key.strip()] = value.strip()
        meta["headers"] = preamble

    elif reader == "msp":
        with path.open(encoding="utf-8") as handle:
            for raw in handle:
                line = raw.strip()
                if line.startswith("Instrument_type:"):
                    meta["instrument_type"] = line.split(":", 1)[1].strip()
                    break

    elif reader == "csv":
        with path.open(encoding="utf-8", newline="") as handle:
            meta["columns"] = next(csv.reader(handle))

    return meta


def audit_metadata(
    meta: dict[str, Any], format_spec: dict[str, str], source_meta: dict[str, Any],
    source_path: Path,
) -> dict[str, Any]:
    """Cross-check export metadata against the reader-produced source metadata.

    A metadata field the writer omits entirely is recorded as a *gap* rather
    than a numeric mismatch; this audit does not modify writers to fill it.
    """
    checks: dict[str, bool] = {}
    gaps: list[dict[str, Any]] = []
    notes: list[dict[str, Any]] = []
    reader = format_spec["reader"]

    if reader == "mzml":
        checks["source_file"] = meta.get("source_file") == source_path.name
        checks["software_version"] = meta.get("software_version") == "0.1.0"
        source_instrument = source_meta.get("instrument")
        if source_instrument:
            if meta.get("instrument_model"):
                checks["instrument_model"] = meta.get("instrument_model") == source_instrument
            else:
                gaps.append({
                    "field": "instrument_model",
                    "recoverable_from_run_metadata": True,
                    "action": "small writer fix: emit run instrument into mzML instrument configuration",
                    "detail": f"reader metadata instrument={source_instrument!r}",
                })
    elif reader == "unified":
        headers = meta.get("headers", {})
        checks["extractor"] = headers.get("Extractor") == "agilent-raw"
        checks["extractor_version"] = headers.get("ExtractorVersion") == "0.1.0"
        source_instrument = source_meta.get("instrument")
        if source_instrument:
            if headers.get("InstrumentType"):
                checks["instrument_type"] = headers.get("InstrumentType") == source_instrument
            else:
                gaps.append({
                    "field": "InstrumentType",
                    "recoverable_from_run_metadata": True,
                    "action": "small writer fix: pass run metadata into text exporters so "
                               "InstrumentType is emitted",
                    "detail": f"reader metadata instrument={source_instrument!r}",
                })
        else:
            notes.append({
                "field": "InstrumentType",
                "recoverable_from_run_metadata": False,
                "action": "uncovered metadata: the reader exposes no instrument for this "
                           "bundle; document, do not block",
            })
    elif reader == "csv":
        checks["columns"] = meta.get("columns") == _CSV_EXPECTED_COLUMNS

    checks["gaps"] = gaps
    checks["notes"] = notes
    booleans = {k: v for k, v in checks.items() if k not in ("gaps", "notes")}
    checks["all_match"] = all(booleans.values()) and not gaps
    return checks


def _classify_conversion_error(exc: Exception) -> dict[str, Any]:
    """Distinguish a documented format boundary from an unexpected failure.

    The MS2 writer reasonably rejects MS1-only input (``ms_level >= 2``);
    that is an expected format limit, not an engineering blocker.
    """
    message = str(exc)
    is_boundary = (
        type(exc).__name__ == "FormatError"
        and (
            "ms_level >= 2" in message or "MS/MS" in message
            or "ms_level == 1" in message or "full-scan" in message
        )
    )
    return {
        "type": type(exc).__name__,
        "message": message,
        "stage": "convert",
        "traceback": traceback.format_exc(limit=4),
        "classification": "expected_format_boundary" if is_boundary else "unexpected_failure",
    }


def audit_export(
    sample_id: str,
    format_spec: dict[str, str],
    source_path: Path,
    spectra: list[Any],
    work_dir: Path,
    source_meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    out_path = work_dir / f"{sample_id}.{format_spec['ext']}"
    result: dict[str, Any] = {
        "format": format_spec["label"],
        "status": "blocked",
        "output": None,
        "bytes": None,
        "sha256": None,
        "error": None,
    }

    try:
        from agilent_raw import convert
    except ImportError as exc:  # pragma: no cover - environment dependent
        result["error"] = {"type": "ImportError", "message": str(exc), "stage": "import",
                           "classification": "unexpected_failure"}
        return result

    try:
        conversion = convert(
            str(source_path), str(out_path), format_spec["key"],
            writer_options={"overwrite": True},
        )
    except Exception as exc:  # noqa: BLE001 - boundary vs blocker recorded here
        result["error"] = _classify_conversion_error(exc)
        if result["error"]["classification"] == "expected_format_boundary":
            result["status"] = "boundary"
        return result

    if not out_path.exists():
        result["error"] = {"type": "OutputMissing", "message": "convert() returned but no file was written",
                           "stage": "convert"}
        return result

    result["status"] = "ok"
    result["output"] = str(out_path.relative_to(ROOT)) if out_path.is_relative_to(ROOT) else str(out_path)
    result["bytes"] = out_path.stat().st_size
    result["sha256"] = _sha256(out_path)
    result["spectra_written"] = int(conversion.spectra_written)
    result["elapsed_seconds"] = float(conversion.elapsed_seconds)

    tol = _ROUNDTRIP_TOL["mzml" if format_spec["reader"] == "mzml" else "text"]
    try:
        readback = _read_export(format_spec, out_path)
        comparison = compare_export(readback, spectra, tol)
    except Exception as exc:  # noqa: BLE001 - readback failure is also a blocker
        result["error"] = {
            "type": type(exc).__name__,
            "message": str(exc),
            "stage": "readback",
            "traceback": traceback.format_exc(limit=4),
        }
        result["status"] = "blocked"
        return result

    result["readback"] = comparison
    result["rt_first_sec"] = (readback[0]["rt"] if readback else None)
    result["rt_last_sec"] = (readback[-1]["rt"] if readback else None)

    try:
        export_meta = extract_metadata(format_spec, out_path)
        meta_checks = audit_metadata(export_meta, format_spec, source_meta or {}, source_path)
    except Exception as exc:  # noqa: BLE001 - metadata read failure recorded, not fatal
        export_meta = {"error": {"type": type(exc).__name__, "message": str(exc)}}
        meta_checks = {"all_match": False}
    result["metadata"] = export_meta
    result["metadata_checks"] = meta_checks
    comparison["all_match"] = comparison["all_match"] and meta_checks["all_match"]

    # mzML gets a second independent reader cross-check (count + RT only).
    if format_spec["reader"] == "mzml":
        try:
            second = read_mzml_pymzml(out_path)
            result["secondary_reader"] = {
                "name": "pymzml",
                "spectra_read_back": len(second),
                "rt_first_sec": second[0]["rt"] if second else None,
                "rt_last_sec": second[-1]["rt"] if second else None,
                "count_match": len(second) == len(spectra),
            }
        except Exception as exc:  # noqa: BLE001
            result["secondary_reader"] = {"name": "pymzml", "error":
                                           {"type": type(exc).__name__, "message": str(exc)}}
    return result


def audit_sample(
    entry: dict[str, Any], work_dir: Path, manifest: dict[str, Any]
) -> dict[str, Any]:
    sample_id = entry["id"]
    directory = entry["directory"]
    fixture_path, resolved_from = resolve_sample_dir(directory)
    sample_result: dict[str, Any] = {
        "directory": directory,
        "resolved_from": resolved_from,
        "fixture_exists": fixture_path is not None,
        "reader": {"status": "blocked", "error": None, "spectra": 0},
        "reference": {"available": False, "checks": None},
        "exports": {},
    }

    if fixture_path is None:
        sample_result["reader"]["error"] = {
            "type": "FixtureMissing",
            "message": f"sample bundle not found in committed fixtures, AGILENT_RAW_SAMPLE_ROOT, "
                       f"or {EXTERNAL_SAMPLE_DIR}",
            "stage": "locate",
            "classification": "unexpected_failure",
        }
        for fmt in FORMATS:
            sample_result["exports"][fmt["key"]] = {
                "format": fmt["label"], "status": "blocked",
                "error": {"type": "FixtureMissing", "message": "source bundle absent",
                          "stage": "locate", "classification": "unexpected_failure"},
            }
        return sample_result

    source = read_source(fixture_path)
    if source["status"] != "ok":
        sample_result["reader"] = {
            "status": "blocked", "backend": source["backend"],
            "error": source["error"], "spectra": 0,
        }
        for fmt in FORMATS:
            sample_result["exports"][fmt["key"]] = {
                "format": fmt["label"], "status": "blocked",
                "error": {"type": source["error"]["type"],
                          "message": f"reader blocked: {source['error']['message']}",
                          "stage": "reader"},
            }
        return sample_result

    spectra = source["spectra"]
    summary = source_summary(spectra)
    sample_result["reader"] = {
        "status": "ok",
        "backend": source["backend"],
        "chromatograms": source["chromatograms"],
        "metadata": source["metadata"],
        **summary,
    }

    manifest_entry = _manifest_entry(manifest, sample_id)
    if manifest_entry and manifest_entry.get("ms_recordings"):
        reference = manifest_entry["ms_recordings"][0].get("reference")
        if reference:
            sample_result["reference"] = {
                "available": True,
                "source": reference.get("backend"),
                "captured_at": reference.get("captured_at"),
                "checks": compare_manifest_reference(summary, reference),
            }

    for fmt in FORMATS:
        sample_result["exports"][fmt["key"]] = audit_export(
            sample_id, fmt, fixture_path, spectra, work_dir,
            source_meta=source["metadata"],
        )
    return sample_result


# ---------------------------------------------------------------------------
# Yellow Scan/SIM guard
# ---------------------------------------------------------------------------


def yellow_guard(manifest: dict[str, Any]) -> dict[str, Any]:
    """Confirm the manifest pins both Scan and SIM streams; neither is dropped.

    The yellow bundle is not part of this audit's committed fixture set, so
    the guard here is manifest-level: Scan count + SIM count must equal the
    interleaved total, and the text parsers in this module never filter on
    acquisition mode.
    """
    entry = _manifest_entry(manifest, "yellow-chemstation-gc-ms")
    guard: dict[str, Any] = {"fixture_present": (FIXTURE_DIR / "yellow.D").exists()}
    if entry is None:
        guard["note"] = "yellow entry absent from manifest"
        return guard
    recordings = {r["name"]: r["reference"] for r in entry.get("ms_recordings", [])}
    scan_ref = recordings.get("data.ms")
    sim_ref = recordings.get("dataSim.ms")
    bundle = entry.get("bundle_reference") or {}
    guard.update({
        "manifest_scan": scan_ref["n_scans"] if scan_ref else None,
        "manifest_sim": sim_ref["n_scans"] if sim_ref else None,
        "manifest_total": bundle.get("n_scans_total"),
        "scan_plus_sim_equals_total": (
            scan_ref is not None and sim_ref is not None and bundle is not None
            and scan_ref["n_scans"] + sim_ref["n_scans"] == bundle["n_scans_total"]
        ),
        "parser_policy": "all parser blocks are retained; no Scan/SIM mode filter is applied",
    })
    return guard


# ---------------------------------------------------------------------------
# Top-level audit
# ---------------------------------------------------------------------------


def run_audit(work_dir: Path | None = None) -> dict[str, Any]:
    manifest = load_manifest()
    own_dir = work_dir is not None
    if work_dir is None:
        work_dir = Path(tempfile.mkdtemp(prefix="agilent_real_audit_"))
    work_dir.mkdir(parents=True, exist_ok=True)

    samples: dict[str, Any] = {}
    blockers: list[dict[str, Any]] = []
    expected_boundaries: list[dict[str, Any]] = []
    findings: list[dict[str, Any]] = []
    for entry in SCOPE_SAMPLES:
        result = audit_sample(entry, work_dir, manifest)
        samples[entry["id"]] = result
        if result["reader"]["status"] != "ok":
            blockers.append({"sample": entry["id"], "format": "*",
                             **(result["reader"].get("error") or {})})
        for fmt_key, export in result["exports"].items():
            error = export.get("error") or {}
            if export["status"] == "boundary" or error.get("classification") == "expected_format_boundary":
                expected_boundaries.append({
                    "sample": entry["id"], "format": export["format"],
                    "stage": error.get("stage"),
                    "error_type": error.get("type"),
                    "message": error.get("message"),
                })
            elif export["status"] != "ok":
                blockers.append({
                    "sample": entry["id"], "format": export["format"],
                    "stage": error.get("stage"),
                    "error_type": error.get("type"),
                    "message": error.get("message"),
                    "classification": error.get("classification", "unexpected_failure"),
                })
            elif not export.get("readback", {}).get("all_match", True):
                findings.append({
                    "sample": entry["id"], "format": export["format"],
                    "count_match": export["readback"].get("count_match"),
                    "peaks_match": export["readback"].get("peaks_match"),
                    "rt_match": export["readback"].get("rt_match"),
                    "metadata_match": export.get("metadata_checks", {}).get("all_match"),
                    "metadata_gaps": export.get("metadata_checks", {}).get("gaps", []),
                    "metadata_notes": export.get("metadata_checks", {}).get("notes", []),
                    "mismatches": export["readback"].get("mismatches", [])[:3],
                })

    exports_ok = sum(
        1 for s in samples.values() for e in s["exports"].values() if e["status"] == "ok"
    )
    exports_boundary = sum(
        1 for s in samples.values() for e in s["exports"].values() if e["status"] == "boundary"
    )
    exports_blocked = sum(
        1 for s in samples.values() for e in s["exports"].values() if e["status"] == "blocked"
    )
    all_roundtrips_match = all(
        e.get("readback", {}).get("all_match", True)
        for s in samples.values() for e in s["exports"].values() if e["status"] == "ok"
    )

    evidence = {
        "schema": "agilent-raw-real-output-readback/1",
        "generated_at": __import__("datetime").datetime.now().isoformat(timespec="seconds"),
        "platform": platform.platform(),
        "python": platform.python_version(),
        "library_versions": {
            "numpy": _version("numpy"),
            "pyteomics": _version("pyteomics"),
            "pymzml": _version("pymzml"),
        },
        "scope": [s["id"] for s in SCOPE_SAMPLES],
        "formats": [f["label"] for f in FORMATS],
        "policy": {
            "negative_intensity": (
                "Negative intensity values are preserved and counted; sign alone "
                "is never flagged illegal. Only NaN/Inf values and m/z-intensity "
                "length mismatches are rejected."
            ),
            "expected_boundary": (
                "The MS2 writer reasonably rejecting an MS1-only input is a "
                "documented format boundary, recorded separately from blockers."
            ),
            "no_mock": (
                "Unexpected failures are recorded as blockers with error type and "
                "message; no synthetic/mock spectrum fills a missing real export."
            ),
            "csv_sentinel": (
                "Empty-spectrum CSV rows keep scan metadata with paired-empty "
                "mz/intensity fields; the parser recognizes the sentinel and "
                "never coerces empty fields to NaN or drops the row."
            ),
            "yellow": (
                "Interleaved Scan and SIM records are both retained; selectors "
                "split modes without dropping either stream."
            ),
        },
        "samples": samples,
        "yellow_guard": yellow_guard(manifest),
        "blockers": blockers,
        "expected_boundaries": expected_boundaries,
        "findings": findings,
        "summary": {
            "samples": len(samples),
            "exports_ok": exports_ok,
            "exports_boundary": exports_boundary,
            "exports_blocked": exports_blocked,
            "findings": len(findings),
            "all_roundtrips_match": all_roundtrips_match,
        },
        "scope_note": (
            "This audit validates writer roundtrip fidelity against the project "
            "reader and the pinned manifest reference where available. It does "
            "not prove vendor-instrument scientific accuracy for every Agilent "
            "variant."
        ),
    }
    if not own_dir:
        # Temporary work directory is disposable; evidence JSON is the deliverable.
        pass
    return evidence


def main() -> int:
    evidence = run_audit()
    EVIDENCE_PATH.parent.mkdir(parents=True, exist_ok=True)
    EVIDENCE_PATH.write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(evidence["summary"], indent=2))
    for blocker in evidence["blockers"]:
        print(f"BLOCKER {blocker['sample']} {blocker['format']}: "
              f"{blocker.get('error_type')} @ {blocker.get('stage')}: "
              f"{blocker.get('message')}")
    for boundary in evidence["expected_boundaries"]:
        print(f"BOUNDARY {boundary['sample']} {boundary['format']}: "
              f"{boundary.get('error_type')}: {boundary.get('message')}")
    for finding in evidence["findings"]:
        print(f"FINDING {finding['sample']} {finding['format']}: "
              f"count={finding['count_match']} peaks={finding['peaks_match']} "
              f"rt={finding['rt_match']}")
    print(f"Evidence written: {EVIDENCE_PATH.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
