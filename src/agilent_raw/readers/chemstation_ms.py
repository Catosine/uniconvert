"""Legacy Agilent ChemStation GC/LC-MS ``.ms`` binary decoder.

Scope
-----
This reader decodes the classic ChemStation/MSD ``data.ms`` (GC) and
``MSD1.ms`` (LC) payloads — the pre-MassHunter ``AcqData`` container. Modern
MassHunter ``MSScan.bin`` / ``MSPeak.bin`` / ``MSProfile.bin`` files are
handled by the :mod:`agilent_raw.readers.masshunter_openaraw` reader, not here.

The implementation is pure Python + NumPy (``mmap`` optional for fast bulk
views); no vendor DLL or closed-source component is loaded.

Channel selection
-----------------
A ChemStation bundle may hold more than one ``.ms`` binary: the main scan
file (``data.ms`` for GC, ``MSD1.ms`` for LC) and a SIM companion
(``dataSim.ms``). Real GC bundles interleave the two: e.g. a yellow fixture
holds 1307 full-scan records (``Scan``) in ``data.ms`` and 1309 SIM records
(``monitoring``) in ``dataSim.ms``, with interleaved retention times and
different peak counts. **The default keeps every channel**; nothing is
dropped. Each spectrum carries its source file in both
``metadata["source_file"]`` (contract key) and ``metadata["native_file"]``
(alias used by the rainbow-adjacent manifest selector), so channel grouping
works under either key. The source label is filled for every open mode —
explicit single file, ``main_only`` directory, and multi-channel directory
alike.

Retention-time ordering
-----------------------
The merged stream is concatenated channel by channel. Retention times are
**non-decreasing within one channel**; the concatenated stream is *not*
globally monotonic across channel boundaries (a later channel's early RT can
precede an earlier channel's late RT). The reader neither reorders scans nor
drops out-of-order ones; time-series analysis must group by channel first.

Narrow the stream with:

* ``main_only=True``: open only the main marker (``data.ms`` / ``MSD1.ms``),
  skipping companion files such as ``dataSim.ms``.
* ``monitoring=True/False``: keep SIM records only / full-scan records only.
* ``scan_types=[...]``: keep the given raw segment scan-type codes
  (``1`` = Scan, ``3`` = SIM).

An explicit file path always opens that single file, whatever its name.

Binary layout evidence
----------------------
Primary reference: rainbow-api 1.10.0 format documentation
https://rainbow-api.readthedocs.io/en/latest/agilent/ms.html
Cross-checked against the rainbow 1.10.0 implementation
(``rainbow/agilent/chemstation.py``, ``parse_ms`` / ``ms_scan_times``) and
against the committed real fixtures. Where the documentation table and the
reference implementation disagreed, the implementation evidence was followed
and the discrepancy is recorded below.

File header (big-endian unless noted)
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
============  ============================================================
Offset        Field
============  ============================================================
0x00          Magic ``>I`` = ``0x01320000``. A zero magic marks a partial
              (interrupted acquisition) file; every other value is rejected.
0x04          Type string: length byte + ASCII. ``"MSD Spectral File"`` =
              LC-MS; anything else (e.g. ``"GC / MS Data File"``) = GC-MS.
0x104         Footer start offset, ``>I``, in *shorts*. Byte offset =
              ``value * 2 - 2``; a zero value means "no footer".
0x10A         File header length, ``>H``, in *shorts*. Body byte offset =
              ``value * 2 - 2``. Partial files store zero and the body starts
              at the common fallback offset ``0x2F2``.
0x116         LC-MS scan count, ``>I``.
0x142         GC-MS scan count, ``<H`` (little-endian!).
============  ============================================================

.. note::
   The rainbow docs table lists the LC scan count at ``0x118``, but the 1.10.0
   reference implementation reads it at ``0x116``; real LC fixtures
   (``orange.D/MSD1.MS``) confirm ``0x116``. This reader uses ``0x116``.

Data segment (body)
~~~~~~~~~~~~~~~~~~~
Each scan is one segment, 18-byte header then paired data then a 10-byte
footer. All multi-byte values are unsigned big-endian:

==============  ==========================================================
Bytes           Field
==============  ==========================================================
0:2             Segment length, in shorts (informational; navigation does
                **not** trust this field).
2:6             Retention time, milliseconds.
6:12            Unknown; scan-type code lives at byte 9 (``1`` = Scan,
                ``3`` = SIM).
12:14           Number of m/z-intensity pairs.
14:18           Unknown.
18:18+4*n       ``n`` pairs: m/z raw ``>H``, intensity encoded ``>H``.
18+4*n:+10      Segment footer: 6 unknown bytes, TIC ``>I``.
==============  ==========================================================

* m/z = raw short / 20.0 (0.05 Da lattice). Pairs are emitted on an
  ascending m/z axis; m/z and intensity stay position-paired under the sort.
* Intensity: top 2 bits = power of eight (``0..3``), low 14 bits = base;
  intensity = ``base * 8**power``. Lookup table ``[1, 8, 64, 512]``.

File footer (scan index)
~~~~~~~~~~~~~~~~~~~~~~~~
When the footer offset at ``0x104`` is valid, the footer begins with one
12-byte summary per scan, unsigned big-endian:

============  ==========================================================
Bytes         Field
============  ==========================================================
0:4           Scan start offset, in shorts. Byte offset = ``value * 2 - 2``.
4:8           Retention time, milliseconds.
8:12          TIC.
============  ==========================================================

The footer region may carry additional undocumented bytes after the
summaries (observed in ``orange.D/MSD1.MS``: 520 summary-sized records for
469 scans), so summaries are capped at the scan count declared in the
header instead of being walked to end-of-file.

Two decode paths
~~~~~~~~~~~~~~~~
1. **Footer scan index**: summaries are read first; each summary's byte
   offset points straight at its segment. Offsets and times are cross-
   checked against the segment headers; any inconsistency aborts this path.
2. **Sequential walk**: used when the footer is absent, partial, or fails
   validation. Segments are walked in acquisition order from the body start
   up to the footer start (or end of file).

All boundary arithmetic is checked against the file size; truncated or
overrunning segments raise :class:`FormatError` instead of silently
producing empty spectra. Retention times are reported in **seconds**.
"""
from __future__ import annotations

import mmap
import struct
from pathlib import Path
from typing import Any, Iterator, Optional, Sequence

import numpy as np

# ---------------------------------------------------------------------------
# Shared exceptions and data model.
#
# The integrator owns ``agilent_raw.exceptions`` and ``agilent_raw.models``.
# Import them when present; otherwise keep minimal local mirrors with the
# exact contract names/fields so this module stays importable and its tests
# run before the integrator modules land. The mirrors are superseded as soon
# as the real package modules are installed.
# ---------------------------------------------------------------------------
try:  # pragma: no cover - exercised against the installed package layout
    from agilent_raw.exceptions import (
        AgilentRawError,
        FormatError,
        UnsupportedFormatError,
    )
except ImportError:  # pragma: no cover - fallback mirror for standalone tests
    class AgilentRawError(Exception):
        """Base error for the agilent-raw package."""

    class FormatError(AgilentRawError):
        """The source data is malformed, truncated or internally inconsistent."""

    class UnsupportedFormatError(AgilentRawError):
        """The source format / variant is not supported."""

try:  # pragma: no cover - exercised against the installed package layout
    from agilent_raw.base import RawReader
    from agilent_raw.models import Chromatogram, RunMetadata, Spectrum
except ImportError:  # pragma: no cover - fallback mirror for standalone tests
    from dataclasses import dataclass, field

    @dataclass(slots=True)
    class Spectrum:  # type: ignore[no-redef]
        scan_id: str
        index: int
        retention_time: Optional[float]
        mz_array: np.ndarray
        intensity_array: np.ndarray
        ms_level: int = 1
        polarity: str = "unknown"
        centroid: bool = True
        precursor_mz: Optional[float] = None
        precursor_charge: Optional[int] = None
        metadata: dict[str, Any] = field(default_factory=dict)

    @dataclass(slots=True)
    class Chromatogram:  # type: ignore[no-redef]
        id: str
        times: np.ndarray
        intensities: np.ndarray
        kind: str = "other"
        wavelength: Optional[float] = None
        metadata: dict[str, Any] = field(default_factory=dict)

    @dataclass(slots=True)
    class RunMetadata:  # type: ignore[no-redef]
        source: Path
        format_name: str
        instrument: Optional[str]
        acquisition_time: Optional[str]
        scan_count: Optional[int]
        extra: dict[str, Any] = field(default_factory=dict)

    class RawReader:  # type: ignore[no-redef]
        def __enter__(self) -> "RawReader":
            return self

        def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
            self.close()

        def close(self) -> None:
            pass


__all__ = ["ChemStationMSReader"]

#: Magic number at file offset 0x00 (``>I``).
_MS_MAGIC = 0x01320000
#: Fallback body start for partial files (zero header-length word).
_PARTIAL_DATA_START = 0x2F2

# Header field offsets (see module docstring for the evidence trail).
_OFF_TYPE = 0x04
_OFF_FOOTER_WORD = 0x104
_OFF_HEADER_WORD = 0x10A
_OFF_LC_NUM_TIMES = 0x116
_OFF_GC_NUM_TIMES = 0x142
_OFF_DATE = 0xB2
_OFF_METHOD = 0xE4
_OFF_INSTRUMENT = 0xD0

# Segment layout constants, in bytes.
_SEGMENT_HEADER = 18
_SEGMENT_FOOTER = 10
_PAIR_BYTES = 4
_FOOTER_RECORD = 12

#: m/z lattice: raw short = m/z * 20.
_MZ_PER_DALTON = 20.0
#: Intensity scale: 8 ** (encoded >> 14), 2-bit head field 0..3.
_POW8 = np.array([1, 8, 64, 512], dtype=np.uint32)

#: Scan-type codes stored at segment header byte 9 (rainbow ``_MS_SCAN_TYPES``).
_SCAN_TYPES = {1: "Scan", 3: "SIM"}
_VALID_SCAN_TYPES = frozenset(_SCAN_TYPES)

#: Walk sanity bound: retention time in ms; 24 h ceiling for a GC/LC run.
_MAX_RT_MS = 24 * 3600 * 1000

#: Main-channel directory candidates, in priority order (lowercased).
_MAIN_CHANNELS = ("data.ms", "msd1.ms")


def _read_length_prefixed_string(buf: Sequence[int], offset: int) -> str:
    """Read a length-byte-prefixed ASCII header string at *offset*."""
    if offset >= len(buf):
        return ""
    length = buf[offset]
    if length == 0 or offset + 1 + length > len(buf):
        return ""
    try:
        return bytes(buf[offset + 1 : offset + 1 + length]).decode("utf-8").strip()
    except UnicodeDecodeError:
        return ""


def _resolve_ms_paths(path: str | Path, main_only: bool) -> list[Path]:
    """Resolve the ``.ms`` channel(s) for *path*.

    An explicit file path opens that single file. A directory opens every
    ``*.ms`` entry by default; ``main_only`` keeps just the main marker
    (``data.ms`` then ``MSD1.ms``) and skips companions such as
    ``dataSim.ms``.
    """
    source = Path(path)
    if source.is_file():
        if source.suffix.lower() != ".ms":
            raise UnsupportedFormatError(
                f"Not a ChemStation .ms file: {source.name!r}"
            )
        return [source]
    if not source.is_dir():
        raise UnsupportedFormatError(f"Source is neither a file nor a directory: {source}")

    grouped: dict[str, list[Path]] = {}
    for entry in source.iterdir():
        if entry.is_file() and entry.suffix.lower() == ".ms":
            grouped.setdefault(entry.name.casefold(), []).append(entry)
    for matches in grouped.values():
        if len(matches) > 1:
            raise FormatError(
                f"Ambiguous {matches[0].name!r}: {len(matches)} case-variant "
                f".ms channels in {source}; expected exactly one"
            )
    entries = {key: matches[0] for key, matches in grouped.items()}
    main = [entries[name] for name in _MAIN_CHANNELS if name in entries]
    others = sorted(
        (entry for name, entry in entries.items() if name not in _MAIN_CHANNELS),
        key=lambda entry: entry.name.lower(),
    )
    if main_only:
        if main:
            return [main[0]]
        if others:
            return [others[0]]
        raise UnsupportedFormatError(
            f"No data.ms / MSD1.ms found in directory: {source}"
        )
    return main + others


class _Segment:
    """Lazy pointer into one decoded scan segment."""

    __slots__ = (
        "offset",
        "time_ms",
        "scan_type",
        "count",
        "body_offset",
        "footer_offset",
        "tic",
        "length_shorts",
    )

    def __init__(
        self,
        offset: int,
        time_ms: int,
        scan_type: int,
        count: int,
        body_offset: int,
        footer_offset: int,
        tic: int,
        length_shorts: int,
    ) -> None:
        self.offset = offset
        self.time_ms = time_ms
        self.scan_type = scan_type
        self.count = count
        self.body_offset = body_offset
        self.footer_offset = footer_offset
        self.tic = tic
        self.length_shorts = length_shorts


class _MsChannel:
    """One decoded ``.ms`` file: header, scan index and spectrum factory."""

    def __init__(self, path: Path, *, use_mmap: bool = True) -> None:
        self.path = path
        self._file = open(path, "rb")
        self._mmap: Optional[mmap.mmap] = None
        self._buf: bytes | mmap.mmap
        self._closed = False

        try:
            self._size = self._file.seek(0, 2)
            self._file.seek(0)
            if self._size == 0:
                raise FormatError(f"Source file is empty: {self.path}")

            if use_mmap:
                try:
                    self._mmap = mmap.mmap(
                        self._file.fileno(), 0, access=mmap.ACCESS_READ
                    )
                    self._buf = self._mmap
                except (ValueError, OSError):
                    self._mmap = None
                    self._buf = self._file.read()
            else:
                self._buf = self._file.read()

            self._parse_header()
            self.segments = self._build_index()
            if not self.segments:
                raise FormatError(f"No decodable MS scans found in {self.path}")
        except Exception:
            self.close()
            raise

    # ------------------------------------------------------------------
    # Header / index construction
    # ------------------------------------------------------------------

    def _parse_header(self) -> None:
        buf = self._buf
        size = self._size

        if size < _OFF_GC_NUM_TIMES + 2:
            raise FormatError(f"File header truncated: {self.path}")

        magic = struct.unpack(">I", buf[0:4])[0]
        file_type = _read_length_prefixed_string(buf, _OFF_TYPE)

        if magic == _MS_MAGIC:
            self.partial = False
            self.file_type = file_type
            self.is_lc = file_type == "MSD Spectral File"

            if self.is_lc:
                num_times = struct.unpack(">I", buf[_OFF_LC_NUM_TIMES : _OFF_LC_NUM_TIMES + 4])[0]
            else:
                num_times = struct.unpack("<H", buf[_OFF_GC_NUM_TIMES : _OFF_GC_NUM_TIMES + 2])[0]
            self.declared_scan_count: Optional[int] = num_times

            footer_word = struct.unpack(">I", buf[_OFF_FOOTER_WORD : _OFF_FOOTER_WORD + 4])[0]
            self.footer_start = footer_word * 2 - 2 if footer_word else 0

            header_word = struct.unpack(">H", buf[_OFF_HEADER_WORD : _OFF_HEADER_WORD + 2])[0]
            self.data_start = header_word * 2 - 2 if header_word else _PARTIAL_DATA_START
        elif magic == 0:
            # Partial acquisition: header-length word must also be zero.
            header_word = struct.unpack(">H", buf[_OFF_HEADER_WORD : _OFF_HEADER_WORD + 2])[0]
            if header_word != 0:
                raise UnsupportedFormatError(
                    f"Unrecognised .ms header magic 0x{magic:08X}: {self.path}"
                )
            self.partial = True
            self.file_type = file_type
            self.is_lc = file_type == "MSD Spectral File"
            self.declared_scan_count = None
            self.footer_start = 0
            self.data_start = _PARTIAL_DATA_START
        else:
            raise UnsupportedFormatError(
                f"Unrecognised .ms header magic 0x{magic:08X}: {self.path}"
            )

        if self.data_start < 0 or self.data_start >= size:
            raise FormatError(f"Body start offset outside file: {self.data_start}")

        if 0 < self.footer_start <= size and self.data_start < self.footer_start:
            self.stop = self.footer_start
        else:
            self.footer_start = 0
            self.stop = size

        self.method = _read_length_prefixed_string(buf, _OFF_METHOD)
        self.instrument = _read_length_prefixed_string(buf, _OFF_INSTRUMENT)
        self.date = _read_length_prefixed_string(buf, _OFF_DATE)

    def _read_segment(self, offset: int, *, sanity: bool = False) -> _Segment:
        """Parse and bounds-check one segment header at *offset*.

        When *sanity* is set (sequential / partial walk), extra header
        consistency guards reject garbage alignment: scan-type code, RT
        range, and the segment-length field checked against the pair count.
        """
        buf = self._buf
        size = self.stop

        if offset < 0 or offset + _SEGMENT_HEADER > size:
            raise FormatError(
                f"Segment header truncated at byte offset {offset}"
            )

        length_shorts = struct.unpack(">H", buf[offset : offset + 2])[0]
        time_ms = struct.unpack(">I", buf[offset + 2 : offset + 6])[0]
        scan_type = buf[offset + 9]
        count = struct.unpack(">H", buf[offset + 12 : offset + 14])[0]

        body_offset = offset + _SEGMENT_HEADER
        footer_offset = body_offset + count * _PAIR_BYTES
        segment_end = footer_offset + _SEGMENT_FOOTER

        if segment_end > size:
            raise FormatError(
                f"Segment at offset {offset} overruns body: {count} pairs "
                f"end at {segment_end}, body stops at {size}"
            )

        if sanity:
            if scan_type not in _VALID_SCAN_TYPES:
                raise FormatError(
                    f"Segment at offset {offset} has unknown scan-type "
                    f"code {scan_type}; refusing to walk past it"
                )
            if not (0 <= time_ms <= _MAX_RT_MS):
                raise FormatError(
                    f"Segment at offset {offset} has out-of-range RT "
                    f"{time_ms} ms; refusing to walk past it"
                )
            declared_bytes = length_shorts * 2
            expected_bytes = (
                _SEGMENT_HEADER + count * _PAIR_BYTES + _SEGMENT_FOOTER
            )
            if declared_bytes != expected_bytes:
                raise FormatError(
                    f"Segment at offset {offset} length field "
                    f"{length_shorts} shorts disagrees with {count} pairs "
                    f"({expected_bytes} bytes); refusing to walk past it"
                )

        tic = struct.unpack(">I", buf[footer_offset + 6 : footer_offset + 10])[0]
        return _Segment(
            offset=offset,
            time_ms=time_ms,
            scan_type=scan_type,
            count=count,
            body_offset=body_offset,
            footer_offset=footer_offset,
            tic=tic,
            length_shorts=length_shorts,
        )

    def _build_index(self) -> list[_Segment]:
        """Build the scan index via the footer path, then fall back to walk."""
        footer_segments = self._read_footer_index()
        if footer_segments is not None:
            self.index_source = "footer"
            return footer_segments
        self.index_source = "sequential"
        return self._walk_body()

    def _read_footer_index(self) -> Optional[list[_Segment]]:
        if self.partial or not self.footer_start:
            return None

        buf = self._buf
        region_end = self._size
        declared = self.declared_scan_count
        record_cap = (
            declared
            if declared is not None
            else (region_end - self.footer_start) // _FOOTER_RECORD
        )

        records: list[tuple[int, int, int]] = []
        pos = self.footer_start
        while len(records) < record_cap and pos + _FOOTER_RECORD <= region_end:
            offset_shorts, time_ms, tic = struct.unpack(
                ">III", buf[pos : pos + _FOOTER_RECORD]
            )
            records.append((offset_shorts * 2 - 2, time_ms, tic))
            pos += _FOOTER_RECORD

        if not records:
            return None

        segments: list[_Segment] = []
        previous_offset = -1
        for byte_offset, time_ms, tic in records:
            if byte_offset < self.data_start or byte_offset >= self.stop:
                return None  # Footer summary points outside the body; reject.
            if byte_offset <= previous_offset:
                return None  # Offsets must be strictly ascending.
            try:
                segment = self._read_segment(byte_offset)
            except FormatError:
                return None
            if segment.time_ms != time_ms:
                return None  # Footer time disagrees with the segment header.
            if segment.tic != tic:
                # Footer TIC disagrees: keep the segment header TIC, but do
                # not trust the rest of the footer index.
                return None
            segments.append(segment)
            previous_offset = byte_offset

        if declared is not None and len(segments) != declared:
            return None
        return segments

    def _walk_body(self) -> list[_Segment]:
        segments: list[_Segment] = []
        pos = self.data_start
        declared = self.declared_scan_count

        while pos < self.stop:
            if declared is not None and len(segments) >= declared:
                break
            try:
                segment = self._read_segment(pos, sanity=True)
            except FormatError:
                if not segments:
                    raise
                # A truncated tail on an otherwise readable acquisition:
                # stop with the scans already decoded rather than fabricating.
                break
            segments.append(segment)
            pos = segment.footer_offset + _SEGMENT_FOOTER

        return segments

    # ------------------------------------------------------------------
    # Spectrum decoding
    # ------------------------------------------------------------------

    def _decode_segment(self, segment: _Segment) -> tuple[np.ndarray, np.ndarray]:
        if self._closed:
            raise FormatError(
                f"Reader for {self.path.name} has been closed; "
                "spectrum data can no longer be decoded"
            )
        buf = self._buf
        count = segment.count
        body = segment.body_offset

        mz_raw = np.ndarray(count, ">H", buf, body, _PAIR_BYTES)
        int_encoded = np.ndarray(count, ">H", buf, body + 2, _PAIR_BYTES)

        mz = (mz_raw / _MZ_PER_DALTON).astype(np.float64)
        base = int_encoded & 0x3FFF
        power = int_encoded >> 14
        intensity = (base * _POW8[power]).astype(np.float64)

        # Segments are stored high-mass first; expose the conventional
        # ascending centroid axis (stable sort keeps file order on ties).
        # m/z and intensity are reordered together, so pairing is preserved.
        order = np.argsort(mz, kind="stable")
        return mz[order], intensity[order]

    def make_spectrum(self, index: int, segment: _Segment,
                      source_label: Optional[str] = None,
                      local_index: Optional[int] = None) -> Spectrum:
        mz_array, intensity_array = self._decode_segment(segment)
        scan_type_name = _SCAN_TYPES.get(segment.scan_type, str(segment.scan_type))
        label = source_label if source_label is not None else self.path.name
        metadata: dict[str, Any] = {
            "tic": float(segment.tic),
            "scan_type": scan_type_name,
            "scan_method": segment.scan_type,
            "monitoring": segment.scan_type == 3,
            "segment_offset": segment.offset,
            "pair_count": segment.count,
            "source_file": label,
            "native_file": label,
        }
        if self.file_type:
            metadata["file_type"] = self.file_type
        local_no = (local_index if local_index is not None else index) + 1
        return Spectrum(
            scan_id=f"{label}:{local_no}",
            index=index,
            retention_time=segment.time_ms / 1000.0,
            mz_array=mz_array,
            intensity_array=intensity_array,
            ms_level=1,
            polarity="unknown",
            centroid=True,
            metadata=metadata,
        )

    def close(self) -> None:
        self._closed = True
        if self._mmap is not None:
            try:
                self._mmap.close()
            except ValueError:
                pass
            self._mmap = None
        if not self._file.closed:
            self._file.close()


class ChemStationMSReader(RawReader):
    """Reader for legacy ChemStation GC/LC-MS ``.ms`` acquisitions.

    Parameters
    ----------
    path:
        Path to a ``.ms`` file or a ``.D`` directory containing one.
    main_only:
        Keep just the main marker (``data.ms`` / ``MSD1.ms``) instead of
        every ``*.ms`` in the directory. Ignored for an explicit file path.
    monitoring:
        ``True`` keeps SIM records only, ``False`` keeps full-scan records
        only, ``None`` (default) keeps both. Maps the segment scan-type
        code ``3`` to SIM/monitoring and ``1`` to Scan.
    scan_types:
        Optional allowlist of raw segment scan-type codes to keep
        (``1`` = Scan, ``3`` = SIM). Applied together with ``monitoring``.
    use_mmap:
        Memory-map each file for bulk NumPy views. Defaults to ``True``;
        falls back to a plain byte buffer if mmap is unavailable.
    """

    #: Constructor options this reader accepts; anything else forwarded
    #: from ``open_raw(..., **options)`` is rejected as an unsupported
    #: option instead of leaking a bare ``TypeError``.
    _ALLOWED_OPTIONS = frozenset(
        {"main_only", "monitoring", "scan_types", "use_mmap"}
    )

    def __init__(
        self,
        path: str | Path,
        *,
        main_only: bool = False,
        monitoring: Optional[bool] = None,
        scan_types: Optional[Sequence[int]] = None,
        use_mmap: bool = True,
        **kwargs: Any,
    ) -> None:
        unknown = sorted(set(kwargs) - self._ALLOWED_OPTIONS)
        if unknown:
            raise UnsupportedFormatError(
                f"Unsupported option(s) for ChemStationMSReader: {unknown}; "
                f"valid options are {sorted(self._ALLOWED_OPTIONS)}"
            )
        if monitoring is not None and not isinstance(monitoring, bool):
            raise FormatError("monitoring must be a boolean or None")
        self._monitoring = monitoring
        self._scan_types = set(scan_types) if scan_types else None
        self._closed = False
        self._channels: list[_MsChannel] = []

        paths = _resolve_ms_paths(path, main_only)
        try:
            for channel_path in paths:
                self._channels.append(
                    _MsChannel(channel_path, use_mmap=use_mmap)
                )
        except Exception:
            self.close()
            raise
        self._main_only = main_only
        self._multi = len(self._channels) > 1
        self._scan_count = sum(
            1 for ch in self._channels for s in ch.segments if self._passes(s)
        )

    def _require_open(self) -> None:
        if self._closed:
            raise FormatError("Reader has been closed; data is no longer accessible")

    def _passes(self, segment: _Segment) -> bool:
        if self._scan_types is not None and segment.scan_type not in self._scan_types:
            return False
        if self._monitoring is not None:
            if (segment.scan_type == 3) != self._monitoring:
                return False
        return True

    # ------------------------------------------------------------------
    # RawReader interface
    # ------------------------------------------------------------------

    @property
    def metadata(self) -> RunMetadata:
        self._require_open()
        first = self._channels[0]
        modes = {
            _SCAN_TYPES.get(s.scan_type, str(s.scan_type))
            for ch in self._channels
            for s in ch.segments
        }
        extra: dict[str, Any] = {
            "channels": [ch.path.name for ch in self._channels],
            "main_only": self._main_only,
            "monitoring_filter": self._monitoring,
            "scan_types_filter": sorted(self._scan_types) if self._scan_types else None,
            "is_partial": first.partial,
            "instrument_variant": "LC-MS" if first.is_lc else "GC-MS",
            "method": first.method or None,
        }
        if len(self._channels) == 1:
            extra["index_source"] = first.index_source
        if len(modes) == 1:
            extra["acquisition_mode"] = next(iter(modes))
        return RunMetadata(
            source=first.path,
            format_name="agilent_chemstation_ms",
            instrument=first.instrument or None,
            acquisition_time=first.date or None,
            scan_count=self._scan_count,
            extra=extra,
        )

    def iter_spectra(self) -> Iterator[Spectrum]:
        self._require_open()
        global_index = 0
        for channel in self._channels:
            local_index = 0
            for segment in channel.segments:
                if not self._passes(segment):
                    continue
                yield channel.make_spectrum(
                    global_index, segment, channel.path.name,
                    local_index=local_index,
                )
                local_index += 1
                global_index += 1

    def __iter__(self) -> Iterator[Spectrum]:
        return self.iter_spectra()

    def iter_chromatograms(self) -> Iterator[Chromatogram]:
        self._require_open()
        filtered = self._monitoring is not None or self._scan_types is not None
        for channel in self._channels:
            # The TIC follows the current filter view: only segments kept by
            # ``monitoring`` / ``scan_types`` contribute, and a channel that
            # the filter removes entirely emits no chromatogram at all.
            segments = [s for s in channel.segments if self._passes(s)]
            if not segments:
                continue
            times = np.fromiter(
                (s.time_ms / 1000.0 for s in segments),
                dtype=np.float64,
                count=len(segments),
            )
            tics = np.fromiter(
                (float(s.tic) for s in segments),
                dtype=np.float64,
                count=len(segments),
            )
            chrom_id = "TIC" if not self._multi else f"TIC:{channel.path.name}"
            yield Chromatogram(
                id=chrom_id,
                times=times,
                intensities=tics,
                kind="TIC",
                metadata={
                    "source": "segment footer TIC",
                    "index_source": channel.index_source,
                    "source_file": channel.path.name,
                    "native_file": channel.path.name,
                    "filtered": filtered,
                    "n_points": len(segments),
                },
            )

    def close(self) -> None:
        self._closed = True
        for channel in self._channels:
            channel.close()
