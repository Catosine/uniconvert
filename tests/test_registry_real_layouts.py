"""Routing semantics for real Agilent bundle layouts.

These tests pin the evidence-based reader selection in
:func:`agilent_raw.registry.detect_reader` and the forced ``reader=`` override
in :func:`agilent_raw.open_raw`:

* Legacy ChemStation ``*.ms`` layout wins even when an ``AcqData/`` copy
  folder coexists in the same mixed bundle (real example: ``yellow.D``).
* A modern MassHunter ``AcqData/`` bundle with no legacy ``*.ms`` channel at
  the top level routes to the MassHunter reader.
* Auxiliary-only bundles route to the chromatography reader.
* An explicit ``reader=`` key forces the selected reader; an unregistered key
  raises before any reader is loaded.

Real bundles are resolved from the committed fixtures,
``AGILENT_RAW_SAMPLE_ROOT``, or the out-of-repository ``artifacts/samples``
copy. A missing bundle skips; no spectrum or chromatogram is synthesized to
stand in for it.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any, Iterator

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from agilent_raw import open_raw  # noqa: E402
from agilent_raw.base import RawReader  # noqa: E402
from agilent_raw.registry import READER_ENTRY_POINTS, detect_reader  # noqa: E402
from agilent_raw.exceptions import UnsupportedFormatError  # noqa: E402

COMMITTED_FIXTURE_DIR = ROOT / "tests" / "fixtures"
FALLBACK_SAMPLE_DIR = ROOT.parent / "artifacts" / "samples"


def _locate(bundle: str) -> Path | None:
    """Find a real bundle, skipping cleanly when none is present."""
    candidates = [COMMITTED_FIXTURE_DIR / bundle]
    env_root = os.environ.get("AGILENT_RAW_SAMPLE_ROOT")
    if env_root:
        candidates.append(Path(env_root) / bundle)
    candidates.append(FALLBACK_SAMPLE_DIR / bundle)
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return None


def _require(bundle: str) -> Path:
    path = _locate(bundle)
    if path is None:
        pytest.skip(f"real bundle not present: {bundle}")
    return path


# --------------------------------------------------------------------------- #
# Synthetic layout detection (no vendor data required)
# --------------------------------------------------------------------------- #


def _make_acqdata_bundle(tmp_path: Path) -> Path:
    bundle = tmp_path / "sample.d"
    (bundle / "AcqData").mkdir(parents=True)
    (bundle / "AcqData" / "Contents.xml").write_text("<manifest/>")
    return bundle


def _touch(bundle: Path, name: str, payload: bytes = b"\x00\x01") -> None:
    (bundle / name).write_bytes(payload)


def test_mixed_bundle_legacy_ms_wins_over_acqdata(tmp_path: Path) -> None:
    bundle = _make_acqdata_bundle(tmp_path)
    _touch(bundle, "data.ms")
    assert detect_reader(bundle) == "chemstation_ms"


def test_mixed_bundle_companion_ms_wins_over_acqdata(tmp_path: Path) -> None:
    bundle = _make_acqdata_bundle(tmp_path)
    # dataSim.ms is a legacy companion channel, not a main marker.
    _touch(bundle, "dataSim.ms")
    assert detect_reader(bundle) == "chemstation_ms"


def test_pure_acqdata_routes_to_masshunter(tmp_path: Path) -> None:
    bundle = _make_acqdata_bundle(tmp_path)
    assert detect_reader(bundle) == "masshunter_openaraw"


def test_pure_acqdata_with_ch_channel_stays_masshunter(tmp_path: Path) -> None:
    bundle = _make_acqdata_bundle(tmp_path)
    _touch(bundle, "FID1A.ch")
    assert detect_reader(bundle) == "masshunter_openaraw"


def test_legacy_ms_only_routes_to_chemstation(tmp_path: Path) -> None:
    bundle = tmp_path / "sample.d"
    bundle.mkdir()
    _touch(bundle, "MSD1.ms")
    assert detect_reader(bundle) == "chemstation_ms"


def test_auxiliary_only_routes_to_auxiliary(tmp_path: Path) -> None:
    bundle = tmp_path / "sample.d"
    bundle.mkdir()
    _touch(bundle, "ADC1A.CH")
    assert detect_reader(bundle) == "auxiliary"


def test_standalone_ms_file_routes_to_chemstation(tmp_path: Path) -> None:
    standalone = tmp_path / "data.ms"
    standalone.write_bytes(b"\x00\x01")
    assert detect_reader(standalone) == "chemstation_ms"


def test_standalone_ch_file_rejected_at_routing(tmp_path: Path) -> None:
    # The auxiliary reader supports bundle directories only. A loose .ch is a
    # capability mismatch: routing raises UnsupportedFormatError before any
    # reader is constructed, rather than returning a key that cannot open it.
    standalone = tmp_path / "ADC1A.CH"
    standalone.write_bytes(b"\x00\x01")
    with pytest.raises(UnsupportedFormatError, match="standalone channel file"):
        detect_reader(standalone)


def test_open_raw_standalone_ch_never_loads_reader(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    standalone = tmp_path / "ADC1A.CH"
    standalone.write_bytes(b"\x00\x01")

    def boom(_key: str) -> type[RawReader]:
        pytest.fail("reader loader must not be reached for a loose .ch")

    monkeypatch.setattr("agilent_raw.registry.load_reader_class", boom)
    with pytest.raises(UnsupportedFormatError, match="standalone channel file"):
        open_raw(standalone)


# --------------------------------------------------------------------------- #
# Real bundle routing
# --------------------------------------------------------------------------- #


REAL_EXPECTED: list[tuple[str, str]] = [
    ("yellow.D", "chemstation_ms"),
    ("orange.D", "chemstation_ms"),
    ("amber.D", "masshunter_openaraw"),
    ("copper.D", "masshunter_openaraw"),
    ("gold.D", "masshunter_openaraw"),
]


@pytest.mark.real
@pytest.mark.parametrize("bundle, expected", REAL_EXPECTED, ids=[b for b, _ in REAL_EXPECTED])
def test_real_bundle_routing(bundle: str, expected: str) -> None:
    path = _require(bundle)
    assert detect_reader(path) == expected


# --------------------------------------------------------------------------- #
# Real mixed bundle: both legacy channels must survive routing
# --------------------------------------------------------------------------- #


@pytest.mark.real
def test_yellow_mixed_bundle_keeps_scan_and_sim_channels() -> None:
    """yellow.D carries data.ms (Scan) + dataSim.ms (SIM) beside AcqData.

    Detection must route to the ChemStation reader; neither the Scan nor the
    SIM channel may be dropped. Reference counts are pinned in
    ``tests/golden_manifest.json`` (all 2616; Scan 1307; SIM 1309).
    """
    path = _require("yellow.D")
    assert detect_reader(path) == "chemstation_ms"

    with open_raw(path) as reader:
        assert isinstance(reader, RawReader)
        spectra = list(reader)

    assert len(spectra) == 2616

    scan = [s for s in spectra if s.metadata.get("monitoring") is False]
    sim = [s for s in spectra if s.metadata.get("monitoring") is True]
    assert len(scan) == 1307
    assert len(sim) == 1309
    # Every spectrum belongs to exactly one of the two legacy channels.
    assert len(scan) + len(sim) == len(spectra)

    scan_files = {s.metadata.get("source_file") for s in scan}
    sim_files = {s.metadata.get("source_file") for s in sim}
    assert scan_files == {"data.ms"}
    assert sim_files == {"dataSim.ms"}
    assert {s.metadata.get("scan_type") for s in scan} == {"Scan"}
    assert {s.metadata.get("scan_type") for s in sim} == {"SIM"}


@pytest.mark.real
def test_orange_legacy_bundle_opens_through_chemstation() -> None:
    path = _require("orange.D")
    with open_raw(path) as reader:
        assert isinstance(reader, RawReader)
        spectra = list(reader)

    assert len(spectra) == 469
    assert spectra[0].retention_time is not None


@pytest.mark.real
def test_amber_acqdata_bundle_opens_through_masshunter() -> None:
    path = _require("amber.D")
    with open_raw(path) as reader:
        assert isinstance(reader, RawReader)
        spectra = list(reader)

    assert len(spectra) == 500


# --------------------------------------------------------------------------- #
# Explicit reader-key override
# --------------------------------------------------------------------------- #


def _recording_class(seen: dict[str, Any], expected_key: str) -> type[RawReader]:
    class RecordingReader(RawReader):
        def __init__(self, source: Any, **options: Any) -> None:
            seen["key"] = expected_key
            seen["source"] = Path(source)
            seen["options"] = options

        @property
        def metadata(self) -> Any:
            return None

        def iter_spectra(self) -> Iterator[Any]:
            return iter(())

        def iter_chromatograms(self) -> Iterator[Any]:
            return iter(())

    return RecordingReader


def test_open_raw_reader_override_forces_selected_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bundle = _make_acqdata_bundle(tmp_path)
    # Pure AcqData would auto-detect as MassHunter; force auxiliary instead.
    assert detect_reader(bundle) == "masshunter_openaraw"

    seen: dict[str, Any] = {}
    reader_cls = _recording_class(seen, "auxiliary")

    def fake_loader(key: str) -> type[RawReader]:
        assert key == "auxiliary"
        return reader_cls

    monkeypatch.setattr("agilent_raw.registry.load_reader_class", fake_loader)
    reader = open_raw(bundle, reader="auxiliary", delay_load=True)

    assert isinstance(reader, RawReader)
    assert seen["key"] == "auxiliary"
    assert seen["source"] == Path(bundle)
    assert seen["options"] == {"delay_load": True}


def test_open_raw_unknown_reader_key_rejected_before_loading(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bundle = _make_acqdata_bundle(tmp_path)

    def boom(_key: str) -> type[RawReader]:
        pytest.fail("reader loader must not be reached for an unknown key")

    monkeypatch.setattr("agilent_raw.registry.load_reader_class", boom)
    with pytest.raises(UnsupportedFormatError, match="Unknown reader key"):
        open_raw(bundle, reader="does_not_exist")


def test_registered_reader_keys_are_stable() -> None:
    # Guard against silent renames that would break caller override strings.
    assert set(READER_ENTRY_POINTS) == {
        "chemstation_ms",
        "masshunter_openaraw",
        "auxiliary",
    }
