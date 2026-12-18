"""Independent red-team regressions for the core public API.

Scope (kept separate from the implementer and from the binary reader attack
suite in ``test_redteam_binary.py``):

* Registry contract: the three registered reader keys resolve to concrete
  :class:`~agilent_raw.base.RawReader` subclasses; the historical alias
  ``AuxiliaryAgilentReader`` must stay identical to the canonical class;
  :func:`agilent_raw.open_raw` returns a ``RawReader`` instance.
* Container auto-detection against the checked-in real acquisitions:
  MassHunter ``AcqData`` bundles, legacy ChemStation ``.ms`` bundles, the
  auxiliary ``.ch`` channel; case-insensitivity, detection priority, and the
  backend fallback ordering inside the MassHunter reader.
* Conversion pipeline (:func:`agilent_raw.convert`): atomic staged write,
  overwrite protection, partial-file cleanup on failure, progress callback,
  empty-acquisition rejection, reader lifecycle (closed on success and on
  failure), option forwarding, and the ABF native-chromatogram / derived-TIC
  branch.
* Format inference, non-finite value rejection, caller-owned stream
  ownership, and malformed-path handling.

Readers and writers are replaced with in-memory fakes where the pipeline
behaviour is under test; real checked-in fixtures are used only where the
route through the real registry/reader is what is being locked.

This file owns only red-team regressions. ``src/`` is not modified;
implementation gaps are surfaced here and recorded in
``docs/RED_TEAM_CORE.md``.
"""
from __future__ import annotations

import sys
from importlib import import_module
from pathlib import Path
from typing import Any, Iterator

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from agilent_raw import open_raw, registry  # noqa: E402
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
from agilent_raw.readers.auxiliary import (  # noqa: E402
    AgilentChromatographyReader,
    AuxiliaryAgilentReader,
)
from agilent_raw.readers.masshunter_openaraw import MassHunterReader  # noqa: E402

convert_mod = import_module("agilent_raw.convert")

FIX = ROOT / "tests" / "fixtures"
COPPER = FIX / "copper.D"
GOLD = FIX / "gold.D"
AMBER = FIX / "amber.D"
ORANGE = FIX / "orange.D"

MASSHUNTER_BUNDLES = [COPPER, GOLD, AMBER]


# --------------------------------------------------------------------------- #
# Fakes
# --------------------------------------------------------------------------- #


_UNSET = object()


def _spec(index: int, rt: Any = _UNSET) -> Spectrum:
    retention_time = 1.0 + index if rt is _UNSET else rt
    return Spectrum(
        scan_id=str(index),
        index=index,
        retention_time=retention_time,
        mz_array=[100.0, 200.0],
        intensity_array=[10.0, 20.0],
    )


def _chrom(times: list[float], intensities: list[float], chrom_id: str = "TIC") -> Chromatogram:
    return Chromatogram(
        id=chrom_id,
        times=times,
        intensities=intensities,
        kind="TIC",
    )


class _FakeReader(RawReader):
    """Minimal RawReader double recording options, lifecycle and iteration."""

    def __init__(
        self,
        source: Any,
        *,
        spectra: list[Spectrum] | None = None,
        chroms: list[Chromatogram] | None = None,
        iter_error: Exception | None = None,
        **options: Any,
    ) -> None:
        self.source = Path(source)
        self.options = options
        self.closed = False
        self._spectra = list(spectra) if spectra is not None else [_spec(0), _spec(1)]
        self._chroms = list(chroms) if chroms is not None else []
        self._iter_error = iter_error
        self.spectra_consumed = False

    @property
    def metadata(self) -> RunMetadata:
        return RunMetadata(
            source=self.source,
            format_name="fake",
            instrument=None,
            acquisition_time=None,
            scan_count=len(self._spectra),
            extra={},
        )

    def iter_spectra(self) -> Iterator[Spectrum]:
        if self._iter_error is not None:
            raise self._iter_error
        self.spectra_consumed = True
        yield from self._spectra

    def iter_chromatograms(self) -> Iterator[Chromatogram]:
        yield from self._chroms

    def close(self) -> None:
        self.closed = True


def _install_reader(monkeypatch: pytest.MonkeyPatch, factory: Any) -> None:
    """Replace the registry factory used by ``convert`` and ``open_raw``."""
    monkeypatch.setattr(registry, "open_raw", lambda path, **kw: factory(path, **kw))


def _install_writer(monkeypatch: pytest.MonkeyPatch, writer: Any) -> None:
    monkeypatch.setattr(convert_mod, "_load_writer", lambda module, fn: writer)


def _recording_writer(seen: dict[str, Any], payload: bytes = b"fake-payload") -> Any:
    def writer(items: Any, output: Any, **options: Any) -> int:
        materialised = list(items)
        seen["items"] = materialised
        seen["options"] = options
        seen["output"] = Path(output)
        Path(output).write_bytes(payload)
        return len(materialised)

    return writer


# --------------------------------------------------------------------------- #
# 1. Registry contract: class aliases and RawReader isinstance
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    "key, expected_class_name",
    [
        ("masshunter_openaraw", "MassHunterReader"),
        ("chemstation_ms", "ChemStationMSReader"),
        ("auxiliary", "AgilentChromatographyReader"),
    ],
)
def test_registry_keys_resolve_to_raw_reader_subclasses(
    key: str, expected_class_name: str
) -> None:
    cls = registry.load_reader_class(key)
    assert cls.__name__ == expected_class_name
    assert issubclass(cls, RawReader)


def test_masshunter_registered_class_is_the_public_reader() -> None:
    cls = registry.load_reader_class("masshunter_openaraw")
    assert cls is MassHunterReader
    assert issubclass(cls, RawReader)


def test_auxiliary_backwards_compatible_alias_identity() -> None:
    """``AuxiliaryAgilentReader`` must remain an alias of the canonical class."""
    assert AuxiliaryAgilentReader is AgilentChromatographyReader
    assert issubclass(AuxiliaryAgilentReader, RawReader)
    cls = registry.load_reader_class("auxiliary")
    assert cls is AgilentChromatographyReader
    assert cls is AuxiliaryAgilentReader


def test_open_raw_returns_raw_reader_instance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bundle = tmp_path / "sample.d"
    bundle.mkdir()
    (bundle / "AcqData").mkdir()

    def fake_loader(key: str) -> type[RawReader]:
        return _FakeReader

    monkeypatch.setattr(registry, "load_reader_class", fake_loader)
    reader = open_raw(bundle, cache=False)
    try:
        assert isinstance(reader, RawReader)
        assert reader.options == {"cache": False}
    finally:
        reader.close()


def test_load_reader_class_unknown_key_rejected() -> None:
    with pytest.raises(UnsupportedFormatError, match="Unknown reader key"):
        registry.load_reader_class("does_not_exist")


# --------------------------------------------------------------------------- #
# 2. Real-fixture detection, routing and backend fallback
# --------------------------------------------------------------------------- #


@pytest.mark.real
@pytest.mark.parametrize("bundle", MASSHUNTER_BUNDLES, ids=lambda p: p.name)
def test_detect_real_masshunter_bundles(bundle: Path) -> None:
    assert registry.detect_reader(bundle) == "masshunter_openaraw"


@pytest.mark.real
def test_detect_real_chemstation_bundle() -> None:
    assert registry.detect_reader(ORANGE) == "chemstation_ms"


def test_detect_standalone_auxiliary_channel() -> None:
    channel = ORANGE / "ADC1A.CH"
    if not channel.exists():
        pytest.skip(f"auxiliary fixture absent: {channel}")
    # A loose .ch routes to the auxiliary reader, which opens the parent
    # bundle and keeps only this target channel.
    assert registry.detect_reader(channel) == "auxiliary"


@pytest.mark.real
def test_open_real_chemstation_orange() -> None:
    with open_raw(ORANGE) as reader:
        assert isinstance(reader, RawReader)
        assert type(reader).__name__ == "ChemStationMSReader"
        spectra = list(reader.iter_spectra())
        chroms = list(reader.iter_chromatograms())
    assert spectra, "legacy ChemStation acquisition must not open empty"
    assert spectra[0].retention_time is not None
    assert np.all(np.isfinite(spectra[0].mz_array))
    assert np.all(np.isfinite(spectra[0].intensity_array))
    assert len(chroms) == 1
    assert chroms[0].kind == "TIC"


@pytest.mark.real
@pytest.mark.parametrize("bundle", MASSHUNTER_BUNDLES, ids=lambda p: p.name)
def test_real_masshunter_auto_either_opens_or_aggregates_backend_failure(
    bundle: Path,
) -> None:
    """``auto`` tries OpenARaw first, then rainbow.

    Acceptable outcomes, per the fallback contract:

    * the rainbow fallback opens the bundle and yields a non-empty spectrum
      stream; or
    * every backend rejected it, and one aggregated :class:`AgilentRawError`
      names both backends.

    A silent empty acquisition or an unclassified crash is not acceptable.
    Rainbow decode of the truncated/profile fixtures is environment-dependent
    (see ``docs/RED_TEAM_CORE.md``), so the test does not pin which outcome
    occurs for a given bundle.
    """
    try:
        reader = open_raw(bundle, backend="auto")
    except DependencyError as exc:
        pytest.skip(f"optional backend unavailable: {exc}")
    except AgilentRawError as exc:
        message = str(exc)
        assert "openaraw" in message
        assert "rainbow" in message
        return

    with reader:
        assert isinstance(reader, RawReader)
        assert reader.backend_name == "rainbow"
        spectra = list(reader.iter_spectra())
    assert spectra, "fallback backend must yield spectra, not an empty acquisition"


@pytest.mark.real
@pytest.mark.parametrize("bundle", MASSHUNTER_BUNDLES, ids=lambda p: p.name)
def test_forced_openaraw_does_not_silently_fallback(bundle: Path) -> None:
    """A forced OpenARaw backend must reject without switching to rainbow."""
    try:
        reader = open_raw(bundle, backend="openaraw")
    except DependencyError as exc:
        pytest.skip(f"optional backend unavailable: {exc}")
    except (FormatError, AgilentRawError):
        return  # forced openaraw rejected the bundle; no fallback occurred
    reader.close()
    pytest.fail("forced openaraw unexpectedly opened the bundle")


def test_masshunter_rejects_unknown_backend_name(tmp_path: Path) -> None:
    bundle = tmp_path / "sample.d"
    (bundle / "AcqData").mkdir(parents=True)
    with pytest.raises(ValueError, match="backend"):
        MassHunterReader(bundle, backend="vendor-dll")


# --------------------------------------------------------------------------- #
# 3. Detection details: case folding, priority, malformed paths
# --------------------------------------------------------------------------- #


def test_detect_case_insensitive_extensions(tmp_path: Path) -> None:
    ms = tmp_path / "UPPER.MS"
    ms.write_bytes(b"\x00\x01")
    assert registry.detect_reader(ms) == "chemstation_ms"
    ch = tmp_path / "UPPER.CH"
    ch.write_bytes(b"\x00\x01")
    assert registry.detect_reader(ch) == "auxiliary"


def test_detect_case_insensitive_directory_entry(tmp_path: Path) -> None:
    bundle = tmp_path / "case.d"
    (bundle / "ACQDATA").mkdir(parents=True)
    assert registry.detect_reader(bundle) == "masshunter_openaraw"


def test_chemstation_takes_priority_over_auxiliary_channel(tmp_path: Path) -> None:
    bundle = tmp_path / "mix.d"
    bundle.mkdir()
    (bundle / "data.ms").write_bytes(b"\x00")
    (bundle / "channel.ch").write_bytes(b"\x00")
    assert registry.detect_reader(bundle) == "chemstation_ms"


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


def test_detect_unrecognised_bundle_raises(tmp_path: Path) -> None:
    weird = tmp_path / "weird.d"
    weird.mkdir()
    (weird / "notes.txt").write_text("nothing vendor-like here")
    with pytest.raises(UnsupportedFormatError, match="Unrecognised"):
        registry.detect_reader(weird)


def test_detect_unrecognised_file_extension_raises(tmp_path: Path) -> None:
    odd = tmp_path / "run.raw"
    odd.write_bytes(b"abc")
    with pytest.raises(UnsupportedFormatError, match="Unsupported raw file"):
        registry.detect_reader(odd)


@pytest.mark.real
def test_detect_accepts_trailing_slash_and_string_path() -> None:
    assert registry.detect_reader(str(ORANGE) + "/") == "chemstation_ms"
    assert registry.detect_reader(ORANGE) == "chemstation_ms"


def test_standalone_ch_routes_to_auxiliary_reader(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A loose ``.ch`` routes to the auxiliary reader.

    Detection selects ``auxiliary`` and the reader loader is reached with
    that key; any bundle-level decode failure surfaces later as a classified
    reader error rather than a routing-layer rejection.
    """
    channel = tmp_path / "channel.ch"
    channel.write_bytes(b"\x00\x01")
    assert registry.detect_reader(channel) == "auxiliary"

    seen: dict[str, Any] = {}

    def fake_loader(key: str) -> type[RawReader]:
        seen["key"] = key
        return _FakeReader

    monkeypatch.setattr(registry, "load_reader_class", fake_loader)
    reader = open_raw(channel)
    try:
        assert seen["key"] == "auxiliary"
        assert reader.source == channel
    finally:
        reader.close()


# --------------------------------------------------------------------------- #
# 4. Conversion pipeline: staging, overwrite, cleanup, progress, lifecycle
# --------------------------------------------------------------------------- #


def test_convert_writes_atomically_to_final_destination(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: dict[str, Any] = {}
    _install_reader(monkeypatch, lambda p, **kw: _FakeReader(p, **kw))
    _install_writer(monkeypatch, _recording_writer(seen))

    destination = tmp_path / "run.mzml"
    result = convert_mod.convert("fake.d", destination, output_format="mzml")

    assert destination.exists()
    assert destination.read_bytes() == b"fake-payload"
    assert not list(tmp_path.glob(".*.partial")), "staged partial must be renamed away"
    assert result.spectra_written == 2
    assert result.chromatograms_written == 0
    assert result.output_format == "mzml"
    assert result.input_path == Path("fake.d")
    assert result.output_path == destination


def test_convert_refuses_existing_output_without_overwrite(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    destination = tmp_path / "run.mzml"
    destination.write_bytes(b"original-marker")
    _install_reader(monkeypatch, lambda p, **kw: _FakeReader(p))
    _install_writer(monkeypatch, _recording_writer({}))

    with pytest.raises(FileExistsError, match="overwrite"):
        convert_mod.convert("fake.d", destination, output_format="mzml")
    assert destination.read_bytes() == b"original-marker"


def test_convert_overwrite_replaces_existing_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    destination = tmp_path / "run.mzml"
    destination.write_bytes(b"original-marker")
    _install_reader(monkeypatch, lambda p, **kw: _FakeReader(p))
    _install_writer(monkeypatch, _recording_writer({}, b"replaced"))

    result = convert_mod.convert(
        "fake.d", destination, output_format="mzml",
        writer_options={"overwrite": True},
    )
    assert destination.read_bytes() == b"replaced"
    assert result.output_path == destination


def test_partial_file_cleaned_on_writer_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom_writer(items: Any, output: Any, **options: Any) -> int:
        Path(output).write_bytes(b"partial-content")
        raise RuntimeError("boom mid-write")

    reader = _FakeReader("fake.d")
    _install_reader(monkeypatch, lambda p, **kw: reader)
    _install_writer(monkeypatch, boom_writer)
    destination = tmp_path / "run.mzml"

    with pytest.raises(RuntimeError, match="boom"):
        convert_mod.convert("fake.d", destination, output_format="mzml")

    assert reader.closed, "reader must be released even when the writer fails"
    assert not destination.exists()
    assert not list(tmp_path.glob(".*.partial")), "partial stage must be removed"


def test_partial_cleaned_and_reader_closed_on_empty_spectra(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    reader = _FakeReader("fake.d", spectra=[])
    _install_reader(monkeypatch, lambda p, **kw: reader)
    _install_writer(monkeypatch, _recording_writer({}))
    destination = tmp_path / "empty.mzml"

    with pytest.raises(FormatError, match="no mass spectra"):
        convert_mod.convert("fake.d", destination, output_format="mzml")

    assert reader.closed
    assert not destination.exists()
    assert not list(tmp_path.glob(".*.partial"))


def test_partial_cleaned_on_reader_iteration_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    reader = _FakeReader(
        "fake.d", iter_error=RuntimeError("decode boom")
    )
    _install_reader(monkeypatch, lambda p, **kw: reader)
    _install_writer(monkeypatch, _recording_writer({}))
    destination = tmp_path / "boom.mzml"

    with pytest.raises(RuntimeError, match="decode boom"):
        convert_mod.convert("fake.d", destination, output_format="mzml")

    assert reader.closed
    assert not destination.exists()
    assert not list(tmp_path.glob(".*.partial"))


def test_reader_closed_after_successful_convert(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    reader = _FakeReader("fake.d")
    _install_reader(monkeypatch, lambda p, **kw: reader)
    _install_writer(monkeypatch, _recording_writer({}))

    convert_mod.convert("fake.d", tmp_path / "ok.mzml", output_format="mzml")
    assert reader.closed


def test_progress_callback_invoked_per_spectrum_in_order(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    progress: list[int] = []
    reader = _FakeReader("fake.d", spectra=[_spec(0), _spec(1), _spec(2)])
    _install_reader(monkeypatch, lambda p, **kw: reader)
    _install_writer(monkeypatch, _recording_writer({}))

    convert_mod.convert(
        "fake.d", tmp_path / "ok.mzml", output_format="mzml",
        progress=progress.append,
    )
    assert progress == [1, 2, 3]


def test_reader_options_forwarded_to_reader(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    constructed: list[_FakeReader] = []

    def factory(path: Any, **kw: Any) -> _FakeReader:
        reader = _FakeReader(path, **kw)
        constructed.append(reader)
        return reader

    _install_reader(monkeypatch, factory)
    _install_writer(monkeypatch, _recording_writer({}))

    convert_mod.convert(
        "fake.d", tmp_path / "ok.mzml", output_format="mzml",
        reader_options={"use_mmap": False, "centroid": True},
    )
    assert len(constructed) == 1
    assert constructed[0].options == {"use_mmap": False, "centroid": True}


def test_writer_options_passed_through_overwrite_popped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: dict[str, Any] = {}
    _install_reader(monkeypatch, lambda p, **kw: _FakeReader(p))
    _install_writer(monkeypatch, _recording_writer(seen))

    convert_mod.convert(
        "fake.d", tmp_path / "ok.mgf", output_format="mgf",
        writer_options={"overwrite": True, "precision": 32},
    )
    assert "overwrite" not in seen["options"]
    # Caller options pass through untouched; the pipeline additionally hands
    # the text writer the projected run-metadata mapping (empty here because
    # the fake reader exposes no instrument or acquisition time).
    assert seen["options"]["precision"] == 32
    assert seen["options"]["metadata"] == {}


def test_convert_missing_input_raises(tmp_path: Path) -> None:
    with pytest.raises(AgilentRawError, match="does not exist"):
        convert_mod.convert(tmp_path / "ghost.d", tmp_path / "out.mzml")


def test_convert_missing_output_directory_raises(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install_reader(monkeypatch, lambda p, **kw: _FakeReader(p))
    with pytest.raises(FileNotFoundError, match="Output directory"):
        convert_mod.convert(
            "fake.d", tmp_path / "no_such_dir" / "out.mzml"
        )


# --------------------------------------------------------------------------- #
# 5. ABF branch: native chromatograms, derived TIC, spectrum rejection
# --------------------------------------------------------------------------- #


def test_abf_prefers_native_chromatograms_over_derived_tic(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    native = [_chrom([0.0, 1.0, 2.0], [1.0, 2.0, 3.0], "DAD1")]
    reader = _FakeReader("fake.d", chroms=native)
    _install_reader(monkeypatch, lambda p, **kw: reader)
    seen: dict[str, Any] = {}
    _install_writer(monkeypatch, _recording_writer(seen))

    result = convert_mod.convert("fake.d", tmp_path / "out.abf", output_format="abf")

    assert len(seen["items"]) == 1
    assert seen["items"][0].id == "DAD1"
    assert reader.spectra_consumed is False, "native channels must not force spectrum scan"
    assert result.chromatograms_written == 1
    assert result.spectra_written == 0


def test_abf_derives_tic_from_spectra_when_no_native_channel(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    reader = _FakeReader(
        "fake.d",
        spectra=[_spec(0), _spec(1)],
        chroms=[],
    )
    _install_reader(monkeypatch, lambda p, **kw: reader)
    seen: dict[str, Any] = {}
    _install_writer(monkeypatch, _recording_writer(seen))

    result = convert_mod.convert("fake.d", tmp_path / "out.abf", output_format="abf")

    assert len(seen["items"]) == 1
    derived = seen["items"][0]
    assert derived.kind == "TIC"
    assert derived.metadata.get("derived_from") == "sum of each mass spectrum"
    np.testing.assert_allclose(derived.times, [1.0, 2.0])
    np.testing.assert_allclose(derived.intensities, [30.0, 30.0])
    assert result.chromatograms_written == 1
    assert result.spectra_written == 0


def test_abf_rejects_acquisition_with_neither_spectra_nor_channels(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    reader = _FakeReader("fake.d", spectra=[], chroms=[])
    _install_reader(monkeypatch, lambda p, **kw: reader)
    _install_writer(monkeypatch, _recording_writer({}))

    with pytest.raises(FormatError, match="No chromatograms or spectra"):
        convert_mod.convert("fake.d", tmp_path / "out.abf", output_format="abf")
    assert not list(tmp_path.glob(".*.partial"))


def test_abf_writer_receives_no_spectrum_payloads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    reader = _FakeReader("fake.d", chroms=[_chrom([0.0, 1.0], [1.0, 2.0])])
    _install_reader(monkeypatch, lambda p, **kw: reader)
    seen: dict[str, Any] = {}
    _install_writer(monkeypatch, _recording_writer(seen))

    convert_mod.convert("fake.d", tmp_path / "out.abf", output_format="abf")
    for item in seen["items"]:
        assert not hasattr(item, "mz_array"), "ABF must never receive m/z spectra"


def test_abf_derived_tic_missing_retention_time_raises_typed_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Missing RT in the derived TIC must raise a contract ``FormatError``.

    The error belongs to the :class:`AgilentRawError` family; on failure the
    partial stage is cleaned up, no destination is written, and the reader
    is closed.
    """
    reader = _FakeReader(
        "fake.d",
        spectra=[_spec(0, rt=None), _spec(1)],
        chroms=[],
    )
    _install_reader(monkeypatch, lambda p, **kw: reader)
    _install_writer(monkeypatch, _recording_writer({}))
    destination = tmp_path / "out.abf"

    with pytest.raises(FormatError, match="retention time") as exc_info:
        convert_mod.convert("fake.d", destination, output_format="abf")

    assert isinstance(exc_info.value, AgilentRawError)
    assert reader.closed
    assert not destination.exists()
    assert not list(tmp_path.glob(".*.partial"))


@pytest.mark.real
def test_real_orange_abf_nonuniform_native_grid_is_rejected_and_cleaned(
    tmp_path: Path,
) -> None:
    """The legacy ChemStation TIC is not on a uniform ABF sample grid.

    The writer raises :class:`FormatError`; the pipeline must remove the
    staged partial and leave no destination file.
    """
    destination = tmp_path / "orange.abf"
    try:
        convert_mod.convert(ORANGE, destination, output_format="abf")
    except FormatError:
        pass
    else:
        pytest.fail("non-uniform legacy TIC grid should be rejected for ABF")
    assert not destination.exists()
    assert not list(tmp_path.glob(".*.partial"))


# --------------------------------------------------------------------------- #
# 6. Format inference
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    "suffix, expected",
    [
        (".mzml", "mzml"),
        (".MS1", "ms1"),
        (".ms2", "ms2"),
        (".mgf", "mgf"),
        (".msp", "msp"),
        (".csv", "csv"),
        (".abf", "abf"),
    ],
)
def test_format_inferred_from_suffix(suffix: str, expected: str) -> None:
    canonical, _module, _fn = convert_mod._resolve_format(
        Path(f"run{suffix}"), None
    )
    assert canonical == expected


def test_explicit_format_overrides_suffix() -> None:
    canonical, _module, _fn = convert_mod._resolve_format(
        Path("run.mzml"), "mgf"
    )
    assert canonical == "mgf"


def test_explicit_format_is_case_insensitive() -> None:
    canonical, _module, _fn = convert_mod._resolve_format(
        Path("run"), "MZML"
    )
    assert canonical == "mzml"


def test_unknown_format_rejected() -> None:
    with pytest.raises(UnsupportedFormatError, match="Unknown output format"):
        convert_mod._resolve_format(Path("run.bin"), None)


def test_format_neither_suffix_named_rejected() -> None:
    with pytest.raises(UnsupportedFormatError, match="Unknown output format"):
        convert_mod._resolve_format(Path("run"), None)


def test_available_formats_canonical_tuple() -> None:
    assert convert_mod.available_formats() == (
        "mzml", "ms1", "ms2", "mgf", "msp", "csv", "abf"
    )


# --------------------------------------------------------------------------- #
# 7. Non-finite values are rejected at the model boundary
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("bad", [np.nan, np.inf, -np.inf])
def test_spectrum_rejects_non_finite_intensity(bad: float) -> None:
    with pytest.raises(FormatError, match="non-finite"):
        Spectrum(
            scan_id="1", index=0, retention_time=1.0,
            mz_array=[100.0], intensity_array=[bad],
        )


@pytest.mark.parametrize("bad", [np.nan, np.inf, -np.inf])
def test_spectrum_rejects_non_finite_mz(bad: float) -> None:
    with pytest.raises(FormatError, match="non-finite"):
        Spectrum(
            scan_id="1", index=0, retention_time=1.0,
            mz_array=[bad], intensity_array=[1.0],
        )


@pytest.mark.parametrize("field", ["times", "intensities"])
def test_chromatogram_rejects_non_finite(field: str) -> None:
    kwargs: dict[str, Any] = {
        "id": "TIC", "times": [0.0, 1.0], "intensities": [1.0, 2.0],
    }
    kwargs[field] = [0.0, np.inf]
    with pytest.raises(FormatError, match="non-finite"):
        Chromatogram(**kwargs)


# --------------------------------------------------------------------------- #
# 8. Reader lifecycle / close
# --------------------------------------------------------------------------- #


def test_reader_context_manager_closes() -> None:
    reader = _FakeReader("run.d")
    with reader as context:
        assert context is reader
    assert reader.closed is True


def test_explicit_close_releases_reader() -> None:
    reader = _FakeReader("run.d")
    reader.close()
    assert reader.closed is True


def test_auxiliary_reader_post_close_access_rejected() -> None:
    class _FakeDataDir:
        datafiles: list[Any] = []
        metadata: dict[str, Any] = {}

    reader = AgilentChromatographyReader(
        "/tmp/sample.d", backend=lambda _path: _FakeDataDir()
    )
    reader.close()
    with pytest.raises(FormatError, match="closed"):
        _ = reader.metadata
    with pytest.raises(FormatError):
        list(reader.iter_spectra())
    with pytest.raises(FormatError):
        list(reader.iter_chromatograms())


@pytest.mark.real
def test_chemstation_reader_post_close_rejected_with_contract_error() -> None:
    """A closed ChemStation reader must raise a contract ``FormatError``.

    The reader must not yield spectra after close; the exception belongs to
    the :class:`AgilentRawError` family rather than a bare mmap ``ValueError``.
    """
    reader = open_raw(ORANGE)
    reader.close()
    with pytest.raises(FormatError) as exc_info:
        list(reader.iter_spectra())
    assert isinstance(exc_info.value, AgilentRawError)


@pytest.mark.real
def test_chemstation_rejects_unsupported_option_as_classified_error() -> None:
    """An option the ChemStation reader does not accept raises a classified
    :class:`UnsupportedFormatError`, not a bare constructor ``TypeError``.
    """
    with pytest.raises(UnsupportedFormatError) as exc_info:
        open_raw(ORANGE, backend="auto")
    assert isinstance(exc_info.value, AgilentRawError)
    assert "backend" in str(exc_info.value)


# --------------------------------------------------------------------------- #
# 9. Caller-owned stream ownership
# --------------------------------------------------------------------------- #
#
# ``convert`` accepts filesystem paths only; stream ownership (a caller-owned
# stream is written to but never closed) is a writer-layer contract locked in
# the writer suites:
#   - ``tests/test_mzml_writer.py::test_caller_owned_stream_is_not_closed``
#   - ``tests/test_abf_writer.py::test_writes_to_stream_without_closing``
#   - ``tests/test_text_writers.py::test_caller_owned_stream_is_not_closed``
# This core suite does not re-invoke the writers, so it stays decoupled from
# their in-progress refactors.
# --------------------------------------------------------------------------- #
# 10. End-to-end convert against a real checked-in acquisition
# --------------------------------------------------------------------------- #


@pytest.mark.real
def test_convert_real_orange_to_mzml(tmp_path: Path) -> None:
    progress: list[int] = []
    destination = tmp_path / "orange.mzml"
    result = convert_mod.convert(
        ORANGE, destination, output_format="mzml", progress=progress.append
    )
    assert destination.exists()
    assert result.spectra_written == len(progress)
    assert result.spectra_written > 0
    assert result.output_format == "mzml"
    assert not list(tmp_path.glob(".*.partial"))
