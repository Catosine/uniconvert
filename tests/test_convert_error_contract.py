"""Error-contract regressions for the :func:`uniconvert.convert` pipeline.

This suite locks the taxonomy and cleanup behaviour:

* **Derived-TIC missing retention time** — an ABF derived TIC over a spectrum
  missing its retention time must raise :class:`~uniconvert.exceptions.
  FormatError` (the contract family), not a bare :class:`ValueError`; the reader
  is released and no partial stage or destination file remains.
* **G7** — when a writer returns without producing the staged file, the
  pipeline must classify the failure as :class:`~uniconvert.exceptions.
  FormatError` carrying the writer and staged/destination path context,
  instead of leaking a bare :class:`FileNotFoundError` from ``os.replace``;
  the partial stage is removed and the reader closed.
* **B2/B33** — the ABF report sidecar is committed beside the final ABF; the
  pipeline hands the writer the final sidecar path so the report JSON and the
  ABF header comment reference the final ``<out>.json`` rather than a staged
  ``.partial.json``. A failure rolls back any committed sidecar, so no orphan
  report survives; a caller-supplied explicit ``sidecar`` option is passed
  through untouched.

Existing contracts preserved:

* A writer exception propagates unchanged, with partial cleanup and reader
  release.
* A missing output *directory* still raises the bare :class:`FileNotFoundError`
  resolved before the reader/writer are opened; it is not reclassified into
  the ``UniConvertError`` family.
* ``overwrite`` semantics: an existing destination is refused without
  ``writer_options={"overwrite": True}`` and its bytes are untouched; with the
  flag set the destination is replaced.

Readers and writers are in-memory fakes installed through the registry and
writer-loader seams; no optional backend or checked-in fixture is required.
"""
from __future__ import annotations

import json
import sys
from importlib import import_module
from pathlib import Path
from typing import Any, Iterator

import pytest
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from uniconvert.base import RawReader  # noqa: E402
from uniconvert.exceptions import (  # noqa: E402
    UniConvertError,
    FormatError,
)
from uniconvert.models import (  # noqa: E402
    Chromatogram,
    RunMetadata,
    Spectrum,
)
from uniconvert import registry  # noqa: E402

convert_mod = import_module("uniconvert.convert")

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


def _chrom(times: list[float], intensities: list[float]) -> Chromatogram:
    return Chromatogram(
        id="TIC",
        times=times,
        intensities=intensities,
        kind="TIC",
    )


class _FakeReader(RawReader):
    """Minimal reader double recording options, lifecycle and consumption."""

    def __init__(
        self,
        source: Any,
        *,
        spectra: list[Spectrum] | None = None,
        chroms: list[Chromatogram] | None = None,
        **options: Any,
    ) -> None:
        self.source = Path(source)
        self.options = options
        self.closed = False
        self._spectra = list(spectra) if spectra is not None else [_spec(0), _spec(1)]
        self._chroms = list(chroms) if chroms is not None else []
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
        self.spectra_consumed = True
        yield from self._spectra

    def iter_chromatograms(self) -> Iterator[Chromatogram]:
        yield from self._chroms

    def close(self) -> None:
        self.closed = True


def _install_reader(monkeypatch: pytest.MonkeyPatch, factory: Any) -> None:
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


def _no_stage_writer() -> Any:
    """Writer that consumes the payload but never lands a staged file."""

    def writer(items: Any, output: Any, **options: Any) -> int:
        return len(list(items))

    return writer


def _abf_writer(seen: dict[str, Any], payload: bytes = b"abf-bytes") -> Any:
    """Fake ABF writer mirroring the real paired main + sidecar layout."""

    def writer(chromatograms: Any, output: Any, **options: Any) -> int:
        out = Path(output)
        out.write_bytes(payload)
        seen["items"] = list(chromatograms)
        seen["sidecar_option"] = options.get("sidecar")
        sidecar = options.get("sidecar")
        if sidecar is not None:
            Path(sidecar).parent.mkdir(parents=True, exist_ok=True)
            Path(sidecar).write_text(json.dumps({"resampled": True, "lossy": True}))
        return len(seen["items"])

    return writer


def _hidden_leftovers(directory: Path) -> list[Path]:
    # Retained advisory lock siblings (``.*.lock``) are intentional stable
    # files, not staged residue; see D4 flock design.
    return [
        path
        for path in directory.glob(".*")
        if path.name != "." and not path.name.endswith(".lock")
    ]


def _partials(directory: Path) -> list[Path]:
    return list(directory.glob(".*.partial"))


# --------------------------------------------------------------------------- #
# Writer failure: propagate, clean partial, release reader
# --------------------------------------------------------------------------- #


def test_writer_failure_cleans_partial_and_closes_reader(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    reader = _FakeReader("fake.d")
    _install_reader(monkeypatch, lambda p, **kw: reader)

    def boom_writer(items: Any, output: Any, **options: Any) -> int:
        Path(output).write_bytes(b"partial-content")
        raise RuntimeError("boom mid-write")

    _install_writer(monkeypatch, boom_writer)
    destination = tmp_path / "run.mzml"

    with pytest.raises(RuntimeError, match="boom"):
        convert_mod.convert("fake.d", destination, output_format="mzml")

    assert reader.closed, "reader must be released when the writer fails"
    assert not destination.exists()
    assert not _partials(tmp_path), "partial stage must be removed"


# --------------------------------------------------------------------------- #
# G7: writer returns without producing the staged file
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("output_format", ["mzml", "abf"])
def test_writer_without_staging_file_classified_as_format_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, output_format: str
) -> None:
    """A missing staged file must not leak a bare ``FileNotFoundError``."""
    reader = _FakeReader("fake.d")
    _install_reader(monkeypatch, lambda p, **kw: reader)
    _install_writer(monkeypatch, _no_stage_writer())
    destination = tmp_path / f"run.{output_format}"

    with pytest.raises(FormatError) as exc_info:
        convert_mod.convert("fake.d", destination, output_format=output_format)

    error = exc_info.value
    assert isinstance(error, UniConvertError)
    assert not isinstance(error, FileNotFoundError)
    message = str(error)
    assert "write_" in message or "writer" in message.lower()
    assert str(destination) in message
    assert reader.closed, "reader must be released when staging is missing"
    assert not destination.exists()
    assert not _partials(tmp_path)


def test_missing_stage_error_names_writer_and_paths(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install_reader(monkeypatch, lambda p, **kw: _FakeReader(p))
    _install_writer(monkeypatch, _no_stage_writer())
    destination = tmp_path / "run.mgf"

    with pytest.raises(FormatError) as exc_info:
        convert_mod.convert("fake.d", destination, output_format="mgf")

    message = str(exc_info.value)
    assert "write_mgf" in message
    assert ".partial" in message
    assert str(destination) in message


# --------------------------------------------------------------------------- #
# G4: ABF derived TIC over a spectrum without retention time
# --------------------------------------------------------------------------- #


def test_derived_tic_missing_retention_time_is_format_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    reader = _FakeReader(
        "fake.d",
        spectra=[_spec(0, rt=None), _spec(1)],
        chroms=[],
    )
    _install_reader(monkeypatch, lambda p, **kw: reader)
    _install_writer(monkeypatch, _recording_writer({}))
    destination = tmp_path / "out.abf"

    with pytest.raises(FormatError) as exc_info:
        convert_mod.convert("fake.d", destination, output_format="abf")

    assert isinstance(exc_info.value, UniConvertError)
    assert not isinstance(exc_info.value, ValueError)
    assert "retention time" in str(exc_info.value)
    assert reader.closed, "reader must be released on the derived-TIC rejection"
    assert not destination.exists()
    assert not _partials(tmp_path)


# --------------------------------------------------------------------------- #
# Reader lifecycle: closed on success as well as on failure
# --------------------------------------------------------------------------- #


def test_reader_closed_after_successful_convert(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    reader = _FakeReader("fake.d")
    _install_reader(monkeypatch, lambda p, **kw: reader)
    _install_writer(monkeypatch, _recording_writer({}))

    result = convert_mod.convert(
        "fake.d", tmp_path / "ok.mzml", output_format="mzml"
    )

    assert reader.closed
    assert result.output_path.exists()
    assert not _partials(tmp_path)


def test_empty_spectra_cleaned_and_reader_closed(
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
    assert not _partials(tmp_path)


# --------------------------------------------------------------------------- #
# overwrite semantics
# --------------------------------------------------------------------------- #


def test_existing_output_refused_without_overwrite_and_bytes_untouched(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    destination = tmp_path / "run.mzml"
    destination.write_bytes(b"original-marker")
    reader_opened = False

    def factory(path: Any, **kw: Any) -> _FakeReader:
        nonlocal reader_opened
        reader_opened = True
        return _FakeReader(path, **kw)

    _install_reader(monkeypatch, factory)
    _install_writer(monkeypatch, _recording_writer({}))

    with pytest.raises(FileExistsError, match="overwrite"):
        convert_mod.convert("fake.d", destination, output_format="mzml")

    assert destination.read_bytes() == b"original-marker"
    assert reader_opened is False, "refusal happens before the reader opens"
    assert not _partials(tmp_path)


def test_overwrite_replaces_existing_destination(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    destination = tmp_path / "run.mzml"
    destination.write_bytes(b"original-marker")
    _install_reader(monkeypatch, lambda p, **kw: _FakeReader(p))
    _install_writer(monkeypatch, _recording_writer({}, b"replaced"))

    result = convert_mod.convert(
        "fake.d",
        destination,
        output_format="mzml",
        writer_options={"overwrite": True},
    )

    assert destination.read_bytes() == b"replaced"
    assert result.output_path == destination
    assert not _partials(tmp_path)


# --------------------------------------------------------------------------- #
# Preserved contract: missing output directory stays a bare FileNotFoundError
# --------------------------------------------------------------------------- #


def test_missing_output_directory_keeps_bare_filenotfounderror(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    reader_opened = False
    writer_loaded = False

    def factory(path: Any, **kw: Any) -> _FakeReader:
        nonlocal reader_opened
        reader_opened = True
        return _FakeReader(path, **kw)

    def writer(_items: Any, _output: Any, **_options: Any) -> int:
        nonlocal writer_loaded
        writer_loaded = True
        return 0

    _install_reader(monkeypatch, factory)
    _install_writer(monkeypatch, writer)

    destination = tmp_path / "no_such_dir" / "out.mzml"
    with pytest.raises(FileNotFoundError, match="Output directory") as exc_info:
        convert_mod.convert("fake.d", destination, output_format="mzml")

    assert not isinstance(exc_info.value, UniConvertError)
    assert reader_opened is False, "reader must not open before the directory check"
    assert writer_loaded is False, "writer must not load before the directory check"


# --------------------------------------------------------------------------- #
# B2/B33: ABF sidecar references the final file; failure rolls it back
# --------------------------------------------------------------------------- #


def test_abf_sidecar_receives_final_path_and_lands_beside_abf(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    reader = _FakeReader(
        "fake.d", chroms=[_chrom([0.0, 1.0, 2.0], [1.0, 2.0, 3.0])]
    )
    _install_reader(monkeypatch, lambda p, **kw: reader)
    seen: dict[str, Any] = {}
    _install_writer(monkeypatch, _abf_writer(seen))
    destination = tmp_path / "run.abf"
    sidecar_final = Path(str(destination) + ".json")

    result = convert_mod.convert("fake.d", destination, output_format="abf")

    assert destination.exists()
    assert sidecar_final.exists(), "sidecar must land next to the final ABF"
    report = json.loads(sidecar_final.read_text(encoding="utf-8"))
    assert report["resampled"] is True
    assert reader.closed
    assert result.output_path == destination
    # The writer is handed the final sidecar path, so the report record and
    # ABF header comment name the final file, not a staged partial.
    assert seen["sidecar_option"] == sidecar_final
    assert not _hidden_leftovers(tmp_path), "no staged partial or sidecar residue"


def test_abf_writer_failure_removes_committed_sidecar(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    reader = _FakeReader("fake.d", chroms=[_chrom([0.0, 1.0], [1.0, 2.0])])
    _install_reader(monkeypatch, lambda p, **kw: reader)

    def boom_writer(chromatograms: Any, output: Any, **options: Any) -> int:
        out = Path(output)
        out.write_bytes(b"partial-abf")
        sidecar = options.get("sidecar")
        if sidecar is not None:
            Path(sidecar).write_text('{"resampled": true}')
        raise RuntimeError("boom mid-abf-write")

    _install_writer(monkeypatch, boom_writer)
    destination = tmp_path / "run.abf"
    sidecar_final = Path(str(destination) + ".json")

    with pytest.raises(RuntimeError, match="boom"):
        convert_mod.convert("fake.d", destination, output_format="abf")

    assert reader.closed
    assert not destination.exists()
    assert not sidecar_final.exists()
    assert not _hidden_leftovers(tmp_path), "committed sidecar must be rolled back"


def test_abf_missing_staged_file_leaves_no_committed_sidecar(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    reader = _FakeReader("fake.d", chroms=[_chrom([0.0, 1.0], [1.0, 2.0])])
    _install_reader(monkeypatch, lambda p, **kw: reader)
    _install_writer(monkeypatch, _no_stage_writer())
    destination = tmp_path / "run.abf"
    sidecar_final = Path(str(destination) + ".json")

    with pytest.raises(FormatError):
        convert_mod.convert("fake.d", destination, output_format="abf")

    assert reader.closed
    assert not destination.exists()
    assert not sidecar_final.exists()
    assert not _hidden_leftovers(tmp_path)


def test_explicit_sidecar_option_is_passed_through(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A caller-supplied ``sidecar`` path is honored; no default JSON appears."""
    reader = _FakeReader("fake.d", chroms=[_chrom([0.0, 1.0], [1.0, 2.0])])
    _install_reader(monkeypatch, lambda p, **kw: reader)
    seen: dict[str, Any] = {}
    _install_writer(monkeypatch, _abf_writer(seen))
    destination = tmp_path / "explicit.abf"
    explicit = tmp_path / "reports" / "trace.json"

    convert_mod.convert(
        "fake.d",
        destination,
        output_format="abf",
        writer_options={"sidecar": explicit},
    )

    assert seen["sidecar_option"] == explicit
    assert explicit.exists()
    assert not Path(str(destination) + ".json").exists()
    assert not _hidden_leftovers(tmp_path)


# --------------------------------------------------------------------------- #
# Public pipeline parameters: progress callback, option forwarding
# --------------------------------------------------------------------------- #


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
    assert seen["options"]["precision"] == 32
    assert seen["options"]["metadata"] == {}


# --------------------------------------------------------------------------- #
# ABF channel selection: native chromatograms preferred, derived TIC fallback
# --------------------------------------------------------------------------- #


def test_abf_prefers_native_chromatograms_over_derived_tic(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    native = [Chromatogram(
        id="DAD1", times=[0.0, 1.0, 2.0], intensities=[1.0, 2.0, 3.0], kind="UV"
    )]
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
    reader = _FakeReader("fake.d", spectra=[_spec(0), _spec(1)], chroms=[])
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
    assert not _partials(tmp_path)


def test_abf_writer_receives_no_spectrum_payloads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    reader = _FakeReader(
        "fake.d", chroms=[_chrom([0.0, 1.0], [1.0, 2.0])]
    )
    _install_reader(monkeypatch, lambda p, **kw: reader)
    seen: dict[str, Any] = {}
    _install_writer(monkeypatch, _recording_writer(seen))

    convert_mod.convert("fake.d", tmp_path / "out.abf", output_format="abf")
    for item in seen["items"]:
        assert not hasattr(item, "mz_array"), "ABF must never receive m/z spectra"


@pytest.mark.real
@pytest.mark.parametrize("fixture", ["orange.D", "copper.D"])
def test_real_resample_sidecar_lands_next_to_final_abf(
    tmp_path: Path, fixture: str
) -> None:
    """End-to-end resample through ``convert`` on real checked-in acquisitions."""
    from uniconvert.exceptions import DependencyError

    source = ROOT / "tests" / "fixtures" / fixture
    out = tmp_path / "resampled.abf"
    sidecar = Path(str(out) + ".json")

    try:
        convert_mod.convert(
            source,
            out,
            writer_options={"overwrite": True, "resample": True, "num_points": 200},
        )
    except DependencyError as exc:
        pytest.skip(f"optional backend unavailable: {exc}")

    assert out.exists(), "final ABF was not produced"
    assert sidecar.exists(), f"sidecar missing beside final ABF: {sidecar}"
    report = json.loads(sidecar.read_text(encoding="utf-8"))
    assert report["resampled"] is True
    assert report["lossy"] is True
    assert report["raw_intensities"] is False
    assert report["sidecar"] == sidecar.name
    assert report["target_grid"]["num_points"] == 200
    assert not _hidden_leftovers(tmp_path), "no partial residue left behind"
