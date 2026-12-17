"""Repair regressions for the plain-text writers (red-team findings F-TEXT-2/3/4).

This suite pins the corrected behaviour owned by ``src/agilent_raw/writers/text.py``
after the independent red-team pass:

* **F-TEXT-3** — an MS/MS scan with charge but no precursor m/z must not emit a
  one-token ``Z <charge>`` line (compliant readers index the missing second
  field and crash). The ``Z`` line is omitted for that charge-only case;
  complete charge + precursor m/z records keep the two-token line.
* **F-TEXT-4** — precursor m/z/charge are MS/MS semantics. An MS1 scan that
  still carries the fields on the model must not leak them into the MGF
  ``PEPMASS``/``CHARGE`` block or the MSP ``PrecursorMZ:``/``Charge:`` fields.
* **F-TEXT-2** — identifier sanitization removes both C0 controls (< 0x20) and
  U+007F (DEL) before writing line-based text.
* **F-TEXT-1** — negative intensity is *not* a generic validation failure: raw
  baseline/noise values (e.g. the silver.D fixture's ``-1`` counts) are
  preserved, sign and all. The writer must not add a non-negative rejection.

The original implementer suite (``test_text_writers.py``) and the red-team
suite (``test_redteam_text.py``) are unchanged; this file only locks in the
repair contract.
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

from agilent_raw.exceptions import FormatError  # noqa: E402
from agilent_raw.models import Spectrum  # noqa: E402
from agilent_raw.writers import text as text_writer  # noqa: E402


# --------------------------------------------------------------------------- #
# Fixtures / helpers
# --------------------------------------------------------------------------- #


def _spec(**overrides: Any) -> Spectrum:
    kwargs: dict[str, Any] = dict(
        scan_id="scan-1",
        index=0,
        retention_time=1.5,
        mz_array=[100.0, 200.5],
        intensity_array=[10.0, 20.0],
    )
    kwargs.update(overrides)
    return Spectrum(**kwargs)


def _write(writer: Any, spectra: list[Any], **kwargs: Any) -> str:
    buf = io.StringIO()
    writer(spectra, buf, **kwargs)
    return buf.getvalue()


# --------------------------------------------------------------------------- #
# F-TEXT-3: MS2 charge-only scan omits the Z line; complete fields keep it
# --------------------------------------------------------------------------- #


def test_ms2_charge_only_scan_omits_single_token_z_line() -> None:
    # Charge present, precursor m/z absent: no Z line at all, so no reader can
    # index past a missing second field. The S line and peak rows stay intact.
    spec = _spec(
        scan_id="z-only",
        ms_level=2,
        polarity="positive",
        precursor_mz=None,
        precursor_charge=3,
        mz_array=[118.0865],
        intensity_array=[320.5],
    )
    out = _write(text_writer.write_ms2, [spec])

    assert "Z " not in out
    assert "S 1 1\n" in out
    assert "I ScanId z-only\n" in out
    assert "118.086500 320.5\n" in out


def test_ms2_complete_precursor_keeps_two_token_z_line() -> None:
    # Both fields present: the documented two-token Z line is retained.
    spec = _spec(
        ms_level=2,
        polarity="positive",
        precursor_mz=534.04,
        precursor_charge=2,
        mz_array=[157.1],
        intensity_array=[17102.0],
    )
    out = _write(text_writer.write_ms2, [spec])

    assert "Z 2 534.040000\n" in out
    # No dangling second field / trailing whitespace on the Z line.
    assert "Z 2 \n" not in out


def test_ms2_precursor_mz_without_charge_emits_no_z_line() -> None:
    # Precursor m/z present but charge unknown: the Z line (charge-guarded)
    # is omitted; the m/z still rides the S line.
    spec = _spec(
        ms_level=2,
        precursor_mz=284.0917,
        precursor_charge=None,
        mz_array=[118.0865],
        intensity_array=[320.5],
    )
    out = _write(text_writer.write_ms2, [spec])

    assert "Z " not in out
    assert "S 1 1 284.091700\n" in out


def test_ms2_charge_only_record_still_reads_back_through_pyteomics(tmp_path: Path) -> None:
    # Interop guard: the charge-only record must be parseable by a compliant
    # reader (no IndexError on the missing Z second field). Charge is absent
    # on this channel by design; peaks and metadata round-trip.
    pytest.importorskip("pyteomics", reason="pyteomics optional validation reader")
    from pyteomics import ms2

    spec = _spec(
        scan_id="z-only",
        ms_level=2,
        precursor_mz=None,
        precursor_charge=3,
        mz_array=[118.0865],
        intensity_array=[320.5],
    )
    destination = tmp_path / "charge-only.ms2"
    text_writer.write_ms2([spec], destination)
    records = list(ms2.read(str(destination)))

    assert len(records) == 1
    record = records[0]
    assert record["m/z array"].tolist() == [118.0865]
    assert record["intensity array"].tolist() == [320.5]
    assert "charge" not in record["params"]


# --------------------------------------------------------------------------- #
# F-TEXT-4: MS1 precursor fields must not leak into MGF / MSP
# --------------------------------------------------------------------------- #


def test_ms1_precursor_fields_do_not_leak_into_mgf() -> None:
    spec = _spec(
        ms_level=1,
        precursor_mz=534.04,
        precursor_charge=2,
        mz_array=[100.0],
        intensity_array=[1.0],
    )
    out = _write(text_writer.write_mgf, [spec])

    assert "PEPMASS" not in out
    assert "CHARGE" not in out
    # The rest of the MS1 block is still emitted.
    assert "BEGIN IONS\n" in out
    assert "MSLEVEL=1\n" in out
    assert "100.000000 1\n" in out


def test_ms1_precursor_fields_do_not_leak_into_msp() -> None:
    spec = _spec(
        ms_level=1,
        precursor_mz=534.04,
        precursor_charge=2,
        mz_array=[100.0],
        intensity_array=[1.0],
    )
    out = _write(text_writer.write_msp, [spec])

    assert "PrecursorMZ:" not in out
    assert "Charge:" not in out
    assert "Name: scan-1\n" in out
    assert "Num Peaks: 1\n" in out


def test_ms2_precursor_fields_still_populate_mgf_and_msp() -> None:
    # The gate must only suppress MS1; MS/MS scans keep their precursor block.
    spec = _spec(
        ms_level=2,
        polarity="positive",
        precursor_mz=534.04,
        precursor_charge=2,
        mz_array=[157.1],
        intensity_array=[17102.0],
    )
    mgf_out = _write(text_writer.write_mgf, [spec])
    assert "PEPMASS=534.040000\n" in mgf_out
    assert "CHARGE=2+\n" in mgf_out

    msp_out = _write(text_writer.write_msp, [spec])
    assert "PrecursorMZ: 534.040000\n" in msp_out
    assert "Charge: 2+\n" in msp_out


def test_ms1_unified_container_carries_no_precursor_vocabulary() -> None:
    spec = _spec(
        ms_level=1,
        precursor_mz=534.04,
        precursor_charge=2,
        mz_array=[100.0],
        intensity_array=[1.0],
    )
    out = _write(text_writer.write_ms1, [spec])

    assert "Z " not in out
    assert "PEPMASS" not in out
    assert "S 1 1\n" in out


# --------------------------------------------------------------------------- #
# F-TEXT-2: C0 controls and U+007F (DEL) are both sanitized
# --------------------------------------------------------------------------- #


def test_clean_text_removes_c0_controls_and_del() -> None:
    assert text_writer._clean_text("a\x01b\x7fc\r\nd\te") == "a b c  d e"
    # Plain printable text and non-ASCII survive untouched.
    assert text_writer._clean_text("hélicoïde α") == "hélicoïde α"


def test_scan_id_del_does_not_reach_emitted_text() -> None:
    spec = _spec(scan_id="ctl\x7fDEL", mz_array=[100.0], intensity_array=[1.0])

    mgf_out = _write(text_writer.write_mgf, [spec])
    assert "\x7f" not in mgf_out
    assert "TITLE=ctl DEL\n" in mgf_out

    msp_out = _write(text_writer.write_msp, [spec])
    assert "\x7f" not in msp_out

    csv_buf = io.StringIO()
    text_writer.write_csv([spec], csv_buf)
    rows = list(csv.reader(io.StringIO(csv_buf.getvalue())))
    assert "\x7f" not in rows[1][0]
    assert rows[1][0] == "ctl DEL"


# --------------------------------------------------------------------------- #
# F-TEXT-1: negative intensity is preserved, never rejected
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("intensity", [-1.0, -5.0])
def test_negative_intensity_is_preserved_in_each_writer(intensity: float) -> None:
    # Raw baseline/noise counts are data: sign preserved, scan accepted.
    expected = f"{intensity:.6g}"
    writers = [
        text_writer.write_ms1,
        text_writer.write_ms2,
        text_writer.write_mgf,
        text_writer.write_msp,
    ]
    for writer in writers:
        spec = _spec(
            ms_level=2 if writer is text_writer.write_ms2 else 1,
            mz_array=[100.0],
            intensity_array=[intensity],
        )
        out = _write(writer, [spec])
        assert expected in out, f"{writer.__name__} dropped negative intensity"
        assert f"100.000000 {expected}\n" in out

    csv_buf = io.StringIO()
    csv_spec = _spec(mz_array=[100.0], intensity_array=[intensity])
    text_writer.write_csv([csv_spec], csv_buf)
    rows = list(csv.reader(io.StringIO(csv_buf.getvalue())))
    assert rows[1][8] == expected


def test_negative_mz_rejection_is_retained() -> None:
    # The negative-m/z guard is unrelated to intensity and still loud-fails.
    # Duck-typed payload bypasses the model constructor, exercising the
    # writer-level validation directly.
    from types import SimpleNamespace

    fake = SimpleNamespace(
        scan_id="fake",
        index=0,
        retention_time=1.0,
        mz_array=np.array([-1.0]),
        intensity_array=np.array([1.0]),
        ms_level=1,
        polarity="unknown",
        centroid=True,
        precursor_mz=None,
        precursor_charge=None,
        metadata={},
    )
    with pytest.raises(FormatError, match="negative m/z"):
        text_writer.write_mgf([fake], io.StringIO())
