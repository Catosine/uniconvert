"""Focused tests for the plain-text spectrum writers.

Covers exact dialect text (MS1/MS2 unified format, MGF, MSP, CSV), numeric
precision, spectrum / peak counts, empty spectra, precursor and retention-time
handling, special-character escaping, caller-owned stream lifecycle, and the
loud-failure validation paths. Real :class:`~agilent_raw.models.Spectrum`
objects are used where possible; a duck-typed fake exercises writer-level
validation that the model constructor already rejects first.
"""
from __future__ import annotations

import csv
import io
import sys
from pathlib import Path
from typing import Any, Iterator

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from agilent_raw.exceptions import (  # noqa: E402
    AgilentRawError,
    FormatError,
    UnsupportedFormatError,
)
from agilent_raw.models import Spectrum  # noqa: E402
from agilent_raw.writers import text  # noqa: E402


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #


def make_spectrum(**overrides: Any) -> Spectrum:
    kwargs: dict[str, Any] = dict(
        scan_id="scan-1",
        index=0,
        retention_time=1.5,
        mz_array=[100.0, 200.5],
        intensity_array=[10.0, 20.0],
    )
    kwargs.update(overrides)
    return Spectrum(**kwargs)


class _FakeSpectrum:
    """Minimal Spectrum-like object that bypasses model validation."""

    def __init__(self, **kw: Any) -> None:
        self.scan_id = "fake"
        self.index = 0
        self.retention_time = 1.0
        self.mz_array = np.array([1.0, 2.0])
        self.intensity_array = np.array([1.0, 2.0])
        self.ms_level = 1
        self.polarity = "unknown"
        self.centroid = True
        self.precursor_mz = None
        self.precursor_charge = None
        self.metadata: dict[str, Any] = {}
        self.__dict__.update(kw)


class _RecordingStream:
    """Text stream that records whether ``close()`` was ever called."""

    def __init__(self) -> None:
        self.buf = ""
        self.closed = False

    def write(self, text: str) -> int:
        self.buf += text
        return len(text)

    def flush(self) -> None:
        pass

    def close(self) -> None:
        self.closed = True


def _write(writer: Any, spectra: list[Any], **kwargs: Any) -> tuple[str, int]:
    buf = io.StringIO()
    count = writer(spectra, buf, **kwargs)
    return buf.getvalue(), count


# --------------------------------------------------------------------------- #
# MS1 unified dialect
# --------------------------------------------------------------------------- #


def test_write_ms1_exact_text_and_count() -> None:
    spec = make_spectrum(
        scan_id="scan-1",
        index=0,
        retention_time=1.5,
        polarity="positive",
        mz_array=[100.0, 200.5],
        intensity_array=[10.0, 20.0],
    )
    empty = make_spectrum(
        scan_id="empty",
        index=1,
        retention_time=None,
        polarity="unknown",
        centroid=False,
        mz_array=[],
        intensity_array=[],
    )

    text_out, count = _write(text.write_ms1, [spec, empty])

    assert count == 2
    assert text_out == (
        "H CreationDate unknown\n"
        "H Extractor agilent-raw\n"
        "H ExtractorVersion 0.1.0\n"
        "H ExtractorOptions ms1 text export\n"
        "S 1 1\n"
        "I ScanId scan-1\n"
        "I RTimeSec 1.500000\n"
        "I Polarity positive\n"
        "I Representation centroid\n"
        "100.000000 10\n"
        "200.500000 20\n"
        "S 2 2\n"
        "I ScanId empty\n"
        "I Representation profile\n"
    )


def test_write_ms1_metadata_header_lines() -> None:
    spec = make_spectrum()
    text_out, _ = _write(
        text.write_ms1,
        [spec],
        metadata={"instrument": "G6550B", "creation_date": "2026-12-17"},
    )
    assert "H InstrumentType G6550B\n" in text_out
    assert "H CreationDate 2026-12-17\n" in text_out


def test_write_ms1_rejects_ms2_level() -> None:
    ms2 = make_spectrum(ms_level=2, precursor_mz=534.04, precursor_charge=2)
    with pytest.raises(FormatError, match="ms_level == 1"):
        text.write_ms1([ms2], io.StringIO())


def test_ms1_has_no_precursor_or_z_lines() -> None:
    spec = make_spectrum()
    text_out, _ = _write(text.write_ms1, [spec])
    assert "Z " not in text_out
    assert "PEPMASS" not in text_out


# --------------------------------------------------------------------------- #
# MS2 unified dialect
# --------------------------------------------------------------------------- #


def test_write_ms2_exact_text_and_count() -> None:
    spec = make_spectrum(
        scan_id="scan-2",
        index=1,
        retention_time=2.25,
        ms_level=2,
        polarity="positive",
        precursor_mz=534.04,
        precursor_charge=2,
        mz_array=[157.1],
        intensity_array=[17102.0],
    )
    no_charge = make_spectrum(
        scan_id="no-charge",
        index=2,
        retention_time=3.0,
        ms_level=2,
        precursor_mz=284.0917,
        precursor_charge=None,
        mz_array=[118.0865],
        intensity_array=[320.5],
    )

    text_out, count = _write(text.write_ms2, [spec, no_charge])

    assert count == 2
    assert text_out == (
        "H CreationDate unknown\n"
        "H Extractor agilent-raw\n"
        "H ExtractorVersion 0.1.0\n"
        "H ExtractorOptions ms2 text export\n"
        "S 2 2 534.040000\n"
        "I ScanId scan-2\n"
        "I RTimeSec 2.250000\n"
        "I Polarity positive\n"
        "I Representation centroid\n"
        "Z 2 534.040000\n"
        "157.100000 17102\n"
        "S 3 3 284.091700\n"
        "I ScanId no-charge\n"
        "I RTimeSec 3.000000\n"
        "I Representation centroid\n"
        "118.086500 320.5\n"
    )


def test_write_ms2_charge_without_precursor_mz_omits_incomplete_z_line() -> None:
    spec = make_spectrum(
        scan_id="z-only",
        index=0,
        retention_time=1.0,
        ms_level=2,
        precursor_mz=None,
        precursor_charge=3,
        mz_array=[118.0865],
        intensity_array=[320.5],
    )
    text_out, count = _write(text.write_ms2, [spec])
    assert count == 1
    assert "S 1 1\n" in text_out
    # The 2004 dialect's Z line requires charge and precursor m/z. A lone
    # charge crashes independent readers, so omit the incomplete optional line.
    assert "\nZ " not in "\n" + text_out
    assert "118.086500 320.5\n" in text_out


def test_write_ms2_rejects_ms1_level() -> None:
    ms1 = make_spectrum(ms_level=1)
    with pytest.raises(FormatError, match="ms_level >= 2"):
        text.write_ms2([ms1], io.StringIO())


# --------------------------------------------------------------------------- #
# MGF
# --------------------------------------------------------------------------- #


def test_write_mgf_exact_blocks_and_count() -> None:
    ms2 = make_spectrum(
        scan_id="scan-2",
        index=1,
        retention_time=2.25,
        ms_level=2,
        polarity="positive",
        precursor_mz=534.04,
        precursor_charge=2,
        mz_array=[157.1],
        intensity_array=[17102.0],
    )
    ms1 = make_spectrum(
        scan_id="scan-1",
        index=0,
        retention_time=1.5,
        mz_array=[100.0, 200.5],
        intensity_array=[10.0, 20.0],
    )

    text_out, count = _write(
        text.write_mgf,
        [ms2, ms1],
        metadata={"comment": "run 42"},
    )

    assert count == 2
    assert text_out == (
        "COMMENT=run 42\n"
        "BEGIN IONS\n"
        "TITLE=scan-2\n"
        "SCANS=2\n"
        "MSLEVEL=2\n"
        "RTINSECONDS=2.250000\n"
        "PEPMASS=534.040000\n"
        "CHARGE=2+\n"
        "157.100000 17102\n"
        "END IONS\n"
        "\n"
        "BEGIN IONS\n"
        "TITLE=scan-1\n"
        "SCANS=1\n"
        "MSLEVEL=1\n"
        "RTINSECONDS=1.500000\n"
        "100.000000 10\n"
        "200.500000 20\n"
        "END IONS\n"
        "\n"
    )


def test_mgf_negative_polarity_charge_is_minus() -> None:
    spec = make_spectrum(
        ms_level=2,
        polarity="negative",
        precursor_mz=284.0917,
        precursor_charge=1,
        mz_array=[118.0865],
        intensity_array=[320.5],
    )
    text_out, _ = _write(text.write_mgf, [spec])
    assert "CHARGE=1-\n" in text_out
    assert "PEPMASS=284.091700\n" in text_out


def test_mgf_empty_spectrum_emits_block_without_peaks() -> None:
    empty = make_spectrum(
        scan_id="empty",
        index=0,
        retention_time=None,
        ms_level=2,
        precursor_mz=None,
        mz_array=[],
        intensity_array=[],
    )
    text_out, count = _write(text.write_mgf, [empty])
    assert count == 1
    assert text_out == (
        "BEGIN IONS\n"
        "TITLE=empty\n"
        "SCANS=1\n"
        "MSLEVEL=2\n"
        "END IONS\n"
        "\n"
    )


# --------------------------------------------------------------------------- #
# MSP
# --------------------------------------------------------------------------- #


def test_write_msp_exact_entries_and_count() -> None:
    spec = make_spectrum(
        scan_id="scan-2",
        index=1,
        retention_time=2.25,
        ms_level=2,
        polarity="positive",
        precursor_mz=534.04,
        precursor_charge=2,
        mz_array=[157.1],
        intensity_array=[17102.0],
    )
    empty = make_spectrum(
        scan_id="empty",
        index=2,
        retention_time=None,
        ms_level=2,
        mz_array=[],
        intensity_array=[],
    )

    text_out, count = _write(
        text.write_msp,
        [spec, empty],
        metadata={"instrument": "G6550B"},
    )

    assert count == 2
    assert text_out == (
        "Name: scan-2\n"
        "DB#: 2\n"
        "PrecursorMZ: 534.040000\n"
        "Charge: 2+\n"
        "Ion_mode: Positive\n"
        "RetentionTime: 2.250000\n"
        "Instrument_type: G6550B\n"
        "Num Peaks: 1\n"
        "157.100000 17102\n"
        "\n"
        "Name: empty\n"
        "DB#: 3\n"
        "Instrument_type: G6550B\n"
        "Num Peaks: 0\n"
        "\n"
    )


def test_msp_negative_ion_mode_and_minus_charge() -> None:
    spec = make_spectrum(
        ms_level=2,
        polarity="negative",
        precursor_mz=284.0917,
        precursor_charge=1,
        mz_array=[118.0865],
        intensity_array=[320.5],
    )
    text_out, _ = _write(text.write_msp, [spec])
    assert "Ion_mode: Negative\n" in text_out
    assert "Charge: 1-\n" in text_out


def test_mgf_and_msp_keywords_do_not_leak_into_each_other() -> None:
    spec = make_spectrum(ms_level=2, precursor_mz=534.04, precursor_charge=2)
    mgf_out, _ = _write(text.write_mgf, [spec])
    msp_out, _ = _write(text.write_msp, [spec])

    assert "BEGIN IONS" in mgf_out and "PEPMASS" in mgf_out
    assert "Num Peaks:" not in mgf_out and "PrecursorMZ:" not in mgf_out

    assert "PrecursorMZ:" in msp_out and "Num Peaks:" in msp_out
    assert "BEGIN IONS" not in msp_out and "PEPMASS" not in msp_out


# --------------------------------------------------------------------------- #
# CSV
# --------------------------------------------------------------------------- #


def test_csv_long_format_returns_point_count() -> None:
    spec1 = make_spectrum(
        scan_id="scan-1",
        index=0,
        retention_time=1.5,
        mz_array=[100.0, 200.5],
        intensity_array=[10.0, 20.0],
    )
    spec2 = make_spectrum(
        scan_id="scan-2",
        index=1,
        retention_time=2.25,
        ms_level=2,
        polarity="positive",
        precursor_mz=534.04,
        precursor_charge=2,
        mz_array=[157.1],
        intensity_array=[17102.0],
    )
    empty = make_spectrum(
        scan_id="empty",
        index=2,
        retention_time=None,
        mz_array=[],
        intensity_array=[],
    )

    text_out, point_count = _write(text.write_csv, [spec1, spec2, empty])

    # Three peak rows total; the empty spectrum contributes none.
    assert point_count == 3
    rows = list(csv.reader(io.StringIO(text_out)))
    assert rows[0] == [
        "scan_id",
        "index",
        "ms_level",
        "retention_time_sec",
        "polarity",
        "precursor_mz",
        "precursor_charge",
        "mz",
        "intensity",
    ]
    assert rows[1] == [
        "scan-1", "0", "1", "1.500000", "unknown", "", "", "100.000000", "10"
    ]
    assert rows[2] == [
        "scan-1", "0", "1", "1.500000", "unknown", "", "", "200.500000", "20"
    ]
    assert rows[3] == [
        "scan-2", "1", "2", "2.250000", "positive", "534.040000", "2",
        "157.100000", "17102",
    ]
    # The empty spectrum contributes a metadata-only sentinel row but no peak.
    assert len(rows) == 5
    assert rows[4] == ["empty", "2", "1", "", "unknown", "", "", "", ""]


def test_csv_escapes_comma_quote_and_newline_in_scan_id() -> None:
    spec = make_spectrum(scan_id='a,b "c"\nd\te', mz_array=[100.0], intensity_array=[1.0])
    text_out, point_count = _write(text.write_csv, [spec])
    assert point_count == 1
    rows = list(csv.reader(io.StringIO(text_out)))
    # Control characters are sanitized to spaces before writing; the csv
    # module still quotes the field because it holds a comma and quotes.
    assert rows[1][0] == 'a,b "c" d e'


# --------------------------------------------------------------------------- #
# Cross-cutting behaviour
# --------------------------------------------------------------------------- #


def test_retention_time_written_in_seconds_not_minutes() -> None:
    # 90 seconds must stay 90.000000; writers must not apply a /60 conversion.
    spec = make_spectrum(retention_time=90.0)
    mgf_out, _ = _write(text.write_mgf, [spec])
    ms1_out, _ = _write(text.write_ms1, [spec])
    msp_out, _ = _write(text.write_msp, [spec])
    csv_out, _ = _write(text.write_csv, [spec])

    assert "RTINSECONDS=90.000000\n" in mgf_out
    assert "I RTimeSec 90.000000\n" in ms1_out
    assert "RetentionTime: 90.000000\n" in msp_out
    assert "90.000000" in csv_out
    assert "1.500000" not in mgf_out


def test_numeric_precision_is_deterministic() -> None:
    spec = make_spectrum(
        mz_array=[100.0, 200.5, 534.04],
        intensity_array=[10.0, 17102.0, 320.5],
    )
    text_out, _ = _write(text.write_ms1, [spec])
    assert "100.000000 10\n" in text_out
    assert "200.500000 17102\n" in text_out
    assert "534.040000 320.5\n" in text_out


def test_line_based_formats_sanitize_control_characters() -> None:
    spec = make_spectrum(scan_id="line1\nline2\ttab", mz_array=[100.0], intensity_array=[1.0])

    mgf_out, _ = _write(text.write_mgf, [spec])
    ms1_out, _ = _write(text.write_ms1, [spec])
    msp_out, _ = _write(text.write_msp, [spec])

    for out in (mgf_out, ms1_out, msp_out):
        assert "\nline2" not in out
        assert "\t" not in out
    assert "TITLE=line1 line2 tab\n" in mgf_out
    assert "I ScanId line1 line2 tab\n" in ms1_out
    assert "Name: line1 line2 tab\n" in msp_out


def test_writers_accept_a_generator() -> None:
    def spectra() -> Iterator[Spectrum]:
        yield make_spectrum(index=0)
        yield make_spectrum(index=1, ms_level=2, precursor_mz=534.04, precursor_charge=2)

    buf = io.StringIO()
    count = text.write_mgf(spectra(), buf)
    assert count == 2
    assert buf.getvalue().count("BEGIN IONS") == 2


def test_caller_owned_stream_is_not_closed() -> None:
    spec = make_spectrum()
    stream = _RecordingStream()

    text.write_ms1([spec], stream)
    assert stream.closed is False
    text.write_mgf([spec], stream)
    assert stream.closed is False
    text.write_msp([spec], stream)
    assert stream.closed is False
    text.write_csv([spec], stream)
    assert stream.closed is False


def test_binary_stream_is_accepted_and_decoded_as_utf8() -> None:
    spec = make_spectrum(scan_id="hélicoïde", mz_array=[100.0], intensity_array=[1.0])
    buf = io.BytesIO()
    count = text.write_mgf([spec], buf)
    assert count == 1
    assert buf.getvalue().decode("utf-8").startswith("BEGIN IONS\n")


def test_path_output_roundtrip(tmp_path: Path) -> None:
    spec = make_spectrum(scan_id="path-scan", mz_array=[100.0], intensity_array=[1.0])
    destination = tmp_path / "out.mgf"
    count = text.write_mgf([spec], destination)
    assert count == 1
    written = destination.read_text(encoding="utf-8")
    assert "TITLE=path-scan\n" in written
    assert "BEGIN IONS" in written


def test_empty_input_writes_header_only_and_returns_zero() -> None:
    buf = io.StringIO()
    assert text.write_mgf([], buf) == 0
    assert buf.getvalue() == ""

    buf = io.StringIO()
    assert text.write_ms1([], buf) == 0
    assert "H Extractor agilent-raw" in buf.getvalue()


# --------------------------------------------------------------------------- #
# Loud validation failures
# --------------------------------------------------------------------------- #


def test_rejects_mismatched_array_lengths() -> None:
    fake = _FakeSpectrum(
        mz_array=np.array([1.0, 2.0, 3.0]),
        intensity_array=np.array([1.0, 2.0]),
    )
    with pytest.raises(FormatError, match="does not match"):
        text.write_mgf([fake], io.StringIO())


def test_rejects_non_finite_values() -> None:
    fake = _FakeSpectrum(mz_array=np.array([np.inf]), intensity_array=np.array([1.0]))
    with pytest.raises(FormatError, match="non-finite"):
        text.write_mgf([fake], io.StringIO())


def test_rejects_two_dimensional_arrays() -> None:
    fake = _FakeSpectrum(
        mz_array=np.array([[1.0, 2.0]]),
        intensity_array=np.array([[1.0, 2.0]]),
    )
    with pytest.raises(FormatError, match="1-D"):
        text.write_mgf([fake], io.StringIO())


def test_rejects_negative_mz() -> None:
    fake = _FakeSpectrum(mz_array=np.array([-1.0]), intensity_array=np.array([1.0]))
    with pytest.raises(FormatError, match="negative m/z"):
        text.write_mgf([fake], io.StringIO())


def test_rejects_output_neither_path_nor_stream() -> None:
    fake = _FakeSpectrum()
    with pytest.raises(UnsupportedFormatError, match="writable stream"):
        text.write_mgf([fake], 12345)  # type: ignore[arg-type]


def test_writer_errors_are_agilent_raw_errors() -> None:
    assert issubclass(FormatError, AgilentRawError)
    assert issubclass(UnsupportedFormatError, AgilentRawError)
