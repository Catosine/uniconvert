"""Opt-in real Q-TOF MS/MS regression using PRIDE PXD030293 and its MGF export."""
from __future__ import annotations

import hashlib
import os
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import uniconvert  # noqa: E402

pyteomics = pytest.importorskip("pyteomics")
from pyteomics import mgf, ms1, ms2, mzml  # noqa: E402


def _sample() -> tuple[Path, Path]:
    override = os.environ.get("AGILENT_RAW_SAMPLE_PXD030293")
    if override:
        raw = Path(override)
    else:
        env_root = os.environ.get("AGILENT_RAW_SAMPLE_ROOT")
        if not env_root:
            pytest.skip("opt-in PXD030293 raw .d and PRIDE MGF are not both present")
        raw = Path(env_root) / "PXD030293" / "180814-Sample19.d"
    reference = raw.with_suffix(".mgf")
    if not raw.is_dir() or not reference.is_file():
        pytest.skip("opt-in PXD030293 raw .d and PRIDE MGF are not both present")
    return raw, reference


@pytest.mark.real
def test_real_qtof_msms_matches_pride_and_exports(tmp_path: Path) -> None:
    raw_path, reference_path = _sample()
    assert hashlib.md5(reference_path.read_bytes()).hexdigest() == (
        "2a9c63688012437ccccf66ec955588a2"
    )
    with uniconvert.open_raw(raw_path) as reader:
        source = list(reader.iter_spectra())
    source_ms1 = [spectrum for spectrum in source if spectrum.ms_level == 1]
    source_ms2 = [spectrum for spectrum in source if spectrum.ms_level == 2]
    assert (len(source), len(source_ms1), len(source_ms2)) == (4616, 4116, 500)
    assert sum(len(spectrum.mz_array) for spectrum in source) == 58753
    assert sum(len(spectrum.mz_array) for spectrum in source_ms2) == 40250
    residuals = [
        float(spectrum.collision_energy)
        - (3.6 * float(spectrum.isolation_target_mz) / 100.0 - 4.8)
        for spectrum in source_ms2
    ]
    assert max(abs(value) for value in residuals) <= 0.005000001
    assert all(spectrum.collision_energy_unit == "V" for spectrum in source_ms2)

    with mgf.read(str(reference_path)) as handle:
        reference = list(handle)
    assert len(reference) == len(source_ms2)
    raw_by_id = {spectrum.scan_id: spectrum for spectrum in source_ms2}
    source_by_id = {spectrum.scan_id: spectrum for spectrum in source}
    assert raw_by_id.keys() == {row["params"]["title"] for row in reference}
    for row in reference:
        spectrum = raw_by_id[row["params"]["title"]]
        assert spectrum.precursor_charge == int(row["params"]["charge"][0])
        parent = source_by_id[spectrum.parent_scan_id]
        assert parent.ms_level == 1
        assert parent.index < spectrum.index
        assert spectrum.metadata["parent_scan_number"] == parent.metadata["scan_number"]
        np.testing.assert_allclose(
            row["m/z array"], spectrum.mz_array, rtol=0.0, atol=1e-6
        )
        np.testing.assert_allclose(
            row["intensity array"], spectrum.intensity_array, rtol=0.0, atol=1e-8
        )
        assert float(row["params"]["rtinseconds"]) == pytest.approx(
            spectrum.retention_time, abs=1e-6
        )

    mzml_path = tmp_path / "real.mzML"
    uniconvert.convert(raw_path, mzml_path, "mzml")
    with mzml.read(str(mzml_path)) as handle:
        mzml_rows = list(handle)
    assert len(mzml_rows) == len(source)
    validated_volt_ce = 0
    target_only_windows = 0
    for row, spectrum in zip(mzml_rows, source, strict=True):
        np.testing.assert_array_equal(row.get("m/z array", []), spectrum.mz_array)
        np.testing.assert_array_equal(row.get("intensity array", []), spectrum.intensity_array)
        if spectrum.ms_level != 2:
            continue
        precursor = row["precursorList"]["precursor"][0]
        selected = precursor["selectedIonList"]["selectedIon"][0]
        assert precursor["spectrumRef"] == spectrum.parent_scan_id
        assert selected["charge state"] == spectrum.precursor_charge
        assert spectrum.activation_method is None
        assert spectrum.isolation_width is None
        window = precursor["isolationWindow"]
        assert window["isolation window target m/z"] == spectrum.isolation_target_mz
        assert "isolation window lower offset" not in window
        assert "isolation window upper offset" not in window
        target_only_windows += 1
        activation = precursor["activation"]
        assert activation["source collision energy"] == spectrum.collision_energy
        assert activation["source collision energy unit"] == "V"
        assert "collision energy" not in activation
        assert spectrum.metadata["collision_energy_unit_evidence"] == (
            "AcqMethod.xml ramp formula; per-spectrum target/energy match"
        )
        validated_volt_ce += 1
    assert target_only_windows == validated_volt_ce == 500

    for fmt, module, expected in ((("ms1"), ms1, source_ms1), (("ms2"), ms2, source_ms2)):
        output = tmp_path / f"real.{fmt}"
        result = uniconvert.convert(raw_path, output, fmt)
        assert result.spectra_written == len(expected)
        with module.read(str(output)) as handle:
            rows = list(handle)
        assert len(rows) == len(expected)
        assert sum(len(row.get("m/z array", [])) for row in rows) == sum(
            len(spectrum.mz_array) for spectrum in expected
        )

    mgf_path = tmp_path / "real.mgf"
    uniconvert.convert(raw_path, mgf_path, "mgf")
    with mgf.read(str(mgf_path)) as handle:
        mgf_rows = list(handle)
    assert len(mgf_rows) == len(source)
    assert sum(int(row["params"]["mslevel"]) == 2 for row in mgf_rows) == 500


@pytest.mark.real
def test_real_qtof_rainbow_normalized_layout_matches_openaraw(tmp_path: Path) -> None:
    """The absent optional XSD field is normalized without changing raw data."""
    raw_path, _ = _sample()
    pytest.importorskip("rainbow")
    protected = [raw_path / "AcqData" / name for name in ("MSScan.xsd", "MSScan.bin")]
    hashes_before = [hashlib.sha256(path.read_bytes()).hexdigest() for path in protected]

    with uniconvert.open_raw(raw_path) as reader:
        expected = list(reader.iter_spectra())
    with uniconvert.open_raw(raw_path, backend="rainbow") as reader:
        actual = list(reader.iter_spectra())
        assert reader.metadata.extra["msscan_xsd_normalization"] == (
            "temporary XSD omits NumOfActualsPerScan; original acquisition is unchanged"
        )

    assert len(actual) == len(expected) == 4616
    actual_by_id = {spectrum.scan_id: spectrum for spectrum in actual}
    assert sum(spectrum.ms_level == 2 for spectrum in actual) == 500
    for reference, spectrum in zip(expected, actual, strict=True):
        assert spectrum.ms_level == reference.ms_level
        assert spectrum.retention_time == pytest.approx(reference.retention_time, abs=1e-9)
        np.testing.assert_allclose(spectrum.mz_array, reference.mz_array, rtol=0.0, atol=1e-12)
        np.testing.assert_array_equal(spectrum.intensity_array, reference.intensity_array)
        if spectrum.ms_level == 2:
            assert spectrum.precursor_charge == reference.precursor_charge
            assert spectrum.isolation_target_mz == pytest.approx(reference.isolation_target_mz)
            parent = actual_by_id[spectrum.parent_scan_id]
            assert parent.ms_level == 1 and parent.index < spectrum.index

    output = tmp_path / "rainbow-normalized.mzML"
    uniconvert.convert(
        raw_path,
        output,
        "mzml",
        reader_options={"backend": "rainbow"},
    )
    with mzml.read(str(output)) as handle:
        rows = list(handle)
    assert len(rows) == len(actual)
    charge_count = parent_ref_count = 0
    for row, spectrum in zip(rows, actual, strict=True):
        np.testing.assert_allclose(row.get("m/z array", []), spectrum.mz_array, rtol=0.0, atol=1e-12)
        np.testing.assert_array_equal(row.get("intensity array", []), spectrum.intensity_array)
        if spectrum.ms_level == 2:
            precursor = row["precursorList"]["precursor"][0]
            selected = precursor["selectedIonList"]["selectedIon"][0]
            assert selected["charge state"] == spectrum.precursor_charge
            assert precursor["spectrumRef"] == spectrum.parent_scan_id
            charge_count += 1
            parent_ref_count += 1
    assert charge_count == parent_ref_count == 500
    assert [hashlib.sha256(path.read_bytes()).hexdigest() for path in protected] == hashes_before
