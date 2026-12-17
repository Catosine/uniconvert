"""Independent red-team review of explicit profile / centroid channel semantics.

Scope (independent review, kept separate from the implementer suites):

The L-1/L-2 fix in the MassHunter rainbow delegate must make the caller's
explicit ``centroid`` request the only gate for which MS channel is served,
while leaving the documented **default** centroid-first preference untouched.
This file locks the six contracts below:

1. Explicit ``centroid=False, hrms=True`` on a dual-channel bundle selects the
   ``MSProfile.bin`` view only.
2. A centroid-class file the backend still reports back is excluded under the
   profile request — classification (rainbow datafile type), not filename,
   drives the gate.
3. An explicit profile request whose profile decoder needs the missing
   ``python-lzf`` extra raises :class:`~agilent_raw.exceptions.DependencyError`;
   it must not retry with centroid enabled or silently serve centroid-only data.
4. An explicit profile request must never be silently served a centroid-only
   stream: if no profile channel decoded, the reader fails loudly.
5. The default opening still prefers the centroid channel when both channels
   are present (documented default, not a defect).
6. An advertised ``MSPeak.bin`` that decoded no usable centroid channel is
   refused rather than hidden behind the intact ``MSProfile.bin`` trace.

Boundary notes:

* This file does not modify ``src/``; failures are plain assertions, no
  ``xfail``. The only ``skipif`` guards are the rainbow wheel / fixture
  availability environment checks.
* Synthetic cases inject a scripted backend or patch ``_import_rainbow``;
  fixture-copy cases patch ``_import_rainbow`` so the on-disk header validation
  still runs.
"""
from __future__ import annotations

import importlib.util
import inspect
import shutil
import struct
import sys
from pathlib import Path
from typing import Any
from unittest import mock

import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from agilent_raw.exceptions import DependencyError, FormatError  # noqa: E402
from agilent_raw.readers import masshunter_rainbow as mr  # noqa: E402
from agilent_raw.readers.masshunter_openaraw import MassHunterReader  # noqa: E402

RAINBOW_AVAILABLE = importlib.util.find_spec("rainbow") is not None
FIX = ROOT / "tests" / "fixtures"
COPPER = FIX / "copper.D"


# --------------------------------------------------------------------------- #
# Backend / datafile fakes
# --------------------------------------------------------------------------- #


class CentroidDataFile:
    """Stand-in for rainbow ``CentroidDataFile`` (per-scan centroid axis)."""

    detector = "MS"

    def __init__(self, name: str = "MSPeak.bin", scans: int = 1) -> None:
        self.name = name
        self.xlabels = [0.1 * (i + 1) for i in range(scans)]
        self._mz = [[100.0 + i, 200.0 + i] for i in range(scans)]
        self._intensity = [[10.0 + i, 20.0 + i] for i in range(scans)]
        self.metadata: dict[str, Any] = {
            "scans": {"ms_level": [1] * scans, "polarity": ["+"] * scans}
        }

    def mass_labels(self, index: int) -> list[float]:
        return self._mz[index]

    def scan(self, index: int) -> tuple[list[float], list[float]]:
        return self._mz[index], self._intensity[index]


class ProfileDataFile:
    """Stand-in for rainbow ``ProfileDataFile`` (per-scan profile axis)."""

    detector = "MS"

    def __init__(self, name: str = "MSProfile.bin", scans: int = 1) -> None:
        self.name = name
        self.xlabels = [0.1 * (i + 1) for i in range(scans)]
        self._mz = [[823.8, 823.82, 823.84] for _ in range(scans)]
        self._intensity = [[137.0, 138.0, 137.0] for _ in range(scans)]
        self.metadata: dict[str, Any] = {
            "scans": {"ms_level": [1] * scans, "polarity": ["-"] * scans}
        }

    def mass_labels(self, index: int) -> list[float]:
        return self._mz[index]

    def scan(self, index: int) -> tuple[list[float], list[float]]:
        return self._mz[index], self._intensity[index]


class _FakeDir:
    def __init__(self, files: list[Any]) -> None:
        self.datafiles = files
        self.metadata: dict[str, Any] = {}


class _ScriptedBackend:
    """Stand-in for the rainbow module recording every ``read`` kwargs."""

    def __init__(
        self,
        datadir: _FakeDir | None = None,
        *,
        lzf_on_hrms: bool = False,
    ) -> None:
        self._datadir = datadir
        self._lzf_on_hrms = lzf_on_hrms
        self.calls: list[dict[str, Any]] = []

    def read(self, path: str, **kwargs: Any) -> _FakeDir:
        self.calls.append(kwargs)
        if kwargs.get("hrms", False) and self._lzf_on_hrms:
            raise ModuleNotFoundError("No module named 'lzf'")
        if self._datadir is None:
            raise ModuleNotFoundError("No module named 'lzf'")
        return self._datadir


def _bundle(tmp_path: Path, name: str = "sample.D") -> Path:
    bundle = tmp_path / name
    (bundle / "AcqData").mkdir(parents=True)
    return bundle


def _copy_fixture(tmp_path: Path, source: Path) -> Path:
    destination = tmp_path / source.name
    shutil.copytree(source, destination)
    return destination


# --------------------------------------------------------------------------- #
# 1. Explicit profile request selects the profile view only
# --------------------------------------------------------------------------- #


@pytest.mark.skipif(not RAINBOW_AVAILABLE, reason="rainbow-api backend not installed")
def test_explicit_profile_selects_only_profile_channel(tmp_path: Path) -> None:
    """``centroid=False, hrms=True`` keeps ``MSProfile.bin``, drops the peak view."""
    bundle = _bundle(tmp_path)
    datadir = _FakeDir([CentroidDataFile(), ProfileDataFile()])
    backend = _ScriptedBackend(datadir=datadir)

    reader = mr.MassHunterRainbowReader(
        bundle, backend=backend, centroid=False, hrms=True
    )
    try:
        selected = [f.name for f in reader._ms_files]
        assert selected == ["MSProfile.bin"], (
            f"explicit profile request served the centroid channel: {selected}"
        )
        spectra = list(reader.iter_spectra())
        assert spectra, "profile channel decoded no spectra"
        assert all(s.centroid is False for s in spectra)
        assert all(
            s.metadata["native_file"] == "MSProfile.bin" for s in spectra
        )
    finally:
        reader.close()


# --------------------------------------------------------------------------- #
# 2. Backend-mixed centroid file is still excluded under the profile request
# --------------------------------------------------------------------------- #


@pytest.mark.skipif(not RAINBOW_AVAILABLE, reason="rainbow-api backend not installed")
def test_mislabeled_centroid_file_excluded_when_profile_requested(
    tmp_path: Path,
) -> None:
    """Classification by rainbow datafile type, not by filename suffix.

    The backend returns a centroid-class file carrying a profile-looking name
    and a profile-class file carrying a peak-looking name. Under the explicit
    profile request only the profile-class file may be selected; under the
    default request only the centroid-class file may be selected.
    """
    bundle = _bundle(tmp_path)
    mislabeled_centroid = CentroidDataFile("MSProfile.bin")
    mislabeled_profile = ProfileDataFile("MSPeak.bin")
    datadir = _FakeDir([mislabeled_centroid, mislabeled_profile])

    profile_reader = mr.MassHunterRainbowReader(
        bundle, backend=_ScriptedBackend(datadir=datadir),
        centroid=False, hrms=True,
    )
    try:
        selected = [type(f).__name__ for f in profile_reader._ms_files]
        assert selected == ["ProfileDataFile"], (
            f"centroid-class file leaked into the profile-only selection: "
            f"{selected}"
        )
    finally:
        profile_reader.close()

    default_reader = mr.MassHunterRainbowReader(
        bundle, backend=_ScriptedBackend(datadir=datadir)
    )
    try:
        selected = [type(f).__name__ for f in default_reader._ms_files]
        assert selected == ["CentroidDataFile"]
    finally:
        default_reader.close()


# --------------------------------------------------------------------------- #
# 3. Explicit profile + missing lzf -> DependencyError, no centroid retry
# --------------------------------------------------------------------------- #


@pytest.mark.skipif(not RAINBOW_AVAILABLE, reason="rainbow-api backend not installed")
def test_explicit_profile_missing_lzf_raises_dependency_error(
    tmp_path: Path,
) -> None:
    """Profile-only request with the lzf extra unavailable must fail as a dep.

    The reader must not fall back to a second ``hrms=False`` read with centroid
    enabled: the requested profile channel is unavailable, and substituting a
    centroid view would silently change the acquisition semantics.
    """
    bundle = _bundle(tmp_path)
    backend = _ScriptedBackend(lzf_on_hrms=True)

    with pytest.raises(DependencyError, match="lzf|optional dependency"):
        mr.MassHunterRainbowReader(
            bundle, backend=backend, centroid=False, hrms=True
        )

    assert backend.calls, "backend.read was never invoked"
    for call in backend.calls:
        assert call.get("centroid") is False, (
            f"explicit profile request issued a centroid read: {backend.calls}"
        )
    # No profile-disabled retry that would salvage a centroid-only stream.
    assert all(call.get("hrms") is True for call in backend.calls)


# --------------------------------------------------------------------------- #
# 4. Explicit profile must not be silently served centroid-only
# --------------------------------------------------------------------------- #


@pytest.mark.skipif(not RAINBOW_AVAILABLE, reason="rainbow-api backend not installed")
def test_explicit_profile_not_served_centroid_only(tmp_path: Path) -> None:
    """Backend reports only a centroid channel; the profile request fails loudly.

    Serving the peak list anyway would be a silent downgrade from the requested
    profile view. The reader must raise rather than yield centroid spectra.
    """
    bundle = _bundle(tmp_path)
    datadir = _FakeDir([CentroidDataFile()])
    backend = _ScriptedBackend(datadir=datadir)

    with pytest.raises(FormatError, match="No MS spectra|No MS scans"):
        mr.MassHunterRainbowReader(
            bundle, backend=backend, centroid=False, hrms=True
        )

    assert backend.calls
    assert backend.calls[0].get("centroid") is False


# --------------------------------------------------------------------------- #
# 5. Default centroid-first preference is unchanged
# --------------------------------------------------------------------------- #


@pytest.mark.skipif(not RAINBOW_AVAILABLE, reason="rainbow-api backend not installed")
def test_default_request_still_prefers_centroid(tmp_path: Path) -> None:
    """Default open keeps the centroid channel when both views are advertised."""
    bundle = _bundle(tmp_path)
    datadir = _FakeDir([ProfileDataFile(), CentroidDataFile()])
    backend = _ScriptedBackend(datadir=datadir)

    reader = mr.MassHunterRainbowReader(bundle, backend=backend)
    try:
        selected = [f.name for f in reader._ms_files]
        assert selected == ["MSPeak.bin"]
        assert backend.calls[0] == {"hrms": True, "centroid": True}
        spectra = list(reader.iter_spectra())
        assert all(s.centroid is True for s in spectra)
    finally:
        reader.close()


def test_adapter_default_centroid_flag_is_true() -> None:
    """The outer adapter default matches the rainbow delegate's centroid-first
    default; ``centroid=False`` remains an explicit opt-out only.
    """
    param = inspect.signature(MassHunterReader.__init__).parameters["centroid"]
    assert param.default is True


# --------------------------------------------------------------------------- #
# 6. Damaged advertised MSPeak.bin is not replaced by the profile trace
# --------------------------------------------------------------------------- #


def _minimal_disk_bundle(tmp_path: Path) -> Path:
    """Synthetic on-disk bundle that passes the delegate's header validation."""
    bundle = tmp_path / "sample.D"
    acq = bundle / "AcqData"
    acq.mkdir(parents=True)

    # MSScan.bin: 0x5C-byte header, LE u16 magic 0x0101, record-start = end.
    scan = bytearray(0x5C)
    struct.pack_into("<H", scan, 0, 0x0101)
    struct.pack_into("<I", scan, 0x58, 0x5C)
    (acq / "MSScan.bin").write_bytes(bytes(scan))

    # MSPeak.bin: tagged 0x0103 but payload-less (decodes no centroid channel).
    peak = bytearray(4)
    struct.pack_into("<H", peak, 0, 0x0103)
    (acq / "MSPeak.bin").write_bytes(bytes(peak))

    # Intact-looking profile placeholder (minimum length only is enforced).
    (acq / "MSProfile.bin").write_bytes(b"\x00\x00\x00\x00")
    return bundle


@pytest.mark.skipif(not RAINBOW_AVAILABLE, reason="rainbow-api backend not installed")
def test_damaged_mspeak_not_hidden_behind_profile(tmp_path: Path) -> None:
    """Advertised MSPeak.bin decoded no centroid channel -> refuse, don't swap.

    The backend reports only a profile-class file; because an ``MSPeak.bin``
    was advertised on disk, the integrity guard must raise rather than register
    the intact profile trace as a stand-in for the damaged centroid channel.
    Header validation still runs: ``_import_rainbow`` is patched instead of
    injecting a backend object.
    """
    bundle = _minimal_disk_bundle(tmp_path)
    datadir = _FakeDir([ProfileDataFile()])
    backend = _ScriptedBackend(datadir=datadir)

    with mock.patch.object(mr, "_import_rainbow", return_value=backend):
        with pytest.raises(FormatError, match="MSPeak.bin|refusing to substitute"):
            mr.MassHunterRainbowReader(bundle)

    assert backend.calls, "backend.read was never invoked"


@pytest.mark.skipif(not RAINBOW_AVAILABLE, reason="rainbow-api backend not installed")
@pytest.mark.skipif(not COPPER.exists(), reason="copper fixture absent")
def test_truncated_copper_mspeak_does_not_serve_profile(
    tmp_path: Path,
) -> None:
    """Real dual-channel fixture: truncated peak must not yield profile spectra."""
    bundle = _copy_fixture(tmp_path, COPPER)
    peak = bundle / "AcqData" / "MSPeak.bin"
    peak.write_bytes(peak.read_bytes()[:20])

    with pytest.raises(FormatError):
        reader = mr.MassHunterRainbowReader(bundle)
        try:
            list(reader.iter_spectra())
        finally:
            reader.close()
