"""Regression guard for portable mzML ``sourceFile`` provenance.

The mzML ``sourceFileList/sourceFile`` entry must identify the source bundle
by name while keeping its directory a stable relative URI. It must not embed
an absolute checkout/home path: the same input exported from two clones at
different roots has to produce byte-identical documents, and the scientific
payload (m/z, intensity, retention time) must be unchanged.

This suite exercises the writer directly with synthetic spectra; it does not
decode a checked-in vendor fixture and does not depend on pymzML/pyteomics.
"""
from __future__ import annotations

import base64
import io
import sys
import zlib
from pathlib import Path

import numpy as np
import xml.etree.ElementTree as ET

SRC_DIR = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SRC_DIR))

from agilent_raw.models import Spectrum  # noqa: E402
from agilent_raw.writers.mzml import write_mzml  # noqa: E402

NS = "{http://psi.hupo.org/ms/mzml}"


def _spec(**overrides) -> Spectrum:
    defaults = dict(
        scan_id="scan=1",
        index=0,
        retention_time=12.5,
        mz_array=[100.0, 200.0, 300.0],
        intensity_array=[10.0, 500.0, 20.0],
        ms_level=1,
        polarity="positive",
        centroid=True,
        precursor_mz=None,
        precursor_charge=None,
        metadata={},
    )
    defaults.update(overrides)
    return Spectrum(**defaults)


def _write(source: object, spectra=None) -> bytes:
    buf = io.BytesIO()
    write_mzml(spectra or [_spec()], buf, source=source, compression="zlib", precision=64)
    return buf.getvalue()


def _source_file(raw: bytes) -> ET.Element:
    root = ET.fromstring(raw)
    source = root.find(f".//{NS}sourceFile")
    assert source is not None, "sourceFileList entry missing"
    return source


def _decode_arrays(raw: bytes) -> tuple[np.ndarray, np.ndarray]:
    root = ET.fromstring(raw)
    block = root.find(f".//{NS}binaryDataArray")
    blocks = root.findall(f".//{NS}binaryDataArray")
    arrays: dict[str, str] = {}
    for blk in blocks:
        acc = None
        for cp in blk.findall(f"{NS}cvParam"):
            if cp.attrib["accession"] in ("MS:1000514", "MS:1000515"):
                acc = cp.attrib["accession"]
        arrays[acc] = blk.find(f"{NS}binary").text or ""
    mz = np.frombuffer(
        zlib.decompress(base64.b64decode(arrays["MS:1000514"]))
    ).astype(np.float64)
    intensity = np.frombuffer(
        zlib.decompress(base64.b64decode(arrays["MS:1000515"]))
    ).astype(np.float64)
    return mz, intensity


def test_source_name_is_preserved_for_absolute_source() -> None:
    raw = _write(Path("/home/operator/checkout-a/tests/fixtures/amber.D"))
    source = _source_file(raw)
    assert source.attrib["name"] == "amber.D"
    # Absolute source is reduced to the neutral relative URI.
    assert source.attrib["location"] == "./"


def test_location_never_embeds_home_or_clone_root() -> None:
    for root in ("/home/operator/checkout-a/repo", "/var/lib/build/clone-b"):
        raw = _write(Path(root) / "tests/fixtures/amber.D")
        source = _source_file(raw)
        assert "/home/" not in source.attrib["location"]
        assert "/var/" not in source.attrib["location"]
        assert not Path(source.attrib["location"]).is_absolute()


def test_two_clone_roots_export_byte_identical() -> None:
    spectra = [
        _spec(index=0),
        _spec(index=1, scan_id="scan=2", mz_array=[150.0, 250.0],
              intensity_array=[7.0, 8.0], ms_level=2, precursor_mz=300.1),
        _spec(index=2, scan_id="scan=3", mz_array=[400.0], intensity_array=[9.0]),
    ]
    clone_a = Path("/home/operator/checkout-a/tests/fixtures/amber.D")
    clone_b = Path("/var/lib/build/clone-b/tests/fixtures/amber.D")

    raw_a = _write(clone_a, spectra)
    raw_b = _write(clone_b, spectra)

    assert raw_a == raw_b
    source_a, source_b = _source_file(raw_a), _source_file(raw_b)
    assert source_a.attrib["name"] == source_b.attrib["name"] == "amber.D"
    assert source_a.attrib["location"] == source_b.attrib["location"] == "./"


def test_relative_source_keeps_relative_parent() -> None:
    raw = _write(Path("tests/fixtures/amber.D"))
    source = _source_file(raw)
    assert source.attrib["name"] == "amber.D"
    assert source.attrib["location"] == "tests/fixtures"
    assert not Path(source.attrib["location"]).is_absolute()


def test_bare_filename_source_uses_dot_location() -> None:
    raw = _write("amber.D")
    source = _source_file(raw)
    assert source.attrib["name"] == "amber.D"
    assert source.attrib["location"] == "./"


def test_payload_unchanged_across_clone_roots() -> None:
    mz_in = np.array([100.0, 200.0, 300.0])
    intensity_in = np.array([10.0, 500.0, 20.0])
    spectra = [_spec(mz_array=mz_in, intensity_array=intensity_in)]

    raw_a = _write(Path("/home/operator/checkout-a/amber.D"), spectra)
    raw_b = _write(Path("/var/lib/build/clone-b/amber.D"), spectra)

    mz_a, int_a = _decode_arrays(raw_a)
    mz_b, int_b = _decode_arrays(raw_b)
    np.testing.assert_allclose(mz_a, mz_in)
    np.testing.assert_allclose(int_a, intensity_in)
    np.testing.assert_array_equal(mz_a, mz_b)
    np.testing.assert_array_equal(int_a, int_b)
