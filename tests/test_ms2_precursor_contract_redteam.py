"""MS2 / precursor semantic contract gap audit (independent red-team suite).

Scope
-----
This file audits, read-only, how far the current pipeline carries the
MS/MS semantics: ``ms_level``, precursor m/z, precursor charge, isolation
window (target m/z / lower / upper offset), and collision energy. It does
**not** repeat the MS1 round-trip / writer-format red-team work already
covered elsewhere; it pins the MS/MS contract surface and the gaps that
remain.

Conventions used here
=====================

* Tests named ``test_*`` pin behavior that holds on the current code base.
  They read the committed fixtures and the packaged writers/models only.
* The nine former ``test_gap_*`` anchors were converted into positive
  behavioral contracts when the implementation landed. No contract is hidden
  with ``xfail`` or ``skip``; real MS/MS evidence remains a separate gap.

Evidence this suite cross-checks
===============================

* Committed fixtures under ``tests/fixtures/`` (small real slices).
* ``tests/golden_manifest.json`` golden reference records.
* ``artifacts/verification/all_real_samples.json`` prior validation evidence
  (when present).

The companion gap write-up lives in ``docs/MS2_PRECURSOR_GAP.md``.
"""
from __future__ import annotations

import io
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Iterator

import numpy as np
import pytest
import xml.etree.ElementTree as ET

TESTS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TESTS_DIR.parent
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from uniconvert.exceptions import FormatError  # noqa: E402
from uniconvert.models import Spectrum  # noqa: E402
from uniconvert.registry import open_raw  # noqa: E402
from uniconvert.readers import masshunter_openaraw as openaraw_reader  # noqa: E402
from uniconvert.readers import masshunter_rainbow as rainbow_reader  # noqa: E402
from uniconvert.writers import mzml as mzml_writer  # noqa: E402
from uniconvert.writers import text as text_writer  # noqa: E402

NS = "{http://psi.hupo.org/ms/mzml}"

#: CV terms the mzML 1.1.0 schema expects for a precursor isolation window.
ISOLATION_TARGET = "MS:1000827"  # isolation window target m/z
ISOLATION_LOWER = "MS:1000828"  # isolation window lower offset
ISOLATION_UPPER = "MS:1000829"  # isolation window upper offset
COLLISION_ENERGY = "MS:1000045"
SELECTED_ION_MZ = "MS:1000744"
CHARGE_STATE = "MS:1000041"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _spec(**overrides: Any) -> Spectrum:
    defaults: dict[str, Any] = dict(
        scan_id="scan=1",
        index=0,
        retention_time=1.5,
        mz_array=[100.0, 200.5, 300.25],
        intensity_array=[10.0, 500.0, 20.0],
        ms_level=1,
        polarity="positive",
        centroid=True,
        precursor_mz=None,
        precursor_charge=None,
        isolation_target_mz=None,
        isolation_lower_offset=None,
        isolation_upper_offset=None,
        isolation_width=None,
        collision_energy=None,
        collision_energy_unit=None,
        activation_method=None,
        metadata={},
    )
    defaults.update(overrides)
    return Spectrum(**defaults)


def _duck_spec(**overrides: Any) -> SimpleNamespace:
    """Duck-typed Spectrum-like object bypassing model validation."""
    defaults: dict[str, Any] = dict(
        scan_id="scan=1",
        index=0,
        retention_time=1.5,
        mz_array=np.array([100.0, 200.5, 300.25]),
        intensity_array=np.array([10.0, 500.0, 20.0]),
        ms_level=1,
        polarity="positive",
        centroid=True,
        precursor_mz=None,
        precursor_charge=None,
        isolation_target_mz=None,
        isolation_lower_offset=None,
        isolation_upper_offset=None,
        isolation_width=None,
        collision_energy=None,
        collision_energy_unit=None,
        activation_method=None,
        metadata={},
    )
    defaults.update(overrides)
    return SimpleNamespace(**defaults)


def _write_mzml(spectra: list[Any], **kwargs: Any) -> bytes:
    buf = io.BytesIO()
    kwargs.setdefault("compression", "none")
    kwargs.setdefault("precision", 64)
    mzml_writer.write_mzml(spectra, buf, **kwargs)
    buf.seek(0)
    return buf.read()


def _first_spectrum(document: bytes) -> ET.Element:
    root = ET.fromstring(document)
    spectrum = root.find(f".//{NS}spectrum")
    assert spectrum is not None, "writer produced no spectrum element"
    return spectrum


def _cvmap(spectrum: ET.Element) -> dict[str, ET.Element]:
    return {
        cp.attrib["accession"]: cp
        for cp in spectrum.iter(f"{NS}cvParam")
    }


def _committed_fixtures() -> list[Path]:
    return [p for p in (TESTS_DIR / "fixtures").iterdir() if p.is_dir()]


def _probe_fixture(path: Path) -> dict[str, Any]:
    """Open one committed fixture and summarize MS/MS-relevant fields."""
    summary: dict[str, Any] = {
        "name": path.name,
        "scan_count": 0,
        "ms_levels": {},
        "precursor_mz_scans": 0,
        "precursor_charge_scans": 0,
        "isolation_width_scans": 0,
        "collision_energy_scans": 0,
        "reader": None,
        "error": None,
    }
    try:
        with open_raw(str(path)) as reader:
            summary["reader"] = reader.metadata.format_name
            for spectrum in reader.iter_spectra():
                summary["scan_count"] += 1
                level = spectrum.ms_level
                summary["ms_levels"][level] = (
                    summary["ms_levels"].get(level, 0) + 1
                )
                if spectrum.precursor_mz is not None:
                    summary["precursor_mz_scans"] += 1
                if spectrum.precursor_charge is not None:
                    summary["precursor_charge_scans"] += 1
                precursor_meta = spectrum.metadata.get("precursor") or {}
                if isinstance(precursor_meta, dict) and precursor_meta.get(
                    "isolation_width"
                ) is not None:
                    summary["isolation_width_scans"] += 1
                if (
                    spectrum.metadata.get("collision_energy") is not None
                    or precursor_meta.get("collision_energy") is not None
                ):
                    summary["collision_energy_scans"] += 1
    except Exception as exc:  # noqa: BLE001 - record, do not mask the summary
        summary["error"] = f"{type(exc).__name__}: {exc}"
    return summary


# ---------------------------------------------------------------------------
# 1. Model contract: what the data model carries today
# ---------------------------------------------------------------------------


def test_model_exposes_ms_level_and_precursor_scalars() -> None:
    """The contract model carries ms_level, precursor m/z and charge."""
    spec = _spec(
        ms_level=2,
        precursor_mz=524.286,
        precursor_charge=2,
    )
    assert spec.ms_level == 2
    assert spec.precursor_mz == pytest.approx(524.286)
    assert spec.precursor_charge == 2


def test_model_validates_ms_level_and_charge() -> None:
    with pytest.raises(FormatError):
        _spec(ms_level=0)
    with pytest.raises(FormatError):
        _spec(ms_level=True)  # type: ignore[arg-type]
    with pytest.raises(FormatError):
        _spec(precursor_charge=0)
    with pytest.raises(FormatError):
        _spec(precursor_charge=-1)
    with pytest.raises(FormatError):
        _spec(precursor_charge=2.5)  # type: ignore[arg-type]


def test_model_has_first_class_isolation_window() -> None:
    """Target/lower/upper are model fields and survive construction exactly."""
    spec = _spec(
        ms_level=2,
        precursor_mz=524.286,
        precursor_charge=2,
        isolation_target_mz=524.286,
        isolation_lower_offset=0.6,
        isolation_upper_offset=0.7,
        isolation_width=1.3,
    )
    assert spec.isolation_target_mz == pytest.approx(524.286)
    assert spec.isolation_lower_offset == pytest.approx(0.6)
    assert spec.isolation_upper_offset == pytest.approx(0.7)
    assert spec.isolation_width == pytest.approx(1.3)


def test_model_has_first_class_collision_energy_and_activation() -> None:
    """Collision energy and activation method no longer live only in metadata."""
    spec = _spec(
        ms_level=2,
        precursor_mz=524.286,
        collision_energy=25.0,
        collision_energy_unit="eV",
        activation_method="MS:1000133",
    )
    assert spec.collision_energy == pytest.approx(25.0)
    assert spec.collision_energy_unit == "eV"
    assert spec.activation_method == "MS:1000133"
    with pytest.raises(FormatError):
        _spec(collision_energy=-1.0)
    with pytest.raises(FormatError):
        _spec(activation_method="")


# ---------------------------------------------------------------------------
# 2. Reader field mapping
# ---------------------------------------------------------------------------


@pytest.mark.real
def test_committed_fixtures_carry_no_validated_precursor() -> None:
    """Every committed fixture must report zero precursor m/z/charge.

    This is a guard against silent overclaiming: if a future real MS/MS
    bundle is added under ``tests/fixtures/`` without this audit being
    updated, this test fails loudly instead of letting the corpus look
    precursor-bearing by accident.
    """
    summaries = [_probe_fixture(p) for p in _committed_fixtures()]
    assert summaries, "no committed fixtures found"
    for summary in summaries:
        assert summary["error"] is None, (
            f"{summary['name']} did not open: {summary['error']}"
        )
        assert summary["precursor_mz_scans"] == 0, (
            f"{summary['name']} reports precursor m/z on "
            f"{summary['precursor_mz_scans']} scan(s); update the MS2 gap audit"
        )
        assert summary["precursor_charge_scans"] == 0, (
            f"{summary['name']} reports precursor charge on "
            f"{summary['precursor_charge_scans']} scan(s); update the audit"
        )


@pytest.mark.real
def test_chemstation_reader_is_ms1_only_without_precursor() -> None:
    """Legacy ChemStation reader hardcodes MS1 and never parses a precursor."""
    orange = TESTS_DIR / "fixtures" / "orange.D"
    if not orange.exists():
        pytest.fail("committed fixture orange.D is missing")
    summary = _probe_fixture(orange)
    assert summary["error"] is None
    assert summary["ms_levels"] == {1: summary["scan_count"]}
    assert summary["precursor_mz_scans"] == 0
    assert summary["precursor_charge_scans"] == 0

    source = (SRC_DIR / "uniconvert" / "readers" / "chemstation_ms.py").read_text(
        encoding="utf-8"
    )
    # The constructor call site hardcodes ms_level=1 and passes no
    # precursor kwargs; SIM (scan type 3) is monitoring, not MS/MS.
    assert "ms_level=1" in source


def test_rainbow_reader_maps_precursor_semantics() -> None:
    """Backend scan-table precursor fields reach the public model."""
    reader = object.__new__(rainbow_reader.MassHunterRainbowReader)
    datafile = SimpleNamespace(
        name="MSPeak.bin",
        xlabels=np.array([1.25]),
        metadata={
            "scans": {
                "ms_level": [2],
                "polarity": ["+"],
                "precursor_mz": [524.286],
                "precursor_charge": [2],
                "isolation_target_mz": [524.286],
                "isolation_lower_offset": [0.6],
                "isolation_upper_offset": [0.6],
                "collision_energy": [25.0],
                "collision_energy_unit": ["eV"],
                "activation_method": ["MS:1000133"],
            }
        },
        scan=lambda _index: (
            np.array([100.0, 200.0]), np.array([10.0, 20.0])
        ),
    )
    spectrum = reader._map_spectrum(datafile, 0, 0, 0)
    assert spectrum.precursor_mz == pytest.approx(524.286)
    assert spectrum.precursor_charge == 2
    assert spectrum.isolation_target_mz == pytest.approx(524.286)
    assert spectrum.isolation_lower_offset == pytest.approx(0.6)
    assert spectrum.isolation_upper_offset == pytest.approx(0.6)
    assert spectrum.collision_energy == pytest.approx(25.0)
    assert spectrum.collision_energy_unit == "eV"
    assert spectrum.activation_method == "MS:1000133"


def test_openaraw_reader_promotes_isolation_and_collision_energy() -> None:
    """OpenARaw precursor values are promoted without guessing missing offsets."""
    reader = object.__new__(openaraw_reader.MassHunterOpenArawReader)
    record = SimpleNamespace(
        mz=[100.0, 200.0],
        intensity=[10.0, 20.0],
        precursor={
            "selected_mz": 524.286,
            "target_mz": 524.286,
            "charge": 2,
            "isolation_lower_offset": 0.6,
            "isolation_upper_offset": 0.6,
            "isolation_width": 1.2,
            "collision_energies": [{"value": 25.0, "unit": "eV"}],
            "activation": "MS:1000133",
        },
        ms_level=2,
        native_id="scan=1",
        polarity="positive",
        scan_mode="centroid",
        retention_time_sec=75.0,
        extra={},
    )
    spectrum = reader._map_spectrum(record, 0)
    assert spectrum.precursor_charge == 2
    assert spectrum.isolation_target_mz == pytest.approx(524.286)
    assert spectrum.isolation_lower_offset == pytest.approx(0.6)
    assert spectrum.isolation_upper_offset == pytest.approx(0.6)
    assert spectrum.isolation_width == pytest.approx(1.2)
    assert spectrum.collision_energy == pytest.approx(25.0)
    assert spectrum.collision_energy_unit == "eV"
    assert spectrum.activation_method == "MS:1000133"


# ---------------------------------------------------------------------------
# 3. mzML writer
# ---------------------------------------------------------------------------


def test_ms2_precursor_mz_and_charge_roundtrip_mzml() -> None:
    """An MS2 precursor m/z and charge survive an mzML write/read cycle."""
    document = _write_mzml(
        [
            _duck_spec(
                ms_level=2,
                precursor_mz=524.286,
                precursor_charge=2,
                metadata={},
            )
        ]
    )
    spectrum = _first_spectrum(document)
    cv = _cvmap(spectrum)
    assert cv["MS:1000511"].attrib["value"] == "2"
    assert cv[SELECTED_ION_MZ].attrib["value"] == "524.286"
    assert cv[CHARGE_STATE].attrib["value"] == "2"


def test_ms1_never_emits_a_precursor_list() -> None:
    document = _write_mzml([_duck_spec(ms_level=1, precursor_mz=150.0)])
    spectrum = _first_spectrum(document)
    assert spectrum.find(f".//{NS}precursorList") is None


def test_collision_energy_from_precursor_metadata_roundtrips() -> None:
    """CE supplied through ``metadata["precursor"]["collision_energy"]``."""
    document = _write_mzml(
        [
            _duck_spec(
                ms_level=2,
                precursor_mz=524.286,
                precursor_charge=2,
                metadata={
                    "precursor": {
                        "collision_energy": 25.0,
                        "collision_energy_unit": "eV",
                    }
                },
            )
        ]
    )
    cv = _cvmap(_first_spectrum(document))
    assert cv[COLLISION_ENERGY].attrib["value"] == "25.0"


def test_ms1_zero_placeholder_ce_is_not_written_as_activation() -> None:
    """A 0.0 CE placeholder on an MS1 scan must not appear under activation."""
    document = _write_mzml(
        [
            _duck_spec(
                ms_level=1,
                metadata={"collision_energy": 0.0},
            )
        ]
    )
    cv = _cvmap(_first_spectrum(document))
    assert COLLISION_ENERGY not in cv


def test_isolation_window_is_emitted_in_mzml() -> None:
    """Legacy precursor metadata produces standard isolation-window CV terms."""
    document = _write_mzml(
        [
            _duck_spec(
                ms_level=2,
                precursor_mz=524.286,
                precursor_charge=2,
                metadata={
                    "precursor": {
                        "isolation_target_mz": 524.286,
                        "isolation_lower_offset": 0.6,
                        "isolation_upper_offset": 0.6,
                        "isolation_width": 1.2,
                    }
                },
            )
        ]
    )
    spectrum = _first_spectrum(document)
    precursor = spectrum.find(f".//{NS}precursor")
    assert precursor is not None
    window = precursor.find(f"{NS}isolationWindow")
    assert window is not None, "precursor isolationWindow element is missing"
    cv = {cp.attrib["accession"]: cp.attrib for cp in window.iter(f"{NS}cvParam")}
    assert ISOLATION_TARGET in cv
    assert ISOLATION_LOWER in cv
    assert ISOLATION_UPPER in cv
    assert float(cv[ISOLATION_TARGET]["value"]) == pytest.approx(524.286)
    assert float(cv[ISOLATION_LOWER]["value"]) == pytest.approx(0.6)
    assert float(cv[ISOLATION_UPPER]["value"]) == pytest.approx(0.6)


def test_isolation_target_without_offsets_is_emitted() -> None:
    """Real Q-TOF scans may declare a target without a decoded window width."""
    document = _write_mzml(
        [
            _spec(
                ms_level=2,
                precursor_mz=498.58587646484375,
                isolation_target_mz=498.58587646484375,
                collision_energy=13.15,
            )
        ]
    )
    precursor = _first_spectrum(document).find(f".//{NS}precursor")
    assert precursor is not None
    window = precursor.find(f"{NS}isolationWindow")
    assert window is not None
    cv = {cp.attrib["accession"]: cp.attrib for cp in window.iter(f"{NS}cvParam")}
    assert float(cv[ISOLATION_TARGET]["value"]) == pytest.approx(498.58587646484375)
    assert ISOLATION_LOWER not in cv
    assert ISOLATION_UPPER not in cv


@pytest.mark.parametrize(("lower", "upper"), [(0.6, None), (None, 0.6)])
def test_isolation_offsets_must_be_paired(lower: float | None, upper: float | None) -> None:
    """A half-decoded offset pair must not be presented as a complete window."""
    with pytest.raises(FormatError, match="lower and upper offsets together"):
        _write_mzml(
            [
                _spec(
                    ms_level=2,
                    precursor_mz=524.286,
                    isolation_target_mz=524.286,
                    isolation_lower_offset=lower,
                    isolation_upper_offset=upper,
                )
            ]
        )


def test_mzml_precursor_contract_pyteomics_readback(tmp_path: Path) -> None:
    """A separate mzML parser reads the complete precursor contract."""
    from pyteomics import mzml as pyteomics_mzml

    output = tmp_path / "precursor-contract.mzML"
    mzml_writer.write_mzml(
        [
            _spec(
                scan_id="synthetic-ms2",
                ms_level=2,
                precursor_mz=524.286,
                precursor_charge=2,
                isolation_target_mz=524.286,
                isolation_lower_offset=0.6,
                isolation_upper_offset=0.6,
                collision_energy=25.0,
                collision_energy_unit="eV",
                activation_method="MS:1000133",
            )
        ],
        output,
        compression="none",
    )
    reader = pyteomics_mzml.read(str(output))
    try:
        rows = list(reader)
    finally:
        reader.close()
    precursor = rows[0]["precursorList"]["precursor"][0]
    window = precursor["isolationWindow"]
    assert window["isolation window target m/z"] == pytest.approx(524.286)
    assert window["isolation window lower offset"] == pytest.approx(0.6)
    assert window["isolation window upper offset"] == pytest.approx(0.6)
    selected = precursor["selectedIonList"]["selectedIon"][0]
    assert selected["selected ion m/z"] == pytest.approx(524.286)
    assert selected["charge state"] == 2
    assert precursor["activation"]["collision energy"] == pytest.approx(25.0)
    assert b'accession="MS:1000133"' in output.read_bytes()


def test_ms2_without_precursor_mz_is_rejected_loudly() -> None:
    """An MSn scan cannot silently lose its required precursor identity."""
    with pytest.raises(FormatError, match="no precursor m/z"):
        _write_mzml([_duck_spec(ms_level=2, precursor_mz=None)])


# ---------------------------------------------------------------------------
# 4. Text writers
# ---------------------------------------------------------------------------


def test_ms2_writer_rejects_ms1_and_ms1_writer_rejects_ms2() -> None:
    with pytest.raises(FormatError):
        list(text_writer.write_ms2([_spec(ms_level=1)], io.StringIO()))
    with pytest.raises(FormatError):
        list(text_writer.write_ms1([_spec(ms_level=2)], io.StringIO()))


def test_mgf_precursor_fields_are_gated_by_ms_level() -> None:
    ms1 = io.StringIO()
    text_writer.write_mgf(
        [_spec(ms_level=1, precursor_mz=524.286, precursor_charge=2)], ms1
    )
    assert "PEPMASS" not in ms1.getvalue()
    assert "CHARGE" not in ms1.getvalue()

    ms2 = io.StringIO()
    text_writer.write_mgf(
        [_spec(ms_level=2, precursor_mz=524.286, precursor_charge=2)], ms2
    )
    assert "PEPMASS=524.286" in ms2.getvalue()
    assert "CHARGE=2+" in ms2.getvalue()


def test_csv_columns_carry_ms_level_and_precursor() -> None:
    out = io.StringIO()
    text_writer.write_csv(
        [_spec(ms_level=2, precursor_mz=524.286, precursor_charge=2)], out
    )
    header = out.getvalue().splitlines()[0]
    for column in ("ms_level", "precursor_mz", "precursor_charge"):
        assert column in header


def test_mgf_carries_isolation_window_and_collision_energy() -> None:
    """MGF preserves decoded semantics through labelled non-standard keys."""
    out = io.StringIO()
    text_writer.write_mgf(
        [
            _spec(
                ms_level=2,
                precursor_mz=524.286,
                precursor_charge=2,
                metadata={
                    "precursor": {
                        "collision_energy": 25.0,
                        "isolation_target_mz": 524.286,
                        "isolation_lower_offset": 0.6,
                        "isolation_upper_offset": 0.6,
                    }
                },
            )
        ],
        out,
    )
    text = out.getvalue()
    assert "COLLISION_ENERGY=25.0" in text
    assert "ISOLATION_TARGET_MZ=524.286" in text
    assert "ISOLATION_LOWER_OFFSET=0.6" in text
    assert "ISOLATION_UPPER_OFFSET=0.6" in text


def test_mgf_allows_target_without_decoded_offsets() -> None:
    """MGF mirrors the real Q-TOF target-only isolation metadata shape."""
    out = io.StringIO()
    text_writer.write_mgf(
        [
            _spec(
                ms_level=2,
                precursor_mz=498.58587646484375,
                isolation_target_mz=498.58587646484375,
                collision_energy=13.15,
            )
        ],
        out,
    )
    text = out.getvalue()
    assert "ISOLATION_TARGET_MZ=498.58587646484375" in text
    assert "ISOLATION_LOWER_OFFSET" not in text
    assert "ISOLATION_UPPER_OFFSET" not in text
    assert "COLLISION_ENERGY=13.15" in text


# ---------------------------------------------------------------------------
# 5. CLI and manifest
# ---------------------------------------------------------------------------


def test_cli_formats_advertise_ms_oriented_outputs() -> None:
    from uniconvert.cli import FORMATS

    for fmt in ("mzml", "ms1", "ms2", "mgf", "msp", "csv"):
        assert fmt in FORMATS
        assert FORMATS[fmt]["kind"] == "spectra"


def test_cli_info_reports_ms_level_and_precursor_summary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``info`` streams spectra and reports level/precursor semantic counts."""
    from uniconvert import cli
    from uniconvert import exceptions

    spectra = [
        _spec(scan_id="ms1", index=0, ms_level=1),
        _spec(
            scan_id="ms2",
            index=1,
            ms_level=2,
            precursor_mz=524.286,
            isolation_target_mz=524.286,
            collision_energy=25.0,
        ),
    ]

    class Reader:
        metadata = SimpleNamespace(
            source=tmp_path,
            format_name="synthetic",
            instrument="test",
            acquisition_time=None,
            scan_count=2,
            extra={},
        )

        def __enter__(self) -> "Reader":
            return self

        def __exit__(self, *_args: Any) -> None:
            return None

        def iter_spectra(self) -> Iterator[Spectrum]:
            return iter(spectra)

        def iter_chromatograms(self) -> Iterator[Any]:
            return iter(())

    monkeypatch.setattr(
        cli,
        "_API",
        {"open_raw": lambda *_args, **_kwargs: Reader(), "convert": None,
         "exceptions": exceptions},
    )
    args = SimpleNamespace(
        input=str(tmp_path), centroid=False, hrms=False, reader_option=[]
    )
    out, err = io.StringIO(), io.StringIO()
    assert cli.cmd_info(args, out, err) == cli.EXIT_OK
    text = out.getvalue()
    assert "MS1=1, MS2=1" in text
    assert "precursor-bearing scans: 1" in text
    assert "isolation-window scans: 1" in text
    assert "collision-energy scans: 1" in text


def test_manifest_captures_ms_level_and_precursor_reference() -> None:
    """Golden records pin level distributions and explicit precursor absence."""
    manifest = json.loads(
        (TESTS_DIR / "golden_manifest.json").read_text(encoding="utf-8")
    )
    samples = {sample["id"]: sample for sample in manifest["samples"]}
    expected = {
        "orange-chemstation-ms": {"1": 469},
        "amber-masshunter-profile": {"1": 500},
        "silver-masshunter-icpms": {"2": 1861},
    }
    for sample_id, levels in expected.items():
        semantics = samples[sample_id]["ms_semantics"]
        assert semantics["ms_levels"] == levels
        assert semantics["precursor_mz_scans"] == 0
        assert semantics["precursor_charge_scans"] == 0
        assert semantics["isolation_window_scans"] == 0
        assert semantics["collision_energy_scans"] == 0
    assert "not fragmentation MS/MS" in samples[
        "silver-masshunter-icpms"
    ]["ms_semantics"]["evidence_scope"]
    pride = samples["pxd030293-sample19-qtof-msms"]["ms_semantics"]
    assert pride["ms_levels"] == {"1": 4116, "2": 500}
    assert pride["precursor_mz_scans"] == 500
    assert pride["precursor_charge_scans"] == 0
    assert pride["isolation_window_scans"] == 500
    assert pride["collision_energy_scans"] == 500
    assert pride["collision_energy_unit_scans"] == 0
    assert pride["activation_method_scans"] == 0
    assert "target-only" in pride["evidence_scope"]


# ---------------------------------------------------------------------------
# 6. Prior real-corpus evidence guard
# ---------------------------------------------------------------------------


def test_prior_evidence_records_no_validated_precursor() -> None:
    """Prior validation evidence never captured a precursor field.

    If evidence later records precursor m/z/charge for a real bundle, this
    test fails and forces the gap audit (and any support claim) to be
    updated before that evidence is quoted as MS/MS validation.
    """
    evidence_path = (
        REPO_ROOT / "artifacts" / "verification" / "all_real_samples.json"
    )
    if not evidence_path.exists():
        pytest.skip("prior corpus evidence is archived outside the public source tree")
    evidence = json.loads(evidence_path.read_text(encoding="utf-8"))

    precursor_keys = {
        "precursor_mz",
        "precursor_charge",
        "precursor",
        "isolation_width",
        "isolation_target_mz",
        "collision_energy",
    }
    hits: list[str] = []

    def scan(block: Any, path: str) -> None:
        if isinstance(block, dict):
            for key, value in block.items():
                if key in precursor_keys and value not in (None, "", [], {}):
                    hits.append(f"{path}.{key}={value!r}")
                scan(value, f"{path}.{key}")
        elif isinstance(block, list):
            for index, value in enumerate(block):
                scan(value, f"{path}[{index}]")

    scan(evidence, "evidence")
    assert not hits, f"evidence captures precursor fields: {hits}"


def test_evidence_level_two_sample_is_monitoring_not_fragmentation() -> None:
    """The only level-2 labeled corpus sample is ICP-MS monitoring.

    ``silver-masshunter-icpms`` carries vendor ``MSLevel=2`` on monitored
    channels but has no precursor m/z, charge, isolation window or
    collision energy. A level label alone must not be quoted as MS/MS
    support.
    """
    evidence_path = (
        REPO_ROOT / "artifacts" / "verification" / "all_real_samples.json"
    )
    if not evidence_path.exists():
        pytest.skip("prior corpus evidence is archived outside the public source tree")
    evidence = json.loads(evidence_path.read_text(encoding="utf-8"))

    def find_sample(block: Any, sample_id: str) -> dict[str, Any] | None:
        if isinstance(block, dict):
            if block.get("id") == sample_id:
                return block
            for value in block.values():
                found = find_sample(value, sample_id)
                if found is not None:
                    return found
        elif isinstance(block, list):
            for value in block:
                found = find_sample(value, sample_id)
                if found is not None:
                    return found
        return None

    silver = find_sample(evidence, "silver-masshunter-icpms")
    assert silver is not None, "silver sample missing from prior evidence"
    reader = silver.get("reader", {})
    assert reader.get("ms_levels") == [2]
    note = (silver.get("note") or "").lower()
    assert "icp" in note or "monitor" in note, (
        "silver is no longer described as ICP-MS monitoring; re-audit whether "
        "its level-2 scans are real MS/MS fragmentation"
    )
    # No precursor identity anywhere in the silver record.
    blob = json.dumps(silver)
    for token in ("precursor_mz", "precursor_charge", "isolation",
                   "collision_energy"):
        assert token not in blob, f"silver evidence now carries {token}"
