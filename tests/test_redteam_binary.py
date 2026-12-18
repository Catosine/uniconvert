"""Red-team binary attack regressions for the Agilent readers.

Scope (second independent review, kept separate from the implementer):

* Registry wiring: registered reader class names must resolve to concrete
  :class:`~agilent_raw.base.RawReader` subclasses, and ``open_raw`` must return
  a ``RawReader`` instance.
* Real checked-in acquisitions under ``tests/fixtures``: MassHunter bundles
  (``copper.D``, ``gold.D``, ``amber.D``) and the legacy ChemStation bundle
  (``orange.D``).
* Backend fallback: when OpenARaw rejects a bundle, the ``auto`` backend must
  try rainbow; forced backends must not silently switch; a total failure must
  surface an aggregated :class:`AgilentRawError`, never an empty acquisition.
* Decoded-spectrum invariants: per-scan m/z axis, dtype/shape, finiteness,
  polarity/ms-level vocabulary, acquisition order, seconds-based retention time.
* Binary decoding invariants: little-endian MassHunter tags, big-endian legacy
  ``.ms`` magic/header, footer/stride bounds.
* Malformed inputs: empty file/directory, truncated payloads, bad magic,
  missing index file, mismatched array lengths, non-finite values, negative
  m/z, and an oversized declared point count that must not trigger an
  out-of-memory allocation.

Evidence for the on-disk layout this suite guards:

* ChemStation ``.ms``: https://github.com/evanyeyeye/rainbow/blob/main/rainbow/agilent/chemstation.py
* MassHunter ``AcqData``: https://github.com/openreadout/openreadout/blob/main/crates/openreadout-agilent-ms/src/layout.rs
* OpenARaw format notes: https://sigilweaver.app/openaraw/docs/format/msscan
* Prior reverse-engineering review: ``artifacts/reverse_engineering.md`` in the
  parent session workspace.

This file owns only red-team regressions. It must not modify ``src/``; reader
implementation gaps are surfaced as failing tests and recorded in
``docs/RED_TEAM_BINARY.md``.
"""
from __future__ import annotations

import shutil
import struct
import sys
import time
import types
from pathlib import Path
from typing import Any, Iterator

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from agilent_raw import registry  # noqa: E402
from agilent_raw.base import RawReader  # noqa: E402
from agilent_raw.exceptions import (  # noqa: E402
    AgilentRawError,
    DependencyError,
    FormatError,
    UnsupportedFormatError,
)
from agilent_raw.models import (  # noqa: E402
    Chromatogram,
    RunMetadata,
    Spectrum,
)
from agilent_raw.readers import masshunter_openaraw as mh_adapter  # noqa: E402
from agilent_raw.registry import open_raw  # noqa: E402

FIX = ROOT / "tests" / "fixtures"

COPPER = FIX / "copper.D"
GOLD = FIX / "gold.D"
AMBER = FIX / "amber.D"
ORANGE = FIX / "orange.D"

MASSHUNTER_BUNDLES = [COPPER, GOLD, AMBER]

#: Wall-clock bound for a malformed input: the reader must reject it promptly
#: instead of spinning or allocating on an untrusted length field.
PROMPT_BOUND_SECONDS = 5.0


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #


def _copy_bundle(tmp_path: Path, source: Path) -> Path:
    destination = tmp_path / source.name
    shutil.copytree(source, destination)
    return destination


def _minimal_bundle(tmp_path: Path, name: str = "sample.d") -> Path:
    bundle = tmp_path / name
    (bundle / "AcqData").mkdir(parents=True)
    return bundle


# --------------------------------------------------------------------------- #
# Synthetic legacy ``.ms`` image (sequential-walk path, no footer index)
# --------------------------------------------------------------------------- #

_LEGACY_MAGIC = 0x01320000
_LEGACY_DATA_START = 754


def _encode_legacy_intensity(base: int, power: int) -> int:
    """Pack a ChemStation intensity: 2-bit eight-power head + 14-bit base."""
    return (power << 14) | (base & 0x3FFF)


def _legacy_segment(
    time_ms: int,
    pairs: list[tuple[int, int]],
    scan_type: int,
    tic: int,
) -> bytes:
    count = len(pairs)
    out = struct.pack(">H", (18 + count * 4 + 10) // 2)
    out += struct.pack(">I", time_ms)
    out += bytes([0, 0, 0, scan_type, 0, 0])
    out += struct.pack(">H", count)
    out += bytes(4)
    for mz_raw, encoded in pairs:
        out += struct.pack(">HH", mz_raw, encoded)
    out += bytes(6)
    out += struct.pack(">I", tic)
    return out


def _build_legacy_ms(segments: list[dict[str, Any]]) -> bytes:
    header = bytearray(0x300)
    struct.pack_into(">I", header, 0, _LEGACY_MAGIC)
    file_type = "MSD Spectral File"
    header[4] = len(file_type)
    header[5 : 5 + len(file_type)] = file_type.encode("ascii")
    struct.pack_into(">H", header, 0x10A, (_LEGACY_DATA_START + 2) // 2)
    struct.pack_into(">I", header, 0x104, 0)  # no footer index: sequential walk
    struct.pack_into(">I", header, 0x116, len(segments))
    body = b"".join(_legacy_segment(**seg) for seg in segments)
    return bytes(header[:_LEGACY_DATA_START]) + body


def _two_channel_legacy_bundle(tmp_path: Path) -> Path:
    """Scan channel (``data.ms``) + SIM companion (``dataSim.ms``), mirroring
    the yellow GC-MS layout: 1 Scan scan and 1 SIM scan.
    """
    bundle = tmp_path / "yellow-like.D"
    bundle.mkdir()
    (bundle / "data.ms").write_bytes(
        _build_legacy_ms(
            [
                {
                    "time_ms": 1000,
                    "pairs": [(2000, _encode_legacy_intensity(100, 0))],
                    "scan_type": 1,
                    "tic": 1000,
                }
            ]
        )
    )
    (bundle / "dataSim.ms").write_bytes(
        _build_legacy_ms(
            [
                {
                    "time_ms": 2000,
                    "pairs": [(2620, _encode_legacy_intensity(200, 0))],
                    "scan_type": 3,
                    "tic": 2000,
                }
            ]
        )
    )
    return bundle


def _records(reader: RawReader) -> list[Spectrum]:
    return list(reader.iter_spectra())


# --------------------------------------------------------------------------- #
# Registry wiring: entry-point class names and isinstance checks
# --------------------------------------------------------------------------- #


def test_registry_entry_points_declare_known_reader_classes() -> None:
    assert set(registry.READER_ENTRY_POINTS) == {
        "masshunter_openaraw",
        "chemstation_ms",
        "auxiliary",
    }
    assert registry.READER_ENTRY_POINTS["masshunter_openaraw"] == (
        "agilent_raw.readers.masshunter_openaraw",
        "MassHunterReader",
    )
    assert registry.READER_ENTRY_POINTS["chemstation_ms"] == (
        "agilent_raw.readers.chemstation_ms",
        "ChemStationMSReader",
    )
    assert registry.READER_ENTRY_POINTS["auxiliary"] == (
        "agilent_raw.readers.auxiliary",
        "AgilentChromatographyReader",
    )


def test_load_masshunter_reader_class_is_raw_reader_subclass() -> None:
    cls = registry.load_reader_class("masshunter_openaraw")
    assert cls.__name__ == "MassHunterReader"
    assert issubclass(cls, RawReader)


def test_load_chemstation_reader_class_is_raw_reader_subclass() -> None:
    # Gap: the chemstation_ms reader module is referenced by the registry but
    # not yet implemented. Contract: it must expose ChemStationMSReader and
    # that class must subclass RawReader.
    cls = registry.load_reader_class("chemstation_ms")
    assert cls.__name__ == "ChemStationMSReader"
    assert issubclass(cls, RawReader)


def test_load_auxiliary_reader_class_is_raw_reader_subclass() -> None:
    cls = registry.load_reader_class("auxiliary")
    assert issubclass(cls, RawReader)


# --------------------------------------------------------------------------- #
# Container auto-detection on the real fixtures
# --------------------------------------------------------------------------- #


@pytest.mark.real
@pytest.mark.parametrize("bundle", MASSHUNTER_BUNDLES)
def test_detect_real_masshunter_bundles(bundle: Path) -> None:
    assert registry.detect_reader(bundle) == "masshunter_openaraw"


@pytest.mark.real
def test_detect_real_chemstation_bundle() -> None:
    assert registry.detect_reader(ORANGE) == "chemstation_ms"


# --------------------------------------------------------------------------- #
# Scan / SIM channel retention and filter metadata (yellow GC-MS regression)
#
# Root cause recorded by the integrator: a simultaneous Scan+SIM run holds
# two recordings (yellow: 1307 Scan + 1309 SIM = 2616). The reader default
# must retain both; dropping the SIM companion to make a test pass is a bug.
# Separate comparison is done by an explicit scan-type filter recorded in
# metadata, not by reader-side pre-filtering.
# --------------------------------------------------------------------------- #


def test_default_bundle_retains_scan_and_sim_channels(tmp_path: Path) -> None:
    bundle = _two_channel_legacy_bundle(tmp_path)
    reader = open_raw(bundle)
    try:
        spectra = _records(reader)
        # No channel silently dropped: Scan + SIM both present.
        assert reader.metadata.scan_count == 2
        assert sorted(reader.metadata.extra["channels"]) == [
            "data.ms",
            "dataSim.ms",
        ]
        # Default run carries no monitoring/scan-type filter.
        assert reader.metadata.extra["main_only"] is False
        assert reader.metadata.extra["monitoring_filter"] is None
        assert reader.metadata.extra["scan_types_filter"] is None
        sources = [s.metadata.get("source_file") for s in spectra]
        assert sorted(sources) == ["data.ms", "dataSim.ms"]
    finally:
        reader.close()


def test_sim_scan_type_and_monitoring_metadata_preserved(
    tmp_path: Path,
) -> None:
    bundle = _two_channel_legacy_bundle(tmp_path)
    reader = open_raw(bundle)
    try:
        spectra = {
            s.metadata["source_file"]: s for s in _records(reader)
        }
        scan = spectra["data.ms"]
        sim = spectra["dataSim.ms"]
        assert scan.metadata["scan_type"] == "Scan"
        assert scan.metadata["monitoring"] is False
        assert sim.metadata["scan_type"] == "SIM"
        assert sim.metadata["monitoring"] is True
        # Per-scan native file tag keeps the two recordings separable.
        assert scan.scan_id == "data.ms:1"
        assert sim.scan_id == "dataSim.ms:1"
    finally:
        reader.close()


def test_explicit_monitoring_filter_keeps_only_requested_type(
    tmp_path: Path,
) -> None:
    bundle = _two_channel_legacy_bundle(tmp_path)

    sim_only = open_raw(bundle, monitoring=True)
    try:
        sim_spectra = _records(sim_only)
        assert len(sim_spectra) == 1
        assert sim_spectra[0].metadata["scan_type"] == "SIM"
        assert sim_only.metadata.extra["monitoring_filter"] is True
    finally:
        sim_only.close()

    scan_only = open_raw(bundle, monitoring=False)
    try:
        scan_spectra = _records(scan_only)
        assert len(scan_spectra) == 1
        assert scan_spectra[0].metadata["scan_type"] == "Scan"
        assert scan_only.metadata.extra["monitoring_filter"] is False
    finally:
        scan_only.close()


@pytest.mark.real
def test_real_orange_scan_type_metadata_present_on_every_scan() -> None:
    reader = open_raw(ORANGE)
    try:
        spectra = _records(reader)
        assert len(spectra) > 0
        for spectrum in spectra:
            assert spectrum.metadata.get("scan_type"), (
                "every scan must carry its scan-type label"
            )
    finally:
        reader.close()


def test_detect_rejects_empty_file_and_directory_and_unknown(tmp_path: Path) -> None:
    empty_file = tmp_path / "data.ms"
    empty_file.write_bytes(b"")
    with pytest.raises(FormatError, match="empty"):
        registry.detect_reader(empty_file)

    empty_dir = tmp_path / "empty.d"
    empty_dir.mkdir()
    with pytest.raises(FormatError, match="empty"):
        registry.detect_reader(empty_dir)

    weird = tmp_path / "weird.d"
    weird.mkdir()
    (weird / "notes.txt").write_text("nothing vendor-like here")
    with pytest.raises(UnsupportedFormatError):
        registry.detect_reader(weird)


def test_detect_missing_path_raises() -> None:
    with pytest.raises(AgilentRawError, match="does not exist"):
        registry.detect_reader("/no/such/place/run.d")


# --------------------------------------------------------------------------- #
# Real acquisition: open and decoded-spectrum invariants
# --------------------------------------------------------------------------- #


def _assert_spectrum_invariants(spectrum: Spectrum, position: int) -> None:
    assert isinstance(spectrum, Spectrum)
    assert isinstance(spectrum.scan_id, str) and spectrum.scan_id
    assert spectrum.index == position
    assert isinstance(spectrum.ms_level, int) and spectrum.ms_level >= 1
    assert spectrum.polarity in {"positive", "negative", "unknown"}
    assert isinstance(spectrum.centroid, bool)
    assert isinstance(spectrum.metadata, dict)

    mz = spectrum.mz_array
    intensity = spectrum.intensity_array
    assert mz.dtype == np.float64
    assert intensity.dtype == np.float64
    assert mz.ndim == 1
    assert intensity.ndim == 1
    assert mz.shape[0] == intensity.shape[0]
    assert np.all(np.isfinite(mz)), f"m/z contains non-finite values: {mz}"
    assert np.all(np.isfinite(intensity)), f"intensity contains non-finite values"
    assert np.all(mz >= 0), "negative m/z value present"
    assert np.all(mz <= 20000.0), "m/z outside a plausible mass range"
    # Per-scan m/z axis must be ordered (centroid ascending, profile grid
    # non-decreasing); this guards against a swapped/garbled peak block.
    assert np.all(np.diff(mz) >= 0), "m/z axis is not monotonic"

    rt = spectrum.retention_time
    if rt is not None:
        assert np.isfinite(rt) and rt >= 0.0, f"bad retention time: {rt}"
        # Contract: retention time is seconds. A multi-hour upper bound keeps
        # the minute-vs-second regression detectable without rejecting long runs.
        assert rt < 86400.0


@pytest.mark.real
@pytest.mark.parametrize("bundle", MASSHUNTER_BUNDLES)
def test_open_real_masshunter_bundle_yields_spectra(bundle: Path) -> None:
    reader = open_raw(bundle)
    try:
        spectra = _records(reader)
    finally:
        reader.close()
    assert len(spectra) > 0, "refuse to return a silent empty acquisition"
    for position, spectrum in enumerate(spectra):
        _assert_spectrum_invariants(spectrum, position)


@pytest.mark.real
def test_open_real_chemstation_bundle_yields_spectra() -> None:
    reader = open_raw(ORANGE)
    try:
        spectra = _records(reader)
    finally:
        reader.close()
    assert len(spectra) > 0
    for position, spectrum in enumerate(spectra):
        _assert_spectrum_invariants(spectrum, position)


@pytest.mark.real
def test_real_copper_auto_path_falls_back_to_rainbow_backend() -> None:
    # OpenARaw 2.0.0 rejects this fixture's stride; the ``auto`` reader must
    # record the rainbow delegate as the backend that actually decoded it.
    reader = open_raw(COPPER, backend="auto")
    try:
        assert reader.backend_name == "rainbow"
        assert len(_records(reader)) > 0
    finally:
        reader.close()


@pytest.mark.real
def test_metadata_scan_count_matches_iteration(tmp_path: Path) -> None:
    reader = open_raw(COPPER)
    try:
        spectra = _records(reader)
        assert reader.metadata.scan_count == len(spectra)
        assert reader.metadata.format_name
    finally:
        reader.close()


@pytest.mark.real
def test_spectra_preserve_acquisition_order() -> None:
    reader = open_raw(GOLD)
    try:
        spectra = _records(reader)
    finally:
        reader.close()
    assert [s.index for s in spectra] == list(range(len(spectra)))


# --------------------------------------------------------------------------- #
# Backend selection and OpenARaw -> rainbow fallback
# --------------------------------------------------------------------------- #


class _FakeBackendReader:
    """Minimal backend reader standing in for the openaraw wheel object."""

    def __init__(self, path: str, spectra: list[Any] | None = None) -> None:
        self.path = path
        self.scan_count = len(spectra or [])
        self._spectra = spectra or []

    def read_spectrum(self, index: int) -> Any:
        return self._spectra[index]

    def read_chromatograms(self) -> list[Any]:
        return []

    def run_info(self) -> dict[str, Any]:
        return {}

    def device_info(self) -> dict[str, Any]:
        return {}


class _FakeRainbowReader(RawReader):
    """Rainbow-side reader double used to exercise the fallback path."""

    def __init__(self, path: str | Path, **kwargs: Any) -> None:
        self.path = Path(path)
        self.kwargs = kwargs
        self.closed = False
        self.backend_name = "rainbow"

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


def _install_fake_rainbow_module(monkeypatch: pytest.MonkeyPatch, reader_cls: type) -> None:
    module = types.ModuleType("agilent_raw.readers.masshunter_rainbow")
    module.MassHunterRainbowReader = reader_cls
    monkeypatch.setitem(sys.modules, "agilent_raw.readers.masshunter_rainbow", module)


@pytest.mark.real
def test_forced_openaraw_rejects_unsupported_stride_fixtures() -> None:
    # Documented trigger condition: OpenARaw 2.0.0 cannot determine a record
    # stride for these public fixtures, so the auto path must fall back rather
    # than report a decoded-but-empty acquisition.
    with pytest.raises((AgilentRawError, FormatError, RuntimeError)):
        open_raw(COPPER, backend="openaraw")


def test_auto_falls_back_to_rainbow_when_openaraw_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bundle = _minimal_bundle(tmp_path)

    class _BoomOpenAraw:
        def __init__(self, path: Any, **kwargs: Any) -> None:
            raise FormatError("stride unsupported")

    monkeypatch.setattr(mh_adapter, "MassHunterOpenArawReader", _BoomOpenAraw)
    _install_fake_rainbow_module(monkeypatch, _FakeRainbowReader)

    reader = mh_adapter.MassHunterReader(bundle, backend="auto")
    try:
        assert reader.backend_name == "rainbow"
        spectra = _records(reader)
        assert len(spectra) == 1
    finally:
        reader.close()


def test_forced_rainbow_backend_uses_rainbow(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bundle = _minimal_bundle(tmp_path)
    _install_fake_rainbow_module(monkeypatch, _FakeRainbowReader)

    reader = mh_adapter.MassHunterReader(bundle, backend="rainbow")
    try:
        assert reader.backend_name == "rainbow"
        assert len(_records(reader)) == 1
    finally:
        reader.close()


def test_forced_openaraw_does_not_silently_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bundle = _minimal_bundle(tmp_path)
    rainbow_called = False

    class _BoomOpenAraw:
        def __init__(self, path: Any, **kwargs: Any) -> None:
            raise FormatError("stride unsupported")

    class _SpyRainbow(_FakeRainbowReader):
        def __init__(self, path: Any, **kwargs: Any) -> None:
            nonlocal rainbow_called
            rainbow_called = True
            super().__init__(path, **kwargs)

    monkeypatch.setattr(mh_adapter, "MassHunterOpenArawReader", _BoomOpenAraw)
    _install_fake_rainbow_module(monkeypatch, _SpyRainbow)

    with pytest.raises((AgilentRawError, FormatError)):
        mh_adapter.MassHunterReader(bundle, backend="openaraw")
    assert rainbow_called is False, "forced openaraw must not switch to rainbow"


def test_both_backends_failing_raises_aggregated_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bundle = _minimal_bundle(tmp_path)

    class _BoomOpenAraw:
        def __init__(self, path: Any, **kwargs: Any) -> None:
            raise FormatError("openaraw: stride unsupported")

    class _BoomRainbow:
        def __init__(self, path: Any, **kwargs: Any) -> None:
            raise RuntimeError("rainbow: no usable parser either")

    monkeypatch.setattr(mh_adapter, "MassHunterOpenArawReader", _BoomOpenAraw)
    _install_fake_rainbow_module(monkeypatch, _BoomRainbow)

    with pytest.raises(AgilentRawError, match="openaraw") as excinfo:
        mh_adapter.MassHunterReader(bundle, backend="auto")
    assert "rainbow" in str(excinfo.value)


def test_unknown_backend_option_rejected(tmp_path: Path) -> None:
    bundle = _minimal_bundle(tmp_path)
    with pytest.raises(ValueError, match="backend"):
        mh_adapter.MassHunterReader(bundle, backend="vendor-dll")


# --------------------------------------------------------------------------- #
# Binary layout invariants read straight off the checked-in fixtures
# --------------------------------------------------------------------------- #


@pytest.mark.real
@pytest.mark.parametrize(
    ("bundle", "filename", "tag"),
    [
        (COPPER, "MSScan.bin", 0x0101),
        (COPPER, "MSPeak.bin", 0x0103),
        (COPPER, "MSProfile.bin", 0x0102),
        (AMBER, "MSMassCal.bin", 0x0104),
    ],
)
def test_masshunter_bin_tags_are_little_endian(
    bundle: Path, filename: str, tag: int
) -> None:
    scan_bin = bundle / "AcqData" / filename
    if not scan_bin.exists():
        pytest.skip(f"{filename} not in fixture")
    raw = scan_bin.read_bytes()
    assert struct.unpack("<H", raw[:2])[0] == tag
    # The LE u32 view must agree with the LE u16 tag (high half is zero).
    assert struct.unpack("<I", raw[:4])[0] == tag


@pytest.mark.real
def test_masshunter_msscan_global_header_size_field() -> None:
    raw = (COPPER / "AcqData" / "MSScan.bin").read_bytes()
    ghs = struct.unpack("<I", raw[0x58:0x5C])[0]
    assert ghs == 0xE4  # 228-byte global header observed in the fixtures
    assert len(raw) >= ghs


@pytest.mark.real
def test_legacy_ms_magic_is_big_endian_and_type_string() -> None:
    raw = (ORANGE / "MSD1.MS").read_bytes()
    magic = struct.unpack(">I", raw[:4])[0]
    assert magic == 0x01320000
    type_len = raw[4]
    assert raw[5 : 5 + type_len].decode("ascii") == "MSD Spectral File"


@pytest.mark.real
def test_legacy_ms_header_offsets_are_big_endian() -> None:
    raw = (ORANGE / "MSD1.MS").read_bytes()
    header_words = struct.unpack(">H", raw[0x10A:0x10C])[0]
    body_offset = header_words * 2 - 2
    assert 0 < body_offset < len(raw)
    scan_count = struct.unpack(">I", raw[0x116:0x11A])[0]
    assert scan_count > 0
    # First legacy scan record: BE u16 length, BE u32 time(ms), BE u16 pairs.
    record_len = struct.unpack(">H", raw[body_offset : body_offset + 2])[0]
    pair_count = struct.unpack(
        ">H", raw[body_offset + 12 : body_offset + 14]
    )[0]
    assert record_len > 0 and pair_count > 0
    # Record body must fit inside the file (footer bounds the declared scan).
    assert body_offset + record_len * 2 <= len(raw)


# --------------------------------------------------------------------------- #
# Malformed and attack inputs (black-box, copies of real fixtures)
# --------------------------------------------------------------------------- #


@pytest.mark.real
def test_bad_magic_tag_is_rejected(tmp_path: Path) -> None:
    # RED-TEAM finding G1 (closed, see docs/RED_TEAM_BINARY.md): rewriting
    # the LE tag at offset 0 must invalidate the bundle. Baseline once decoded
    # despite an invalid MSScan tag; the current reader rejects it.
    bundle = _copy_bundle(tmp_path, COPPER)
    scan = bundle / "AcqData" / "MSScan.bin"
    raw = bytearray(scan.read_bytes())
    raw[0:4] = b"\xFF\xFF\x00\x00"
    scan.write_bytes(raw)
    with pytest.raises((FormatError, UnsupportedFormatError, AgilentRawError)):
        open_raw(bundle)


@pytest.mark.real
def test_truncated_msscan_bin_raises_promptly(tmp_path: Path) -> None:
    bundle = _copy_bundle(tmp_path, COPPER)
    scan = bundle / "AcqData" / "MSScan.bin"
    scan.write_bytes(scan.read_bytes()[:120])

    started = time.monotonic()
    with pytest.raises((FormatError, AgilentRawError)):
        reader = open_raw(bundle)
        _records(reader)
    assert time.monotonic() - started < PROMPT_BOUND_SECONDS


@pytest.mark.real
def test_truncated_mspeak_bin_raises(tmp_path: Path) -> None:
    # RED-TEAM GAP (finding G2): a 20-byte MSPeak.bin against a 3-scan
    # centroid bundle must fail loudly. Observed baseline: the rainbow delegate
    # still yields scans (axes/labels come from another channel) with near-zero
    # intensities, i.e. a silent partial decode. Expected contract:
    # FormatError on payload shorter than the declared block byte count.
    bundle = _copy_bundle(tmp_path, COPPER)
    peak = bundle / "AcqData" / "MSPeak.bin"
    peak.write_bytes(peak.read_bytes()[:20])

    with pytest.raises((FormatError, AgilentRawError)):
        reader = open_raw(bundle)
        _records(reader)


@pytest.mark.real
def test_missing_msscan_index_file_rejected(tmp_path: Path) -> None:
    bundle = _copy_bundle(tmp_path, COPPER)
    (bundle / "AcqData" / "MSScan.bin").unlink()
    with pytest.raises((FormatError, UnsupportedFormatError, AgilentRawError)):
        open_raw(bundle)


@pytest.mark.real
def test_oversized_declared_point_count_does_not_allocate(
    tmp_path: Path,
) -> None:
    """A block declaring 10M points from a 12-byte payload must fail before
    allocating point_count-sized arrays. Guards the ordering: bounds check
    against available bytes first, capacity allocation second.
    """
    bundle = _minimal_bundle(tmp_path)
    acq = bundle / "AcqData"

    # MSScan.bin: 228-byte global header, one 196-byte stride-196 record.
    header = bytearray(228)
    struct.pack_into("<I", header, 0, 257)  # MSScan magic LE u32
    struct.pack_into("<I", header, 0x58, 228)  # global header size
    record = bytearray(196)
    struct.pack_into("<I", record, 0, 1)  # ScanID
    struct.pack_into("<d", record, 12, 0.5)  # ScanTime min
    struct.pack_into("<H", record, 20, 1)  # MSLevel
    # Centroid block at stride-196 offset 144: format_id, offset, byte_count,
    # point_count. Declare 10,000,000 points but only 12 bytes on disk.
    struct.pack_into("<I", record, 144, 3)
    struct.pack_into("<Q", record, 148, 0)
    struct.pack_into("<I", record, 156, 12)
    struct.pack_into("<I", record, 160, 10_000_000)
    (acq / "MSScan.bin").write_bytes(bytes(header) + bytes(record))

    peak = bytearray(12)
    (acq / "MSPeak.bin").write_bytes(peak)
    # Copy the schema alongside so schema-driven readers have a manifest.
    shutil.copy(COPPER / "AcqData" / "MSScan.xsd", acq / "MSScan.xsd")

    started = time.monotonic()
    with pytest.raises((FormatError, AgilentRawError, DependencyError)):
        reader = open_raw(bundle, backend="openaraw")
        _records(reader)
    elapsed = time.monotonic() - started
    assert elapsed < PROMPT_BOUND_SECONDS, f"malformed block took {elapsed:.2f}s"


# --------------------------------------------------------------------------- #
# Adapter boundary: backend records must be validated before the model
# --------------------------------------------------------------------------- #


def _record_with(mz: Any, intensity: Any, **extra: Any) -> Any:
    record = types.SimpleNamespace(
        mz=np.asarray(mz, dtype=float),
        intensity=np.asarray(intensity, dtype=float),
        ms_level=1,
        polarity="positive",
        scan_mode="centroid",
        precursor=None,
        native_id="scan-1",
        scan_number=1,
        extra=None,
        retention_time_sec=1.0,
        total_ion_current=None,
    )
    for key, value in extra.items():
        setattr(record, key, value)
    return record


def _open_adapter_with_record(
    tmp_path: Path, record: Any
) -> mh_adapter.MassHunterOpenArawReader:
    bundle = _minimal_bundle(tmp_path)
    backend_reader = _FakeBackendReader(str(bundle), [record])

    class _BackendModule:
        RawReader = lambda _path: backend_reader  # noqa: E731

    return mh_adapter.MassHunterOpenArawReader(
        str(bundle), backend=_BackendModule(), _reader=backend_reader
    )


def test_adapter_rejects_nonfinite_backend_spectrum(tmp_path: Path) -> None:
    record = _record_with([100.0, 200.0], [1.0, np.nan])
    reader = _open_adapter_with_record(tmp_path, record)
    with pytest.raises(FormatError, match="non-finite"):
        _records(reader)


def test_adapter_rejects_mismatched_array_lengths(tmp_path: Path) -> None:
    record = _record_with([100.0, 200.0, 300.0], [1.0, 2.0])
    reader = _open_adapter_with_record(tmp_path, record)
    with pytest.raises(FormatError, match="length"):
        _records(reader)


def test_adapter_rejects_non_one_dimensional_array(tmp_path: Path) -> None:
    record = _record_with([[100.0, 200.0]], [1.0, 2.0])
    reader = _open_adapter_with_record(tmp_path, record)
    with pytest.raises(FormatError, match="one-dimensional"):
        _records(reader)


def test_adapter_rejects_negative_mz(tmp_path: Path) -> None:
    record = _record_with([-1.0, 200.0], [1.0, 2.0])
    reader = _open_adapter_with_record(tmp_path, record)
    with pytest.raises(FormatError, match="negative m/z"):
        _records(reader)


# --------------------------------------------------------------------------- #
# Intensity fidelity: negative baseline/noise values are evidence, not a
# missing-value code. The validation rule is finite-only; the reader must
# not clip negatives to zero or drop the scan. Reference case: silver ICP-MS
# scans 174/177/178 each carry one m/z-12 peak at intensity -1, matching the
# rainbow oracle verbatim (manifest: silver-masshunter-icpms).
# --------------------------------------------------------------------------- #


def test_negative_intensity_preserved_not_clipped_or_dropped(
    tmp_path: Path,
) -> None:
    record = _record_with([12.0, 200.0], [-1.0, 2.0])
    reader = _open_adapter_with_record(tmp_path, record)
    spectra = _records(reader)
    assert len(spectra) == 1
    intensity = spectra[0].intensity_array
    # Exact round-trip: -1 stays -1, it is neither clipped to 0 nor replaced
    # by a NaN / sentinel.
    np.testing.assert_array_equal(intensity, np.array([-1.0, 2.0]))
    assert np.any(intensity < 0), "negative baseline value was removed"


def test_model_accepts_negative_intensity_but_not_nonfinite() -> None:
    Spectrum(
        scan_id="neg",
        index=0,
        retention_time=1.0,
        mz_array=[12.0, 200.0],
        intensity_array=[-1.0, 2.0],
    )  # constructs cleanly
    with pytest.raises(FormatError, match="non-finite"):
        Spectrum(
            scan_id="nan",
            index=1,
            retention_time=1.0,
            mz_array=[12.0],
            intensity_array=[np.inf],
        )


@pytest.mark.real
def test_orange_scan_count_and_first_peak_match_rainbow_oracle() -> None:
    """Point-level sanity against the rainbow 1.10.0 parser on the committed
    legacy fixture: scan count agrees, and the first nonzero encoded intensity
    is preserved verbatim (manifest reference: m/z 150.0, intensity 3083).
    """
    from rainbow.agilent import chemstation as cs_oracle

    oracle = cs_oracle.parse_ms(str(ORANGE / "MSD1.MS"))
    oracle_rows = list(oracle.data)

    reader = open_raw(ORANGE)
    try:
        spectra = _records(reader)
    finally:
        reader.close()

    assert len(spectra) == len(oracle_rows) == 469
    first = spectra[0]
    nonzero = first.intensity_array[first.intensity_array > 0]
    assert nonzero[0] == pytest.approx(3083.0, rel=0.0, abs=1.0)
    # Per-scan arrays stay aligned position-wise with each other.
    for spectrum in spectra:
        assert spectrum.mz_array.shape == spectrum.intensity_array.shape


def test_reader_context_manager_and_iterable_protocol(tmp_path: Path) -> None:
    record = _record_with([100.0], [1.0])
    reader = _open_adapter_with_record(tmp_path, record)
    with reader as context:
        assert context is reader
        via_iter = list(context)
        via_method = list(context.iter_spectra())
    assert len(via_iter) == len(via_method) == 1
    assert reader._closed is True
