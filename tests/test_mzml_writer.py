"""Tests for the streaming mzML writer.

The tests decode the base64 binary arrays themselves (base64 -> optional zlib
-> little-endian float) and validate the PSI-MS CV annotations, so they do
not depend on pymzML or pyOpenMS being installed. Coverage spans the four
output modes called out in the contract: in-memory binary stream, filesystem
path, empty acquisition, and a multi-spectrum run fed through a generator.
"""

from __future__ import annotations

import base64
import io
import re
import sys
import zlib
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import xml.etree.ElementTree as ET

SRC_DIR = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SRC_DIR))

from agilent_raw.exceptions import (  # noqa: E402
    FormatError,
    UnsupportedFormatError,
)
from agilent_raw.models import Spectrum  # noqa: E402
from agilent_raw.writers.mzml import write_mzml  # noqa: E402

NS = "{http://psi.hupo.org/ms/mzml}"


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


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


def _raw_spec(**overrides) -> SimpleNamespace:
    """Bypass the shared model validation to exercise the writer's own guards."""
    defaults = dict(
        scan_id="scan=1",
        index=0,
        retention_time=12.5,
        mz_array=np.array([100.0, 200.0, 300.0]),
        intensity_array=np.array([10.0, 500.0, 20.0]),
        ms_level=1,
        polarity="positive",
        centroid=True,
        precursor_mz=None,
        precursor_charge=None,
        metadata={},
    )
    defaults.update(overrides)
    return SimpleNamespace(**defaults)


def _parse(data: bytes | io.BytesIO) -> ET.Element:
    if isinstance(data, io.BytesIO):
        data.seek(0)
        data = data.read()
    return ET.fromstring(data)


def _cvmap(spectrum: ET.Element) -> dict[str, ET.Element]:
    return {
        cp.attrib["accession"]: cp.attrib
        for cp in spectrum.iter(f"{NS}cvParam")
    }


def _binary_arrays(spectrum: ET.Element) -> dict[str, str]:
    out: dict[str, str] = {}
    for block in spectrum.findall(f".//{NS}binaryDataArray"):
        acc = None
        for cp in block.findall(f"{NS}cvParam"):
            if cp.attrib["accession"] in ("MS:1000514", "MS:1000515"):
                acc = cp.attrib["accession"]
        text_el = block.find(f"{NS}binary")
        out[acc] = text_el.text or ""
    return out


def _decode(text: str, precision: int, compression: str) -> np.ndarray:
    raw = base64.b64decode(text or "")
    if compression == "zlib":
        raw = zlib.decompress(raw)
    dtype = "<f4" if precision == 32 else "<f8"
    return np.frombuffer(raw, dtype=dtype).astype(np.float64)


def _write(spectra, **kwargs) -> tuple[io.BytesIO, int]:
    buf = io.BytesIO()
    kwargs.setdefault("compression", "zlib")
    kwargs.setdefault("precision", 64)
    count = write_mzml(spectra, buf, **kwargs)
    return buf, count


def _check_arrays(
    spectrum: ET.Element,
    mz: np.ndarray,
    intensity: np.ndarray,
    *,
    precision: int = 64,
    compression: str = "zlib",
) -> None:
    arrays = _binary_arrays(spectrum)
    decoded_mz = _decode(arrays["MS:1000514"], precision, compression)
    decoded_int = _decode(arrays["MS:1000515"], precision, compression)
    np.testing.assert_allclose(decoded_mz, np.asarray(mz, dtype=np.float64))
    np.testing.assert_allclose(decoded_int, np.asarray(intensity, dtype=np.float64))


# ---------------------------------------------------------------------------
# header / document structure
# ---------------------------------------------------------------------------


def test_header_namespace_and_version():
    buf, _ = _write([_spec()])
    raw = buf.getvalue()
    root = _parse(raw)
    assert root.tag == f"{NS}mzML"
    assert root.attrib["version"] == "1.1.0"
    assert b'xmlns="http://psi.hupo.org/ms/mzml"' in raw


def test_header_software_instrument_and_data_processing():
    buf, _ = _write(
        [_spec()],
        metadata={"instrument": "Q-TOF", "acquisition_time": "2026-01-01 12:00:00"},
    )
    root = _parse(buf)

    software = root.find(f".//{NS}software")
    assert software is not None
    assert software.attrib["id"]
    assert software.attrib["version"]

    instrument = root.find(f".//{NS}instrumentConfiguration")
    assert instrument is not None
    instrument_cv = {
        cp.attrib["accession"]: cp.attrib
        for cp in instrument.findall(f"{NS}cvParam")
    }
    assert instrument_cv["MS:1000031"]["value"] == "Q-TOF"

    method = root.find(f".//{NS}processingMethod")
    assert method is not None
    assert method.attrib["softwareRef"] == software.attrib["id"]

    run = root.find(f"{NS}run")
    assert run.attrib["defaultInstrumentConfigurationRef"] == instrument.attrib["id"]


def test_start_time_stamp_normalized_to_xs_datetime():
    buf, _ = _write([_spec()], metadata={"acquisition_time": "2026-01-01 12:00:00"})
    run = _parse(buf).find(f"{NS}run")
    assert run.attrib["startTimeStamp"] == "2026-01-01T12:00:00"


# ---------------------------------------------------------------------------
# MS1 round trip
# ---------------------------------------------------------------------------


def test_ms1_roundtrip_zlib_64bit():
    mz = np.array([100.0, 200.0, 300.0])
    intensity = np.array([10.0, 500.0, 20.0])
    buf, count = _write([_spec(mz_array=mz, intensity_array=intensity)])
    root = _parse(buf)
    spectrum = root.find(f".//{NS}spectrum")

    assert count == 1
    assert spectrum.attrib["index"] == "0"
    assert spectrum.attrib["defaultArrayLength"] == "3"

    cv = _cvmap(spectrum)
    assert cv["MS:1000511"]["value"] == "1"
    assert "MS:1000579" in cv  # MS1 spectrum
    assert "MS:1000130" in cv  # positive scan
    assert "MS:1000127" in cv  # centroid spectrum

    scan_time = cv["MS:1000016"]
    assert float(scan_time["value"]) == pytest.approx(12.5)
    assert scan_time["unitAccession"] == "UO:0000010"
    assert scan_time["unitName"] == "second"

    assert float(cv["MS:1000285"]["value"]) == pytest.approx(530.0)
    assert float(cv["MS:1000504"]["value"]) == pytest.approx(200.0)
    assert float(cv["MS:1000505"]["value"]) == pytest.approx(500.0)

    _check_arrays(spectrum, mz, intensity, precision=64, compression="zlib")

    for block in spectrum.findall(f".//{NS}binaryDataArray"):
        block_cv = {cp.attrib["accession"] for cp in block.findall(f"{NS}cvParam")}
        assert "MS:1000574" in block_cv  # zlib compression
        assert "MS:1000523" in block_cv  # 64-bit float
        encoded = block.attrib["encodedLength"]
        binary = block.find(f"{NS}binary").text or ""
        assert int(encoded) == len(binary)


def test_no_compression_32bit():
    mz = np.array([100.0, 200.5, 300.25])
    intensity = np.array([10.0, 500.0, 20.0])
    buf, _ = _write(
        [_spec(mz_array=mz, intensity_array=intensity)],
        compression="none",
        precision=32,
    )
    spectrum = _parse(buf).find(f".//{NS}spectrum")

    _check_arrays(spectrum, mz, intensity, precision=32, compression="none")

    for block in spectrum.findall(f".//{NS}binaryDataArray"):
        block_cv = {cp.attrib["accession"] for cp in block.findall(f"{NS}cvParam")}
        assert "MS:1000576" in block_cv  # no compression
        assert "MS:1000521" in block_cv  # 32-bit float
        assert "MS:1000574" not in block_cv
        assert "MS:1000523" not in block_cv


# ---------------------------------------------------------------------------
# MS2 / precursor
# ---------------------------------------------------------------------------


def test_ms2_precursor_mz_charge_and_activation():
    buf, _ = _write(
        [
            _spec(
                ms_level=2,
                polarity="positive",
                precursor_mz=524.286,
                precursor_charge=2,
            )
        ]
    )
    spectrum = _parse(buf).find(f".//{NS}spectrum")
    cv = _cvmap(spectrum)

    assert cv["MS:1000511"]["value"] == "2"
    assert "MS:1000580" in cv  # MSn spectrum

    precursor = spectrum.find(f".//{NS}precursor")
    assert precursor is not None
    # activation is a required child of precursor in the mzML 1.1.0 schema
    activation = precursor.find(f"{NS}activation")
    assert activation is not None
    activation_cv = {
        cp.attrib["accession"] for cp in activation.findall(f"{NS}cvParam")
    }
    assert "MS:1000044" in activation_cv  # dissociation method
    assert b"<activation/>" not in buf.getvalue()  # non-empty activation

    selected = precursor.find(f".//{NS}selectedIon")
    selected_cv = {
        cp.attrib["accession"]: cp.attrib
        for cp in selected.findall(f"{NS}cvParam")
    }
    assert float(selected_cv["MS:1000744"]["value"]) == pytest.approx(524.286)
    assert selected_cv["MS:1000744"]["unitAccession"] == "MS:1000040"
    assert selected_cv["MS:1000041"]["value"] == "2"


def test_scan_carries_no_combination_term():
    buf, _ = _write([_spec()])
    scan = _parse(buf).find(f".//{NS}scan")
    cv = {cp.attrib["accession"] for cp in scan.findall(f"{NS}cvParam")}
    assert "MS:1000795" in cv  # no combination


def test_activation_carries_metadata_method_and_energy():
    spec = _spec(
        ms_level=2,
        precursor_mz=300.1,
        metadata={
            "precursor": {
                "activation": "MS:1000133",
                "collision_energies": [
                    {"value": 25.0, "unit": "eV"}
                ],
            }
        },
    )
    buf, _ = _write([spec])
    activation = _parse(buf).find(f".//{NS}activation")
    cv = {cp.attrib["accession"]: cp.attrib for cp in activation.findall(f"{NS}cvParam")}
    assert "MS:1000044" in cv  # dissociation method
    assert "MS:1000133" in cv  # collision-induced dissociation
    assert cv["MS:1000133"]["name"] == "collision-induced dissociation"
    assert "MS:1000045" in cv  # collision energy
    assert float(cv["MS:1000045"]["value"]) == pytest.approx(25.0)
    assert cv["MS:1000045"]["unitAccession"] == "UO:0000266"
    assert cv["MS:1000045"]["unitName"] == "electronvolt"
    assert b"<activation/>" not in buf.getvalue()


def test_ms2_without_charge_omits_charge_term():
    buf, _ = _write([_spec(ms_level=2, precursor_mz=300.1)])
    selected = _parse(buf).find(f".//{NS}selectedIon")
    selected_cv = {cp.attrib["accession"] for cp in selected.findall(f"{NS}cvParam")}
    assert "MS:1000744" in selected_cv
    assert "MS:1000041" not in selected_cv


def test_ms2_parent_scan_id_becomes_precursor_spectrum_ref():
    parent = _spec(scan_id="scanId=100", index=0)
    child = _spec(
        scan_id="scanId=200", index=1, ms_level=2, precursor_mz=300.1,
        precursor_charge=3, parent_scan_id="scanId=100",
    )
    buf, _ = _write([parent, child])
    precursor = _parse(buf).find(f".//{NS}precursor")
    assert precursor.attrib["spectrumRef"] == "scanId=100"


def test_ms1_does_not_emit_precursor_list():
    buf, _ = _write([_spec(precursor_mz=150.0)])
    spectrum = _parse(buf).find(f".//{NS}spectrum")
    assert spectrum.find(f"{NS}precursorList") is None


# ---------------------------------------------------------------------------
# polarity / scan mode
# ---------------------------------------------------------------------------


def test_negative_polarity_and_profile_spectrum():
    buf, _ = _write([_spec(polarity="negative", centroid=False)])
    cv = _cvmap(_parse(buf).find(f".//{NS}spectrum"))
    assert "MS:1000129" in cv  # negative scan
    assert "MS:1000128" in cv  # profile spectrum
    assert "MS:1000130" not in cv
    assert "MS:1000127" not in cv


def test_unknown_polarity_is_omitted():
    buf, _ = _write([_spec(polarity="unknown")])
    cv = _cvmap(_parse(buf).find(f".//{NS}spectrum"))
    assert "MS:1000130" not in cv
    assert "MS:1000129" not in cv


# ---------------------------------------------------------------------------
# empty spectrum / metadata overrides
# ---------------------------------------------------------------------------


def test_empty_spectrum_omits_binary_arrays():
    buf, count = _write(
        [_spec(mz_array=[], intensity_array=[], retention_time=None)]
    )
    spectrum = _parse(buf).find(f".//{NS}spectrum")

    assert count == 1
    assert spectrum.attrib["defaultArrayLength"] == "0"
    cv = _cvmap(spectrum)
    assert "MS:1000504" not in cv
    assert "MS:1000505" not in cv

    # An empty spectrum carries no binary arrays; the list is omitted rather
    # than emitting two empty arrays.
    assert spectrum.find(f"{NS}binaryDataArrayList") is None
    assert _binary_arrays(spectrum) == {}


def test_empty_spectrum_keeps_reported_tic_from_metadata():
    buf, _ = _write(
        [
            _spec(
                mz_array=[],
                intensity_array=[],
                metadata={"tic": 42.5},
            )
        ]
    )
    cv = _cvmap(_parse(buf).find(f".//{NS}spectrum"))
    assert float(cv["MS:1000285"]["value"]) == pytest.approx(42.5)


def test_metadata_tic_and_base_peak_override():
    buf, _ = _write(
        [
            _spec(
                metadata={
                    "tic": 999.0,
                    "base_peak_mz": 777.7,
                    "base_peak_intensity": 1234.0,
                }
            )
        ]
    )
    cv = _cvmap(_parse(buf).find(f".//{NS}spectrum"))
    assert float(cv["MS:1000285"]["value"]) == pytest.approx(999.0)
    assert float(cv["MS:1000504"]["value"]) == pytest.approx(777.7)
    assert float(cv["MS:1000505"]["value"]) == pytest.approx(1234.0)


# ---------------------------------------------------------------------------
# errors
# ---------------------------------------------------------------------------


def test_array_length_mismatch_raises_format_error():
    spec = _raw_spec(
        mz_array=np.array([1.0, 2.0, 3.0]),
        intensity_array=np.array([1.0, 2.0]),
    )
    with pytest.raises(FormatError):
        write_mzml([spec], io.BytesIO())


def test_non_one_dimensional_array_raises_format_error():
    spec = _raw_spec(mz_array=np.array([[1.0, 2.0], [3.0, 4.0]]))
    with pytest.raises(FormatError):
        write_mzml([spec], io.BytesIO())


def test_invalid_compression_raises():
    with pytest.raises(UnsupportedFormatError):
        write_mzml([_spec()], io.BytesIO(), compression="gz")


def test_invalid_precision_raises():
    with pytest.raises(UnsupportedFormatError):
        write_mzml([_spec()], io.BytesIO(), precision=16)


def test_rejects_non_numeric_array_elements():
    spec = _raw_spec(mz_array=np.array(["abc", 2.0]))
    with pytest.raises(FormatError):
        write_mzml([spec], io.BytesIO())


def test_rejects_non_numeric_scalar_fields():
    bad = [
        _raw_spec(ms_level=2, precursor_mz="abc"),
        _raw_spec(ms_level=2, precursor_mz=300.1, precursor_charge="x"),
        _raw_spec(retention_time="abc"),
        _raw_spec(ms_level=2, precursor_mz=300.1, precursor_charge=2.5),
        _raw_spec(ms_level=2, precursor_mz=-1.0),
        _raw_spec(metadata={"tic": "high"}),
    ]
    for spec in bad:
        with pytest.raises(FormatError):
            write_mzml([spec], io.BytesIO())


def test_empty_ms2_record_is_independently_parsable():
    buf, count = _write(
        [
            _spec(
                ms_level=2,
                precursor_mz=300.1,
                precursor_charge=2,
                mz_array=[],
                intensity_array=[],
            )
        ]
    )
    assert count == 1
    root = _parse(buf)
    precursor = root.find(f".//{NS}precursor")
    assert precursor is not None
    activation = precursor.find(f"{NS}activation")
    assert activation is not None
    assert b"<activation/>" not in buf.getvalue()
    assert root.find(f".//{NS}binaryDataArrayList") is None


def test_rejects_non_finite_and_negative_values_on_raw_record():
    cases = [
        {"mz_array": np.array([np.nan, 2.0]),
         "intensity_array": np.array([1.0, 2.0])},
        {"mz_array": np.array([np.inf, 2.0]),
         "intensity_array": np.array([1.0, 2.0])},
        {"mz_array": np.array([-1.0, 2.0]),
         "intensity_array": np.array([1.0, 2.0])},
        {"mz_array": np.array([1.0, 2.0]),
         "intensity_array": np.array([np.nan, 2.0])},
        {"mz_array": np.array([1.0, 2.0]),
         "intensity_array": np.array([-np.inf, 2.0])},
    ]
    for overrides in cases:
        spec = _raw_spec(**overrides)
        with pytest.raises(FormatError):
            write_mzml([spec], io.BytesIO())


# ---------------------------------------------------------------------------
# output modes: stream ownership, path, empty run, generator, non-seekable
# ---------------------------------------------------------------------------


def test_caller_owned_stream_is_not_closed():
    buf = io.BytesIO()
    write_mzml([_spec()], buf)
    assert not buf.closed
    buf.seek(0)
    assert buf.read().startswith(b"<?xml")


def test_path_output_writes_file_and_roundtrips(tmp_path):
    out_path = tmp_path / "sample.mzML"
    mz = np.array([100.0, 200.0])
    intensity = np.array([7.0, 8.0])
    count = write_mzml(
        [_spec(mz_array=mz, intensity_array=intensity, index=0)], out_path
    )
    assert count == 1
    assert out_path.exists()

    root = ET.fromstring(out_path.read_bytes())
    spectrum = root.find(f".//{NS}spectrum")
    _check_arrays(spectrum, mz, intensity)


def test_empty_iterable_writes_valid_shell_document():
    buf, count = _write([])
    root = _parse(buf)
    assert count == 0
    spectrum_list = root.find(f".//{NS}spectrumList")
    assert spectrum_list is not None
    assert int(spectrum_list.attrib["count"]) == 0
    assert list(spectrum_list) == []


def test_multi_spectrum_count_is_patched_to_final_value():
    specs = [
        _spec(index=0, scan_id="scan=1"),
        _spec(index=1, scan_id="scan=2", mz_array=[150.0, 250.0],
              intensity_array=[7.0, 8.0], ms_level=2, precursor_mz=300.1),
        _spec(index=2, scan_id="scan=3", mz_array=[400.0], intensity_array=[9.0]),
    ]
    buf, count = _write(specs)
    root = _parse(buf)
    spectra = root.findall(f".//{NS}spectrum")
    assert count == 3
    assert len(spectra) == 3

    spectrum_list = root.find(f"{NS}run/{NS}spectrumList")
    assert int(spectrum_list.attrib["count"]) == 3

    for expected, spectrum in zip(specs, spectra):
        _check_arrays(
            spectrum, expected.mz_array, expected.intensity_array
        )


def test_generator_input_is_consumed_one_at_a_time():
    specs = [_spec(index=0), _spec(index=1, scan_id="scan=2")]

    def generator():
        yield from specs

    buf, count = _write(generator())
    root = _parse(buf)
    assert count == 2
    assert len(root.findall(f".//{NS}spectrum")) == 2


class _NonSeekableStream:
    """Minimal binary stream that deliberately refuses seek/tell."""

    def __init__(self) -> None:
        self._buf = io.BytesIO()
        self.closed = False

    def write(self, data: bytes) -> int:
        return self._buf.write(data)

    def flush(self) -> None:
        self._buf.flush()

    def seekable(self) -> bool:
        return False

    def getvalue(self) -> bytes:
        return self._buf.getvalue()


def test_non_seekable_stream_count_is_patched_and_stream_not_closed():
    stream = _NonSeekableStream()
    count = write_mzml([_spec(), _spec(index=1, scan_id="scan=2")], stream)
    assert count == 2
    assert not stream.closed
    raw = stream.getvalue()
    # The count placeholder is filled in even though the sink cannot seek.
    assert b'count="000000000002"' in raw
    root = _parse(raw)
    assert len(root.findall(f".//{NS}spectrum")) == 2
    spectrum_list = root.find(f"{NS}run/{NS}spectrumList")
    assert int(spectrum_list.attrib["count"]) == 2


def test_spectrum_list_tag_intact_after_count_patch():
    buf, _ = _write([_spec(), _spec(index=1), _spec(index=2)])
    raw = buf.getvalue()
    match = re.search(
        rb'<spectrumList count="(\d+)" defaultDataProcessingRef="dp1">', raw
    )
    assert match is not None, "count patch must not corrupt the list tag"
    assert int(match.group(1)) == 3


# ---------------------------------------------------------------------------
# XML escaping
# ---------------------------------------------------------------------------


def test_xml_special_characters_in_scan_id_are_escaped():
    weird_id = 'scan=<a>&"x'
    buf, _ = _write([_spec(scan_id=weird_id)])
    root = _parse(buf)  # raises if the document is not well formed
    spectrum = root.find(f".//{NS}spectrum")
    assert spectrum.attrib["id"] == weird_id


def test_source_file_name_is_escaped(tmp_path):
    weird_source = tmp_path / "a&b<c>.d"
    weird_source.mkdir()
    buf = io.BytesIO()
    write_mzml([_spec()], buf, source=weird_source)
    source_file = _parse(buf).find(f".//{NS}sourceFile")
    assert source_file.attrib["name"] == "a&b<c>.d"
