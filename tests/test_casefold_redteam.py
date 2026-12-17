"""A1 casefold-path red-team regressions for MassHunter AcqData bundles.

Scope (independent review, kept separate from the implementer):

* Registry container detection must resolve a directory/payload that differs
  only in case (``acqdata`` / ``ACQDATA`` / ``MSPeak.BIN``), and must **reject**
  two entries that casefold to the same name instead of silently keeping the
  last filesystem entry.
* The rainbow MassHunter delegate must resolve payload bins by exact
  casefold equality; a case-variant duplicate payload is an ambiguous
  :class:`FormatError`, and a missing / corrupt payload must surface a
  :class:`FormatError` rather than an empty or silently re-channeled read.
* The outer auto backend must not paper over an ambiguous or corrupt bundle:
  it raises an :class:`AgilentRawError`-family error and never returns a reader
  that serves spectra from the other channel.

Boundary notes:

* This file owns only red-team regressions. It does **not** modify ``src/``;
  gaps are surfaced as plain failing tests (no ``xfail``). Once the owner
  fixes the implementation, re-run this module targeted; see
  ``docs/CASEFOLD_REDTEAM.md`` for the current pass/fail status.
* Reader-level tests skip cleanly when the rainbow backend is not installed;
  registry-level tests need no optional dependency.
* Synthetic bundles here carry no vendor payload; on-disk header validation
  runs before the backend parser is consulted, so the rejection paths under
  test are the layout/validation boundary, not a real decode.
"""
from __future__ import annotations

import importlib.util
import struct
import sys
from pathlib import Path
from typing import Any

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
from agilent_raw.registry import detect_reader  # noqa: E402

RAINBOW_AVAILABLE = importlib.util.find_spec("rainbow") is not None

#: Minimal valid MSScan.bin global header: LE u16 magic 0x0101, record-start
#: u32 at offset 0x58 pointing at end-of-header (empty record body). Enough to
#: pass the index header check and reach payload validation.
def _valid_msscan() -> bytes:
    raw = bytearray(0x5C)
    struct.pack_into("<H", raw, 0, 0x0101)
    struct.pack_into("<I", raw, 0x58, 0x5C)
    return bytes(raw)


def _bundle(tmp_path: Path, *, dirs: tuple[str, ...] = (), files: dict[str, bytes] | None = None) -> Path:
    bundle = tmp_path / "casefold.D"
    bundle.mkdir(parents=True, exist_ok=True)
    for directory in dirs:
        (bundle / directory).mkdir(parents=True, exist_ok=True)
    for rel, payload in (files or {}).items():
        target = bundle / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(payload)
    return bundle


# --------------------------------------------------------------------------- #
# 1. Registry detection: case-only variants resolve, casefold conflicts raise
# --------------------------------------------------------------------------- #


def test_registry_lowercase_acqdata_routes_to_masshunter(tmp_path: Path) -> None:
    """A lowercase ``acqdata/`` directory still detects as MassHunter."""
    bundle = _bundle(
        tmp_path,
        dirs=("acqdata",),
        files={"acqdata/MSScan.bin": _valid_msscan(), "acqdata/MSPeak.bin": b"\x03" + b"\x00" * 8},
    )
    assert detect_reader(bundle) == "masshunter_openaraw"


def test_registry_uppercase_acqdata_routes_to_masshunter(tmp_path: Path) -> None:
    """An uppercase ``ACQDATA/`` directory still detects as MassHunter."""
    bundle = _bundle(
        tmp_path,
        dirs=("ACQDATA",),
        files={"ACQDATA/MSScan.bin": _valid_msscan()},
    )
    assert detect_reader(bundle) == "masshunter_openaraw"


def test_registry_mixed_case_payload_name_is_recognized(tmp_path: Path) -> None:
    """A mixed-case ``MSPeak.BIN`` still counts as an MS payload marker."""
    bundle = _bundle(
        tmp_path,
        dirs=("acqdata",),
        files={"acqdata/MSPeak.BIN": b"\x03" + b"\x00" * 8},
    )
    assert detect_reader(bundle) == "masshunter_openaraw"


def test_registry_ambiguous_acqdata_casefold_raises_format_error(tmp_path: Path) -> None:
    """Two case-variant AcqData directories must be rejected, not collapsed.

    casefold-equal directory names collide on a case-insensitive volume and are
    indistinguishable there; on a case-sensitive volume the detection must not
    silently keep the last entry. Contract: :class:`FormatError`.
    """
    bundle = _bundle(tmp_path, dirs=("AcqData", "acqdata"))
    with pytest.raises(FormatError, match="[Aa]mbiguous|case-variant|casefold"):
        detect_reader(bundle)


def test_registry_ambiguous_legacy_ms_casefold_raises_format_error(tmp_path: Path) -> None:
    """Two case-variant legacy ``.ms`` channels must not collapse to one."""
    bundle = _bundle(
        tmp_path,
        files={"data.ms": b"\x00\x01", "DATA.MS": b"\x00\x02"},
    )
    with pytest.raises(FormatError, match="[Aa]mbiguous|case-variant|casefold"):
        detect_reader(bundle)


def test_registry_ms_backup_suffix_is_not_matched(tmp_path: Path) -> None:
    """A ``.ms.bak`` / lookalike suffix must not route to the ChemStation reader."""
    bundle = _bundle(tmp_path, files={"data.ms.bak": b"\x00\x01"})
    with pytest.raises(UnsupportedFormatError):
        detect_reader(bundle)


# --------------------------------------------------------------------------- #
# 2. Rainbow delegate: payload casefold resolution, ambiguity, corrupt/missing
# --------------------------------------------------------------------------- #


@pytest.mark.skipif(not RAINBOW_AVAILABLE, reason="rainbow-api backend not installed")
def test_reader_ambiguous_payload_casefold_raises_format_error(tmp_path: Path) -> None:
    """``MSPeak.bin`` + ``mspeak.bin`` in one AcqData dir is ambiguous."""
    from agilent_raw.readers import masshunter_rainbow as mr

    bundle = _bundle(
        tmp_path,
        dirs=("AcqData",),
        files={
            "AcqData/MSScan.bin": _valid_msscan(),
            "AcqData/MSPeak.bin": b"\x03" + b"\x00" * 8,
            "AcqData/mspeak.bin": b"\x03" + b"\x00" * 8,
        },
    )
    with pytest.raises(FormatError, match="Ambiguous"):
        mr.MassHunterRainbowReader(bundle)


@pytest.mark.skipif(not RAINBOW_AVAILABLE, reason="rainbow-api backend not installed")
def test_reader_missing_msscan_under_lowercase_dir_raises_format_error(tmp_path: Path) -> None:
    """A lowercase ``acqdata`` dir with no scan index still fails loudly."""
    from agilent_raw.readers import masshunter_rainbow as mr

    bundle = _bundle(
        tmp_path,
        dirs=("acqdata",),
        files={"acqdata/MSPeak.bin": b"\x03" + b"\x00" * 8},
    )
    with pytest.raises(FormatError, match="MSScan.bin"):
        mr.MassHunterRainbowReader(bundle)


@pytest.mark.skipif(not RAINBOW_AVAILABLE, reason="rainbow-api backend not installed")
def test_reader_corrupt_peak_magic_mixed_case_raises_format_error(tmp_path: Path) -> None:
    """A bad-magic ``mspeak.bin`` (mixed case) is rejected by header validation."""
    from agilent_raw.readers import masshunter_rainbow as mr

    bundle = _bundle(
        tmp_path,
        dirs=("AcqData",),
        files={
            "AcqData/MSScan.bin": _valid_msscan(),
            "AcqData/mspeak.bin": b"\xFF\xFF" + b"\x00" * 8,
        },
    )
    with pytest.raises(FormatError, match="MSPeak.bin|magic"):
        mr.MassHunterRainbowReader(bundle)


@pytest.mark.skipif(not RAINBOW_AVAILABLE, reason="rainbow-api backend not installed")
def test_reader_truncated_payload_raises_before_backend_parse(tmp_path: Path) -> None:
    """A payload shorter than the minimum header is rejected on disk."""
    from agilent_raw.readers import masshunter_rainbow as mr

    bundle = _bundle(
        tmp_path,
        dirs=("AcqData",),
        files={
            "AcqData/MSScan.bin": _valid_msscan(),
            "AcqData/MSPeak.bin": b"\x03",  # below _PAYLOAD_MIN_BYTES
        },
    )
    with pytest.raises(FormatError, match="truncated|MSPeak.bin"):
        mr.MassHunterRainbowReader(bundle)


# --------------------------------------------------------------------------- #
# 3. Outer auto backend: no silent fallback for ambiguous / corrupt bundles
# --------------------------------------------------------------------------- #


@pytest.mark.skipif(not RAINBOW_AVAILABLE, reason="rainbow-api backend not installed")
def test_outer_auto_ambiguous_payload_surfaces_error_without_reader(tmp_path: Path) -> None:
    """Auto backend must raise; it must not return a reader serving spectra.

    The ambiguity is a layout defect that neither backend should paper over.
    """
    from agilent_raw.readers import masshunter_openaraw as mo

    bundle = _bundle(
        tmp_path,
        dirs=("AcqData",),
        files={
            "AcqData/MSScan.bin": _valid_msscan(),
            "AcqData/MSPeak.bin": b"\x03" + b"\x00" * 8,
            "AcqData/mspeak.bin": b"\x03" + b"\x00" * 8,
        },
    )
    with pytest.raises(AgilentRawError):
        mo.MassHunterReader(bundle, backend="auto")


@pytest.mark.skipif(not RAINBOW_AVAILABLE, reason="rainbow-api backend not installed")
def test_outer_auto_missing_scan_surfaces_error_not_empty_acquisition(tmp_path: Path) -> None:
    """A missing scan index surfaces an error; no empty acquisition is served."""
    from agilent_raw.readers import masshunter_openaraw as mo

    bundle = _bundle(
        tmp_path,
        dirs=("AcqData",),
        files={"AcqData/MSPeak.bin": b"\x03" + b"\x00" * 8},
    )
    with pytest.raises(AgilentRawError):
        mo.MassHunterReader(bundle, backend="auto")


@pytest.mark.skipif(not RAINBOW_AVAILABLE, reason="rainbow-api backend not installed")
def test_forced_rainbow_corrupt_peak_does_not_switch_to_profile(tmp_path: Path) -> None:
    """A corrupt advertised centroid must not be replaced by the profile trace.

    The bundle advertises both a corrupt MSPeak.bin and an MSProfile.bin; the
    reader must reject the corrupt centroid on disk rather than silently serving
    profile spectra as a stand-in.
    """
    from agilent_raw.readers import masshunter_rainbow as mr

    bundle = _bundle(
        tmp_path,
        dirs=("AcqData",),
        files={
            "AcqData/MSScan.bin": _valid_msscan(),
            "AcqData/MSPeak.bin": b"\xFF\xFF" + b"\x00" * 8,
            "AcqData/MSProfile.bin": b"\x01\x02" + b"\x00" * 8,
        },
    )
    with pytest.raises(FormatError):
        mr.MassHunterRainbowReader(bundle, backend="rainbow")
