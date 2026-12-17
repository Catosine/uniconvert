"""F-04 lzf / channel-selection red-team regressions.

Scope (independent science review, kept separate from the implementer):

* Simulate a missing ``python-lzf`` in an isolated backend stub and decide
  when a :class:`~agilent_raw.exceptions.DependencyError` is the correct
  boundary, versus when a profile request is silently served as
  centroid-only.
* The **default** preference for the centroid channel on a bundle that
  advertises one is *not* treated as a defect. The defended contract is:
  an **explicit** profile request (``centroid=False, hrms=True``) must not be
  downgraded or substituted by the centroid channel, and a profile-only
  bundle that needs lzf must report the missing dependency rather than return
  an empty acquisition.

Boundary notes:

* This file does not modify ``src/``. Gaps are plain failing tests (no
  ``xfail``); status and root cause are recorded in
  ``docs/LZF_CHANNEL_REDTEAM.md``.
* Backend stubs stand in for the ``rainbow`` module; on-disk header validation
  still runs for fixture-copy tests that patch ``_import_rainbow`` instead of
  injecting a backend object.
* Fixture-backed tests skip cleanly when the committed bundle is absent.
"""
from __future__ import annotations

import importlib.util
import shutil
import sys
from pathlib import Path
from typing import Any
from unittest import mock

import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from agilent_raw.exceptions import DependencyError  # noqa: E402
from agilent_raw.readers import masshunter_rainbow as mr  # noqa: E402

RAINBOW_AVAILABLE = importlib.util.find_spec("rainbow") is not None
FIX = ROOT / "tests" / "fixtures"

AMBER = FIX / "amber.D"
COPPER = FIX / "copper.D"


# --------------------------------------------------------------------------- #
# Backend / datafile fakes
# --------------------------------------------------------------------------- #


class _FakeFile:
    """Per-scan MS file classified by its name suffix."""

    detector = "MS"

    def __init__(self, name: str, scans: int = 1) -> None:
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


class _FakeDir:
    def __init__(self, files: list[_FakeFile]) -> None:
        self.datafiles = files
        self.metadata: dict[str, Any] = {}


class _ScriptedBackend:
    """Stand-in for the rainbow module.

    ``lzf_on_hrms`` / ``lzf_on_retry`` control when a ``ModuleNotFoundError``
    carrying the ``lzf`` marker is raised, mirroring the profile decoder's
    missing-extension failure. ``datadir`` is returned on a successful read.
    """

    def __init__(
        self,
        datadir: _FakeDir | None = None,
        *,
        lzf_on_hrms: bool = False,
        lzf_on_retry: bool = False,
    ) -> None:
        self._datadir = datadir
        self._lzf_on_hrms = lzf_on_hrms
        self._lzf_on_retry = lzf_on_retry
        self.calls: list[dict[str, Any]] = []

    def read(self, path: str, **kwargs: Any) -> _FakeDir:
        self.calls.append(kwargs)
        needs_lzf = kwargs.get("hrms", False)
        if needs_lzf and self._lzf_on_hrms:
            raise ModuleNotFoundError("No module named 'lzf'")
        if not needs_lzf and self._lzf_on_retry:
            raise ModuleNotFoundError("No module named 'lzf'")
        if self._datadir is None:
            raise ModuleNotFoundError("No module named 'lzf'")
        return self._datadir


def _copy_fixture(tmp_path: Path, source: Path) -> Path:
    destination = tmp_path / source.name
    shutil.copytree(source, destination)
    return destination


# --------------------------------------------------------------------------- #
# Correct boundaries: missing lzf surfaces DependencyError, no empty read
# --------------------------------------------------------------------------- #


@pytest.mark.skipif(not RAINBOW_AVAILABLE, reason="rainbow-api backend not installed")
@pytest.mark.skipif(not AMBER.exists(), reason="amber fixture absent")
def test_profile_only_fixture_missing_lzf_raises_dependency_error(
    tmp_path: Path,
) -> None:
    """A profile-only bundle needs lzf; missing lzf is a DependencyError.

    Amber advertises only ``MSProfile.bin``. With the profile decoder's
    extension unavailable the reader must report the missing optional
    dependency, not return an empty or centroid-synthesized acquisition.
    """
    bundle = _copy_fixture(tmp_path, AMBER)
    backend = _ScriptedBackend(lzf_on_hrms=True, lzf_on_retry=True)
    with mock.patch.object(mr, "_import_rainbow", return_value=backend):
        with pytest.raises(DependencyError, match="lzf|rainbow optional dependency"):
            mr.MassHunterRainbowReader(bundle)


@pytest.mark.skipif(not RAINBOW_AVAILABLE, reason="rainbow-api backend not installed")
@pytest.mark.skipif(not AMBER.exists(), reason="amber fixture absent")
def test_explicit_profile_request_missing_lzf_raises_dependency_error(
    tmp_path: Path,
) -> None:
    """Explicit profile request on a profile-only bundle: missing lzf errors.

    The reader must not open a reader that silently serves whatever channel
    is left; the requested profile channel is unavailable.
    """
    bundle = _copy_fixture(tmp_path, AMBER)
    backend = _ScriptedBackend(lzf_on_hrms=True)
    with mock.patch.object(mr, "_import_rainbow", return_value=backend):
        with pytest.raises(DependencyError):
            mr.MassHunterRainbowReader(bundle, centroid=False, hrms=True)


# --------------------------------------------------------------------------- #
# Default centroid preference is allowed (not a defect)
# --------------------------------------------------------------------------- #


@pytest.mark.skipif(not RAINBOW_AVAILABLE, reason="rainbow-api backend not installed")
def test_default_opening_prefers_centroid_when_both_channels_present(
    tmp_path: Path,
) -> None:
    """Default request keeps the centroid channel when the backend supplies it.

    Channel priority centroid-over-profile is the documented default; this
    test locks that behavior so it is not misread as the F-04 defect.
    """
    bundle = tmp_path / "sample.D"
    (bundle / "AcqData").mkdir(parents=True)
    datadir = _FakeDir([_FakeFile("MSPeak.bin"), _FakeFile("MSProfile.bin")])
    backend = _ScriptedBackend(datadir=datadir)

    reader = mr.MassHunterRainbowReader(bundle, backend=backend)
    try:
        selected = [f.name for f in reader._ms_files]
        assert selected == ["MSPeak.bin"]
    finally:
        reader.close()


@pytest.mark.skipif(not RAINBOW_AVAILABLE, reason="rainbow-api backend not installed")
def test_default_retry_drops_unavailable_profile_but_keeps_centroid(
    tmp_path: Path,
) -> None:
    """Default open: profile needs lzf, centroid does not; retry keeps centroid.

    Models the realistic two-phase read: the ``hrms=True`` parse fails on the
    missing extension, the retry with profile disabled succeeds on the
    centroid channel. Serving centroid-only under the *default* request is
    acceptable; the profile channel is simply unavailable.
    """
    bundle = tmp_path / "sample.D"
    (bundle / "AcqData").mkdir(parents=True)
    datadir = _FakeDir([_FakeFile("MSPeak.bin")])
    backend = _ScriptedBackend(datadir=datadir, lzf_on_hrms=True)

    reader = mr.MassHunterRainbowReader(bundle, backend=backend)
    try:
        selected = [f.name for f in reader._ms_files]
        assert selected == ["MSPeak.bin"]
        # The second read disabled profile (hrms=False) but kept centroid.
        assert any(call["hrms"] is False for call in backend.calls)
    finally:
        reader.close()


# --------------------------------------------------------------------------- #
# Gaps: explicit profile request must not be downgraded to centroid
# --------------------------------------------------------------------------- #


@pytest.mark.skipif(not RAINBOW_AVAILABLE, reason="rainbow-api backend not installed")
def test_explicit_profile_request_selects_profile_not_centroid(
    tmp_path: Path,
) -> None:
    """``centroid=False`` must honor the profile-only channel selection.

    RED-TEAM gap L-1: ``_collect_ms_files`` currently extends the selected
    list with centroid files whenever any are present, ignoring the requested
    ``centroid=False``. An explicit profile request must not be substituted
    by the centroid trace.
    """
    bundle = tmp_path / "sample.D"
    (bundle / "AcqData").mkdir(parents=True)
    datadir = _FakeDir([_FakeFile("MSPeak.bin"), _FakeFile("MSProfile.bin")])
    backend = _ScriptedBackend(datadir=datadir)

    reader = mr.MassHunterRainbowReader(
        bundle, backend=backend, centroid=False, hrms=True
    )
    try:
        selected = [f.name for f in reader._ms_files]
        assert selected == ["MSProfile.bin"], (
            f"explicit profile request served centroid channel: {selected}"
        )
    finally:
        reader.close()


@pytest.mark.skipif(not RAINBOW_AVAILABLE, reason="rainbow-api backend not installed")
@pytest.mark.skipif(not COPPER.exists(), reason="copper fixture absent")
def test_explicit_profile_does_not_request_centroid_when_peak_on_disk(
    tmp_path: Path,
) -> None:
    """``centroid=False`` must not pull a centroid read from the on-disk peak.

    RED-TEAM gap L-2: ``read_centroid = self._centroid or self._peak_on_disk``
    re-enables the centroid request whenever an ``MSPeak.bin`` is present,
    even when the caller explicitly asked for profile only. Every backend
    read for an explicit profile request must carry ``centroid=False``.
    """
    bundle = _copy_fixture(tmp_path, COPPER)
    backend = _ScriptedBackend(lzf_on_hrms=True, lzf_on_retry=True)
    with mock.patch.object(mr, "_import_rainbow", return_value=backend):
        with pytest.raises(DependencyError):
            mr.MassHunterRainbowReader(bundle, centroid=False, hrms=True)

    assert backend.calls, "backend.read was never invoked"
    for call in backend.calls:
        assert call.get("centroid") is False, (
            f"explicit profile request issued a centroid read: {backend.calls}"
        )
