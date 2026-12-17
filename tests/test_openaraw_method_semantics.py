"""Method-validated OpenARaw collision-energy unit semantics."""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from pyteomics import mzml

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from agilent_raw.readers import masshunter_openaraw as adapter  # noqa: E402
from agilent_raw.writers.mzml import write_mzml  # noqa: E402


def _section(identifier: str, value: str, parent: str = "TS_1_AcqAutoMS2_CollisionEnergyRampTable") -> str:
    return (
        "&lt;SectionInfo&gt;"
        f"&lt;ParentID&gt;{parent}&lt;/ParentID&gt;"
        f"&lt;ID&gt;{identifier}&lt;/ID&gt;"
        f"&lt;Value&gt;{value}&lt;/Value&gt;"
        "&lt;/SectionInfo&gt;"
    )


def _method_xml(slope: str = "3.6", offset: str = "-4.8", *, duplicate: bool = False) -> str:
    sections = [
        _section("CollisionEnergySlope", slope),
        _section("CollisionEnergyOffset", offset),
    ]
    if duplicate:
        sections.extend([
            _section("CollisionEnergySlope", "4.0", "TS_2_AcqAutoMS2_CollisionEnergyRampTable"),
            _section("CollisionEnergyOffset", "-5.0", "TS_2_AcqAutoMS2_CollisionEnergyRampTable"),
        ])
    return '<DataFileMethodReport xmlns="http://tempuri.org/DataFileReport.xsd">' + "".join(sections) + "</DataFileMethodReport>"


def _record(*, collision_energy: float = 13.15):
    return SimpleNamespace(
        mz=np.array([100.0, 200.0]),
        intensity=np.array([10.0, 20.0]),
        precursor={
            "target_mz": 498.58587646484375,
            "collision_energies": [{"value": collision_energy}],
        },
        ms_level=2,
        native_id="scan=1",
        polarity="positive",
        scan_mode="centroid",
        retention_time_sec=75.0,
        total_ion_current=30.0,
        base_peak_mz=200.0,
        base_peak_intensity=20.0,
        extra={},
    )


def _reader(tmp_path: Path, record, method: str | None):
    bundle = tmp_path / "sample.d"
    acq = bundle / "AcqData"
    acq.mkdir(parents=True)
    if method is not None:
        (acq / "AcqMethod.xml").write_text(method, encoding="utf-8")
    backend_reader = SimpleNamespace(
        scan_count=1,
        run_info=lambda: {},
        device_info=lambda: {},
        read_spectrum=lambda _index: record,
    )
    backend = SimpleNamespace(RawReader=lambda _path: backend_reader)
    return adapter.MassHunterOpenArawReader(
        str(bundle), backend=backend, _reader=backend_reader
    )


def test_unique_method_ramp_marks_matching_source_energy_as_volt(tmp_path: Path) -> None:
    reader = _reader(tmp_path, _record(), _method_xml())
    spectrum = next(reader.iter_spectra())
    assert spectrum.collision_energy == pytest.approx(13.15)
    assert spectrum.collision_energy_unit == "V"
    assert spectrum.precursor_charge is None
    assert spectrum.isolation_lower_offset is None
    assert spectrum.isolation_upper_offset is None
    assert spectrum.activation_method is None
    assert spectrum.metadata["collision_energy_unit_evidence"] == (
        "AcqMethod.xml ramp formula; per-spectrum target/energy match"
    )


@pytest.mark.parametrize(
    "record,method",
    [
        (_record(collision_energy=13.16), _method_xml()),
        (_record(), _method_xml(duplicate=True)),
        (_record(), None),
    ],
)
def test_ambiguous_or_mismatched_method_leaves_energy_unit_unknown(
    tmp_path: Path, record, method: str | None
) -> None:
    spectrum = next(_reader(tmp_path, record, method).iter_spectra())
    assert spectrum.collision_energy_unit is None
    assert "collision_energy_unit_evidence" not in spectrum.metadata


def test_volt_source_unit_does_not_become_standard_electronvolt(tmp_path: Path) -> None:
    spectrum = next(_reader(tmp_path, _record(), _method_xml()).iter_spectra())
    output = tmp_path / "volt.mzML"
    assert write_mzml([spectrum], output) == 1
    with mzml.read(str(output)) as handle:
        row = next(iter(handle))
    activation = row["precursorList"]["precursor"][0]["activation"]
    assert activation["source collision energy"] == pytest.approx(13.15)
    assert activation["source collision energy unit"] == "V"
    assert "collision energy" not in activation
