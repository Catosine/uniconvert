"""Hardening regressions for the ``masshunter_rainbow`` delegate.

Scope (this file owns only the rainbow delegate; the original
``test_masshunter_rainbow.py`` and the auto-fallback adapter are untouched):

* Channel selection: a dual-channel bundle advertises both ``MSPeak.bin``
  (centroid, independent per-scan m/z axis) and ``MSProfile.bin`` (profile).
  The centroid channel has priority; the profile trace must never be served
  as a stand-in for a damaged or unreadable centroid channel. Shared-grid
  legacy files are deduplicated by name and m/z axis.
* Binary validation: ``MSScan.bin`` magic, minimum header length and
  record-start pointer bounds; ``MSPeak.bin`` magic and minimum length.
* Silent-empty guard: a backend channel that decodes no usable peaks is a
  truncated/unreadable payload, not an empty acquisition.
* Array consistency: m/z and intensity arrays must carry the same length.

Two layers, mirroring the original reader suite:

* **Fake backend** tests inject a rainbow-like object graph so selection,
  classification and dedup are exercised without the wheel or a real bundle.
* **Real fixture / corrupt-copy** tests read the checked-in copper/gold/amber
  bundles and truncated copies under ``tests/fixtures/``; they skip when
  rainbow-api or the fixtures are unavailable.
"""
from __future__ import annotations

import importlib.util
import shutil
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from agilent_raw.exceptions import (  # noqa: E402
    DependencyError,
    FormatError,
)
from agilent_raw.readers import masshunter_rainbow as mr  # noqa: E402

FIXTURE_DIR = ROOT / "tests" / "fixtures"
HAS_RAINBOW = importlib.util.find_spec("rainbow") is not None

pytestmark = pytest.mark.skipif(
    not HAS_RAINBOW, reason="rainbow-api is not installed"
)

PROMPT_BOUND_SECONDS = 5.0


# --------------------------------------------------------------------------- #
# Fake rainbow object graph
# --------------------------------------------------------------------------- #


class FakePerScanFile:
    """Stand-in for ``ProfileDataFile`` / ``CentroidDataFile``."""

    detector = "MS"

    def __init__(
        self,
        name: str,
        xlabels: list[float],
        mz: list[list[float]],
        intensity: list[list[float]],
        scans: dict[str, list[Any]] | None = None,
    ) -> None:
        self.name = name
        self.xlabels = np.asarray(xlabels, dtype=np.float64)
        self._mz = [np.asarray(row, dtype=np.float64) for row in mz]
        self._intensity = [
            np.asarray(row, dtype=np.float64) for row in intensity
        ]
        self.metadata: dict[str, Any] = {"scans": dict(scans or {})}

    def mass_labels(self, index: int) -> np.ndarray:
        return self._mz[index]

    def scan(self, index: int) -> tuple[np.ndarray, np.ndarray]:
        return self._mz[index], self._intensity[index]


class FakeGridFile:
    """Stand-in for the shared-grid legacy ``DataFile``."""

    detector = "MS"

    def __init__(
        self,
        name: str,
        xlabels: list[float],
        ylabels: list[float],
        data: list[list[float]],
    ) -> None:
        self.name = name
        self.xlabels = np.asarray(xlabels, dtype=np.float64)
        self.ylabels = np.asarray(ylabels, dtype=np.float64)
        self.data = np.asarray(data, dtype=np.float64)
        self.metadata = {"scans": {}}


class FakeDataDirectory:
    def __init__(
        self, datafiles: list[Any], metadata: dict[str, Any] | None = None
    ) -> None:
        self.datafiles = datafiles
        self.metadata = dict(metadata or {})


class FakeBackend:
    """Scripted stand-in for the ``rainbow`` module."""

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


def _open_reader(
    tmp_path: Path,
    backend: Any,
    datadir: FakeDataDirectory,
    **kwargs: Any,
) -> mr.MassHunterRainbowReader:
    bundle = tmp_path / "sample.D"
    (bundle / "AcqData").mkdir(parents=True)
    return mr.MassHunterRainbowReader(
        bundle, backend=backend, _datadir=datadir, **kwargs
    )


def _centroid_file(
    name: str = "MSPeak.bin", scans: int = 2
) -> FakePerScanFile:
    return FakePerScanFile(
        name,
        xlabels=[0.1 * (i + 1) for i in range(scans)],
        mz=[[100.0 + i, 200.0 + i] for i in range(scans)],
        intensity=[[10.0 + i, 20.0 + i] for i in range(scans)],
        scans={"ms_level": [1] * scans, "polarity": ["+"] * scans},
    )


def _profile_file(
    name: str = "MSProfile.bin", scans: int = 2
) -> FakePerScanFile:
    return FakePerScanFile(
        name,
        xlabels=[0.1 * (i + 1) for i in range(scans)],
        mz=[[823.8, 823.82, 823.84] for _ in range(scans)],
        intensity=[[137.0, 138.0, 137.0] for _ in range(scans)],
        scans={"ms_level": [1] * scans, "polarity": ["-"] * scans},
    )


# --------------------------------------------------------------------------- #
# Channel selection and dedup (fake backend)
# --------------------------------------------------------------------------- #


def test_centroid_selection_keeps_only_the_peak_channel(
    tmp_path: Path,
) -> None:
    peak = _centroid_file(scans=2)
    profile = _profile_file(scans=3)
    datadir = FakeDataDirectory([peak, profile])
    reader = _open_reader(tmp_path, FakeBackend(datadir), datadir)

    spectra = list(reader.iter_spectra())
    assert [s.metadata["native_file"] for s in spectra] == [
        "MSPeak.bin",
        "MSPeak.bin",
    ]
    assert all(s.centroid is True for s in spectra)
    assert reader.metadata.scan_count == 2


def test_profile_channel_kept_for_profile_only_bundle(
    tmp_path: Path,
) -> None:
    profile = _profile_file(scans=2)
    datadir = FakeDataDirectory([profile])
    reader = _open_reader(
        tmp_path, FakeBackend(datadir), datadir, centroid=False, hrms=True
    )

    spectra = list(reader.iter_spectra())
    assert [s.metadata["native_file"] for s in spectra] == [
        "MSProfile.bin",
        "MSProfile.bin",
    ]
    assert all(s.centroid is False for s in spectra)


def test_centroid_priority_drops_duplicate_profile_view(
    tmp_path: Path,
) -> None:
    # Both views are present; the profile file must not duplicate the scans
    # already served from the centroid channel.
    peak = _centroid_file(scans=1)
    profile = _profile_file(scans=1)
    datadir = FakeDataDirectory([profile, peak])
    reader = _open_reader(tmp_path, FakeBackend(datadir), datadir)

    spectra = list(reader.iter_spectra())
    assert len(spectra) == 1
    assert spectra[0].metadata["native_file"] == "MSPeak.bin"


def test_shared_grid_files_dedup_by_name_and_axis(tmp_path: Path) -> None:
    grid_a = FakeGridFile("MSProfile.bin", [0.1, 0.2], [12.0, 13.0],
                          [[1.0, 2.0], [3.0, 4.0]])
    grid_dup = FakeGridFile("MSProfile.bin", [0.1, 0.2], [12.0, 13.0],
                            [[5.0, 6.0], [7.0, 8.0]])
    grid_other_axis = FakeGridFile(
        "MSProfile.bin", [0.1, 0.2], [99.0, 100.0], [[1.0, 2.0], [3.0, 4.0]]
    )
    datadir = FakeDataDirectory([grid_a, grid_dup, grid_other_axis])
    reader = _open_reader(tmp_path, FakeBackend(datadir), datadir)

    native = [f.name for f in reader._ms_files]
    assert native.count("MSProfile.bin") == 2  # duplicate axis removed once


def test_grid_file_uses_shared_ylabels_axis(tmp_path: Path) -> None:
    grid = FakeGridFile(
        "MSProfile.bin", [0.25, 0.5], [12.0, 13.0],
        [[204242.7, 3969.9], [100.0, 200.0]],
    )
    datadir = FakeDataDirectory([grid])
    reader = _open_reader(tmp_path, FakeBackend(datadir), datadir)

    first = next(iter(reader))
    assert first.mz_array.tolist() == [12.0, 13.0]
    assert first.intensity_array.tolist() == [204242.7, 3969.9]


def test_channel_kind_classifies_per_scan_and_grid() -> None:
    assert mr._channel_kind(_centroid_file()) == "centroid"
    assert mr._channel_kind(_profile_file()) == "profile"
    grid = FakeGridFile("MSProfile.bin", [0.1], [12.0], [[1.0]])
    assert mr._channel_kind(grid) == "grid"


def test_mismatched_array_lengths_raise_same_length(tmp_path: Path) -> None:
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


def test_empty_ms_acquisition_rejected(tmp_path: Path) -> None:
    datadir = FakeDataDirectory([])
    bundle = tmp_path / "sample.D"
    (bundle / "AcqData").mkdir(parents=True)
    with pytest.raises(FormatError, match="No MS spectra"):
        mr.MassHunterRainbowReader(
            bundle, backend=FakeBackend(datadir), _datadir=datadir
        )


def test_lzf_profile_failure_falls_back_to_centroid_only(tmp_path: Path) -> None:
    peak = _centroid_file(scans=1)
    datadir = FakeDataDirectory([peak])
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


# --------------------------------------------------------------------------- #
# Real fixtures: channel counts and per-scan values
# --------------------------------------------------------------------------- #


def _fixture(name: str) -> Path:
    return FIXTURE_DIR / name


@pytest.mark.skipif(not (_fixture("copper.D")).is_dir(), reason="copper absent")
def test_real_copper_centroid_channel_count_and_values() -> None:
    reader = mr.MassHunterRainbowReader(_fixture("copper.D"))
    try:
        spectra = list(reader.iter_spectra())
    finally:
        reader.close()

    assert len(spectra) == 4
    assert reader.metadata.scan_count == 4
    assert {s.metadata["native_file"] for s in spectra} == {"MSPeak.bin"}
    assert all(s.centroid is True for s in spectra)
    assert all(s.polarity == "positive" for s in spectra)

    first = spectra[0]
    assert first.mz_array.shape[0] == 40
    assert first.mz_array[0] == pytest.approx(101.014721, rel=1e-5)
    assert first.intensity_array[0] == pytest.approx(613.012573, rel=1e-4)
    for spectrum in spectra:
        assert spectrum.mz_array.shape == spectrum.intensity_array.shape
        assert spectrum.mz_array.dtype == np.float64


@pytest.mark.skipif(not (_fixture("gold.D")).is_dir(), reason="gold absent")
def test_real_gold_centroid_channel_count() -> None:
    reader = mr.MassHunterRainbowReader(_fixture("gold.D"))
    try:
        spectra = list(reader.iter_spectra())
    finally:
        reader.close()

    assert len(spectra) == 3
    assert reader.metadata.scan_count == 3
    assert {s.metadata["native_file"] for s in spectra} == {"MSPeak.bin"}
    assert all(s.centroid is True for s in spectra)
    assert spectra[0].mz_array.shape[0] == 40


@pytest.mark.skipif(not (_fixture("amber.D")).is_dir(), reason="amber absent")
def test_real_amber_profile_channel_kept() -> None:
    reader = mr.MassHunterRainbowReader(_fixture("amber.D"))
    try:
        spectra = list(reader.iter_spectra())
    finally:
        reader.close()

    assert len(spectra) == 500
    assert reader.metadata.scan_count == 500
    assert {s.metadata["native_file"] for s in spectra} == {"MSProfile.bin"}
    assert all(s.centroid is False for s in spectra)
    first = spectra[0]
    assert first.polarity == "negative"
    # On-disk RT is minutes; the contract stores seconds.
    assert first.retention_time == pytest.approx(0.04086667 * 60.0, rel=1e-4)


# --------------------------------------------------------------------------- #
# Corrupt copies: header, truncation and no-profile-substitution guards
# --------------------------------------------------------------------------- #


def _copy_bundle(tmp_path: Path, source: Path) -> Path:
    destination = tmp_path / source.name
    shutil.copytree(source, destination)
    return destination


@pytest.mark.skipif(not (_fixture("copper.D")).is_dir(), reason="copper absent")
def test_bad_msscan_magic_is_rejected(tmp_path: Path) -> None:
    bundle = _copy_bundle(tmp_path, _fixture("copper.D"))
    scan = bundle / "AcqData" / "MSScan.bin"
    raw = bytearray(scan.read_bytes())
    raw[0:4] = b"\xFF\xFF\x00\x00"
    scan.write_bytes(raw)

    with pytest.raises(FormatError, match="magic"):
        mr.MassHunterRainbowReader(bundle)


@pytest.mark.skipif(not (_fixture("copper.D")).is_dir(), reason="copper absent")
def test_truncated_msscan_header_rejected_promptly(tmp_path: Path) -> None:
    bundle = _copy_bundle(tmp_path, _fixture("copper.D"))
    scan = bundle / "AcqData" / "MSScan.bin"
    scan.write_bytes(scan.read_bytes()[:120])

    started = time.monotonic()
    with pytest.raises(FormatError):
        reader = mr.MassHunterRainbowReader(bundle)
        list(reader.iter_spectra())
    assert time.monotonic() - started < PROMPT_BOUND_SECONDS


@pytest.mark.skipif(not (_fixture("copper.D")).is_dir(), reason="copper absent")
def test_missing_msscan_index_rejected(tmp_path: Path) -> None:
    bundle = _copy_bundle(tmp_path, _fixture("copper.D"))
    (bundle / "AcqData" / "MSScan.bin").unlink()

    with pytest.raises(FormatError, match="MSScan.bin"):
        mr.MassHunterRainbowReader(bundle)


@pytest.mark.skipif(not (_fixture("copper.D")).is_dir(), reason="copper absent")
def test_bad_mspeak_magic_rejected(tmp_path: Path) -> None:
    bundle = _copy_bundle(tmp_path, _fixture("copper.D"))
    peak = bundle / "AcqData" / "MSPeak.bin"
    raw = bytearray(peak.read_bytes())
    raw[0:4] = b"\x99\x99\x00\x00"
    peak.write_bytes(raw)

    with pytest.raises(FormatError, match="MSPeak.bin"):
        mr.MassHunterRainbowReader(bundle)


@pytest.mark.skipif(not (_fixture("copper.D")).is_dir(), reason="copper absent")
def test_truncated_mspeak_does_not_substitute_profile(tmp_path: Path) -> None:
    # A 20-byte MSPeak.bin against a centroid bundle must fail loudly. The
    # intact MSProfile.bin trace must not be served as a stand-in channel.
    bundle = _copy_bundle(tmp_path, _fixture("copper.D"))
    peak = bundle / "AcqData" / "MSPeak.bin"
    peak.write_bytes(peak.read_bytes()[:20])

    reader = mr.MassHunterRainbowReader(bundle)
    try:
        # The damaged centroid channel is the only selected MS file; the
        # intact profile trace must not be registered as a substitute.
        selected = [getattr(f, "name", "?") for f in reader._ms_files]
        assert selected == ["MSPeak.bin"]
        with pytest.raises(FormatError):
            list(reader.iter_spectra())
    finally:
        reader.close()


@pytest.mark.skipif(not (_fixture("copper.D")).is_dir(), reason="copper absent")
def test_short_mspeak_payload_rejected(tmp_path: Path) -> None:
    bundle = _copy_bundle(tmp_path, _fixture("copper.D"))
    peak = bundle / "AcqData" / "MSPeak.bin"
    peak.write_bytes(peak.read_bytes()[:3])

    with pytest.raises(FormatError, match="truncated"):
        mr.MassHunterRainbowReader(bundle)
