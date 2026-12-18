"""Focused regressions for the ``centroid`` default on the MassHunter composite.

Scope (this file owns only the adapter-level centroid/default contract; the
rainbow delegate's own channel-selection rules live in
``test_masshunter_rainbow.py`` / ``test_masshunter_hardening.py`` /
``test_lzf_channel_redteam.py``):

* **Default** channel preference: when the caller omits ``centroid``, the
  rainbow fallback delegate must open with ``centroid=True`` (centroid first),
  matching the rainbow delegate's own default.
* **Explicit profile request**: ``centroid=False`` must reach the rainbow
  delegate as a profile request, both when OpenARaw fails at construction and
  when it fails after opening but before yielding any spectrum.
* **OpenARaw does not consume the option**: the OpenARaw delegate is never
  handed ``centroid`` / ``hrms``; its per-scan profile/centroid flag is derived
  from the backend ``scan_mode`` record, not from the caller's preference. The
  option must not fake a centroid/profile representation on the OpenARaw path.
* **Documentation agreement**: the constructor default, the inline doc comment
  and ``docs/OPENARAW_CENTROID_DEFAULT.md`` describe the same boundary.

Boundary notes:

* This file does not modify ``src/``. Backend doubles stand in for the
  ``openaraw`` wheel and the ``rainbow`` module; no vendor binary is executed.
* Fixture-backed decoding is not required here: the contract under test is the
  option hand-off between the composite reader and its delegates.
"""
from __future__ import annotations

import inspect
import sys
import types
from pathlib import Path
from typing import Any, Iterator

import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from uniconvert.base import RawReader  # noqa: E402
from uniconvert.exceptions import FormatError  # noqa: E402
from uniconvert.models import (  # noqa: E402
    Chromatogram,
    RunMetadata,
    Spectrum,
)
from uniconvert.readers import masshunter_openaraw as mh  # noqa: E402
from uniconvert.readers import masshunter_rainbow as mr  # noqa: E402

SOURCE_FILE = SRC / "uniconvert" / "readers" / "masshunter_openaraw.py"
DOC_FILE = ROOT / "docs" / "OPENARAW_CENTROID_DEFAULT.md"


# --------------------------------------------------------------------------- #
# Doubles
# --------------------------------------------------------------------------- #


def _minimal_bundle(tmp_path: Path, name: str = "sample.d") -> Path:
    bundle = tmp_path / name
    (bundle / "AcqData").mkdir(parents=True)
    return bundle


class _FakeOpenArawRecord:
    """Stand-in for an openaraw ``Spectrum`` record exposing mapped fields."""

    def __init__(self, scan_mode: str | None = "centroid") -> None:
        self.mz = [100.0, 200.0]
        self.intensity = [10.0, 20.0]
        self.precursor = None
        self.ms_level = 1
        self.native_id = None
        self.scan_number = None
        self.extra = None
        self.scan_mode = scan_mode
        self.polarity = "+" if scan_mode == "centroid" else "-"
        self.retention_time_sec = 1.0
        self.analyzer = None
        self.filter = None
        self.total_ion_current = None
        self.reported_total_ion_current = None
        self.base_peak_mz = None
        self.base_peak_intensity = None
        self.reported_base_peak_mz = None
        self.reported_base_peak_intensity = None
        self.low_mz = None
        self.high_mz = None
        self.ion_injection_time_ms = None


class _FakeOpenArawReader:
    """Recording stand-in for the openaraw wheel reader object.

    ``read_spectrum_failure``, when set, is raised from ``read_spectrum`` to
    exercise the iter-time OpenARaw -> rainbow fallback.
    """

    def __init__(
        self,
        path: str,
        *,
        scan_modes: list[str | None] | None = None,
        read_spectrum_failure: Exception | None = None,
    ) -> None:
        self._path = Path(path)
        self._records = [
            _FakeOpenArawRecord(mode)
            for mode in (scan_modes or ["centroid"])
        ]
        self.scan_count = len(self._records)
        self._failure = read_spectrum_failure
        self.closed = False

    def run_info(self) -> dict[str, Any]:
        return {}

    def device_info(self) -> dict[str, Any]:
        return {}

    def read_spectrum(self, index: int) -> _FakeOpenArawRecord:
        if self._failure is not None:
            raise self._failure
        return self._records[index]

    def iter_spectra(self) -> Iterator[_FakeOpenArawRecord]:
        # Mirror the wrapper's iteration: pull each scan through
        # ``read_spectrum`` so a scripted failure surfaces before any yield.
        for index in range(self.scan_count):
            yield self.read_spectrum(index)

    def read_chromatograms(self) -> list[Any]:
        return []

    def close(self) -> None:
        self.closed = True


class _RecordingOpenArawFactory:
    """Replacement for :class:`MassHunterOpenArawReader` recording kwargs.

    A failing factory raises ``FormatError`` to model an OpenARaw open
    rejection; a succeeding factory builds :class:`_FakeOpenArawReader`.
    """

    def __init__(
        self,
        *,
        failure: Exception | None = None,
        scan_modes: list[str | None] | None = None,
        read_spectrum_failure: Exception | None = None,
    ) -> None:
        self.calls: list[dict[str, Any]] = []
        self._failure = failure
        self._scan_modes = scan_modes
        self._read_failure = read_spectrum_failure

    def __call__(self, path: Any, **kwargs: Any) -> _FakeOpenArawReader:
        self.calls.append({"path": str(path), "kwargs": kwargs})
        if self._failure is not None:
            raise self._failure
        return _FakeOpenArawReader(
            path,
            scan_modes=self._scan_modes,
            read_spectrum_failure=self._read_failure,
        )


class _RecordingRainbow(RawReader):
    """Rainbow-side delegate double recording the constructor kwargs it got."""

    instances: list["_RecordingRainbow"] = []

    def __init__(self, path: Any, **kwargs: Any) -> None:
        self.path = Path(path)
        self.kwargs = kwargs
        self.closed = False
        self.backend_name = "rainbow"
        type(self).instances.append(self)

    @property
    def metadata(self) -> RunMetadata:
        return RunMetadata(
            source=self.path,
            format_name="rainbow-test",
            instrument=None,
            acquisition_time=None,
            scan_count=1,
            extra={},
        )

    def iter_spectra(self) -> Iterator[Spectrum]:
        yield Spectrum(
            scan_id="rainbow-1",
            index=0,
            retention_time=1.0,
            mz_array=[100.0],
            intensity_array=[1.0],
        )

    def iter_chromatograms(self) -> Iterator[Chromatogram]:
        return iter(())

    def close(self) -> None:
        self.closed = True


def _install_fake_rainbow(monkeypatch: pytest.MonkeyPatch) -> None:
    module = types.ModuleType("uniconvert.readers.masshunter_rainbow")
    module.MassHunterRainbowReader = _RecordingRainbow
    monkeypatch.setitem(
        sys.modules, "uniconvert.readers.masshunter_rainbow", module
    )


# --------------------------------------------------------------------------- #
# Default and explicit-request hand-off
# --------------------------------------------------------------------------- #


def test_constructor_defaults_match_rainbow_delegate() -> None:
    """The composite ``centroid=True`` default matches the rainbow delegate."""

    composite_defaults = inspect.signature(
        mh.MassHunterReader.__init__
    ).parameters
    assert composite_defaults["centroid"].default is True
    assert composite_defaults["hrms"].default is True

    rainbow_defaults = inspect.signature(
        mr.MassHunterRainbowReader.__init__
    ).parameters
    assert rainbow_defaults["centroid"].default is True
    assert rainbow_defaults["hrms"].default is True


def test_default_auto_fallback_opens_rainbow_centroid_first(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Omitting ``centroid``: the rainbow fallback keeps centroid preference."""
    bundle = _minimal_bundle(tmp_path)
    openaraw = _RecordingOpenArawFactory(
        failure=FormatError("stride unsupported")
    )
    monkeypatch.setattr(mh, "MassHunterOpenArawReader", openaraw)
    _install_fake_rainbow(monkeypatch)
    _RecordingRainbow.instances.clear()

    reader = mh.MassHunterReader(bundle, backend="auto")
    try:
        assert reader.backend_name == "rainbow"
        assert len(_RecordingRainbow.instances) == 1
        rainbow_kwargs = _RecordingRainbow.instances[0].kwargs
        assert rainbow_kwargs["centroid"] is True
        assert rainbow_kwargs["hrms"] is True
    finally:
        reader.close()


@pytest.mark.parametrize("requested, expected", [(False, False), (True, True)])
def test_explicit_centroid_reaches_rainbow_at_construction(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    requested: bool,
    expected: bool,
) -> None:
    """An explicit ``centroid`` value is forwarded to the init-time rainbow."""
    bundle = _minimal_bundle(tmp_path)
    openaraw = _RecordingOpenArawFactory(
        failure=FormatError("stride unsupported")
    )
    monkeypatch.setattr(mh, "MassHunterOpenArawReader", openaraw)
    _install_fake_rainbow(monkeypatch)
    _RecordingRainbow.instances.clear()

    reader = mh.MassHunterReader(
        bundle, backend="auto", centroid=requested, hrms=True
    )
    try:
        assert reader.backend_name == "rainbow"
        rainbow_kwargs = _RecordingRainbow.instances[0].kwargs
        assert rainbow_kwargs["centroid"] is expected
        assert rainbow_kwargs["hrms"] is True
    finally:
        reader.close()


def test_explicit_centroid_false_survives_iter_time_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The profile request survives an OpenARaw failure before first yield."""
    bundle = _minimal_bundle(tmp_path)
    openaraw = _RecordingOpenArawFactory(
        read_spectrum_failure=RuntimeError("LZF invalid back reference")
    )
    monkeypatch.setattr(mh, "MassHunterOpenArawReader", openaraw)
    _install_fake_rainbow(monkeypatch)
    _RecordingRainbow.instances.clear()

    reader = mh.MassHunterReader(bundle, backend="auto", centroid=False)
    try:
        assert reader.backend_name == "openaraw"  # opened, then fails per-scan
        spectra = list(reader.iter_spectra())
        assert reader.backend_name == "rainbow"
        assert len(spectra) == 1
        rainbow_kwargs = _RecordingRainbow.instances[0].kwargs
        assert rainbow_kwargs["centroid"] is False
    finally:
        reader.close()


def test_default_kept_on_iter_time_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Omitting ``centroid``: the iter-time fallback still opens centroid."""
    bundle = _minimal_bundle(tmp_path)
    openaraw = _RecordingOpenArawFactory(
        read_spectrum_failure=RuntimeError("scan decode failed")
    )
    monkeypatch.setattr(mh, "MassHunterOpenArawReader", openaraw)
    _install_fake_rainbow(monkeypatch)
    _RecordingRainbow.instances.clear()

    reader = mh.MassHunterReader(bundle, backend="auto")
    try:
        list(reader.iter_spectra())
        assert reader.backend_name == "rainbow"
        rainbow_kwargs = _RecordingRainbow.instances[0].kwargs
        assert rainbow_kwargs["centroid"] is True
    finally:
        reader.close()


def test_forced_rainbow_keeps_explicit_profile_request(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``backend='rainbow'`` honors an explicit ``centroid=False`` directly."""
    bundle = _minimal_bundle(tmp_path)
    _install_fake_rainbow(monkeypatch)
    _RecordingRainbow.instances.clear()

    reader = mh.MassHunterReader(
        bundle, backend="rainbow", centroid=False, hrms=True
    )
    try:
        assert reader.backend_name == "rainbow"
        assert _RecordingRainbow.instances[0].kwargs["centroid"] is False
    finally:
        reader.close()


# --------------------------------------------------------------------------- #
# OpenARaw does not consume the option
# --------------------------------------------------------------------------- #


def test_openaraw_delegate_is_not_handed_centroid_or_hrms(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The channel-preference option is withheld from the OpenARaw delegate.

    Both injection routes are covered: the non-string injected-backend branch
    and the ``backend='openaraw'`` string branch. Neither may forward
    ``centroid`` / ``hrms``; the OpenARaw backend does not expose a public
    channel-preference option, so passing one would be an unsupported API call
    rather than a real preference.
    """
    bundle = _minimal_bundle(tmp_path)

    # Route 1: injected backend object (composite branch A). The patched
    # wrapper records the kwargs handed to the OpenARaw delegate; the sentinel
    # object only marks the non-string injection branch.
    sentinel = object()
    injected = _RecordingOpenArawFactory()
    monkeypatch.setattr(mh, "MassHunterOpenArawReader", injected)
    reader = mh.MassHunterReader(
        bundle, backend=sentinel, centroid=False, hrms=False
    )
    try:
        assert reader.backend_name == "openaraw"
        assert len(injected.calls) == 1
        delegated = injected.calls[0]["kwargs"]
        assert delegated["backend"] is sentinel
        assert "centroid" not in delegated
        assert "hrms" not in delegated
    finally:
        reader.close()

    # Route 2: forced openaraw string backend (composite branch B).
    forced = _RecordingOpenArawFactory()
    monkeypatch.setattr(mh, "MassHunterOpenArawReader", forced)
    reader = mh.MassHunterReader(bundle, backend="openaraw", centroid=True)
    try:
        assert reader.backend_name == "openaraw"
        delegated = forced.calls[0]["kwargs"]
        assert "centroid" not in delegated
        assert "hrms" not in delegated
    finally:
        reader.close()


@pytest.mark.parametrize(
    "scan_mode, composite_option, expected",
    [
        ("profile", True, False),   # profile record stays profile despite True
        ("centroid", False, True),  # centroid record stays centroid despite False
        (None, False, True),        # unnamed record keeps contract default
    ],
)
def test_openaraw_classification_follows_backend_scan_mode(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    scan_mode: str | None,
    composite_option: bool,
    expected: bool,
) -> None:
    """The OpenARaw spectrum flag comes from ``scan_mode``, not the option.

    The caller preference must not relabel a profile record as centroid (or
    vice versa) on the OpenARaw path.
    """
    bundle = _minimal_bundle(tmp_path)
    record_reader = _FakeOpenArawReader(
        str(bundle), scan_modes=[scan_mode]
    )
    # Injected backend namespace: the real OpenARaw wrapper resolves its
    # reader through ``backend.RawReader(path)``; the record reader stands in
    # for the wheel object.
    backend = types.SimpleNamespace(
        RawReader=lambda path, **kwargs: record_reader
    )
    reader = mh.MassHunterReader(
        bundle, backend=backend, centroid=composite_option
    )
    try:
        spectrum = next(iter(reader.iter_spectra()))
        assert spectrum.centroid is expected
        assert spectrum.metadata["scan_mode"] == scan_mode
    finally:
        reader.close()


# --------------------------------------------------------------------------- #
# Documentation / docstring agreement
# --------------------------------------------------------------------------- #


def test_source_default_and_comment_agree_on_rainbow_only_scope() -> None:
    """The source pins ``centroid=True`` and scopes the option to rainbow."""
    source = SOURCE_FILE.read_text(encoding="utf-8")
    assert "centroid: bool = True" in source
    # The option governs the rainbow fallback; OpenARaw ignores it.
    assert "rainbow" in source.lower()
    assert "ignores" in source


def test_markdown_doc_states_default_boundary() -> None:
    """The companion doc records the default, explicit profile, and scope."""
    if not DOC_FILE.exists():
        pytest.skip("historical companion report is archived outside the public source tree")
    doc = DOC_FILE.read_text(encoding="utf-8")
    # Default: centroid first when omitted.
    assert "True" in doc
    # Explicit profile request boundary.
    assert "False" in doc
    assert "profile" in doc.lower()
    # OpenARaw does not consume the option.
    assert "openaraw" in doc.lower()
    assert "rainbow" in doc.lower()
