#!/usr/bin/env python3
"""Verify ten user-supplied GC/MS .D bundles without modifying acquisitions.

Expected layout: ``1ppb-1.D``, ``1ppb-2.D``, ..., ``20ppb-2.D`` under one
sample root. Every bundle must contain ChemStation ``data.ms``, MassHunter
``AcqData/MSScan.bin``, ``MSPeak.bin``, ``MSScan.xsd`` and a vendor-exported
``tic_front.csv``. Representative low/high bundles are converted and read back
with independent parsers. The input is MS1-only; this is not an MS/MS test.

Example::

    PYTHONPATH=src python scripts/verify_gcms_user_samples.py \
      --sample-root /path/to/D --output-dir <scratch>/gcms-outputs \
      --report <scratch>/gcms-validation.json --source-head "$(git rev-parse HEAD)"
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import importlib.metadata
import json
import platform
import struct
import traceback
from pathlib import Path
from typing import Any, Iterable

import numpy as np
import pyabf
from pyteomics import mgf, ms1, mzml

import uniconvert
from uniconvert import open_raw
from uniconvert.exceptions import FormatError


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def read_spectra(sample: Path, reader: str | None) -> list[Any]:
    options = {} if reader is None else {"reader": reader}
    with uniconvert.open_raw(sample, **options) as handle:
        return list(handle.iter_spectra())


def vendor_tic(sample: Path) -> tuple[np.ndarray, np.ndarray]:
    rows: list[tuple[float, float]] = []
    with (sample / "tic_front.csv").open(newline="", encoding="utf-8-sig") as handle:
        for row in csv.reader(handle):
            try:
                rows.append((float(row[0]) * 60.0, float(row[1])))
            except (ValueError, IndexError):
                pass
    if not rows:
        raise ValueError(f"No vendor TIC points in {sample}")
    return np.asarray([row[0] for row in rows]), np.asarray([row[1] for row in rows])


def summary(spectra: list[Any], rt: np.ndarray, tic: np.ndarray) -> dict[str, Any]:
    source_rt = np.asarray([float(s.retention_time) for s in spectra])
    source_tic = np.asarray([float(np.sum(s.intensity_array)) for s in spectra])
    result: dict[str, Any] = {
        "spectra": len(spectra),
        "ms1": sum(int(s.ms_level) == 1 for s in spectra),
        "ms2": sum(int(s.ms_level) >= 2 for s in spectra),
        "peaks": sum(len(s.mz_array) for s in spectra),
        "vendor_points": len(tic),
        "source_original_rt_seconds": None if not spectra else [source_rt[0], source_rt[-1]],
        "vendor_rt_seconds": [float(rt[0]), float(rt[-1])],
        "vendor_tic_max": float(np.max(tic)),
    }
    if len(spectra) == len(tic):
        delta = source_tic - tic
        result.update(
            rt_max_abs_seconds=float(np.max(np.abs(source_rt - rt))),
            tic_max_abs=float(np.max(np.abs(delta))),
            tic_rmse=float(np.sqrt(np.mean(delta * delta))),
            tic_max_abs_over_vendor_max=float(np.max(np.abs(delta)) / np.max(tic)),
            tic_correlation=float(np.corrcoef(source_tic, tic)[0, 1]),
        )
    return result


def cross_backend(a: list[Any], b: list[Any]) -> dict[str, Any]:
    result: dict[str, Any] = {
        "spectrum_count_equal": len(a) == len(b),
        "shape_mismatches": 0,
        "rt_max_abs_seconds": 0.0,
        "mz_max_abs": 0.0,
        "intensity_max_abs": 0.0,
    }
    for left, right in zip(a, b, strict=False):
        result["rt_max_abs_seconds"] = max(
            result["rt_max_abs_seconds"], abs(float(left.retention_time - right.retention_time))
        )
        if left.mz_array.shape != right.mz_array.shape or left.intensity_array.shape != right.intensity_array.shape:
            result["shape_mismatches"] += 1
            continue
        result["mz_max_abs"] = max(
            result["mz_max_abs"], float(np.max(np.abs(left.mz_array - right.mz_array), initial=0.0))
        )
        result["intensity_max_abs"] = max(
            result["intensity_max_abs"],
            float(np.max(np.abs(left.intensity_array - right.intensity_array), initial=0.0)),
        )
    return result


def array_metrics(rows: Iterable[dict[str, Any]], source: list[Any]) -> dict[str, Any]:
    count = 0
    peaks = 0
    mz_delta = intensity_delta = 0.0
    for row, spectrum in zip(rows, source, strict=True):
        count += 1
        mz = np.asarray(row.get("m/z array", []))
        intensity = np.asarray(row.get("intensity array", []))
        assert mz.shape == spectrum.mz_array.shape
        assert intensity.shape == spectrum.intensity_array.shape
        peaks += len(mz)
        mz_delta = max(mz_delta, float(np.max(np.abs(mz - spectrum.mz_array), initial=0.0)))
        intensity_delta = max(
            intensity_delta,
            float(np.max(np.abs(intensity - spectrum.intensity_array), initial=0.0)),
        )
    return {"spectra": count, "peaks": peaks, "mz_max_abs": mz_delta, "intensity_max_abs": intensity_delta}


def read_msp(path: Path) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    reading_peaks = False
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line.startswith("Name: "):
            assert current is None
            current = {"params": {"title": line[6:]}, "m/z array": [], "intensity array": []}
            reading_peaks = False
        elif not line:
            if current is not None:
                current["m/z array"] = np.asarray(current["m/z array"])
                current["intensity array"] = np.asarray(current["intensity array"])
                entries.append(current)
                current = None
            reading_peaks = False
        elif current is not None and line.startswith("Num Peaks:"):
            current["params"]["num_peaks"] = int(line.split(":", 1)[1])
            reading_peaks = True
        elif current is not None and reading_peaks:
            left, right = line.split()[:2]
            current["m/z array"].append(float(left))
            current["intensity array"].append(float(right))
        elif current is not None and ": " in line:
            key, value = line.split(": ", 1)
            current["params"][key] = value
    assert current is None, "unterminated MSP entry"
    for entry in entries:
        assert len(entry["m/z array"]) == entry["params"]["num_peaks"]
    return entries


def csv_metrics(path: Path, source: list[Any]) -> dict[str, Any]:
    rows = 0
    mz_delta = intensity_delta = rt_delta = 0.0
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        for spectrum in source:
            if not len(spectrum.mz_array):
                continue
            for mz, intensity in zip(spectrum.mz_array, spectrum.intensity_array, strict=True):
                row = next(reader)
                rows += 1
                assert row["scan_id"] == spectrum.scan_id
                assert int(row["ms_level"]) == 1
                mz_delta = max(mz_delta, abs(float(row["mz"]) - float(mz)))
                intensity_delta = max(intensity_delta, abs(float(row["intensity"]) - float(intensity)))
                rt_delta = max(rt_delta, abs(float(row["retention_time_sec"]) - float(spectrum.retention_time)))
        try:
            extra = next(reader)
            raise AssertionError(f"extra CSV row: {extra}")
        except StopIteration:
            pass
    return {"peak_rows": rows, "mz_max_abs": mz_delta, "intensity_max_abs": intensity_delta, "rt_max_abs_seconds": rt_delta}


def convert_case(sample: Path, reader: str, output_dir: Path) -> dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    source = read_spectra(sample, reader)
    result: dict[str, Any] = {"reader": reader, "outputs": {}, "readback": {}}
    options = {"reader": reader}
    for fmt in ("mzml", "ms1", "mgf", "msp", "csv"):
        output = output_dir / f"{sample.stem}.{fmt}"
        uniconvert.convert(sample, output, fmt, reader_options=options, writer_options={"overwrite": True})
        result["outputs"][fmt] = {"bytes": output.stat().st_size, "sha256": sha256(output)}
        if fmt == "mzml":
            with mzml.read(str(output)) as handle:
                metrics = array_metrics(list(handle), source)
            assert metrics["mz_max_abs"] == metrics["intensity_max_abs"] == 0.0
        elif fmt == "ms1":
            with ms1.read(str(output)) as handle:
                metrics = array_metrics(list(handle), source)
        elif fmt == "mgf":
            with mgf.read(str(output)) as handle:
                metrics = array_metrics(list(handle), source)
        elif fmt == "msp":
            metrics = array_metrics(read_msp(output), source)
        else:
            metrics = csv_metrics(output, source)
        result["readback"][fmt] = metrics

    ms2_output = output_dir / f"{sample.stem}.ms2"
    try:
        uniconvert.convert(sample, ms2_output, "ms2", reader_options=options, writer_options={"overwrite": True})
    except FormatError as exc:
        result["ms2_rejection"] = {"rejected": True, "message": str(exc), "output_exists": ms2_output.exists()}
        assert not ms2_output.exists()
    else:
        raise AssertionError("MS1-only acquisition unexpectedly produced MS2")

    strict_abf = output_dir / f"{sample.stem}.strict.abf"
    try:
        uniconvert.convert(sample, strict_abf, "abf", reader_options=options, writer_options={"overwrite": True})
    except FormatError as exc:
        result["abf_strict_rejection"] = {"rejected": True, "message": str(exc), "output_exists": strict_abf.exists()}
        assert not strict_abf.exists()
    else:
        result["abf_strict_rejection"] = {"rejected": False, "note": "source TIC grid was accepted without resampling"}

    abf_path = output_dir / f"{sample.stem}.abf"
    uniconvert.convert(
        sample,
        abf_path,
        "abf",
        reader_options=options,
        writer_options={"overwrite": True, "resample": True, "num_points": len(source)},
    )
    sidecar_path = Path(str(abf_path) + ".json")
    sidecar = json.loads(sidecar_path.read_text())
    abf = pyabf.ABF(str(abf_path))
    abf.setSweep(0, channel=0)
    with open_raw(sample, reader=reader) as handle:
        native = list(handle.iter_chromatograms())
    if native:
        source_rt = np.asarray(native[0].times, dtype=np.float64)
        source_tic = np.asarray(native[0].intensities, dtype=np.float64)
        abf_input_source = "native footer TIC"
    else:
        source_rt = np.asarray([float(s.retention_time) for s in source])
        source_tic = np.asarray([float(np.sum(s.intensity_array)) for s in source])
        abf_input_source = "TIC derived from spectra"
    # pyabf 2.3.8 exposes dataRate/sweepX using an integer Hz rate. At this
    # GC/MS rate (~3.4459 Hz), sweepX is therefore rounded to 3 Hz. ABF1's
    # authoritative fADCSampleInterval is a float at header offset 122.
    with abf_path.open("rb") as handle:
        sample_interval_us = struct.unpack_from("<f", handle.read(126), 122)[0]
    header_dt = sample_interval_us * 1e-6 * abf.channelCount
    header_x = np.arange(len(abf.sweepY), dtype=np.float64) * header_dt
    expected = np.interp(header_x, source_rt - source_rt[0], source_tic)
    delta = abf.sweepY - expected
    pyabf_expected = np.interp(abf.sweepX, source_rt - source_rt[0], source_tic)
    max_abs = float(np.max(np.abs(delta)))
    correlation = float(np.corrcoef(abf.sweepY, expected)[0, 1])
    quantization_bound = float(sidecar["channels"][0]["max_abs_quantization_error"])
    result["abf_lossy_readback"] = {
        "format": "ABF1",
        "channels": abf.channelCount,
        "points": len(abf.sweepX),
        "input_source": abf_input_source,
        "header_sample_interval_us": sample_interval_us,
        "header_dt_seconds": header_dt,
        "pyabf_data_rate_hz": abf.dataRate,
        "pyabf_sweep_dt_seconds": float(abf.sweepX[1] - abf.sweepX[0]),
        "max_abs_interpolated_tic_error": max_abs,
        "rmse_interpolated_tic_error": float(np.sqrt(np.mean(delta * delta))),
        "correlation_to_interpolated_tic": correlation,
        "sidecar_max_abs_quantization_error": quantization_bound,
        "pyabf_rounded_sweepx_correlation_for_compatibility_note": float(
            np.corrcoef(abf.sweepY, pyabf_expected)[0, 1]
        ),
        "compatibility_note": "pyabf 2.3.8 sweepX rounds slow non-integer sample rates; use ABF1 fADCSampleInterval for exact timing",
        "bytes": abf_path.stat().st_size,
        "sha256": sha256(abf_path),
        "sidecar": sidecar,
    }
    assert abf.channelCount == 1 and len(abf.sweepX) == len(source)
    assert abs(header_dt - float(sidecar["target_grid"]["delta_t"])) < 1e-6
    assert correlation >= 0.99999
    assert max_abs <= max(10.0, 1.1 * quantization_bound)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sample-root", type=Path, required=True, help="Directory containing the ten .D bundles")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--source-head", required=True)
    args = parser.parse_args()
    samples = sorted(path for path in args.sample_root.glob("*.D") if path.is_dir())
    report: dict[str, Any] = {
        "status": "running",
        "source_head": args.source_head,
        "sample_root": str(args.sample_root.resolve()),
        "sample_count": len(samples),
        "platform": platform.platform(),
        "python": platform.python_version(),
        "package_module": str(Path(uniconvert.__file__).resolve()),
        "dependency_versions": {
            name: importlib.metadata.version(name)
            for name in ("numpy", "openaraw", "pyteomics", "psims", "pyabf")
        },
        "samples": {},
        "conversions": {},
        "scope": "user-supplied GC/MS MS1-only acquisitions; no claim of MS/MS coverage or arbitrary Agilent layout support",
    }
    args.output_dir.mkdir(parents=True, exist_ok=True)
    protected: dict[str, dict[str, str]] = {}
    try:
        assert len(samples) == 10, f"expected ten bundles, found {len(samples)}"
        for sample in samples:
            protected[sample.name] = {
                name: sha256(sample / name)
                for name in ("data.ms", "tic_front.csv", "AcqData/MSScan.bin", "AcqData/MSPeak.bin", "AcqData/MSScan.xsd")
            }
            rt, tic = vendor_tic(sample)
            chem = read_spectra(sample, "chemstation_ms")
            modern = read_spectra(sample, "masshunter_openaraw")
            chem_summary = summary(chem, rt, tic)
            modern_summary = summary(modern, rt, tic)
            cross = cross_backend(chem, modern)
            assert chem_summary["spectra"] == modern_summary["spectra"] == len(tic)
            assert chem_summary["ms1"] == modern_summary["ms1"] == len(tic)
            assert chem_summary["ms2"] == modern_summary["ms2"] == 0
            assert cross["shape_mismatches"] == 0
            for item in (chem_summary, modern_summary):
                assert item["rt_max_abs_seconds"] <= 0.001
                assert item["tic_correlation"] >= 0.999999
            report["samples"][sample.name] = {
                "chemstation_ms": chem_summary,
                "masshunter_openaraw": modern_summary,
                "cross_backend": cross,
            }
            print(json.dumps({"sample": sample.name, "chemstation": chem_summary, "openaraw": modern_summary, "cross": cross}))

        # Full format coverage on a low-concentration bundle through both readers,
        # and a high-concentration bundle through the more TIC-faithful reader.
        for sample_name, readers in {
            "1ppb-1.D": ("chemstation_ms", "masshunter_openaraw"),
            "20ppb-2.D": ("masshunter_openaraw",),
        }.items():
            sample = args.sample_root / sample_name
            for reader in readers:
                key = f"{sample_name}/{reader}"
                report["conversions"][key] = convert_case(sample, reader, args.output_dir / sample.stem / reader)
                print(json.dumps({"conversion": key, "status": "passed", "formats": list(report["conversions"][key]["outputs"])}))

        for sample in samples:
            after = {
                name: sha256(sample / name)
                for name in ("data.ms", "tic_front.csv", "AcqData/MSScan.bin", "AcqData/MSPeak.bin", "AcqData/MSScan.xsd")
            }
            assert after == protected[sample.name], f"source inputs changed: {sample.name}"
        report["source_hashes_before"] = protected
        report["source_unchanged"] = True
        report["status"] = "passed"
    except Exception as exc:
        report["status"] = "failed"
        report["error"] = {"type": type(exc).__name__, "message": str(exc), "traceback": traceback.format_exc()}
        raise
    finally:
        args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({"status": report["status"], "report": str(args.report)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
