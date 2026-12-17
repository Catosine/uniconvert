"""Independent red-team contracts for MS2 activation and collision energy.

These tests distinguish raw accession presence from correct PSI-MS semantics.
They use synthetic spectra only and are not real Agilent MS/MS validation.
"""
from __future__ import annotations

import io
import xml.etree.ElementTree as ET
from typing import Any

import pytest

from agilent_raw.exceptions import FormatError
from agilent_raw.models import Spectrum
from agilent_raw.writers.mzml import write_mzml

NS = "{http://psi.hupo.org/ms/mzml}"


def _spec(**overrides: Any) -> Spectrum:
    values: dict[str, Any] = {
        "scan_id": "synthetic-ms2",
        "index": 0,
        "retention_time": 1.0,
        "mz_array": [100.0, 200.0],
        "intensity_array": [10.0, 20.0],
        "ms_level": 2,
        "precursor_mz": 524.286,
        "activation_method": "MS:1000133",
    }
    values.update(overrides)
    return Spectrum(**values)


def _activation(spec: Spectrum) -> ET.Element:
    output = io.BytesIO()
    write_mzml([spec], output, compression="none")
    root = ET.fromstring(output.getvalue())
    activation = root.find(f".//{NS}activation")
    assert activation is not None
    return activation


def test_cid_accession_uses_exact_psi_ms_name() -> None:
    activation = _activation(_spec())
    cid = activation.find(f"{NS}cvParam[@accession='MS:1000133']")
    assert cid is not None
    assert cid.attrib["name"] == "collision-induced dissociation"


def test_unknown_activation_accession_is_rejected_not_mislabeled() -> None:
    with pytest.raises(FormatError, match="unknown PSI-MS activation accession"):
        _activation(_spec(activation_method="MS:9999999"))


def test_unitless_collision_energy_is_not_claimed_as_standard_ev() -> None:
    activation = _activation(_spec(collision_energy=25.0))
    assert activation.find(f"{NS}cvParam[@accession='MS:1000045']") is None
    params = {
        node.attrib["name"]: node.attrib["value"]
        for node in activation.findall(f"{NS}userParam")
    }
    assert params["source collision energy"] == "25.0"
    assert params["source collision energy unit"] == "unknown"


def test_explicit_ev_collision_energy_has_uo_unit() -> None:
    activation = _activation(
        _spec(collision_energy=25.0, collision_energy_unit="eV")
    )
    energy = activation.find(f"{NS}cvParam[@accession='MS:1000045']")
    assert energy is not None
    assert energy.attrib["value"] == "25.0"
    assert energy.attrib["unitAccession"] == "UO:0000266"
    assert energy.attrib["unitName"] == "electronvolt"


def test_non_ev_collision_energy_preserves_source_unit_as_user_param() -> None:
    activation = _activation(
        _spec(collision_energy=25.0, collision_energy_unit="NCE")
    )
    assert activation.find(f"{NS}cvParam[@accession='MS:1000045']") is None
    params = {
        node.attrib["name"]: node.attrib["value"]
        for node in activation.findall(f"{NS}userParam")
    }
    assert params["source collision energy"] == "25.0"
    assert params["source collision energy unit"] == "NCE"
