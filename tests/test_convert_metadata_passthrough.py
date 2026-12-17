"""Convert-pipeline metadata passthrough regressions.

The red-team audit found the orange MS1 export missing ``InstrumentType`` even
though the reader's run metadata carried ``instrument='LCMS_2-30'``: the convert
pipeline forwarded ``reader.metadata`` only to the mzML writer and dropped it
for the text exporters. These regressions lock the fixed behaviour:

* reader run metadata is projected onto the mapping text writers consume and
  handed to the MS1/MS2/MGF/MSP/CSV writers;
* when the instrument is recoverable from the run metadata the MS1 header emits
  ``H InstrumentType <value>``;
* when the instrument is unavailable the writer keeps the header line absent
  and never back-fills a guessed instrument name.

The ABF chromatogram route and the mzML route are out of scope here; readers and
writers are in-memory doubles or the real text writer installed through the
writer-loader seam, so no checked-in raw fixture is required.
"""
from __future__ import annotations

import sys
from importlib import import_module
from pathlib import Path
from typing import Any, Iterator

import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from agilent_raw.base import RawReader  # noqa: E402
from agilent_raw.exceptions import FormatError  # noqa: E402
from agilent_raw.models import RunMetadata, Spectrum  # noqa: E402
from agilent_raw import registry  # noqa: E402
from agilent_raw.writers.text import write_ms1, write_ms2  # noqa: E402

convert_mod = import_module("agilent_raw.convert")


def _spec(index: int, *, ms_level: int = 1) -> Spectrum:
    return Spectrum(
        scan_id=str(index),
        index=index,
        retention_time=1.0 + index,
        mz_array=[100.0, 200.0],
        intensity_array=[10.0, 20.0],
        ms_level=ms_level,
        precursor_mz=500.0 if ms_level >= 2 else None,
    )


class _FakeReader(RawReader):
    """Reader double exposing a configurable :class:`RunMetadata`."""

    def __init__(self, source: Any, *, instrument: str | None,
                 acquisition_time: str | None = None) -> None:
        self.source = Path(source)
        self._metadata = RunMetadata(
            source=self.source,
            format_name="fake",
            instrument=instrument,
            acquisition_time=acquisition_time,
            scan_count=1,
            extra={},
        )

    @property
    def metadata(self) -> RunMetadata:
        return self._metadata

    def iter_spectra(self) -> Iterator[Spectrum]:
        yield _spec(0)

    def iter_chromatograms(self) -> Iterator[Any]:
        return iter(())

    def close(self) -> None:
        pass


def _install(
    monkeypatch: pytest.MonkeyPatch,
    reader_factory: Any,
    writer: Any,
) -> None:
    monkeypatch.setattr(registry, "open_raw", reader_factory)
    monkeypatch.setattr(convert_mod, "_load_writer", lambda _mod, _fn: writer)


def test_text_writer_receives_run_metadata_mapping(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The projected instrument/creation-date mapping reaches the text writer."""
    seen: dict[str, Any] = {}

    def recording_writer(items: Any, output: Any, **options: Any) -> int:
        materialised = list(items)
        seen["options"] = options
        Path(output).write_bytes(b"ok")
        return len(materialised)

    _install(
        monkeypatch,
        lambda p, **kw: _FakeReader(p, instrument="LCMS_2-30",
                                    acquisition_time="14 Nov 19   3:08 pm -0500"),
        recording_writer,
    )

    destination = tmp_path / "run.ms1"
    convert_mod.convert("fake.d", destination, output_format="ms1")

    assert seen["options"]["metadata"] == {
        "instrument": "LCMS_2-30",
        "creation_date": "14 Nov 19   3:08 pm -0500",
    }


def test_ms1_header_emits_instrument_when_recoverable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A run-metadata instrument is written into the MS1 header."""
    _install(
        monkeypatch,
        lambda p, **kw: _FakeReader(p, instrument="LCMS_2-30",
                                    acquisition_time="14 Nov 19   3:08 pm -0500"),
        write_ms1,
    )

    destination = tmp_path / "run.ms1"
    convert_mod.convert("fake.d", destination, output_format="ms1")

    header = destination.read_text(encoding="utf-8").splitlines()
    assert "H InstrumentType LCMS_2-30" in header
    assert any(line.startswith("H CreationDate 14 Nov 19") for line in header)


def test_ms1_header_omits_instrument_when_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No instrument in run metadata: the line is absent, not guessed."""
    _install(
        monkeypatch,
        lambda p, **kw: _FakeReader(p, instrument=None),
        write_ms1,
    )

    destination = tmp_path / "run.ms1"
    convert_mod.convert("fake.d", destination, output_format="ms1")

    header = destination.read_text(encoding="utf-8").splitlines()
    assert not any(line.startswith("H InstrumentType") for line in header)
    assert "H CreationDate unknown" in header


class _MixedMsReader(_FakeReader):
    def iter_spectra(self) -> Iterator[Spectrum]:
        yield _spec(0, ms_level=1)
        yield _spec(1, ms_level=2)


@pytest.mark.parametrize(
    ("output_format", "writer", "expected_scan_id"),
    [("ms1", write_ms1, "0"), ("ms2", write_ms2, "1")],
)
def test_convert_selects_requested_level_from_mixed_acquisition(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    output_format: str,
    writer: Any,
    expected_scan_id: str,
) -> None:
    """MS1/MS2 export is useful on a real mixed-level Q-TOF acquisition."""
    _install(
        monkeypatch,
        lambda p, **kw: _MixedMsReader(p, instrument="Q-TOF"),
        writer,
    )
    destination = tmp_path / f"mixed.{output_format}"
    result = convert_mod.convert("fake.d", destination, output_format=output_format)
    scan_ids = [
        line.removeprefix("I ScanId ")
        for line in destination.read_text(encoding="utf-8").splitlines()
        if line.startswith("I ScanId ")
    ]
    assert scan_ids == [expected_scan_id]
    assert result.spectra_written == 1


def test_convert_reports_missing_requested_ms_level_precisely(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An empty level selection remains a documented, actionable boundary."""
    _install(
        monkeypatch,
        lambda p, **kw: _FakeReader(p, instrument="LCMS"),
        write_ms2,
    )
    with pytest.raises(FormatError, match="ms_level >= 2"):
        convert_mod.convert("fake.d", tmp_path / "ms1-only.ms2", output_format="ms2")

    class _Ms2OnlyReader(_FakeReader):
        def iter_spectra(self) -> Iterator[Spectrum]:
            yield _spec(0, ms_level=2)

    _install(monkeypatch, lambda p, **kw: _Ms2OnlyReader(p, instrument="Q-TOF"), write_ms1)
    with pytest.raises(FormatError, match="ms_level == 1"):
        convert_mod.convert("fake.d", tmp_path / "ms2-only.ms1", output_format="ms1")
