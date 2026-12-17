"""Focused tests for the core public API.

These tests exercise the frozen data model, the reader base class, container
auto-detection and the lazy ``open_raw`` / ``convert`` wiring. Reader and
writer implementations that are developed in parallel are replaced with fakes
via ``monkeypatch``, so nothing in this file depends on those unfinished
modules being present.
"""
from __future__ import annotations

import subprocess
import sys
import types
from pathlib import Path
from typing import Any, Iterator

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import agilent_raw  # noqa: E402
from agilent_raw import (  # noqa: E402
    AgilentRawError,
    Chromatogram,
    ConversionResult,
    DependencyError,
    FormatError,
    RunMetadata,
    RawReader,
    Spectrum,
    UnsupportedFormatError,
    open_raw,
)
from agilent_raw import registry  # noqa: E402


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #


def make_spectrum(**overrides: Any) -> Spectrum:
    kwargs: dict[str, Any] = dict(
        scan_id="scan-1",
        index=0,
        retention_time=1.5,
        mz_array=[100.0, 200.0],
        intensity_array=[10.0, 20.0],
    )
    kwargs.update(overrides)
    return Spectrum(**kwargs)


class _DummyReader(RawReader):
    """Minimal RawReader double used by base-class tests."""

    def __init__(self, source: Any, **options: Any) -> None:
        self.source = source
        self.options = options
        self.closed = False

    @property
    def metadata(self) -> RunMetadata:
        return RunMetadata(
            source=self.source,
            format_name="dummy",
            instrument=None,
            acquisition_time=None,
            scan_count=1,
            extra={},
        )

    def iter_spectra(self) -> Iterator[Spectrum]:
        yield make_spectrum()

    def iter_chromatograms(self) -> Iterator[Chromatogram]:
        return iter(())

    def close(self) -> None:
        self.closed = True


# --------------------------------------------------------------------------- #
# Spectrum model
# --------------------------------------------------------------------------- #


def test_spectrum_validates_and_coerces_arrays() -> None:
    spectrum = make_spectrum()
    assert spectrum.mz_array.dtype == np.float64
    assert spectrum.intensity_array.dtype == np.float64
    assert spectrum.mz_array.ndim == 1
    assert spectrum.ms_level == 1
    assert spectrum.polarity == "unknown"
    assert spectrum.centroid is True
    assert spectrum.precursor_mz is None
    assert spectrum.precursor_charge is None
    assert spectrum.metadata == {}


def test_spectrum_rejects_mismatched_array_lengths() -> None:
    with pytest.raises(FormatError, match="same length"):
        make_spectrum(intensity_array=[1.0, 2.0, 3.0])


def test_spectrum_rejects_non_one_dimensional_array() -> None:
    with pytest.raises(FormatError, match="one-dimensional"):
        make_spectrum(mz_array=[[100.0, 200.0]])


def test_spectrum_rejects_non_finite_values() -> None:
    with pytest.raises(FormatError, match="non-finite"):
        make_spectrum(intensity_array=[10.0, np.nan])


def test_spectrum_rejects_negative_mz() -> None:
    with pytest.raises(FormatError, match="negative m/z"):
        make_spectrum(mz_array=[-1.0, 200.0])


@pytest.mark.parametrize("polarity", ["+", "positive ", "neutral", None])
def test_spectrum_rejects_bad_polarity(polarity: Any) -> None:
    with pytest.raises(FormatError, match="polarity"):
        make_spectrum(polarity=polarity)


@pytest.mark.parametrize("ms_level", [0, -1, 1.5, True])
def test_spectrum_rejects_bad_ms_level(ms_level: Any) -> None:
    with pytest.raises(FormatError, match="ms_level"):
        make_spectrum(ms_level=ms_level)


def test_spectrum_rejects_bad_precursor() -> None:
    with pytest.raises(FormatError, match="precursor_mz"):
        make_spectrum(precursor_mz=-5.0)
    with pytest.raises(FormatError, match="precursor_charge"):
        make_spectrum(precursor_charge=0)


# --------------------------------------------------------------------------- #
# Chromatogram model
# --------------------------------------------------------------------------- #


def test_chromatogram_valid() -> None:
    chrom = Chromatogram(
        id="TIC",
        times=[0.0, 1.0],
        intensities=[3.0, 4.0],
        kind="TIC",
    )
    assert chrom.times.dtype == np.float64
    assert chrom.wavelength is None
    assert chrom.metadata == {}


def test_chromatogram_rejects_bad_kind() -> None:
    with pytest.raises(FormatError, match="kind"):
        Chromatogram(id="x", times=[0.0], intensities=[1.0], kind="ECD")


def test_chromatogram_rejects_length_mismatch() -> None:
    with pytest.raises(FormatError, match="same length"):
        Chromatogram(id="x", times=[0.0, 1.0], intensities=[1.0])


def test_chromatogram_rejects_blank_id() -> None:
    with pytest.raises(FormatError, match="non-empty"):
        Chromatogram(id="", times=[0.0], intensities=[1.0])


# --------------------------------------------------------------------------- #
# RunMetadata / ConversionResult
# --------------------------------------------------------------------------- #


def test_run_metadata_coerces_source_path() -> None:
    meta = RunMetadata(
        source="/tmp/run.d",
        format_name="masshunter",
        instrument="G6540B",
        acquisition_time="2026-01-01 10:00:00",
        scan_count=120,
        extra={"note": "ok"},
    )
    assert meta.source == Path("/tmp/run.d")


def test_run_metadata_rejects_negative_scan_count() -> None:
    with pytest.raises(FormatError, match="scan_count"):
        RunMetadata(
            source=Path("run.d"),
            format_name="x",
            instrument=None,
            acquisition_time=None,
            scan_count=-1,
            extra={},
        )


def test_conversion_result_valid() -> None:
    result = ConversionResult(
        input_path="a.d",
        output_path="a.mzml",
        output_format="mzml",
        spectra_written=120,
        chromatograms_written=1,
        elapsed_seconds=0.42,
    )
    assert result.input_path == Path("a.d")
    assert result.output_path == Path("a.mzml")


@pytest.mark.parametrize(
    "kwargs",
    [
        {"spectra_written": -1},
        {"chromatograms_written": -2},
        {"elapsed_seconds": -0.1},
        {"elapsed_seconds": "not-a-number"},
    ],
)
def test_conversion_result_rejects_invalid_counts(kwargs: Any) -> None:
    base: dict[str, Any] = dict(
        input_path="a.d",
        output_path="a.mzml",
        output_format="mzml",
        spectra_written=1,
        chromatograms_written=0,
        elapsed_seconds=0.1,
    )
    base.update(kwargs)
    with pytest.raises(FormatError):
        ConversionResult(**base)


# --------------------------------------------------------------------------- #
# Reader base class
# --------------------------------------------------------------------------- #


def test_reader_context_manager_and_iterable_protocol() -> None:
    reader = _DummyReader("run.d")
    # Iterable protocol aliases iter_spectra; compare scalar fields and arrays
    # because Spectrum instances are compared by identity (eq=False).
    via_iter = list(reader)
    via_method = list(reader.iter_spectra())
    assert len(via_iter) == len(via_method) == 1
    left, right = via_iter[0], via_method[0]
    assert left.scan_id == right.scan_id
    assert left.index == right.index
    assert np.array_equal(left.mz_array, right.mz_array)
    assert np.array_equal(left.intensity_array, right.intensity_array)
    with reader as context:
        assert context is reader
    assert reader.closed is True


# --------------------------------------------------------------------------- #
# Container auto-detection
# --------------------------------------------------------------------------- #


def _make_masshunter_bundle(tmp_path: Path) -> Path:
    bundle = tmp_path / "sample.d"
    (bundle / "AcqData").mkdir(parents=True)
    (bundle / "AcqData" / "Contents.xml").write_text("<manifest/>")
    return bundle


def _make_chemstation_bundle(tmp_path: Path, binary_name: str) -> Path:
    bundle = tmp_path / "sample.d"
    bundle.mkdir()
    (bundle / binary_name).write_bytes(b"\x00\x01")
    return bundle


def _make_auxiliary_bundle(tmp_path: Path) -> Path:
    bundle = tmp_path / "sample.d"
    bundle.mkdir()
    (bundle / "channel.ch").write_bytes(b"\x00\x01")
    return bundle


def test_detect_masshunter_acqdata(tmp_path: Path) -> None:
    bundle = _make_masshunter_bundle(tmp_path)
    assert registry.detect_reader(bundle) == "masshunter_openaraw"


def test_detect_chemstation_data_ms(tmp_path: Path) -> None:
    bundle = _make_chemstation_bundle(tmp_path, "data.ms")
    assert registry.detect_reader(bundle) == "chemstation_ms"


def test_detect_chemstation_msd1_ms(tmp_path: Path) -> None:
    bundle = _make_chemstation_bundle(tmp_path, "MSD1.ms")
    assert registry.detect_reader(bundle) == "chemstation_ms"


def test_detect_chemstation_standalone_ms(tmp_path: Path) -> None:
    standalone = tmp_path / "data.ms"
    standalone.write_bytes(b"\x00\x01")
    assert registry.detect_reader(standalone) == "chemstation_ms"


def test_detect_auxiliary_bundle_routes_to_auxiliary(tmp_path: Path) -> None:
    bundle = _make_auxiliary_bundle(tmp_path)
    assert registry.detect_reader(bundle) == "auxiliary"


def test_detect_standalone_ch_file_rejected_at_routing(tmp_path: Path) -> None:
    standalone = tmp_path / "channel.ch"
    standalone.write_bytes(b"\x00\x01")
    # The auxiliary reader only decodes channels inside a .d bundle; a loose
    # .ch is rejected by the routing layer with a clear UnsupportedFormatError
    # instead of being handed to a reader that cannot construct it.
    with pytest.raises(UnsupportedFormatError, match="standalone channel file"):
        registry.detect_reader(standalone)


def test_detect_missing_path_raises() -> None:
    with pytest.raises(AgilentRawError, match="does not exist"):
        registry.detect_reader("/no/such/place/run.d")


def test_detect_empty_file_raises(tmp_path: Path) -> None:
    empty = tmp_path / "data.ms"
    empty.write_bytes(b"")
    with pytest.raises(FormatError, match="empty"):
        registry.detect_reader(empty)


def test_detect_empty_directory_raises(tmp_path: Path) -> None:
    empty = tmp_path / "empty.d"
    empty.mkdir()
    with pytest.raises(FormatError, match="empty"):
        registry.detect_reader(empty)


def test_detect_unknown_bundle_raises(tmp_path: Path) -> None:
    weird = tmp_path / "weird.d"
    weird.mkdir()
    (weird / "notes.txt").write_text("nothing vendor-like here")
    with pytest.raises(UnsupportedFormatError, match="Unrecognised"):
        registry.detect_reader(weird)


def test_detect_unknown_file_extension_raises(tmp_path: Path) -> None:
    odd = tmp_path / "run.raw"
    odd.write_bytes(b"abc")
    with pytest.raises(UnsupportedFormatError, match="Unsupported raw file"):
        registry.detect_reader(odd)


# --------------------------------------------------------------------------- #
# open_raw routing (real readers replaced by fakes)
# --------------------------------------------------------------------------- #


def _recording_reader_class(expected_key: str, seen: dict[str, Any]) -> type[RawReader]:
    class RecordingReader(RawReader):
        def __init__(self, source: Any, **options: Any) -> None:
            seen["key"] = expected_key
            seen["source"] = Path(source)
            seen["options"] = options

        @property
        def metadata(self) -> RunMetadata:
            return RunMetadata(
                source=seen["source"],
                format_name="recording",
                instrument=None,
                acquisition_time=None,
                scan_count=0,
                extra={},
            )

        def iter_spectra(self) -> Iterator[Spectrum]:
            return iter(())

        def iter_chromatograms(self) -> Iterator[Chromatogram]:
            return iter(())

    return RecordingReader


@pytest.mark.parametrize(
    "factory, expected_key",
    [
        (_make_masshunter_bundle, "masshunter_openaraw"),
        (lambda p: _make_chemstation_bundle(p, "data.ms"), "chemstation_ms"),
        (_make_auxiliary_bundle, "auxiliary"),
    ],
)
def test_open_raw_routes_to_detected_reader(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, factory: Any, expected_key: str
) -> None:
    source = factory(tmp_path)
    seen: dict[str, Any] = {}
    reader_cls = _recording_reader_class(expected_key, seen)

    def fake_loader(key: str) -> type[RawReader]:
        assert key == expected_key
        return reader_cls

    monkeypatch.setattr(registry, "load_reader_class", fake_loader)
    reader = open_raw(source, delay_load=True)

    assert isinstance(reader, RawReader)
    assert seen["source"] == Path(source)
    assert seen["options"] == {"delay_load": True}


def test_open_raw_unknown_container_never_loads_reader(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    weird = tmp_path / "weird.d"
    weird.mkdir()
    (weird / "notes.txt").write_text("x")

    def boom(_key: str) -> type[RawReader]:
        pytest.fail("reader loader must not be reached for an unknown container")

    monkeypatch.setattr(registry, "load_reader_class", boom)
    with pytest.raises(UnsupportedFormatError):
        open_raw(weird)


def test_open_raw_missing_path_never_loads_reader(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(_key: str) -> type[RawReader]:
        pytest.fail("reader loader must not be reached for a missing path")

    monkeypatch.setattr(registry, "load_reader_class", boom)
    with pytest.raises(AgilentRawError):
        open_raw(tmp_path / "missing.d")


def test_load_reader_class_missing_module_raises_dependency_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(
        registry.READER_ENTRY_POINTS, "ghost", ("no.such.module", "GhostReader")
    )
    with pytest.raises(DependencyError, match="dependency"):
        registry.load_reader_class("ghost")


def test_load_reader_class_missing_class_raises_dependency_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(
        registry.READER_ENTRY_POINTS, "ghost", ("agilent_raw", "DoesNotExist")
    )
    with pytest.raises(DependencyError, match="does not expose"):
        registry.load_reader_class("ghost")


# --------------------------------------------------------------------------- #
# convert lazy export
# --------------------------------------------------------------------------- #


def test_convert_is_lazy_delegation(monkeypatch: pytest.MonkeyPatch) -> None:
    sentinel = ConversionResult(
        input_path="a.d",
        output_path="a.mzml",
        output_format="mzml",
        spectra_written=3,
        chromatograms_written=0,
        elapsed_seconds=0.25,
    )

    def fake_convert(
        input_path: Any,
        output_path: Any,
        output_format: str | None = None,
        *,
        reader_options: dict[str, Any] | None = None,
        writer_options: dict[str, Any] | None = None,
        progress: Any = None,
    ) -> ConversionResult:
        assert input_path == "a.d"
        assert output_path == "a.mzml"
        assert output_format == "mzml"
        assert reader_options == {"cache": False}
        assert writer_options == {"precision": 32}
        return sentinel

    fake_module = types.ModuleType("agilent_raw.convert")
    fake_module.convert = fake_convert
    monkeypatch.setitem(sys.modules, "agilent_raw.convert", fake_module)

    result = agilent_raw.convert(
        "a.d",
        "a.mzml",
        "mzml",
        reader_options={"cache": False},
        writer_options={"precision": 32},
    )
    assert result is sentinel


def test_core_import_does_not_load_parallel_modules() -> None:
    # Check in a fresh interpreter: other tests in this process may have
    # already imported reader/writer/convert modules on their own behalf.
    code = (
        "import sys; sys.path.insert(0, %r);"
        "import agilent_raw;"
        "leaked = [k for k in sys.modules"
        " if k.startswith(('agilent_raw.readers.', 'agilent_raw.writers.'))];"
        "print('convert' in sys.modules, leaked)"
        % str(ROOT / "src")
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        check=True,
        capture_output=True,
        text=True,
    )
    assert result.stdout.strip() == "False []"


# --------------------------------------------------------------------------- #
# Exception hierarchy
# --------------------------------------------------------------------------- #


def test_exception_hierarchy() -> None:
    assert issubclass(UnsupportedFormatError, AgilentRawError)
    assert issubclass(FormatError, AgilentRawError)
    assert issubclass(DependencyError, AgilentRawError)
    assert issubclass(DependencyError, ImportError)
