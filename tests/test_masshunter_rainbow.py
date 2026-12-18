"""Tests for the rainbow-api MassHunter AcqData reader.

Two layers are covered:

* **Fake backend** tests inject a rainbow-like object graph, so the mapping
  (seconds, m/z/intensity, polarity, profile/centroid, MS level, precursor)
  and the error paths are exercised without the wheel or any vendor binary.
* **Real fixture** tests read the small public Agilent bundles copied under
  ``tests/fixtures/`` (upstream rainbow-api 1.10.0 corpus, LGPL-3.0-or-later).
  They skip when rainbow-api or the fixtures are unavailable.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from agilent_raw.exceptions import (  # noqa: E402
    DependencyError,
    FormatError,
    UnsupportedFormatError,
)
from agilent_raw.readers import masshunter_rainbow as mr  # noqa: E402

FIXTURE_DIR = ROOT / "tests" / "fixtures"
HAS_RAINBOW = importlib.util.find_spec("rainbow") is not None

pytestmark = pytest.mark.skipif(
    not HAS_RAINBOW, reason="rainbow-api is not installed"
)


# --------------------------------------------------------------------------- #
# Fake rainbow object graph
# --------------------------------------------------------------------------- #


class FakePerScanFile:
    """Stand-in for ``ProfileDataFile`` / ``CentroidDataFile``.

    Exposes the per-scan axis through ``scan(i)``, exactly like the rainbow
    per-scan representations.
    """

    detector = "MS"

    def __init__(
        self,
        name: str,
        xlabels: list[float],
        mz: list[list[float]],
        intensity: list[list[float]],
        scans: dict[str, list[Any]] | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        self.name = name
        self.xlabels = np.asarray(xlabels, dtype=np.float64)
        self._mz = [np.asarray(row, dtype=np.float64) for row in mz]
        self._intensity = [
            np.asarray(row, dtype=np.float64) for row in intensity
        ]
        self.metadata: dict[str, Any] = {"scans": dict(scans or {})}
        self.metadata.update(metadata or {})

    def mass_labels(self, index: int) -> np.ndarray:
        return self._mz[index]

    def scan(self, index: int) -> tuple[np.ndarray, np.ndarray]:
        return self._mz[index], self._intensity[index]


class FakeGridFile:
    """Stand-in for the shared-grid ``DataFile`` (binned profile / legacy .MS)."""

    detector = "MS"

    def __init__(
        self,
        name: str,
        xlabels: list[float],
        ylabels: list[float],
        data: list[list[float]],
        scans: dict[str, list[Any]] | None = None,
    ) -> None:
        self.name = name
        self.xlabels = np.asarray(xlabels, dtype=np.float64)
        self.ylabels = np.asarray(ylabels, dtype=np.float64)
        self.data = np.asarray(data, dtype=np.float64)
        self.metadata = {"scans": dict(scans or {})}


class FakeDataDirectory:
    def __init__(
        self,
        datafiles: list[Any],
        metadata: dict[str, Any] | None = None,
    ) -> None:
        self.datafiles = datafiles
        self.metadata = dict(metadata or {})


class FakeBackend:
    """Scripted stand-in for the ``rainbow`` module.

    ``read`` records its kwargs and returns ``datadir``; set ``failures`` to a
    list of exceptions raised on successive calls before succeeding.
    """

    def __init__(
        self,
        datadir: FakeDataDirectory,
        failures: list[Exception] | None = None,
    ) -> None:
        self._datadir = datadir
        self._failures = list(failures or [])
        self.calls: list[dict[str, Any]] = []

    def read(self, path: str, **kwargs: Any) -> FakeDataDirectory:
        self.calls.append({"path": path, "kwargs": kwargs})
        if self._failures:
            raise self._failures.pop(0)
        return self._datadir


def _open_reader(tmp_path: Path, backend: Any, datadir: FakeDataDirectory) -> mr.MassHunterRainbowReader:
    bundle = tmp_path / "sample.D"
    (bundle / "AcqData").mkdir(parents=True)
    return mr.MassHunterRainbowReader(bundle, backend=backend, _datadir=datadir)


# --------------------------------------------------------------------------- #
# Mapping: per-scan centroid / profile
# --------------------------------------------------------------------------- #


def test_per_scan_centroid_maps_fields_and_seconds(tmp_path: Path) -> None:
    scans = {
        "ms_level": [1, 2],
        "polarity": ["+", "-"],
        "precursor_mz": [150.25, float("nan")],
        "collision_energy": [0.0, 13.15],
        "scan_type": ["Scan", "Scan"],
        "cycle": [1, 2],
    }
    ms_file = FakePerScanFile(
        "MSPeak.bin",
        xlabels=[0.5, 1.0],  # minutes -> seconds
        mz=[[101.0, 202.0], [130.99, 202.0]],
        intensity=[[613.0, 1155.7], [404.0, 354.4]],
        scans=scans,
    )
    datadir = FakeDataDirectory([ms_file], metadata={"vendor": "Agilent"})
    reader = _open_reader(tmp_path, FakeBackend(datadir), datadir)

    spectra = list(reader.iter_spectra())
    assert len(spectra) == 2

    first, second = spectra
    assert first.scan_id == "MSPeak.bin:000000"
    assert first.index == 0
    assert first.retention_time == pytest.approx(30.0)  # 0.5 min * 60
    assert first.ms_level == 1
    assert first.polarity == "positive"
    assert first.centroid is True
    assert first.precursor_mz == pytest.approx(150.25)
    assert first.precursor_charge is None
    assert first.mz_array.dtype == np.float64
    assert first.intensity_array.dtype == np.float64
    assert first.mz_array.shape == first.intensity_array.shape == (2,)
    assert first.metadata["collision_energy"] == pytest.approx(0.0)

    assert second.index == 1
    assert second.retention_time == pytest.approx(60.0)
    assert second.ms_level == 2
    assert second.polarity == "negative"
    assert second.centroid is True
    assert second.precursor_mz is None  # NaN precursor -> None
    assert second.metadata["cycle"] == 2

    assert reader.metadata.scan_count == 2
    assert reader.metadata.format_name == "agilent-masshunter-acqdata"


def test_profile_per_scan_axis_marks_centroid_false(tmp_path: Path) -> None:
    ms_file = FakePerScanFile(
        "MSProfile.bin",
        xlabels=[0.1],
        mz=[[823.8, 823.82, 823.84]],
        intensity=[[137.0, 138.0, 137.0]],
        scans={"ms_level": [1], "polarity": ["-"]},
    )
    datadir = FakeDataDirectory([ms_file])
    reader = _open_reader(tmp_path, FakeBackend(datadir), datadir)

    spectrum = next(iter(reader))
    assert spectrum.centroid is False
    assert spectrum.polarity == "negative"
    assert spectrum.mz_array.shape == (3,)
    assert spectrum.metadata["native_file"] == "MSProfile.bin"


def test_shared_grid_datafile_uses_ylabels_and_data_row(tmp_path: Path) -> None:
    ms_file = FakeGridFile(
        "MSProfile.bin",
        xlabels=[0.25, 0.5],
        ylabels=[12.0, 13.0],
        data=[[204242.7, 3969.9], [100.0, 200.0]],
        scans={"ms_level": [2, 2], "polarity": ["+", "+"]},
    )
    datadir = FakeDataDirectory([ms_file])
    reader = _open_reader(tmp_path, FakeBackend(datadir), datadir)

    spectra = list(reader)
    assert [s.index for s in spectra] == [0, 1]
    assert spectra[0].mz_array.tolist() == [12.0, 13.0]
    assert spectra[0].intensity_array.tolist() == [204242.7, 3969.9]
    assert spectra[0].retention_time == pytest.approx(15.0)
    assert spectra[0].ms_level == 2
    assert spectra[0].polarity == "positive"


def test_empty_peak_scan_maps_to_zero_length_arrays(tmp_path: Path) -> None:
    ms_file = FakePerScanFile(
        "MSPeak.bin",
        xlabels=[0.0],
        mz=[[]],
        intensity=[[]],
        scans={"ms_level": [1], "polarity": [""]},
    )
    datadir = FakeDataDirectory([ms_file])
    reader = _open_reader(tmp_path, FakeBackend(datadir), datadir)

    spectrum = next(iter(reader))
    assert spectrum.mz_array.shape == (0,)
    assert spectrum.intensity_array.shape == (0,)
    assert spectrum.polarity == "unknown"


def test_mismatched_array_lengths_raise_format_error(tmp_path: Path) -> None:
    ms_file = FakePerScanFile(
        "MSPeak.bin",
        xlabels=[0.0],
        mz=[[100.0, 200.0]],
        intensity=[[10.0]],  # one intensity for two m/z
        scans={"ms_level": [1]},
    )
    datadir = FakeDataDirectory([ms_file])
    reader = _open_reader(tmp_path, FakeBackend(datadir), datadir)

    with pytest.raises(FormatError, match="same length"):
        list(reader.iter_spectra())


@pytest.mark.parametrize("invalid_level", [0, -1, 1.5, "not-a-level"])
def test_invalid_backend_ms_level_is_rejected_not_relabelled(
    tmp_path: Path, invalid_level: Any
) -> None:
    """A misaligned scan table must not silently become a valid MS1 run."""
    ms_file = FakePerScanFile(
        "MSPeak.bin",
        xlabels=[0.0],
        mz=[[100.0]],
        intensity=[[10.0]],
        scans={"ms_level": [invalid_level]},
    )
    datadir = FakeDataDirectory([ms_file])

    with pytest.raises(FormatError, match="invalid MS level"):
        _open_reader(tmp_path, FakeBackend(datadir), datadir)


def test_missing_backend_ms_level_still_defaults_to_ms1(tmp_path: Path) -> None:
    ms_file = FakePerScanFile(
        "MSPeak.bin",
        xlabels=[0.0],
        mz=[[100.0]],
        intensity=[[10.0]],
        scans={"ms_level": [float("nan")]},
    )
    datadir = FakeDataDirectory([ms_file])

    reader = _open_reader(tmp_path, FakeBackend(datadir), datadir)
    assert next(iter(reader)).ms_level == 1


def test_qtof_xsd_normalization_removes_only_the_absent_field(tmp_path: Path) -> None:
    source = tmp_path / "MSScan.xsd"
    source.write_text(
        '''<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema">
          <xs:complexType name="ScanRecordType"><xs:sequence>
            <xs:element name="ChargeState" type="xs:int" minOccurs="0" />
            <xs:element name="NumOfActualsPerScan" type="xs:int" minOccurs="0" />
            <xs:element name="DataDependentScanParamType" type="DataDependentScanParamType" minOccurs="0" />
          </xs:sequence></xs:complexType>
        </xs:schema>''',
        encoding="utf-8",
    )
    destination = tmp_path / "normalized.xsd"
    mr._write_qtof_xsd_without_absent_actuals(source, destination)
    root = mr.ET.parse(destination).getroot()
    names = [element.get("name") for element in root.iter() if element.get("name")]
    assert "NumOfActualsPerScan" not in names
    assert "ChargeState" in names and "DataDependentScanParamType" in names
    assert source.read_bytes() != destination.read_bytes()


def test_qtof_xsd_normalization_rejects_unvalidated_field_type(tmp_path: Path) -> None:
    source = tmp_path / "MSScan.xsd"
    source.write_text(
        '''<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema">
          <xs:complexType name="ScanRecordType"><xs:sequence>
            <xs:element name="NumOfActualsPerScan" type="xs:long" minOccurs="0" />
          </xs:sequence></xs:complexType>
        </xs:schema>''',
        encoding="utf-8",
    )
    with pytest.raises(FormatError, match="optional xs:int"):
        mr._write_qtof_xsd_without_absent_actuals(source, tmp_path / "normalized.xsd")


def test_qtof_backend_alignment_rejects_retention_time_mismatch(tmp_path: Path) -> None:
    ms_file = FakePerScanFile(
        "MSPeak.bin", xlabels=[1.0], mz=[[100.0]], intensity=[[10.0]],
        scans={"ms_level": [1]},
    )
    datadir = FakeDataDirectory([ms_file])
    reader = _open_reader(tmp_path, FakeBackend(datadir), datadir)
    reader._qtof_semantics = [{
        "ms_level": 1, "retention_time": 2.0, "peak_point_count": 1,
    }]
    with pytest.raises(FormatError, match="ScanTime disagrees"):
        reader._validate_qtof_backend_alignment()


def test_qtof_mapping_rejects_peak_count_mismatch(tmp_path: Path) -> None:
    ms_file = FakePerScanFile(
        "MSPeak.bin", xlabels=[1.0], mz=[[100.0]], intensity=[[10.0]],
        scans={"ms_level": [1]},
    )
    datadir = FakeDataDirectory([ms_file])
    reader = _open_reader(tmp_path, FakeBackend(datadir), datadir)
    reader._qtof_semantics = [{"peak_point_count": 2}]
    with pytest.raises(FormatError, match="peak count disagrees"):
        list(reader.iter_spectra())


# --------------------------------------------------------------------------- #
# Backend discovery, dependency and error paths
# --------------------------------------------------------------------------- #


def test_missing_backend_raises_dependency_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bundle = tmp_path / "sample.D"
    (bundle / "AcqData").mkdir(parents=True)

    # Ensure the real rainbow import is bypassed for this test.
    monkeypatch.setitem(sys.modules, "rainbow", None)
    try:
        with pytest.raises(DependencyError, match="rainbow-api"):
            mr.MassHunterRainbowReader(bundle)
    finally:
        sys.modules.pop("rainbow", None)


def test_lzf_profile_failure_falls_back_to_centroid_only(tmp_path: Path) -> None:
    ms_file = FakePerScanFile(
        "MSPeak.bin",
        xlabels=[0.1],
        mz=[[101.0]],
        intensity=[[613.0]],
        scans={"ms_level": [1], "polarity": ["+"]},
    )
    datadir = FakeDataDirectory([ms_file])
    backend = FakeBackend(
        datadir,
        failures=[
            ModuleNotFoundError(
                "Reading LZF-compressed MSProfile.bin (HRMS) data needs "
                "python-lzf: pip install rainbow-api[hrms]"
            )
        ],
    )
    bundle = tmp_path / "sample.D"
    (bundle / "AcqData").mkdir(parents=True)
    reader = mr.MassHunterRainbowReader(bundle, backend=backend)

    assert len(backend.calls) == 2
    assert backend.calls[0]["kwargs"] == {"hrms": True, "centroid": True}
    assert backend.calls[1]["kwargs"] == {"hrms": False, "centroid": True}
    assert list(reader.iter_spectra())[0].centroid is True


def test_lzf_fallback_still_missing_raises_dependency_error(
    tmp_path: Path,
) -> None:
    backend = FakeBackend(
        FakeDataDirectory([]),
        failures=[
            ModuleNotFoundError("needs python-lzf"),
            ModuleNotFoundError("needs python-lzf"),
        ],
    )
    bundle = tmp_path / "sample.D"
    (bundle / "AcqData").mkdir(parents=True)

    with pytest.raises(DependencyError, match="lzf|hrms"):
        mr.MassHunterRainbowReader(bundle, backend=backend)


def test_non_directory_and_missing_acqdata_rejected(tmp_path: Path) -> None:
    plain = tmp_path / "loose.D"
    plain.mkdir()
    with pytest.raises(UnsupportedFormatError, match="AcqData"):
        mr.MassHunterRainbowReader(plain, backend=FakeBackend(FakeDataDirectory([])))

    file_path = tmp_path / "file.D"
    file_path.write_text("not a bundle")
    with pytest.raises(UnsupportedFormatError, match="directory"):
        mr.MassHunterRainbowReader(file_path, backend=FakeBackend(FakeDataDirectory([])))


def test_empty_ms_acquisition_raises_format_error(tmp_path: Path) -> None:
    datadir = FakeDataDirectory([])
    bundle = tmp_path / "sample.D"
    (bundle / "AcqData").mkdir(parents=True)
    with pytest.raises(FormatError, match="No MS spectra"):
        mr.MassHunterRainbowReader(bundle, backend=FakeBackend(datadir))


def test_backend_parse_failure_maps_to_format_error(tmp_path: Path) -> None:
    class FailingBackend:
        def read(self, path: str, **kwargs: Any) -> Any:
            raise RuntimeError("corrupt MSScan.bin")

    bundle = tmp_path / "sample.D"
    (bundle / "AcqData").mkdir(parents=True)
    with pytest.raises(FormatError, match="corrupt MSScan.bin"):
        mr.MassHunterRainbowReader(bundle, backend=FailingBackend())


def test_context_manager_and_iterable_protocol(tmp_path: Path) -> None:
    ms_file = FakePerScanFile(
        "MSPeak.bin",
        xlabels=[0.1, 0.2],
        mz=[[100.0], [200.0]],
        intensity=[[10.0], [20.0]],
        scans={"ms_level": [1, 1], "polarity": ["+", "+"]},
    )
    datadir = FakeDataDirectory([ms_file])
    bundle = tmp_path / "sample.D"
    (bundle / "AcqData").mkdir(parents=True)
    with mr.MassHunterRainbowReader(
        bundle, backend=FakeBackend(datadir), _datadir=datadir
    ) as reader:
        via_iter = list(reader)
        via_method = list(reader.iter_spectra())
        # Chromatogram channel is empty for the MS-only rainbow parser.
        assert list(reader.iter_chromatograms()) == []
    assert [s.index for s in via_iter] == [0, 1]
    assert [s.index for s in via_method] == [0, 1]


@pytest.mark.real
def test_detect_layout_only() -> None:
    assert mr.detect(FIXTURE_DIR / "amber.D") is True
    assert mr.detect(FIXTURE_DIR / "orange.D") is False
    assert mr.detect(Path("/no/such/bundle.D")) is False


# --------------------------------------------------------------------------- #
# Real public fixtures (rainbow-api 1.10.0 corpus, LGPL-3.0-or-later)
# --------------------------------------------------------------------------- #


def _fixture(name: str) -> Path:
    return FIXTURE_DIR / name


@pytest.mark.skipif(not (FIXTURE_DIR / "amber.D").is_dir(), reason="amber fixture absent")
def test_real_amber_profile_bundle() -> None:
    reader = mr.MassHunterRainbowReader(_fixture("amber.D"))
    spectra = list(reader.iter_spectra())

    assert reader.metadata.scan_count == len(spectra) == 500
    for spectrum in spectra:
        assert spectrum.mz_array.shape == spectrum.intensity_array.shape
        assert np.all(np.isfinite(spectrum.intensity_array))
        assert np.all(spectrum.mz_array >= 0.0)
        assert spectrum.retention_time is not None
        assert np.isfinite(spectrum.retention_time)

    first = spectra[0]
    assert first.polarity == "negative"
    assert first.centroid is False
    assert first.ms_level == 1
    # On-disk RT is minutes; the contract stores seconds.
    assert first.retention_time == pytest.approx(0.04086667 * 60.0, rel=1e-4)


@pytest.mark.skipif(not (FIXTURE_DIR / "copper.D").is_dir(), reason="copper fixture absent")
def test_real_copper_centroid_bundle() -> None:
    reader = mr.MassHunterRainbowReader(_fixture("copper.D"))
    spectra = list(reader.iter_spectra())

    assert len(spectra) == 4
    assert reader.metadata.scan_count == 4
    for spectrum in spectra:
        assert spectrum.centroid is True
        assert spectrum.polarity == "positive"
        assert spectrum.mz_array.shape == spectrum.intensity_array.shape
        assert np.all(spectrum.mz_array >= 0.0)
        assert spectrum.retention_time is not None

    assert spectra[0].mz_array.shape[0] == 40


@pytest.mark.skipif(not (FIXTURE_DIR / "gold.D").is_dir(), reason="gold fixture absent")
def test_real_gold_centroid_bundle() -> None:
    reader = mr.MassHunterRainbowReader(_fixture("gold.D"))
    spectra = list(reader.iter_spectra())

    assert len(spectra) == 3
    assert reader.metadata.scan_count == 3
    for spectrum in spectra:
        assert spectrum.centroid is True
        assert spectrum.polarity == "positive"
        assert spectrum.mz_array.shape == spectrum.intensity_array.shape
        assert np.all(spectrum.mz_array >= 0.0)
