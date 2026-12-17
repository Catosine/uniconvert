"""Standalone ``.ch`` / ``.uv`` channel routing and targeting regressions.

Scope
-----

* Registry: a loose ``.ch`` / ``.uv`` file (any case) routes to the auxiliary
  reader; standalone ``.ms`` still routes to the ChemStation reader; unknown
  extensions stay rejected. Directory detection and legacy ``.ms`` priority
  are unchanged.
* Auxiliary reader: when handed a single channel file, the backend opens the
  parent bundle and the reader keeps only the requested target. Matching is
  exact and case-insensitive on the resolved ``datafile.path`` when present
  (preferred), otherwise on ``datafile.name``. A missing target, an ambiguous
  match, or a target that decodes to no auxiliary channel raises
  :class:`FormatError`; ``metadata.source`` keeps the original file path.
* Real checked-in fixture: ``orange.D/ADC1A.CH`` opens directly through
  :func:`open_raw` and yields only that channel; a forged two-byte channel
  fails with a classified error, never a bare exception.
* DAD-only MassHunter layout: a ``bronze.D`` style ``AcqData`` bundle with
  ``.cg`` / ``.sp`` traces but no MS payload routes to the auxiliary reader,
  yields no spectra, and exposes the DAD chromatograms. Missing external
  samples skip; no channel or spectrum is synthesized to fill a gap.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from agilent_raw import open_raw, registry  # noqa: E402
from agilent_raw.exceptions import (  # noqa: E402
    AgilentRawError,
    FormatError,
    UnsupportedFormatError,
)
from agilent_raw.readers import auxiliary as aux  # noqa: E402

REPO_FIXTURES = ROOT / "tests" / "fixtures"
SAMPLE_ROOT = Path(
    os.environ.get(
        "AGILENT_RAW_SAMPLE_ROOT",
        "/tmp/agilent-rainbow-verify/tests/inputs",
    )
)


def _rainbow_available() -> bool:
    try:
        import rainbow  # noqa: F401
    except ImportError:
        return False
    return True


def _locate_bundle(name: str) -> Path | None:
    candidates = [
        REPO_FIXTURES / name,
        SAMPLE_ROOT / name,
        ROOT.parent / "artifacts" / "samples" / name,
    ]
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return None


# --------------------------------------------------------------------------- #
# Fakes mimicking the rainbow DataDirectory / DataFile object graph
# --------------------------------------------------------------------------- #


class FakeDataFile:
    def __init__(
        self,
        name: str,
        detector: str | None,
        xlabels: list[float],
        ylabels: list[Any],
        data: list[list[float]],
        metadata: dict[str, Any] | None = None,
        path: str | None = None,
    ) -> None:
        self.name = name
        self.detector = detector
        self.xlabels = np.asarray(xlabels, dtype=np.float64)
        self.ylabels = np.asarray(ylabels, dtype=object)
        self.data = np.asarray(data, dtype=np.float64)
        self.metadata = dict(metadata or {})
        # rainbow 1.10.0 exposes no ``path``; the field is honoured when a
        # backend variant provides it.
        self.path = path


class FakeDataDirectory:
    def __init__(
        self, datafiles: list[FakeDataFile], metadata: dict[str, Any] | None = None
    ) -> None:
        self.datafiles = datafiles
        self.metadata = dict(metadata or {})
        self.name = "sample.d"
        self.path = "/tmp/sample.d"


def _uv_file(name: str, intensity: float, path: str | None = None) -> FakeDataFile:
    return FakeDataFile(
        name, "UV", [0.0], [280.0], [[intensity]], {}, path=path
    )


# --------------------------------------------------------------------------- #
# Registry routing
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("suffix", [".ch", ".CH", ".uv", ".UV"])
def test_standalone_channel_extensions_route_auxiliary(
    tmp_path: Path, suffix: str
) -> None:
    standalone = tmp_path / f"channel{suffix}"
    standalone.write_bytes(b"\x00\x01")
    assert registry.detect_reader(standalone) == "auxiliary"


def test_standalone_ms_still_routes_chemstation(tmp_path: Path) -> None:
    standalone = tmp_path / "data.ms"
    standalone.write_bytes(b"\x00\x01")
    assert registry.detect_reader(standalone) == "chemstation_ms"


def test_standalone_unknown_extension_rejected(tmp_path: Path) -> None:
    odd = tmp_path / "run.raw"
    odd.write_bytes(b"abc")
    with pytest.raises(UnsupportedFormatError, match="Unsupported raw file"):
        registry.detect_reader(odd)


# --------------------------------------------------------------------------- #
# Reader: single-file targeting with an injected fake backend
# --------------------------------------------------------------------------- #


def _make_bundle(tmp_path: Path, channel_name: str) -> tuple[Path, Path]:
    bundle = tmp_path / "sample.d"
    bundle.mkdir()
    target = bundle / channel_name
    target.write_bytes(b"channel-payload")
    return bundle, target


def test_single_file_opens_parent_bundle_and_keeps_target_only(
    tmp_path: Path,
) -> None:
    bundle, target = _make_bundle(tmp_path, "DAD1.ch")
    target_df = _uv_file("DAD1.ch", 1.0)
    other_df = FakeDataFile(
        "FID1A.ch", "FID", [0.0], [0.0], [[2.0]], {"unit": "pA"}
    )

    captured: dict[str, str] = {}

    def backend(bundle_path: str) -> FakeDataDirectory:
        captured["bundle"] = bundle_path
        return FakeDataDirectory([target_df, other_df])

    reader = aux.AgilentChromatographyReader(target, backend=backend)
    try:
        # The backend is handed the parent bundle, not the loose file.
        assert captured["bundle"] == str(bundle)
        assert reader.metadata.source == target
        assert reader.metadata.extra["detectors"] == ["UV"]
        chroms = list(reader.iter_chromatograms())
    finally:
        reader.close()

    assert [c.metadata["native_file"] for c in chroms] == ["DAD1.ch"]
    assert chroms[0].intensities.tolist() == [1.0]


def test_single_file_name_match_is_case_insensitive(tmp_path: Path) -> None:
    bundle, target = _make_bundle(tmp_path, "DAD1.CH")
    df = _uv_file("dad1.ch", 1.0)

    reader = aux.AgilentChromatographyReader(
        target, backend=lambda _b: FakeDataDirectory([df])
    )
    try:
        chroms = list(reader.iter_chromatograms())
    finally:
        reader.close()
    assert [c.metadata["native_file"] for c in chroms] == ["dad1.ch"]


def test_single_file_prefers_resolved_path_match(tmp_path: Path) -> None:
    bundle, target = _make_bundle(tmp_path, "DAD1.ch")
    # Name differs from the target, but the resolved path matches.
    path_df = _uv_file("renamed.ch", 1.0, path=str(bundle / "DAD1.ch"))
    other_df = _uv_file("DAD1.ch", 2.0)

    reader = aux.AgilentChromatographyReader(
        target, backend=lambda _b: FakeDataDirectory([path_df, other_df])
    )
    try:
        chroms = list(reader.iter_chromatograms())
    finally:
        reader.close()
    # Path-preferred match wins over the same-name decoy.
    assert [c.metadata["native_file"] for c in chroms] == ["renamed.ch"]
    assert chroms[0].intensities.tolist() == [1.0]


def test_single_file_no_match_is_format_error(tmp_path: Path) -> None:
    bundle, target = _make_bundle(tmp_path, "DAD1.ch")
    other_df = _uv_file("OTHER1.ch", 1.0)

    with pytest.raises(FormatError, match="no channel file matching"):
        aux.AgilentChromatographyReader(
            target, backend=lambda _b: FakeDataDirectory([other_df])
        )


def test_single_file_ambiguous_match_is_format_error(tmp_path: Path) -> None:
    bundle, target = _make_bundle(tmp_path, "DAD1.ch")
    decoy_a = _uv_file("DAD1.ch", 1.0)
    decoy_b = _uv_file("DAD1.ch", 2.0)

    with pytest.raises(FormatError, match="ambiguous match"):
        aux.AgilentChromatographyReader(
            target, backend=lambda _b: FakeDataDirectory([decoy_a, decoy_b])
        )


def test_single_file_ms_target_yields_no_channel_format_error(
    tmp_path: Path,
) -> None:
    bundle, target = _make_bundle(tmp_path, "DAD1.ch")
    ms_df = FakeDataFile("DAD1.ch", "MS", [0.0], [280.0], [[1.0]])

    reader = aux.AgilentChromatographyReader(
        target, backend=lambda _b: FakeDataDirectory([ms_df])
    )
    try:
        with pytest.raises(FormatError, match="no auxiliary channel decoded"):
            list(reader.iter_chromatograms())
    finally:
        reader.close()


# --------------------------------------------------------------------------- #
# Real checked-in fixture
# --------------------------------------------------------------------------- #


@pytest.mark.real
def test_real_orange_standalone_channel_opens_only_target() -> None:
    channel = REPO_FIXTURES / "orange.D" / "ADC1A.CH"
    if not channel.is_file():
        pytest.skip(f"standalone channel absent: {channel}")
    if not _rainbow_available():
        pytest.skip("rainbow-api backend not installed")

    assert registry.detect_reader(channel) == "auxiliary"

    with open_raw(channel) as reader:
        assert reader.metadata.source == channel
        spectra = list(reader.iter_spectra())
        chroms = list(reader.iter_chromatograms())

    assert spectra == []
    assert len(chroms) == 1
    assert chroms[0].metadata["native_file"] == "ADC1A.CH"
    assert chroms[0].metadata["detector"] == "ELSD"


@pytest.mark.real
def test_forged_two_byte_channel_classified_error(tmp_path: Path) -> None:
    bundle = tmp_path / "forge.d"
    bundle.mkdir()
    forged = bundle / "ADC1A.CH"
    forged.write_bytes(b"\x00\x01")

    assert registry.detect_reader(forged) == "auxiliary"
    # Any decode failure must stay inside the AgilentRawError family; a bare
    # ValueError / OSError leaking out is a contract violation.
    with pytest.raises(AgilentRawError):
        open_raw(forged)


# --------------------------------------------------------------------------- #
# DAD-only MassHunter AcqData bundle (external sample; skips when absent)
# --------------------------------------------------------------------------- #


@pytest.mark.real
@pytest.mark.external
def test_bronze_dad_only_acqdata_routes_auxiliary() -> None:
    bundle = _locate_bundle("bronze.D")
    if bundle is None:
        pytest.skip("bronze.D sample bundle absent")
    if not _rainbow_available():
        pytest.skip("rainbow-api backend not installed")

    # No MSScan.bin / MSProfile.bin / MSPeak.bin: the DAD-only AcqData layout
    # routes to the auxiliary reader instead of failing in the MS reader.
    assert registry.detect_reader(bundle) == "auxiliary"

    with open_raw(bundle) as reader:
        assert list(reader.iter_spectra()) == []
        chroms = list(reader.iter_chromatograms())

    cg = [
        c for c in chroms if c.metadata["native_file"].lower().endswith(".cg")
    ]
    sp = [
        c for c in chroms if c.metadata["native_file"].lower().endswith(".sp")
    ]
    # 5 DAD chromatogram traces (.cg) plus the 181-wavelength DAD spectral
    # file (.sp); no MS spectrum is synthesized for this acquisition.
    assert len(cg) == 5
    assert len(sp) == 181
    assert len(chroms) == len(cg) + len(sp)
