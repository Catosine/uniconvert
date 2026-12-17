#!/usr/bin/env python3
"""Reproducible evidence for the public amber.D fixture.

Checks three different things:
1. The fixture's MSScan.bin is byte-identical to the recorded upstream fixture.
2. agilent-raw's adapter returns exactly the arrays produced by direct rainbow-api.
3. An independent pyteomics mzML reader returns exactly the same arrays after
   agilent-raw conversion. This validates conversion fidelity, not the truth of
   the vendor measurement itself.

Run from the repository root:
    python scripts/verify_amber_evidence.py
"""
from __future__ import annotations

import hashlib
import json
import math
import platform
import struct
import sys
import time
from pathlib import Path

import numpy as np
import rainbow as rb
from pyteomics import mzml as independent_mzml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from agilent_raw import open_raw  # noqa: E402
from agilent_raw.convert import convert  # noqa: E402

FIXTURE = ROOT / "tests" / "fixtures" / "amber.D"
OUTPUT_DIR = ROOT / "artifacts" / "verification"
MZML_PATH = OUTPUT_DIR / "amber.mzML"
REPORT_PATH = OUTPUT_DIR / "amber_evidence.json"
UPSTREAM_MSSCAN_SHA256 = "f60c1647469b64fb5f241fa4ae69002f8d9476f8b2751a803054e542df100859"


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def update_array_digest(digest: "hashlib._Hash", spectrum) -> None:
    digest.update(struct.pack("<Q", spectrum.index))
    digest.update(struct.pack("<d", float(spectrum.retention_time)))
    for array in (spectrum.mz_array, spectrum.intensity_array):
        values = np.ascontiguousarray(array, dtype="<f8")
        digest.update(struct.pack("<Q", values.size))
        digest.update(values.tobytes())


def main() -> None:
    started = time.perf_counter()
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    msscan = FIXTURE / "AcqData" / "MSScan.bin"
    fixture_hash = file_sha256(msscan)
    if fixture_hash != UPSTREAM_MSSCAN_SHA256:
        raise AssertionError("Fixture MSScan.bin differs from the recorded upstream hash")

    direct = rb.read(str(FIXTURE), hrms=True, centroid=True).get_file("MSProfile.bin")
    with open_raw(FIXTURE, backend="rainbow") as reader:
        spectra = list(reader.iter_spectra())

    if len(spectra) != len(direct.xlabels):
        raise AssertionError("Adapter/direct scan counts differ")

    source_digest = hashlib.sha256()
    for index, spectrum in enumerate(spectra):
        expected_mz, expected_intensity = direct.scan(index)
        if not np.array_equal(spectrum.mz_array, expected_mz):
            raise AssertionError(f"Adapter changed m/z values in scan {index}")
        if not np.array_equal(spectrum.intensity_array, expected_intensity):
            raise AssertionError(f"Adapter changed intensities in scan {index}")
        expected_rt = float(direct.xlabels[index]) * 60.0
        if not math.isclose(spectrum.retention_time, expected_rt, rel_tol=0.0, abs_tol=1e-12):
            raise AssertionError(f"Adapter changed retention time in scan {index}")
        update_array_digest(source_digest, spectrum)

    conversion = convert(
        FIXTURE,
        MZML_PATH,
        "mzml",
        reader_options={"backend": "rainbow"},
        writer_options={"overwrite": True},
    )

    converted_digest = hashlib.sha256()
    converted_count = 0
    converted_peaks = 0
    with independent_mzml.read(str(MZML_PATH)) as records:
        for index, (expected, record) in enumerate(zip(spectra, records, strict=True)):
            mz = np.asarray(record["m/z array"])
            intensity = np.asarray(record["intensity array"])
            if not np.array_equal(mz, expected.mz_array):
                raise AssertionError(f"Independent mzML readback changed m/z in scan {index}")
            if not np.array_equal(intensity, expected.intensity_array):
                raise AssertionError(f"Independent mzML readback changed intensity in scan {index}")
            rt = float(record["scanList"]["scan"][0]["scan start time"])
            if not math.isclose(rt, expected.retention_time, rel_tol=0.0, abs_tol=1e-9):
                raise AssertionError(f"Independent mzML readback changed RT in scan {index}")
            expected.retention_time = rt
            update_array_digest(converted_digest, expected)
            converted_count += 1
            converted_peaks += int(mz.size)

    if source_digest.digest() != converted_digest.digest():
        raise AssertionError("Scientific payload digest differs after mzML roundtrip")

    report = {
        "all_checks_passed": True,
        "platform": platform.platform(),
        "python": platform.python_version(),
        "fixture": str(FIXTURE.relative_to(ROOT)),
        "fixture_source": "https://github.com/evanyeyeye/rainbow/tree/main/tests/inputs/amber.D",
        "msscan_sha256": fixture_hash,
        "scan_count": len(spectra),
        "peak_count": sum(int(s.mz_array.size) for s in spectra),
        "adapter_equals_direct_rainbow_for_every_point": True,
        "independent_mzml_reader": "pyteomics",
        "mzml_roundtrip_equals_source_for_every_point": True,
        "scientific_payload_sha256": source_digest.hexdigest(),
        "mzml_path": str(MZML_PATH.relative_to(ROOT)),
        "mzml_sha256": file_sha256(MZML_PATH),
        "mzml_bytes": MZML_PATH.stat().st_size,
        "mzml_spectra_written": conversion.spectra_written,
        "mzml_spectra_read_back": converted_count,
        "mzml_peaks_read_back": converted_peaks,
        "elapsed_seconds": time.perf_counter() - started,
        "scope_note": (
            "These checks prove fixture identity, adapter transparency, and lossless "
            "mzML conversion. Vendor-instrument accuracy is assessed separately using "
            "upstream Agilent BioConfirm ground-truth tests; this script alone does not "
            "prove scientific correctness for every Agilent variant."
        ),
    }
    REPORT_PATH.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
