"""Independent red-team reader + semantic adversary for the plain-text writers.

Scope (separated from the implementer suite in ``test_text_writers.py``):

* Every text writer is read back through an **independent** reader, never the
  writer's own formatting helpers:
  - MS1 / MS2 unified dialect: ``pyteomics.ms1`` / ``pyteomics.ms2``
  - MGF: ``pyteomics.mgf``
  - MSP: a small hand-written NIST/MoNA-flavoured parser (pyteomics ships no
    MSP reader)
  - CSV: the :mod:`csv` module
* Round-trip invariants checked per record: spectrum/scan count, acquisition
  order, retention time in **seconds**, peak arrays point-by-point, empty
  spectra, precursor m/z and charge, polarity, control-character
  sanitization, large (5 000-peak) arrays, and the loud-failure paths for
  non-finite values, length mismatch, non-1-D arrays and negative m/z.
* Dialect limits are pinned down explicitly: the MS1 container carries no
  MS/MS precursor semantics; MSP is a loosely defined dialect with no canonical
  retention-time or charge-token rule; the MS2 ``Z`` second field is the
  observed precursor m/z, not a recomputed neutral parent mass.

Gaps found during this pass are marked ``xfail`` with a ``RED-TEAM`` reason
referencing ``docs/RED_TEAM_TEXT.md``. This file does not modify
``src/``; implementation fixes are the integrator's call.

Bootstrap: this file adds ``src/`` to ``sys.path`` itself, like the other
writer tests.
"""
from __future__ import annotations

import csv
import io
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Iterable, Iterator

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from agilent_raw.exceptions import (  # noqa: E402
    AgilentRawError,
    FormatError,
    UnsupportedFormatError,
)
from agilent_raw.models import Spectrum  # noqa: E402
from agilent_raw.writers import text as text_writer  # noqa: E402

pyteomics = pytest.importorskip("pyteomics", reason="pyteomics optional validation reader")

from pyteomics import mgf, ms1, ms2  # noqa: E402

# --------------------------------------------------------------------------- #
# Tolerances implied by the writer's fixed formatting
# --------------------------------------------------------------------------- #

# m/z is rendered with six decimals (``{:.6f}``): worst-case half-unit rounding
# is 5e-7. Intensity uses six significant digits (``{:.6g}``): relative error
# stays below ~1e-6, with a floor for near-zero counts.
MZ_ATOL = 1e-6
INT_RTOL = 1e-5
INT_ATOL = 1e-3

CSV_COLUMNS = [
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


# --------------------------------------------------------------------------- #
# Fixtures / helpers
# --------------------------------------------------------------------------- #


def _spec(**overrides: Any) -> Spectrum:
    """Real :class:`Spectrum` used for the happy-path round-trips."""
    base: dict[str, Any] = dict(
        scan_id="scan-1",
        index=0,
        retention_time=1.5,
        mz_array=[100.0, 200.5],
        intensity_array=[10.0, 20.0],
    )
    base.update(overrides)
    return Spectrum(**base)


def _fake(**overrides: Any) -> SimpleNamespace:
    """Duck-typed Spectrum-like object that bypasses model validation.

    Writer-level loud-failure guards must work even when the caller built the
    payload without the :class:`Spectrum` constructor.
    """
    defaults: dict[str, Any] = dict(
        scan_id="fake",
        index=0,
        retention_time=1.0,
        mz_array=np.array([100.0, 200.5]),
        intensity_array=np.array([10.0, 20.0]),
        ms_level=1,
        polarity="unknown",
        centroid=True,
        precursor_mz=None,
        precursor_charge=None,
        metadata={},
    )
    defaults.update(overrides)
    return SimpleNamespace(**defaults)


def _write_to_path(
    writer: Any,
    spectra: Iterable[Any],
    tmp_path: Path,
    suffix: str,
    **kwargs: Any,
) -> tuple[Path, int]:
    destination = tmp_path / f"roundtrip{suffix}"
    count = writer(spectra, destination, **kwargs)
    return destination, count


def _read_ms1(path: Path) -> list[dict[str, Any]]:
    return list(ms1.read(str(path)))


def _read_ms2(path: Path) -> list[dict[str, Any]]:
    return list(ms2.read(str(path)))


def _read_mgf(path: Path) -> list[dict[str, Any]]:
    return list(mgf.read(str(path)))


def _parse_msp(text: str) -> list[dict[str, Any]]:
    """Hand-written MSP parser: blank-line separated entries, ``Key: value``
    headers, whitespace-separated ``m/z intensity`` peak rows.

    Deliberately does not reuse any writer helper; only the on-disk text is
    trusted as input.
    """
    entries: list[dict[str, Any]] = []
    for block in text.strip("\n").split("\n\n"):
        if not block.strip():
            continue
        headers: dict[str, str] = {}
        peaks: list[tuple[float, float]] = []
        for line in block.splitlines():
            tokens = line.split()
            # A peak row carries exactly two numeric tokens; a header line has
            # a ``Key: value`` shape and must not be mistaken for a peak even
            # when its value is two words.
            if len(tokens) == 2:
                try:
                    peaks.append((float(tokens[0]), float(tokens[1])))
                    continue
                except ValueError:
                    pass
            if ": " in line:
                key, value = line.split(": ", 1)
                headers[key] = value
        entries.append({"headers": headers, "peaks": peaks})
    return entries


def _read_msp(path: Path) -> list[dict[str, Any]]:
    return _parse_msp(path.read_text(encoding="utf-8"))


def _assert_arrays_match(
    mz: np.ndarray,
    intensity: np.ndarray,
    expected_mz: np.ndarray,
    expected_intensity: np.ndarray,
) -> None:
    np.testing.assert_allclose(np.asarray(mz), expected_mz, atol=MZ_ATOL)
    np.testing.assert_allclose(
        np.asarray(intensity), expected_intensity, rtol=INT_RTOL, atol=INT_ATOL
    )


# --------------------------------------------------------------------------- #
# MS1: pyteomics independent read-back
# --------------------------------------------------------------------------- #


def test_ms1_pyteomics_roundtrip_pointwise_and_order(tmp_path: Path) -> None:
    specs = [
        _spec(scan_id="ms1-a", index=0, retention_time=1.5, polarity="positive",
              mz_array=[100.0, 200.5, 300.25], intensity_array=[10.0, 500.0, 20.0]),
        _spec(scan_id="ms1-b", index=1, retention_time=4.0, polarity="negative",
              mz_array=[150.75], intensity_array=[3.5]),
        _spec(scan_id="ms1-empty", index=2, retention_time=None,
              mz_array=[], intensity_array=[]),
    ]
    path, count = _write_to_path(text_writer.write_ms1, specs, tmp_path, ".ms1")
    records = _read_ms1(path)

    assert count == 3
    assert len(records) == 3

    for record, spec in zip(records, specs):
        _assert_arrays_match(
            record["m/z array"], record["intensity array"],
            np.asarray(spec.mz_array), np.asarray(spec.intensity_array),
        )
        params = record["params"]
        assert params["ScanId"] == spec.scan_id
        if spec.retention_time is None:
            assert "RTimeSec" not in params
        else:
            # Contract unit is seconds; the custom I-line keeps the raw string.
            assert float(params["RTimeSec"]) == pytest.approx(spec.retention_time)
        if spec.polarity == "unknown":
            assert "Polarity" not in params
        else:
            assert params["Polarity"] == spec.polarity


def test_ms1_drops_precursor_and_charge_semantics(tmp_path: Path) -> None:
    # An MS1 scan that somehow carries precursor m/z/charge must not leak
    # MS/MS vocabulary into the unified MS1 container: no Z line, no precursor
    # parameter, and the S line carries only scan numbers.
    spec = _spec(precursor_mz=534.04, precursor_charge=2)
    path, count = _write_to_path(text_writer.write_ms1, [spec], tmp_path, ".ms1")
    raw = path.read_text(encoding="utf-8")

    assert count == 1
    assert "Z " not in raw
    assert "PEPMASS" not in raw
    record = _read_ms1(path)[0]
    assert "precursor m/z" not in record["params"]
    assert record["params"]["scan"] == ("1", "1")


def test_ms1_rejects_ms2_level(tmp_path: Path) -> None:
    ms2 = _fake(ms_level=2, precursor_mz=534.04, precursor_charge=2)
    with pytest.raises(FormatError, match="ms_level == 1"):
        text_writer.write_ms1([ms2], io.StringIO())


def test_ms1_empty_spectrum_reads_back_zero_length(tmp_path: Path) -> None:
    empty = _spec(scan_id="empty", index=0, retention_time=None,
                  mz_array=[], intensity_array=[])
    path, count = _write_to_path(text_writer.write_ms1, [empty], tmp_path, ".ms1")
    record = _read_ms1(path)[0]
    assert count == 1
    assert record["m/z array"].shape == (0,)
    assert record["intensity array"].shape == (0,)


# --------------------------------------------------------------------------- #
# MS2: pyteomics independent read-back
# --------------------------------------------------------------------------- #


def test_ms2_pyteomics_roundtrip_pointwise(tmp_path: Path) -> None:
    specs = [
        _spec(scan_id="ms2-a", index=0, retention_time=2.25, ms_level=2,
              polarity="positive", precursor_mz=534.04, precursor_charge=2,
              mz_array=[157.1, 200.0], intensity_array=[17102.0, 5.0]),
        _spec(scan_id="ms2-b", index=1, retention_time=3.0, ms_level=2,
              polarity="negative", precursor_mz=284.0917, precursor_charge=1,
              mz_array=[118.0865], intensity_array=[320.5]),
    ]
    path, count = _write_to_path(text_writer.write_ms2, specs, tmp_path, ".ms2")
    records = _read_ms2(path)

    assert count == 2 and len(records) == 2
    for record, spec in zip(records, specs):
        _assert_arrays_match(
            record["m/z array"], record["intensity array"],
            np.asarray(spec.mz_array), np.asarray(spec.intensity_array),
        )
        params = record["params"]
        assert params["precursor m/z"] == pytest.approx(spec.precursor_mz)
        assert int(params["charge"][0]) == spec.precursor_charge
        assert float(params["RTimeSec"]) == pytest.approx(spec.retention_time)
        assert params["Polarity"] == spec.polarity


def test_ms2_second_z_field_is_observed_precursor_mz_not_neutral_mass(tmp_path: Path) -> None:
    # Dialect pinning (documented degradation, not a silent bug): the 2004 Z
    # line's second field is the predicted protonated parent mass, but the
    # contract model only carries the observed precursor m/z. pyteomics maps
    # that second field onto ``neutral mass``; the value therefore equals the
    # precursor m/z, which a SEQUEST-style reader must not interpret as a
    # recomputed neutral parent mass.
    spec = _spec(ms_level=2, polarity="positive",
                 precursor_mz=534.04, precursor_charge=2,
                 mz_array=[157.1], intensity_array=[17102.0])
    path, _ = _write_to_path(text_writer.write_ms2, [spec], tmp_path, ".ms2")
    params = _read_ms2(path)[0]["params"]

    assert params["neutral mass"][0] == pytest.approx(534.04)
    assert params["precursor m/z"] == pytest.approx(534.04)
    # A true neutral (monoisotopic) parent mass for a +2 ion would be
    # precursor_mz * charge - charge * proton_mass, not the precursor m/z.


def test_ms2_charge_without_precursor_emits_single_token_on_disk(tmp_path: Path) -> None:
    spec = _spec(scan_id="z-only", index=0, retention_time=1.0, ms_level=2,
                 precursor_mz=None, precursor_charge=3,
                 mz_array=[118.0865], intensity_array=[320.5])
    path, _ = _write_to_path(text_writer.write_ms2, [spec], tmp_path, ".ms2")
    raw = path.read_text(encoding="utf-8")
    assert "Z 3\n" in raw
    # No trailing whitespace / dangling second field on the Z line.
    assert "Z 3 \n" not in raw


@pytest.mark.xfail(reason="RED-TEAM F-TEXT-3: with precursor m/z absent the writer "
                          "emits a single-token ``Z <charge>`` line, but the 2004 "
                          "dialect Z line carries charge + parent mass and "
                          "pyteomics.ms2 indexes the missing second field "
                          "(IndexError). Either omit the Z line when no mass is "
                          "available or pad the second field. See "
                          "docs/RED_TEAM_TEXT.md finding F-TEXT-3.",
                   strict=False)
def test_ms2_single_token_z_reads_back_with_pyteomics(tmp_path: Path) -> None:
    spec = _spec(scan_id="z-only", index=0, retention_time=1.0, ms_level=2,
                 precursor_mz=None, precursor_charge=3,
                 mz_array=[118.0865], intensity_array=[320.5])
    path, _ = _write_to_path(text_writer.write_ms2, [spec], tmp_path, ".ms2")
    records = _read_ms2(path)
    assert len(records) == 1
    assert int(records[0]["params"]["charge"][0]) == 3


def test_ms2_rejects_ms1_level() -> None:
    ms1 = _fake(ms_level=1)
    with pytest.raises(FormatError, match="ms_level >= 2"):
        text_writer.write_ms2([ms1], io.StringIO())


def test_ms2_accepts_higher_ms_level(tmp_path: Path) -> None:
    # The guard is ``ms_level >= 2``; MS3 scans must not be rejected.
    spec = _spec(ms_level=3, precursor_mz=300.1, precursor_charge=3,
                 mz_array=[150.0], intensity_array=[2.0])
    path, count = _write_to_path(text_writer.write_ms2, [spec], tmp_path, ".ms2")
    assert count == 1
    assert len(_read_ms2(path)) == 1


# --------------------------------------------------------------------------- #
# MGF: pyteomics independent read-back
# --------------------------------------------------------------------------- #


def test_mgf_pyteomics_roundtrip_pointwise(tmp_path: Path) -> None:
    specs = [
        _spec(scan_id="mgf-a", index=0, retention_time=2.25, ms_level=2,
              polarity="positive", precursor_mz=534.04, precursor_charge=2,
              mz_array=[157.1, 200.0], intensity_array=[17102.0, 5.0]),
        _spec(scan_id="mgf-b", index=1, retention_time=1.5,
              mz_array=[100.0, 200.5], intensity_array=[10.0, 20.0]),
    ]
    path, count = _write_to_path(
        text_writer.write_mgf, specs, tmp_path, ".mgf",
        metadata={"comment": "run 42"},
    )
    records = _read_mgf(path)

    assert count == 2 and len(records) == 2
    for record, spec in zip(records, specs):
        _assert_arrays_match(
            record["m/z array"], record["intensity array"],
            np.asarray(spec.mz_array), np.asarray(spec.intensity_array),
        )
        params = record["params"]
        assert params["title"] == spec.scan_id
        assert int(params["scans"]) == spec.index + 1
        assert int(params["mslevel"]) == spec.ms_level
        if spec.retention_time is None:
            assert "rtinseconds" not in params
        else:
            # RTINSECONDS is parsed as a numeric value in seconds.
            assert float(params["rtinseconds"]) == pytest.approx(spec.retention_time)
        if spec.precursor_mz is not None:
            assert params["pepmass"][0] == pytest.approx(spec.precursor_mz)
        else:
            assert "pepmass" not in params


def test_mgf_negative_polarity_charge_is_signed_negative(tmp_path: Path) -> None:
    spec = _spec(ms_level=2, polarity="negative",
                 precursor_mz=284.0917, precursor_charge=1,
                 mz_array=[118.0865], intensity_array=[320.5])
    path, _ = _write_to_path(text_writer.write_mgf, [spec], tmp_path, ".mgf")
    params = _read_mgf(path)[0]["params"]
    assert params["charge"] == [-1]


def test_mgf_positive_charge_token(tmp_path: Path) -> None:
    spec = _spec(ms_level=2, polarity="positive",
                 precursor_mz=534.04, precursor_charge=2,
                 mz_array=[157.1], intensity_array=[17102.0])
    path, _ = _write_to_path(text_writer.write_mgf, [spec], tmp_path, ".mgf")
    assert _read_mgf(path)[0]["params"]["charge"] == [2]


def test_mgf_empty_spectrum_emits_complete_block(tmp_path: Path) -> None:
    empty = _spec(scan_id="empty", index=0, retention_time=None,
                  ms_level=2, precursor_mz=None,
                  mz_array=[], intensity_array=[])
    path, count = _write_to_path(text_writer.write_mgf, [empty], tmp_path, ".mgf")
    record = _read_mgf(path)[0]
    assert count == 1
    assert record["m/z array"].shape == (0,)
    assert record["intensity array"].shape == (0,)
    raw = path.read_text(encoding="utf-8")
    assert "BEGIN IONS" in raw and "END IONS" in raw


def test_mgf_ms1_scan_without_precursor_has_no_pepmass(tmp_path: Path) -> None:
    spec = _spec(ms_level=1, mz_array=[100.0], intensity_array=[1.0])
    path, _ = _write_to_path(text_writer.write_mgf, [spec], tmp_path, ".mgf")
    params = _read_mgf(path)[0]["params"]
    assert "pepmass" not in params
    assert "charge" not in params


def test_mgf_metadata_header_lines_roundtrip(tmp_path: Path) -> None:
    spec = _spec()
    path, _ = _write_to_path(
        text_writer.write_mgf, [spec], tmp_path, ".mgf",
        metadata={"instrument": "G6550B", "operator": None},
    )
    raw = path.read_text(encoding="utf-8")
    assert "INSTRUMENT=G6550B" in raw
    # A None-valued metadata entry must not emit a dangling "OPERATOR=" line.
    assert "OPERATOR" not in raw


# --------------------------------------------------------------------------- #
# MSP: hand-written independent parser
# --------------------------------------------------------------------------- #


def test_msp_hand_parser_entries_counts_and_peaks(tmp_path: Path) -> None:
    specs = [
        _spec(scan_id="P1", index=0, retention_time=2.25, ms_level=2,
              polarity="positive", precursor_mz=534.04, precursor_charge=2,
              mz_array=[157.1, 200.0], intensity_array=[17102.0, 5.0]),
        _spec(scan_id="P2", index=1, retention_time=None, ms_level=2,
              polarity="negative", precursor_mz=284.0917, precursor_charge=1,
              mz_array=[], intensity_array=[]),
    ]
    path, count = _write_to_path(
        text_writer.write_msp, specs, tmp_path, ".msp",
        metadata={"instrument": "G6550B"},
    )
    entries = _read_msp(path)

    assert count == 2 and len(entries) == 2

    first, second = entries
    assert first["headers"]["Name"] == "P1"
    assert first["headers"]["DB#"] == "1"
    assert first["headers"]["PrecursorMZ"] == "534.040000"
    assert first["headers"]["Charge"] == "2+"
    assert first["headers"]["Ion_mode"] == "Positive"
    assert float(first["headers"]["RetentionTime"]) == pytest.approx(2.25)
    assert first["headers"]["Instrument_type"] == "G6550B"
    assert int(first["headers"]["Num Peaks"]) == len(first["peaks"]) == 2
    _assert_arrays_match(
        [m for m, _ in first["peaks"]], [i for _, i in first["peaks"]],
        np.asarray(specs[0].mz_array), np.asarray(specs[0].intensity_array),
    )

    assert second["headers"]["Name"] == "P2"
    assert second["headers"]["Charge"] == "1-"
    assert second["headers"]["Ion_mode"] == "Negative"
    assert "RetentionTime" not in second["headers"]
    assert int(second["headers"]["Num Peaks"]) == len(second["peaks"]) == 0


def test_msp_entries_are_blank_line_separated(tmp_path: Path) -> None:
    specs = [_spec(scan_id=f"e{i}", index=i, mz_array=[100.0 + i],
                   intensity_array=[1.0]) for i in range(3)]
    path, _ = _write_to_path(text_writer.write_msp, specs, tmp_path, ".msp")
    raw = path.read_text(encoding="utf-8")
    # One blank line between consecutive entries; no empty entry blocks.
    assert raw.count("\n\n") == 3
    assert "\n\n\n" not in raw


def test_msp_and_mgf_keywords_do_not_leak(tmp_path: Path) -> None:
    spec = _spec(ms_level=2, precursor_mz=534.04, precursor_charge=2)
    mgf_path, _ = _write_to_path(text_writer.write_mgf, [spec], tmp_path, ".mgf")
    msp_path, _ = _write_to_path(text_writer.write_msp, [spec], tmp_path, ".msp")

    mgf_raw = mgf_path.read_text(encoding="utf-8")
    msp_raw = msp_path.read_text(encoding="utf-8")

    assert "BEGIN IONS" in mgf_raw and "PEPMASS=" in mgf_raw
    assert "Num Peaks:" not in mgf_raw and "PrecursorMZ:" not in mgf_raw

    assert "PrecursorMZ:" in msp_raw and "Num Peaks:" in msp_raw
    assert "BEGIN IONS" not in msp_raw and "PEPMASS=" not in msp_raw


@pytest.mark.xfail(reason="RED-TEAM F-TEXT-4: an MS1 scan that still carries "
                          "precursor m/z/charge leaks them into the MGF "
                          "PEPMASS/CHARGE block and the MSP PrecursorMZ/Charge "
                          "fields. The writer docstring says MS1 scans are "
                          "written without a precursor block; emission should "
                          "be gated on ms_level (or the model should reject "
                          "precursor fields on MS1). See "
                          "docs/RED_TEAM_TEXT.md finding F-TEXT-4.",
                   strict=False)
def test_ms1_precursor_fields_do_not_leak_into_mgf_msp(tmp_path: Path) -> None:
    spec = _spec(ms_level=1, precursor_mz=534.04, precursor_charge=2,
                 mz_array=[100.0], intensity_array=[1.0])
    mgf_path, _ = _write_to_path(text_writer.write_mgf, [spec], tmp_path, ".mgf")
    mgf_raw = mgf_path.read_text(encoding="utf-8")
    assert "PEPMASS" not in mgf_raw
    assert "CHARGE" not in mgf_raw

    msp_path, _ = _write_to_path(text_writer.write_msp, [spec], tmp_path, ".msp")
    msp_raw = msp_path.read_text(encoding="utf-8")
    assert "PrecursorMZ:" not in msp_raw
    assert "Charge:" not in msp_raw


def test_msp_unknown_polarity_omits_ion_mode(tmp_path: Path) -> None:
    spec = _spec(scan_id="plain", index=0, ms_level=2, polarity="unknown",
                 mz_array=[100.0], intensity_array=[1.0])
    path, _ = _write_to_path(text_writer.write_msp, [spec], tmp_path, ".msp")
    raw = path.read_text(encoding="utf-8")
    assert "Ion_mode" not in raw
    assert "Charge" not in raw  # precursor_charge is None


# --------------------------------------------------------------------------- #
# CSV: csv-module independent read-back
# --------------------------------------------------------------------------- #


def _read_csv(path: Path) -> tuple[list[str], list[list[str]]]:
    with path.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.reader(handle))
    return rows[0], rows[1:]


def test_csv_roundtrip_pointwise_and_groups(tmp_path: Path) -> None:
    specs = [
        _spec(scan_id="A", index=0, retention_time=1.5,
              mz_array=[100.0, 200.5], intensity_array=[10.0, 20.0]),
        _spec(scan_id="B", index=1, retention_time=2.25, ms_level=2,
              polarity="positive", precursor_mz=534.04, precursor_charge=2,
              mz_array=[157.1], intensity_array=[17102.0]),
        _spec(scan_id="C", index=2, retention_time=None,
              mz_array=[], intensity_array=[]),
    ]
    path, point_count = _write_to_path(text_writer.write_csv, specs, tmp_path, ".csv")
    header, rows = _read_csv(path)

    assert header == CSV_COLUMNS
    # CSV returns peak-row count, not spectrum count: 2 + 1 + 0.
    assert point_count == 3
    assert len(rows) == 3

    by_scan: dict[str, list[list[str]]] = {}
    for row in rows:
        by_scan.setdefault(row[0], []).append(row)

    a_rows = by_scan["A"]
    assert [r[1] for r in a_rows] == ["0", "0"]
    assert [r[3] for r in a_rows] == ["1.500000", "1.500000"]
    assert [r[5] for r in a_rows] == ["", ""]
    assert [r[6] for r in a_rows] == ["", ""]
    _assert_arrays_match(
        [float(r[7]) for r in a_rows], [float(r[8]) for r in a_rows],
        np.asarray(specs[0].mz_array), np.asarray(specs[0].intensity_array),
    )

    b_row = by_scan["B"][0]
    assert b_row[1] == "1" and b_row[2] == "2"
    assert b_row[3] == "2.250000" and b_row[4] == "positive"
    assert b_row[5] == "534.040000" and b_row[6] == "2"

    # Empty spectrum contributes no peak row at all.
    assert "C" not in by_scan


def test_csv_all_rows_have_nine_fields(tmp_path: Path) -> None:
    specs = [
        _spec(scan_id="comma, \"q\"", index=0, mz_array=[100.0], intensity_array=[1.0]),
        _spec(scan_id="plain", index=1, mz_array=[200.0], intensity_array=[2.0]),
    ]
    path, _ = _write_to_path(text_writer.write_csv, specs, tmp_path, ".csv")
    _, rows = _read_csv(path)
    assert all(len(row) == len(CSV_COLUMNS) for row in rows)


def test_csv_escapes_comma_quote_and_sanitizes_controls(tmp_path: Path) -> None:
    spec = _spec(scan_id='a,b "c"\nd\te', mz_array=[100.0], intensity_array=[1.0])
    path, point_count = _write_to_path(text_writer.write_csv, [spec], tmp_path, ".csv")
    assert point_count == 1
    _, rows = _read_csv(path)
    row = rows[0][0]
    # CR/LF/tab become spaces; comma and double quote survive csv unescaping.
    assert row == 'a,b "c" d e'
    assert "\n" not in row and "\t" not in row


# --------------------------------------------------------------------------- #
# Cross-cutting: large arrays, RT unit, streams, empty input
# --------------------------------------------------------------------------- #


def test_large_array_roundtrip_via_generator(tmp_path: Path) -> None:
    rng = np.random.default_rng(42)
    n = 5000
    mz = np.sort(rng.uniform(100.0, 1000.0, n))
    intensity = rng.uniform(1.0, 1.0e6, n)
    spec = _spec(scan_id="big", index=0, retention_time=45.678,
                 ms_level=2, precursor_mz=534.04, precursor_charge=2,
                 mz_array=mz.tolist(), intensity_array=intensity.tolist())

    def stream() -> Iterator[Spectrum]:
        yield spec

    for writer, reader, suffix in [
        (text_writer.write_mgf, _read_mgf, ".mgf"),
        (text_writer.write_ms2, _read_ms2, ".ms2"),
    ]:
        path, count = _write_to_path(writer, stream(), tmp_path, suffix)
        records = reader(path)
        assert count == 1 and len(records) == 1
        record = records[0]
        assert len(record["m/z array"]) == n
        _assert_arrays_match(
            record["m/z array"], record["intensity array"], mz, intensity
        )

    path, point_count = _write_to_path(
        text_writer.write_csv, stream(), tmp_path, ".csv"
    )
    _, rows = _read_csv(path)
    assert point_count == n and len(rows) == n


def test_retention_time_is_seconds_in_each_format(tmp_path: Path) -> None:
    # 90 seconds must stay 90.0; no /60 minute conversion may creep in.
    spec = _spec(retention_time=90.0, ms_level=2,
                 precursor_mz=300.1, precursor_charge=2)

    mgf_path, _ = _write_to_path(text_writer.write_mgf, [spec], tmp_path, ".mgf")
    assert float(_read_mgf(mgf_path)[0]["params"]["rtinseconds"]) == pytest.approx(90.0)

    ms2_path, _ = _write_to_path(text_writer.write_ms2, [spec], tmp_path, ".ms2")
    assert float(_read_ms2(ms2_path)[0]["params"]["RTimeSec"]) == pytest.approx(90.0)

    ms1_spec = _spec(retention_time=90.0)
    ms1_path, _ = _write_to_path(text_writer.write_ms1, [ms1_spec], tmp_path, ".ms1")
    assert float(_read_ms1(ms1_path)[0]["params"]["RTimeSec"]) == pytest.approx(90.0)

    msp_path, _ = _write_to_path(text_writer.write_msp, [spec], tmp_path, ".msp")
    msp_entry = _read_msp(msp_path)[0]
    assert float(msp_entry["headers"]["RetentionTime"]) == pytest.approx(90.0)

    csv_path, _ = _write_to_path(text_writer.write_csv, [spec], tmp_path, ".csv")
    assert _read_csv(csv_path)[1][0][3] == "90.000000"


def test_caller_owned_text_stream_is_not_closed() -> None:
    ms1_spec = _spec()
    ms2_spec = _spec(ms_level=2, precursor_mz=300.1, precursor_charge=2)
    stream = io.StringIO()
    for writer, spec in (
        (text_writer.write_ms1, ms1_spec),
        (text_writer.write_ms2, ms2_spec),
        (text_writer.write_mgf, ms1_spec),
        (text_writer.write_msp, ms1_spec),
        (text_writer.write_csv, ms1_spec),
    ):
        writer([spec], stream)
        assert not stream.closed, f"{writer.__name__} closed the caller stream"


def test_caller_owned_binary_stream_writes_utf8() -> None:
    spec = _spec(scan_id="hélicoïde α", mz_array=[100.0], intensity_array=[1.0])
    stream = io.BytesIO()
    count = text_writer.write_mgf([spec], stream)
    assert count == 1
    assert not stream.closed
    decoded = stream.getvalue().decode("utf-8")
    assert "TITLE=hélicoïde α\n" in decoded


def test_empty_iterable_returns_zero_and_no_records(tmp_path: Path) -> None:
    mgf_path, mgf_count = _write_to_path(text_writer.write_mgf, [], tmp_path, ".mgf")
    assert mgf_count == 0
    assert _read_mgf(mgf_path) == []

    ms1_path, ms1_count = _write_to_path(text_writer.write_ms1, [], tmp_path, ".ms1")
    assert ms1_count == 0
    # A header-only unified MS1 file may surface as one phantom empty record
    # to a dialect reader; what matters is that no peak array carries data.
    ms1_records = _read_ms1(ms1_path)
    assert all(len(r["m/z array"]) == 0 for r in ms1_records)

    csv_path, point_count = _write_to_path(text_writer.write_csv, [], tmp_path, ".csv")
    assert point_count == 0
    _, rows = _read_csv(csv_path)
    assert rows == []

    msp_path, msp_count = _write_to_path(text_writer.write_msp, [], tmp_path, ".msp")
    assert msp_count == 0
    assert _read_msp(msp_path) == []


# --------------------------------------------------------------------------- #
# Loud-failure matrix: every writer rejects corrupt payloads itself
# --------------------------------------------------------------------------- #


def _bad_payloads() -> list[tuple[str, SimpleNamespace]]:
    return [
        ("non-finite m/z NaN", _fake(mz_array=np.array([100.0, np.nan]),
                                     intensity_array=np.array([1.0, 2.0]))),
        ("non-finite m/z Inf", _fake(mz_array=np.array([100.0, np.inf]),
                                     intensity_array=np.array([1.0, 2.0]))),
        ("non-finite intensity", _fake(mz_array=np.array([100.0, 200.0]),
                                       intensity_array=np.array([1.0, np.inf]))),
        ("negative m/z", _fake(mz_array=np.array([-1.0, 100.0]),
                               intensity_array=np.array([1.0, 2.0]))),
        ("length mismatch", _fake(mz_array=np.array([1.0, 2.0, 3.0]),
                                  intensity_array=np.array([1.0, 2.0]))),
        ("two-dimensional", _fake(mz_array=np.array([[1.0, 2.0]]),
                                 intensity_array=np.array([[1.0, 2.0]]))),
    ]


@pytest.mark.parametrize("writer_name", ["ms1", "ms2", "mgf", "msp", "csv"])
@pytest.mark.parametrize("label, payload", _bad_payloads())
def test_writers_reject_corrupt_arrays(
    writer_name: str, label: str, payload: SimpleNamespace
) -> None:
    writer = {
        "ms1": text_writer.write_ms1,
        "ms2": text_writer.write_ms2,
        "mgf": text_writer.write_mgf,
        "msp": text_writer.write_msp,
        "csv": text_writer.write_csv,
    }[writer_name]
    if writer_name == "ms2":
        payload.ms_level = 2
    with pytest.raises((FormatError, AgilentRawError), match=None) as exc_info:
        writer([payload], io.StringIO())
    assert isinstance(exc_info.value, FormatError)


def test_writer_rejects_non_path_non_stream() -> None:
    with pytest.raises(UnsupportedFormatError, match="writable stream"):
        text_writer.write_mgf([_fake()], 12345)  # type: ignore[arg-type]


# --------------------------------------------------------------------------- #
# Red-team gaps (failures recorded for the integrator; implementation not touched)
# --------------------------------------------------------------------------- #


def test_writers_preserve_negative_intensity() -> None:
    """Native baseline/noise values are scientific data, not invalid input.

    The real silver.D fixture contains three -1 intensities. Text conversion
    must preserve their sign rather than clipping or rejecting the scan.
    """
    for writer in (
        text_writer.write_ms1,
        text_writer.write_ms2,
        text_writer.write_mgf,
        text_writer.write_msp,
        text_writer.write_csv,
    ):
        spectrum = _fake(
            mz_array=np.array([100.0]), intensity_array=np.array([-5.0])
        )
        if writer is text_writer.write_ms2:
            spectrum.ms_level = 2
        output = io.StringIO()
        writer([spectrum], output)
        assert "-5" in output.getvalue()


@pytest.mark.xfail(reason="RED-TEAM F-TEXT-2: identifier sanitization replaces C0 "
                          "controls (< 0x20) but leaves U+007F (DEL) intact; a "
                          "DEL in a scan_id reaches the emitted text. See "
                          "docs/RED_TEAM_TEXT.md finding F-TEXT-2.",
                   strict=False)
def test_clean_text_strips_del_character() -> None:
    spec = _spec(scan_id="ctl\x7fDEL", mz_array=[100.0], intensity_array=[1.0])
    buf = io.StringIO()
    text_writer.write_mgf([spec], buf)
    assert "\x7f" not in buf.getvalue()
