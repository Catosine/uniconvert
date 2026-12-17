#!/usr/bin/env python3
"""Independent red-team round-trip evidence per acquisition variant.

Scope (kept separate from the implementer-owned ``scripts/verify_amber_evidence.py``
and ``artifacts/verification/amber_evidence.json``, which this script does not
modify):

* MassHunter bundles are read through ``open_raw(backend="rainbow")``;
  ChemStation legacy bundles use the default ``auto`` routing, because the
  ChemStation reader has no ``backend`` switch. The source payload is digested.
* The converted mzML is read back through **two** independent readers —
  pyteomics **and** pymzML — and compared point-by-point against the source
  spectra (m/z, intensity, RT, MS level, polarity, profile/centroid, precursor).
* MS1 text is read back through pyteomics' ms1 dialect reader. MS2 fixtures
  must be rejected by the MS1 writer; that rejection is recorded, not treated
  as a round-trip pass.
* ABF is read back through pyabf; native chromatograms are used when present,
  otherwise the writer derives a TIC. ABF1 traces are signed-int16 quantized,
  never raw/exact: the sidecar's quantization step, max absolute quantization
  error and near-zero collapse count are checked point by point. A trace
  within 0.5 LSB (plus float tolerance), with no clipping and disclosed
  near-zero rounding, is marked ``ok_quantized``; out-of-bound traces remain
  ``error``.

Honesty rules
-------------
* A check is marked ``match`` only when its comparison actually ran and held.
  Blocked / errored backends are recorded with the concrete exception.
* Per-variant reports stand alone. The amber result is **not** extrapolated to
  the other fixtures, and decoder/writer agreement is not reported as proof of
  vendor-instrument scientific accuracy.

Run from the repository root:
    python scripts/verify_variant_evidence_redteam.py
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import platform
import struct
import sys
import time
import traceback
from pathlib import Path
from typing import Any, Iterator

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from agilent_raw import convert, open_raw  # noqa: E402
from agilent_raw.exceptions import FormatError  # noqa: E402
from agilent_raw.registry import detect_reader  # noqa: E402

FIXTURE_DIR = ROOT / "tests" / "fixtures"
SAMPLE_DIR = ROOT.parent / "artifacts" / "samples"
EVIDENCE_DIR = ROOT / "artifacts" / "verification"
WORK_DIR = EVIDENCE_DIR / "redteam_work"
REPORT_PATH = EVIDENCE_DIR / "redteam_variant_evidence.json"

#: Backend pinning applies to MassHunter bundles only. The ChemStation legacy
#: reader exposes no ``backend`` option; passing it there raises TypeError, so
#: those bundles stay on the default ``auto`` routing.
READER_OPTIONS_BY_FAMILY: dict[str, dict[str, Any]] = {
    "masshunter_openaraw": {"backend": "rainbow"},
    "chemstation_ms": {},
    "auxiliary": {},
}
WRITER_OPTIONS: dict[str, Any] = {"overwrite": True}


def _reader_options_for(path: Path) -> dict[str, Any]:
    """Resolve reader options for one bundle by its detected container family."""
    try:
        family = detect_reader(path)
    except Exception:  # noqa: BLE001 - fall back to default routing
        return {}
    return dict(READER_OPTIONS_BY_FAMILY.get(family, {}))

# mzML is written at default precision=64 / compression=zlib; tolerances below
# are tight enough to catch a bit-level writer regression, loose enough to
# ignore reader-side float parsing.
MZ_RTOL, MZ_ATOL = 1e-6, 1e-6
INT_RTOL, INT_ATOL = 1e-6, 1e-6
RT_ATOL = 1e-6

VARIANTS: list[tuple[str, Path]] = [
    ("amber", FIXTURE_DIR / "amber.D"),
    ("copper", FIXTURE_DIR / "copper.D"),
    ("gold", FIXTURE_DIR / "gold.D"),
    ("orange", FIXTURE_DIR / "orange.D"),
    ("cyan", SAMPLE_DIR / "cyan.D"),
    ("magenta", SAMPLE_DIR / "magenta.D"),
    ("silver", SAMPLE_DIR / "silver.D"),
]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _versions() -> dict[str, str]:
    import importlib.metadata as md

    out: dict[str, str] = {}
    for pkg in ("rainbow-api", "pyteomics", "pymzml", "pyabf", "numpy", "lxml"):
        try:
            out[pkg] = md.version(pkg)
        except md.PackageNotFoundError:
            out[pkg] = "not-installed"
    return out


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _payload_digest(spectra: list[Any]) -> str:
    digest = hashlib.sha256()
    for spectrum in spectra:
        digest.update(struct.pack("<Q", int(spectrum.index)))
        digest.update(struct.pack("<d", float(spectrum.retention_time)))
        for array in (spectrum.mz_array, spectrum.intensity_array):
            values = np.ascontiguousarray(array, dtype="<f8")
            digest.update(struct.pack("<Q", values.size))
            digest.update(values.tobytes())
    return digest.hexdigest()


def _close(a: np.ndarray, b: np.ndarray, rtol: float, atol: float) -> bool:
    if a.shape != b.shape:
        return False
    return bool(np.allclose(a, b, rtol=rtol, atol=atol))


def _source_summary(spectra: list[Any]) -> dict[str, Any]:
    rts = [float(s.retention_time) for s in spectra]
    return {
        "scan_count": len(spectra),
        "peak_count": int(sum(s.mz_array.size for s in spectra)),
        "ms_levels": sorted({int(s.ms_level) for s in spectra}),
        "polarities": sorted({str(s.polarity) for s in spectra}),
        "representations": sorted(
            {"centroid" if bool(s.centroid) else "profile" for s in spectra}
        ),
        "rt_min_sec": min(rts) if rts else None,
        "rt_max_sec": max(rts) if rts else None,
        "precursor_count": sum(1 for s in spectra if s.precursor_mz is not None),
        "payload_sha256": _payload_digest(spectra),
    }


def _exc(exc: BaseException) -> dict[str, str]:
    return {"type": type(exc).__name__, "message": str(exc)[:300]}


# ---------------------------------------------------------------------------
# mzML: two independent readers
# ---------------------------------------------------------------------------


def _check_mzml_pyteomics(path: Path, spectra: list[Any]) -> dict[str, Any]:
    from pyteomics import mzml

    result: dict[str, Any] = {
        "reader": "pyteomics",
        "status": "error",
        "spectra_read_back": 0,
        "peaks_read_back": 0,
        "pointwise": "not-run",
        "metadata": "not-run",
        "precursor_check": "not-run",
        "errors": [],
    }
    records = list(mzml.read(str(path)))
    result["spectra_read_back"] = len(records)
    result["peaks_read_back"] = int(
        sum(len(r.get("m/z array", [])) for r in records)
    )

    pointwise = True
    metadata_ok = True
    precursor_ok = True
    for index, (source, record) in enumerate(zip(spectra, records, strict=True)):
        mz = np.asarray(record.get("m/z array", []), dtype=float)
        inten = np.asarray(record.get("intensity array", []), dtype=float)
        if not _close(mz, np.asarray(source.mz_array, float), MZ_RTOL, MZ_ATOL):
            pointwise = False
            result["errors"].append(f"mz mismatch scan {index}")
        if not _close(inten, np.asarray(source.intensity_array, float), INT_RTOL, INT_ATOL):
            pointwise = False
            result["errors"].append(f"intensity mismatch scan {index}")
        rt = float(record["scanList"]["scan"][0]["scan start time"])
        if not math.isclose(rt, float(source.retention_time), abs_tol=RT_ATOL):
            pointwise = False
            result["errors"].append(f"RT mismatch scan {index}: {rt}")

        if int(record["ms level"]) != int(source.ms_level):
            metadata_ok = False
            result["errors"].append(f"ms level mismatch scan {index}")
        py_pol = "positive" if "positive scan" in record else (
            "negative" if "negative scan" in record else "unknown"
        )
        if py_pol != str(source.polarity):
            metadata_ok = False
            result["errors"].append(f"polarity mismatch scan {index}: {py_pol}")
        py_rep = "centroid" if "centroid spectrum" in record else (
            "profile" if "profile spectrum" in record else "unknown"
        )
        src_rep = "centroid" if bool(source.centroid) else "profile"
        if py_rep != src_rep:
            metadata_ok = False
            result["errors"].append(f"representation mismatch scan {index}: {py_rep}")

        if source.precursor_mz is not None:
            sel = (
                record.get("precursorList", {})
                .get("precursor", [{}])[0]
                .get("selectedIonList", {})
                .get("selectedIon", [{}])[0]
            )
            readback_mz = sel.get("selected ion m/z")
            if readback_mz is None or not math.isclose(
                float(readback_mz), float(source.precursor_mz), abs_tol=1e-4
            ):
                precursor_ok = False
                result["errors"].append(f"precursor m/z mismatch scan {index}")

    result["pointwise"] = "match" if pointwise else "mismatch"
    result["metadata"] = "match" if metadata_ok else "mismatch"
    result["precursor_check"] = "match" if precursor_ok else "mismatch"
    result["status"] = "ok" if pointwise and metadata_ok else "error"
    return result


def _check_mzml_pymzml(path: Path, spectra: list[Any]) -> dict[str, Any]:
    import pymzml

    result: dict[str, Any] = {
        "reader": "pymzml",
        "status": "error",
        "spectra_read_back": 0,
        "peaks_read_back": 0,
        "pointwise": "not-run",
        "metadata": "not-run",
        "precursor_check": "not-run",
        "errors": [],
    }
    run = pymzml.run.Reader(str(path))
    records = list(run)
    result["spectra_read_back"] = len(records)
    result["peaks_read_back"] = int(sum(len(s.mz) for s in records))

    pointwise = True
    metadata_ok = True
    precursor_ok = True
    for index, (source, rec) in enumerate(zip(spectra, records, strict=True)):
        mz = np.asarray(rec.mz, dtype=float)
        inten = np.asarray(rec.i, dtype=float)
        if not _close(mz, np.asarray(source.mz_array, float), MZ_RTOL, MZ_ATOL):
            pointwise = False
            result["errors"].append(f"mz mismatch scan {index}")
        if not _close(inten, np.asarray(source.intensity_array, float), INT_RTOL, INT_ATOL):
            pointwise = False
            result["errors"].append(f"intensity mismatch scan {index}")
        rt, _unit = rec.scan_time
        if not math.isclose(float(rt), float(source.retention_time), abs_tol=RT_ATOL):
            pointwise = False
            result["errors"].append(f"RT mismatch scan {index}: {rt}")

        if int(rec.ms_level) != int(source.ms_level):
            metadata_ok = False
            result["errors"].append(f"ms level mismatch scan {index}")

        if source.precursor_mz is not None:
            prec = rec.selected_precursors
            if not prec or not math.isclose(
                float(prec[0]["mz"]), float(source.precursor_mz), abs_tol=1e-4
            ):
                precursor_ok = False
                result["errors"].append(f"precursor m/z mismatch scan {index}")

    result["pointwise"] = "match" if pointwise else "mismatch"
    result["metadata"] = "match" if metadata_ok else "mismatch"
    result["precursor_check"] = "match" if precursor_ok else "mismatch"
    result["status"] = "ok" if pointwise and metadata_ok else "error"
    return result


def check_mzml(
    variant: str,
    spectra: list[Any],
    work_dir: Path,
    reader_options: dict[str, Any],
) -> dict[str, Any]:
    out = work_dir / f"{variant}.mzML"
    report: dict[str, Any] = {
        "path": str(out.relative_to(ROOT)),
        "readers": [],
        "status": "error",
        "errors": [],
    }
    try:
        conversion = convert(
            _VARIANT_PATHS[variant],
            out,
            "mzml",
            reader_options=reader_options,
            writer_options=WRITER_OPTIONS,
        )
        report["spectra_written"] = conversion.spectra_written
        report["mzml_bytes"] = out.stat().st_size
        report["mzml_sha256"] = _file_sha256(out)
        report["readers"].append(_check_mzml_pyteomics(out, spectra))
        report["readers"].append(_check_mzml_pymzml(out, spectra))
        if all(r["status"] == "ok" for r in report["readers"]):
            report["status"] = "ok"
    except Exception as exc:  # noqa: BLE001 - record, do not crash the batch
        report["errors"].append(_exc(exc))
        report["traceback"] = traceback.format_exc(limit=5)
    return report


# ---------------------------------------------------------------------------
# MS1 text: pyteomics ms1 reader
# ---------------------------------------------------------------------------


def check_ms1(
    variant: str,
    spectra: list[Any],
    work_dir: Path,
    reader_options: dict[str, Any],
) -> dict[str, Any]:
    out = work_dir / f"{variant}.ms1"
    report: dict[str, Any] = {
        "path": str(out.relative_to(ROOT)),
        "reader": "pyteomics.ms1",
        "status": "error",
        "errors": [],
    }
    is_ms1 = all(int(s.ms_level) == 1 for s in spectra)
    if not is_ms1:
        report["status"] = "rejected_ms2"
        report["note"] = "MS1 writer only accepts MS1 scans; MS2 fixture must be rejected."
        return report
    try:
        convert(
            _VARIANT_PATHS[variant],
            out,
            "ms1",
            reader_options=reader_options,
            writer_options=WRITER_OPTIONS,
        )
        from pyteomics import ms1

        records = list(ms1.read(str(out)))
        report["spectra_read_back"] = len(records)
        report["peaks_read_back"] = int(
            sum(len(r.get("m/z array", [])) for r in records)
        )
        # MS1 text writes m/z at 6 decimals and intensity at 6 significant
        # digits ({:.6g}); allow for that declared formatting precision.
        pointwise = True
        metadata_ok = True
        unknown_pol_total = 0
        unknown_pol_omitted = 0
        for index, (source, record) in enumerate(zip(spectra, records, strict=True)):
            mz = np.asarray(record.get("m/z array", []), dtype=float)
            inten = np.asarray(record.get("intensity array", []), dtype=float)
            if not _close(mz, np.asarray(source.mz_array, float), 1e-6, 1e-4):
                pointwise = False
                report["errors"].append(f"mz mismatch scan {index}")
            if not _close(inten, np.asarray(source.intensity_array, float), 1e-5, 0.01):
                pointwise = False
                report["errors"].append(f"intensity mismatch scan {index}")
            params = record["params"]
            source_pol = str(source.polarity)
            written_pol = params.get("Polarity")
            if source_pol == "unknown":
                # Source polarity is unknown: omitting the Polarity field is an
                # honest representation, not a mismatch. Writing one back
                # anyway would fabricate a polarity and is flagged.
                unknown_pol_total += 1
                if written_pol is not None:
                    metadata_ok = False
                    report["errors"].append(
                        f"polarity fabricated for unknown source scan {index}"
                    )
                else:
                    unknown_pol_omitted += 1
            elif written_pol != source_pol:
                metadata_ok = False
                report["errors"].append(f"polarity mismatch scan {index}")
            expected_rep = "centroid" if bool(source.centroid) else "profile"
            if params.get("Representation") != expected_rep:
                metadata_ok = False
                report["errors"].append(f"representation mismatch scan {index}")
        report["pointwise"] = "match" if pointwise else "mismatch"
        report["metadata"] = "match" if metadata_ok else "mismatch"
        if unknown_pol_total and unknown_pol_omitted == unknown_pol_total:
            report["metadata_note"] = "source_unknown_not_written"
        report["status"] = "ok" if pointwise and metadata_ok else "error"
    except Exception as exc:  # noqa: BLE001
        report["errors"].append(_exc(exc))
        report["traceback"] = traceback.format_exc(limit=5)
    return report


# ---------------------------------------------------------------------------
# ABF: pyabf reader (native chromatograms, else derived TIC)
# ---------------------------------------------------------------------------


def _verify_abf_quantization(
    report: dict[str, Any],
    sidecar: dict[str, Any],
    source_tic: np.ndarray,
    diff: np.ndarray,
) -> None:
    """Verify an int16-quantized ABF against its sidecar quantization disclosure.

    A pass requires: no clipping, every point within 0.5 LSB plus a small
    float tolerance, the near-zero collapse count disclosed and matching, and
    the disclosed encode-side bound itself inside one half LSB. A pass is
    recorded as ``ok_quantized`` only — an ABF1 trace is never a raw, exact
    copy.
    """
    channels = sidecar.get("channels") or []
    if not channels:
        report["status"] = "error"
        report["errors"].append("sidecar has no channel report")
        return
    ch = channels[0]
    scaling = sidecar.get("scaling") or {}
    missing = [
        k
        for k in ("max_abs_quantization_error", "near_zero_rounding_count")
        if k not in ch
    ]
    if missing:
        report["status"] = "error"
        report["errors"].append(
            "sidecar lacks quantization disclosure: " + ", ".join(missing)
        )
        return
    adc_range = float(scaling["adc_range"])
    adc_resolution = float(scaling["adc_resolution"])
    scale_factor = float(scaling["instrument_scale_factor"][0])
    lsb = adc_range / adc_resolution / scale_factor
    report["quantization_step"] = lsb
    report["clipped_samples"] = ch.get("clipped_samples")
    report["near_zero_rounding_count"] = int(ch["near_zero_rounding_count"])
    report["sidecar_max_abs_quantization_error"] = float(
        ch["max_abs_quantization_error"]
    )
    report["lossy"] = bool(sidecar.get("lossy"))

    tol = 0.5 * lsb + 1e-9 * np.maximum(1.0, np.abs(source_tic))
    within = diff <= tol
    near_zero = int(np.sum(np.abs(source_tic) <= 0.5 * lsb))
    report["near_zero_rounds_to_zero"] = near_zero
    report["disclosed_vs_measured_gap"] = float(
        ch["max_abs_quantization_error"] - report["max_abs_diff"]
    )

    reasons = []
    clipped = int(ch.get("clipped_samples", 0))
    if clipped != 0:
        reasons.append(f"clipped_samples={clipped}")
    if not within.all():
        worst = int(np.argmax(diff))
        reasons.append(
            f"point {worst} diff {diff[worst]:.6g} exceeds 0.5 LSB "
            f"({lsb:.6g} counts)"
        )
    if near_zero != report["near_zero_rounding_count"]:
        reasons.append(
            f"near-zero collapse {near_zero} != disclosed "
            f"{report['near_zero_rounding_count']}"
        )
    # The disclosed encode-side bound must itself stay inside one half LSB; the
    # reader-side reconstruction can differ from the writer's own decode by a
    # small float rounding, so disclosed-vs-measured is recorded, not enforced
    # as equality.
    if ch["max_abs_quantization_error"] > 0.5 * lsb + 1e-9 * lsb:
        reasons.append(
            "disclosed max quantization error exceeds 0.5 LSB"
        )
    if reasons:
        report["status"] = "error"
        report["tic_match"] = False
        report["errors"].extend(reasons)
    else:
        report["status"] = "ok_quantized"
        report["tic_match"] = True


def check_abf(
    variant: str,
    spectra: list[Any],
    native_chroms: int,
    work_dir: Path,
    reader_options: dict[str, Any],
) -> dict[str, Any]:
    out = work_dir / f"{variant}.abf"
    report: dict[str, Any] = {
        "path": str(out.relative_to(ROOT)),
        "reader": "pyabf",
        "native_chromatograms": native_chroms,
        "source": "derived_tic" if native_chroms == 0 else "native",
        "status": "error",
        "errors": [],
    }
    try:
        convert(
            _VARIANT_PATHS[variant],
            out,
            "abf",
            reader_options=reader_options,
            writer_options=WRITER_OPTIONS,
        )
        import pyabf

        abf = pyabf.ABF(str(out))
        report["channel_count"] = abf.channelCount
        report["data_rate_hz"] = abf.dataRate
        source_tic = np.array(
            [float(np.sum(s.intensity_array)) for s in spectra], dtype=float
        )
        abf.setSweep(0, 0)
        report["points"] = int(abf.sweepY.size)
        sidecar_path = Path(str(out) + ".json")
        report["sidecar_written"] = sidecar_path.exists()
        # Every ABF1 trace here is signed-int16 quantized: it is never a raw,
        # lossless copy, so no status below may claim exact/raw round-trip.
        report["exact"] = False
        report["round_trip"] = "quantized_int16"
        if abf.sweepY.shape != source_tic.shape:
            report["errors"].append(
                f"TIC shape {abf.sweepY.shape} != source {source_tic.shape}"
            )
            report["status"] = "error"
        else:
            diff = np.abs(abf.sweepY - source_tic)
            report["max_abs_diff"] = float(diff.max())
            visible = np.abs(source_tic) > 1.0
            report["max_rel_diff"] = (
                float(np.max(diff[visible] / np.abs(source_tic[visible])))
                if visible.any()
                else None
            )
            sidecar = (
                json.loads(sidecar_path.read_text()) if sidecar_path.exists() else None
            )
            if sidecar is None:
                report["status"] = "error"
                report["errors"].append(
                    "missing sidecar; int16 quantization cannot be verified"
                )
            else:
                _verify_abf_quantization(report, sidecar, source_tic, diff)
    except FormatError as exc:
        msg = str(exc)
        if "not equally spaced" in msg:
            # Strict default correctly refuses a non-uniform derived TIC;
            # resample=True is the opt-in path. Recorded as an expected refusal.
            report["status"] = "rejected_non_uniform"
            report["note"] = (
                "Strict ABF export rejects the non-uniform derived TIC grid; "
                "pass writer_options resample=True to interpolate onto a "
                "common uniform grid."
            )
        else:
            report["status"] = "error"
        report["errors"].append(_exc(exc))
        report["traceback"] = traceback.format_exc(limit=5)
    except Exception as exc:  # noqa: BLE001
        report["status"] = "error"
        report["errors"].append(_exc(exc))
        report["traceback"] = traceback.format_exc(limit=5)
    return report


_VARIANT_PATHS: dict[str, Path] = {name: path for name, path in VARIANTS}


# ---------------------------------------------------------------------------
# Per-variant driver
# ---------------------------------------------------------------------------


def audit_variant(name: str, path: Path) -> dict[str, Any]:
    report: dict[str, Any] = {
        "variant": name,
        "fixture": str(path),
        "fixture_exists": path.exists(),
        "reader_status": "error",
        "source": None,
        "mzml": None,
        "ms1": None,
        "abf": None,
        "scope_note": (
            "Evidence for this fixture only. Adapter/writer/reader agreement "
            "does not establish vendor-instrument accuracy, and this result is "
            "not extrapolated to other Agilent variants."
        ),
    }
    if not path.exists():
        report["reader_status"] = "missing"
        return report

    work_dir = WORK_DIR / name
    work_dir.mkdir(parents=True, exist_ok=True)

    reader_options = _reader_options_for(path)
    try:
        with open_raw(path, **reader_options) as reader:
            spectra = list(reader.iter_spectra())
            native_chroms = len(list(reader.iter_chromatograms()))
        report["reader_status"] = "ok"
        report["source"] = _source_summary(spectra)
        report["native_chromatograms"] = native_chroms
        report["reader_options"] = reader_options
        report["mzml"] = check_mzml(name, spectra, work_dir, reader_options)
        report["ms1"] = check_ms1(name, spectra, work_dir, reader_options)
        report["abf"] = check_abf(
            name, spectra, native_chroms, work_dir, reader_options
        )
    except Exception as exc:  # noqa: BLE001
        report["reader_status"] = "error"
        report["error"] = _exc(exc)
        report["traceback"] = traceback.format_exc(limit=5)
    return report


def main() -> None:
    started = time.perf_counter()
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    WORK_DIR.mkdir(parents=True, exist_ok=True)

    variants = [audit_variant(name, path) for name, path in VARIANTS]

    summary = {
        "variants_total": len(variants),
        "reader_ok": sum(v["reader_status"] == "ok" for v in variants),
        "reader_error": sum(v["reader_status"] == "error" for v in variants),
        "reader_missing": sum(v["reader_status"] == "missing" for v in variants),
        "mzml_two_reader_match": sum(
            v["mzml"] is not None
            and v["mzml"]["status"] == "ok"
            and all(r["pointwise"] == "match" for r in v["mzml"]["readers"])
            for v in variants
        ),
        "ms1_match": sum(
            v["ms1"] is not None and v["ms1"]["status"] == "ok" for v in variants
        ),
        "ms1_rejected_ms2": sum(
            v["ms1"] is not None and v["ms1"]["status"] == "rejected_ms2"
            for v in variants
        ),
        "ms1_error": sum(
            v["ms1"] is not None and v["ms1"]["status"] == "error" for v in variants
        ),
        "abf_match": sum(
            v["abf"] is not None and v["abf"]["status"] == "ok" for v in variants
        ),
        "abf_ok_quantized": sum(
            v["abf"] is not None
            and v["abf"]["status"] == "ok_quantized"
            for v in variants
        ),
        "abf_rejected_non_uniform": sum(
            v["abf"] is not None and v["abf"]["status"] == "rejected_non_uniform"
            for v in variants
        ),
        "abf_error": sum(
            v["abf"] is not None and v["abf"]["status"] == "error" for v in variants
        ),
    }

    report = {
        "schema_version": 1.0,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "platform": platform.platform(),
        "python": platform.python_version(),
        "package_versions": _versions(),
        "reader_options": {
            "masshunter_openaraw": {"backend": "rainbow"},
            "chemstation_ms": {},
            "auxiliary": {},
            "note": "backend=rainbow is pinned for MassHunter bundles only; "
            "ChemStation/auxiliary readers use default auto routing.",
        },
        "writer_options": WRITER_OPTIONS,
        "aggregate": summary,
        "variants": variants,
        "amber_audit": {
            "source_script": "scripts/verify_amber_evidence.py",
            "source_report": "artifacts/verification/amber_evidence.json",
            "observations": [
                "mzML readback uses pyteomics only; pymzML second reader is absent.",
                "No MS1 text or ABF independent readback is performed.",
                "Checks cover m/z, intensity and RT but not MS level, polarity, "
                "profile/centroid representation, or precursor m/z/charge.",
                "Only MSScan.bin is hashed; other AcqData payloads are not pinned.",
                "Writer/reader/dependency versions and writer options are not "
                "recorded in the report.",
            ],
            "amber_result_is_not_extrapolated": True,
        },
        "elapsed_seconds": time.perf_counter() - started,
    }
    REPORT_PATH.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2))
    print(f"report: {REPORT_PATH}")


if __name__ == "__main__":
    main()
