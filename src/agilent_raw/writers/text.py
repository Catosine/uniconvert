"""Plain-text spectrum exporters: MS1, MS2, MGF, MSP, CSV.

This module writes one spectrum at a time from the public
:class:`~agilent_raw.models.Spectrum` model. Every writer accepts either a
filesystem path or a caller-owned writable stream; a caller-owned stream is
never closed. Input spectra are validated defensively (array shape, finite
values, level expectations) and failures raise
:class:`~agilent_raw.exceptions.FormatError` instead of producing a silent
empty or corrupt acquisition.

Dialects and their limits
--------------------------

**MS1 / MS2** follow the unified text formats of McDonald et al. 2004
(``H``/``S``/``I``/peak lines; MS2 adds ``Z``/``D`` lines):

- McDonald WH, Tabb DL, Sadygov RG, MacCoss MJ, Venable J, Graumann J,
  Johnson JR, Cociorva D, Yates JR 3rd. *MS1, MS2, and SQT—three unified,
  compact, and easily parsed file formats for the storage of shotgun
  proteomic spectra and identifications.* Rapid Commun Mass Spectrom.
  2004;18(18):2162–2168. doi:10.1002/rcm.1603
  Format appendix:
  https://thesis.caltech.edu/2103/06/Graumann_PhD-Thesis_Chapter_4,_Appendix_B,_McDonald_2004.pdf
- pyteomics ``ms1`` reader/writer reference:
  https://pyteomics.readthedocs.io/en/latest/api/ms1.html

The 2004 dialect is a minimal peak-list container, not an mzML equivalent.
What it cannot carry, and how this writer degrades it:

* **No controlled vocabulary.** Polarity, acquisition mode and instrument
  type are emitted as free-text ``H``/``I`` lines prefixed by this writer;
  downstream parsers may ignore them.
* **No profile/centroid field.** The dialect predates that distinction; the
  representation is recorded on an ``I Representation`` free-text line
  (``centroid``/``profile``) as an agilent-raw extension. Profile spectra are
  written as plain m/z–intensity rows with no profile-specific encoding.
* **No scan window, ion mobility/CCS, per-peak charge or S/N arrays, and no
  chromatograms.** MS1/MS2 still do not translate isolation/activation/CE;
  MGF carries decoded isolation, activation and collision energy through
  explicitly labelled extension keys. Other native fields remain in metadata.
* **Retention time unit is not mandated by the format.** The contract model
  stores seconds; this writer labels the line ``RTimeSec`` and writes seconds.
* **MS2 ``Z`` line.** The spec's second ``Z`` field is the predicted
  protonated parent mass; the contract model carries only the observed
  precursor m/z and charge, so the second field is the observed precursor
  m/z. A SEQUEST-style reader expecting a parent mass must recompute it. The
  ``Z`` line is emitted only when both charge and precursor m/z are present;
  a charge-only scan (no precursor m/z) omits the line rather than writing a
  one-token record that compliant readers cannot index. The ``D``
  (charge-dependent neutral loss) line has no model source and is not
  emitted.

**MGF** (Mascot Generic Format) is the common MS/MS peak-list exchange text:

- Mascot data format reference:
  https://www.matrixscience.com/help/data_file_help.html
- pyteomics ``mgf`` reference (``TITLE``/``PEPMASS``/``RTINSECONDS``/
  ``CHARGE`` key order):
  https://pyteomics.readthedocs.io/en/latest/api/mgf.html

MGF limitations: polarity has no canonical parameter; profile/centroid is not
expressible; precursor intensity is not on the contract model;
``RTINSECONDS`` is written in seconds. ``COLLISION_ENERGY``, ``ACTIVATION``
and complete ``ISOLATION_TARGET_MZ`` / ``ISOLATION_LOWER_OFFSET`` /
``ISOLATION_UPPER_OFFSET`` lines are explicit agilent-raw extension keys for
MS/MS scans; downstream MGF readers may preserve them as free parameters or
ignore them, so they are not claimed as a universal MGF standard mapping.

**MSP** follows the NIST spectral-library text convention (``Name:`` /
``PrecursorMZ:`` / ``Charge:`` / ``Num Peaks:`` header, peak rows, blank line
between entries). The format is loosely defined and dialects vary:

- Bioconductor ``MsBackendMsp`` vignette (field mappings, entry separation):
  https://bioc.r-universe.dev/MsBackendMsp/doc/MsBackendMsp.html
- Mascot Parser ``ms_spectral_lib_file`` (``Num peaks:`` header, blank line
  after each entry):
  https://www.matrixscience.com/msparser/help/classmatrix__science_1_1ms__spectral__lib__file.html

MSP has no canonical retention-time field; ``RetentionTime:`` is written in
seconds as a non-standard extension, and ion mode is carried on
``Ion_mode:``. MGF and MSP semantics are kept separate: MGF emits
``BEGIN IONS``/``PEPMASS``/``CHARGE`` blocks, MSP emits library entries with
``PrecursorMZ:``/``Num Peaks:`` headers; neither reuses the other's keywords.

**CSV** is a long-format table: one row per peak, columns named explicitly
(``retention_time_sec`` makes the unit unambiguous). The CSV writer returns
the number of peak rows written, not the spectrum count.
"""
from __future__ import annotations

import csv
import io
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterable, Iterator, TextIO, Union

import numpy as np

from ..exceptions import FormatError, UnsupportedFormatError

__all__ = ["write_ms1", "write_ms2", "write_mgf", "write_msp", "write_csv"]

# --------------------------------------------------------------------------- #
# Formatting constants
# --------------------------------------------------------------------------- #

_EXTRACTOR = "agilent-raw"
_EXTRACTOR_VERSION = "0.1.0"

# m/z keeps six decimals; intensity uses general format with enough digits to
# round-trip typical detector counts without fixed-width exponent noise.
_FMT_MZ = "{:.6f}"
_FMT_INTENSITY = "{:.6g}"
_FMT_RT = "{:.6f}"

_CSV_COLUMNS = [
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

PathOrStream = Union[str, Path, TextIO, Any]


# --------------------------------------------------------------------------- #
# Internal helpers
# --------------------------------------------------------------------------- #


def _clean_text(value: Any) -> str:
    """Return *value* as a line-safe string: CR/LF/tab and other C0 controls
    (< 0x20) plus U+007F (DEL) are replaced with spaces so a spectrum
    identifier cannot inject new records or carry an invisible control token
    into a line-based text format."""
    text = str(value)
    return "".join(
        ch if ord(ch) >= 0x20 and ch != "\x7f" else " " for ch in text
    )


def _fmt_mz(value: float) -> str:
    return _FMT_MZ.format(value)


def _fmt_intensity(value: float) -> str:
    return _FMT_INTENSITY.format(value)


def _fmt_rt(value: float | None) -> str | None:
    if value is None:
        return None
    return _FMT_RT.format(float(value))


def _charge_token(charge: int | None, polarity: str) -> str | None:
    """MGF/MSP charge token such as ``2+`` or ``1-``.

    The contract model stores charge as a positive magnitude and keeps the
    ion sign on :attr:`Spectrum.polarity`; the minus sign is used only for
    negative-polarity scans.
    """
    if charge is None:
        return None
    sign = "-" if polarity == "negative" else "+"
    return f"{abs(int(charge))}{sign}"


def _coerce_arrays(spectrum: Any) -> tuple[np.ndarray, np.ndarray]:
    """Normalize the peak arrays to float64 1-D and validate consistency.

    The :class:`~agilent_raw.models.Spectrum` constructor already enforces
    these rules, but writers must stay loud when handed a duck-typed object
    that bypassed the model.
    """
    scan_label = getattr(spectrum, "scan_id", "<unknown>")
    raw_mz = getattr(spectrum, "mz_array", None)
    raw_intensity = getattr(spectrum, "intensity_array", None)
    if raw_mz is None or raw_intensity is None:
        raise FormatError(
            f"spectrum {scan_label!r} lacks mz_array/intensity_array; "
            "expected a Spectrum-like object."
        )
    try:
        mz = np.asarray(raw_mz, dtype=np.float64)
        intensity = np.asarray(raw_intensity, dtype=np.float64)
    except (TypeError, ValueError) as exc:
        raise FormatError(f"spectrum {scan_label!r} arrays are not numeric: {exc}") from exc
    if mz.ndim != 1 or intensity.ndim != 1:
        raise FormatError(f"spectrum {scan_label!r} peak arrays must be 1-D.")
    if mz.shape != intensity.shape:
        raise FormatError(
            f"spectrum {scan_label!r}: m/z length {mz.shape[0]} does not match "
            f"intensity length {intensity.shape[0]}."
        )
    if not np.all(np.isfinite(mz)) or not np.all(np.isfinite(intensity)):
        raise FormatError(f"spectrum {scan_label!r} contains non-finite peak values.")
    if np.any(mz < 0):
        raise FormatError(f"spectrum {scan_label!r} contains negative m/z values.")
    return mz, intensity


def _collect(spectrum: Any) -> dict[str, Any]:
    """Pull the scalar fields a text writer needs off a Spectrum-like object."""
    mz, intensity = _coerce_arrays(spectrum)
    index = getattr(spectrum, "index", None)
    scan_no = index + 1 if isinstance(index, int) and not isinstance(index, bool) else 1
    metadata = getattr(spectrum, "metadata", None)
    if not isinstance(metadata, dict):
        metadata = {}
    return {
        "scan_id": _clean_text(getattr(spectrum, "scan_id", "")),
        "index": index,
        "scan_no": scan_no,
        "retention_time": getattr(spectrum, "retention_time", None),
        "mz": mz,
        "intensity": intensity,
        "ms_level": getattr(spectrum, "ms_level", 1),
        "polarity": getattr(spectrum, "polarity", "unknown"),
        "centroid": getattr(spectrum, "centroid", True),
        "precursor_mz": getattr(spectrum, "precursor_mz", None),
        "precursor_charge": getattr(spectrum, "precursor_charge", None),
        "isolation_target_mz": getattr(spectrum, "isolation_target_mz", None),
        "isolation_lower_offset": getattr(spectrum, "isolation_lower_offset", None),
        "isolation_upper_offset": getattr(spectrum, "isolation_upper_offset", None),
        "isolation_width": getattr(spectrum, "isolation_width", None),
        "collision_energy": getattr(spectrum, "collision_energy", None),
        "activation_method": getattr(spectrum, "activation_method", None),
        "metadata": metadata,
    }


class _BinaryTextAdapter:
    """Write str payloads to a caller-owned binary stream as UTF-8 bytes."""

    def __init__(self, stream: Any) -> None:
        self._stream = stream

    def write(self, text: str) -> int:
        return self._stream.write(text.encode("utf-8"))  # type: ignore[union-attr]

    def flush(self) -> None:
        flush = getattr(self._stream, "flush", None)
        if flush is not None:
            flush()


@contextmanager
def _destination(output: PathOrStream) -> Iterator[ tuple[Any, bool] ]:
    """Yield ``(handle, owned)`` for a path or a caller-owned stream.

    A path is opened as UTF-8 text and closed on exit. A stream is never
    closed; binary streams are wrapped so str writes still work.
    """
    if isinstance(output, (str, Path)):
        handle = open(Path(output), "w", encoding="utf-8", newline="")
        try:
            yield handle, True
        except BaseException:
            handle.close()
            raise
        handle.close()
        return

    if not hasattr(output, "write"):
        raise UnsupportedFormatError(
            "output must be a filesystem path or a writable stream, got "
            f"{type(output).__name__!r}."
        )

    # Text streams derive from TextIOBase (StringIO, TextIOWrapper) or expose
    # an ``encoding`` attribute; stdlib binary buffers derive from
    # BufferedIOBase (BytesIO, "wb" files) and lack one. Other file-like
    # objects are assumed to be text streams.
    if isinstance(output, io.TextIOBase) or getattr(output, "encoding", None) is not None:
        handle: Any = output
    elif isinstance(output, io.BufferedIOBase):
        handle = _BinaryTextAdapter(output)
    else:
        handle = output
    try:
        yield handle, False
    finally:
        flush = getattr(handle, "flush", None)
        if flush is not None:
            flush()


def _peak_rows(mz: np.ndarray, intensity: np.ndarray) -> list[str]:
    return [
        f"{_fmt_mz(m)} {_fmt_intensity(i)}"
        for m, i in zip(mz.tolist(), intensity.tolist())
    ]


def _instrument(metadata: dict[str, Any]) -> str | None:
    for key in ("instrument", "instrument_type", "InstrumentType"):
        value = metadata.get(key)
        if value:
            return _clean_text(value)
    return None


# --------------------------------------------------------------------------- #
# MS1 / MS2 unified text dialects
# --------------------------------------------------------------------------- #


def _write_unified_header(handle: Any, metadata: dict[str, Any], options: str) -> None:
    creation_date = metadata.get("creation_date") or metadata.get("acquisition_time")
    handle.write(f"H CreationDate {_clean_text(creation_date) if creation_date else 'unknown'}\n")
    handle.write(f"H Extractor {_EXTRACTOR}\n")
    handle.write(f"H ExtractorVersion {_EXTRACTOR_VERSION}\n")
    handle.write(f"H ExtractorOptions {options}\n")
    instrument = _instrument(metadata)
    if instrument:
        handle.write(f"H InstrumentType {instrument}\n")


def _write_unified_scan(handle: Any, scan: dict[str, Any], *, ms2: bool) -> None:
    scan_no = scan["scan_no"]
    precursor = _fmt_mz(scan["precursor_mz"]) if scan["precursor_mz"] is not None else ""
    if ms2:
        s_line = f"S {scan_no} {scan_no}"
        if precursor:
            s_line += f" {precursor}"
        handle.write(s_line + "\n")
    else:
        handle.write(f"S {scan_no} {scan_no}\n")

    handle.write(f"I ScanId {scan['scan_id']}\n")
    rt = _fmt_rt(scan["retention_time"])
    if rt is not None:
        handle.write(f"I RTimeSec {rt}\n")
    if scan["polarity"] != "unknown":
        handle.write(f"I Polarity {scan['polarity']}\n")
    representation = "centroid" if scan["centroid"] else "profile"
    handle.write(f"I Representation {representation}\n")

    # The 2004 MS2 Z line carries charge *and* parent mass as two tokens; a
    # one-token ``Z <charge>`` line leaves compliant readers indexing past the
    # line (pyteomics.ms2 raises on the missing second field). Emit the Z line
    # only when both fields are present; a charge-only scan loses its charge
    # on this channel rather than producing an unparseable record. See module
    # docstring: the second Z field carries the observed precursor m/z
    # because the model has no predicted parent mass.
    if (
        ms2
        and scan["precursor_charge"] is not None
        and precursor
    ):
        handle.write(
            f"Z {int(scan['precursor_charge'])} {precursor}\n"
        )

    for row in _peak_rows(scan["mz"], scan["intensity"]):
        handle.write(row + "\n")


def _write_unified(
    spectra: Iterable[Any],
    output: PathOrStream,
    *,
    ms2: bool,
    metadata: dict[str, Any] | None,
) -> int:
    run_metadata = metadata or {}
    count = 0
    with _destination(output) as (handle, _owned):
        _write_unified_header(
            handle, run_metadata, "ms2 text export" if ms2 else "ms1 text export"
        )
        for spectrum in spectra:
            scan = _collect(spectrum)
            if ms2 and scan["ms_level"] < 2:
                raise FormatError(
                    f"MS2 writer expects MS/MS scans (ms_level >= 2); "
                    f"scan {scan['scan_id']!r} has ms_level {scan['ms_level']}."
                )
            if not ms2 and scan["ms_level"] != 1:
                raise FormatError(
                    f"MS1 writer expects full-scan spectra (ms_level == 1); "
                    f"scan {scan['scan_id']!r} has ms_level {scan['ms_level']}."
                )
            _write_unified_scan(handle, scan, ms2=ms2)
            count += 1
    return count


def write_ms1(
    spectra: Iterable[Any],
    output: PathOrStream,
    *,
    metadata: dict[str, Any] | None = None,
) -> int:
    """Write full-scan (MS1) spectra in the McDonald 2004 unified MS1 dialect.

    Parameters
    ----------
    spectra:
        Iterable of :class:`~agilent_raw.models.Spectrum`-like objects. Every
        scan must be ``ms_level == 1``; empty peak lists are kept as header
        blocks with no peak rows, not dropped.
    output:
        Destination path (``str``/``Path``) or an open writable stream. A
        caller-owned stream is written to but never closed.
    metadata:
        Optional run-level dict. Recognized keys: ``instrument`` /
        ``instrument_type``, ``creation_date`` / ``acquisition_time``. Other
        entries are not translated into this free-text dialect.

    Returns
    -------
    int
        Number of spectra written.

    Raises
    ------
    FormatError
        Wrong MS level, mismatched or non-finite peak arrays, non-1-D arrays,
        or negative m/z.
    UnsupportedFormatError
        ``output`` is neither a path nor a writable stream.
    """
    return _write_unified(spectra, output, ms2=False, metadata=metadata)


def write_ms2(
    spectra: Iterable[Any],
    output: PathOrStream,
    *,
    metadata: dict[str, Any] | None = None,
) -> int:
    """Write MS/MS spectra in the McDonald 2004 unified MS2 dialect.

    See :func:`write_ms1` for parameters and the module docstring for the
    dialect's expressiveness limits. Every scan must be ``ms_level >= 2``;
    the precursor m/z is carried on the ``S`` line and the charge on the
    ``Z`` line.

    Returns
    -------
    int
        Number of spectra written.
    """
    return _write_unified(spectra, output, ms2=True, metadata=metadata)


# --------------------------------------------------------------------------- #
# MGF (Mascot Generic Format)
# --------------------------------------------------------------------------- #


def _mgf_semantic(scan: dict[str, Any], key: str) -> Any:
    """Read first-class semantics with legacy precursor-metadata fallback."""
    value = scan.get(key)
    if value is not None:
        return value
    precursor = scan["metadata"].get("precursor")
    if isinstance(precursor, dict) and precursor.get(key) is not None:
        return precursor[key]
    return scan["metadata"].get(key)


def _write_mgf_header(handle: Any, metadata: dict[str, Any]) -> None:
    for key, value in metadata.items():
        if value is None:
            continue
        handle.write(f"{_clean_text(key).upper()}={_clean_text(value)}\n")


def write_mgf(
    spectra: Iterable[Any],
    output: PathOrStream,
    *,
    metadata: dict[str, Any] | None = None,
) -> int:
    """Write spectra in Mascot Generic Format (``BEGIN IONS`` … ``END IONS``).

    Parameters
    ----------
    spectra:
        Iterable of Spectrum-like objects. MS/MS scans populate ``PEPMASS``
        and ``CHARGE``; MS1 scans are written without a precursor block.
        Empty peak lists still emit a complete IONS block with no peak rows.
    output:
        Destination path or open writable stream; caller-owned streams are
        not closed.
    metadata:
        Optional run-level dict; entries are written as top-level
        ``KEY=VALUE`` header lines before the first IONS block.

    Returns
    -------
    int
        Number of spectra written.
    """
    run_metadata = metadata or {}
    count = 0
    with _destination(output) as (handle, _owned):
        _write_mgf_header(handle, run_metadata)
        for spectrum in spectra:
            scan = _collect(spectrum)
            handle.write("BEGIN IONS\n")
            title = scan["scan_id"] or f"scan={scan['scan_no']}"
            handle.write(f"TITLE={_clean_text(title)}\n")
            handle.write(f"SCANS={scan['scan_no']}\n")
            handle.write(f"MSLEVEL={scan['ms_level']}\n")
            rt = _fmt_rt(scan["retention_time"])
            if rt is not None:
                handle.write(f"RTINSECONDS={rt}\n")
            # Precursor m/z and charge are MS/MS semantics; an MS1 scan that
            # still carries the fields on the model must not leak them into
            # the PEPMASS/CHARGE block.
            if scan["ms_level"] >= 2 and scan["precursor_mz"] is not None:
                handle.write(f"PEPMASS={_fmt_mz(scan['precursor_mz'])}\n")
            charge = _charge_token(scan["precursor_charge"], scan["polarity"])
            if scan["ms_level"] >= 2 and charge is not None:
                handle.write(f"CHARGE={charge}\n")
            if scan["ms_level"] >= 2:
                collision_energy = _mgf_semantic(scan, "collision_energy")
                if collision_energy is not None:
                    handle.write(
                        f"COLLISION_ENERGY={_clean_text(collision_energy)}\n"
                    )
                activation = _mgf_semantic(scan, "activation_method")
                if activation is None:
                    activation = _mgf_semantic(scan, "activation")
                if activation is not None:
                    handle.write(f"ACTIVATION={_clean_text(activation)}\n")
                isolation_keys = (
                    "isolation_target_mz",
                    "isolation_lower_offset",
                    "isolation_upper_offset",
                )
                isolation = {key: _mgf_semantic(scan, key) for key in isolation_keys}
                target = isolation["isolation_target_mz"]
                lower = isolation["isolation_lower_offset"]
                upper = isolation["isolation_upper_offset"]
                if target is None and (lower is not None or upper is not None):
                    raise FormatError(
                        "MGF isolation offsets require an isolation target"
                    )
                if (lower is None) != (upper is None):
                    raise FormatError(
                        "MGF isolation extension requires lower and upper "
                        "offsets together"
                    )
                for key, value in isolation.items():
                    if value is not None:
                        handle.write(f"{key.upper()}={_clean_text(value)}\n")
            for row in _peak_rows(scan["mz"], scan["intensity"]):
                handle.write(row + "\n")
            handle.write("END IONS\n\n")
            count += 1
    return count


# --------------------------------------------------------------------------- #
# MSP (NIST spectral-library text)
# --------------------------------------------------------------------------- #


def write_msp(
    spectra: Iterable[Any],
    output: PathOrStream,
    *,
    metadata: dict[str, Any] | None = None,
) -> int:
    """Write spectra as NIST-style MSP library entries.

    Each entry carries a ``Name:`` title, ``PrecursorMZ:``, ``Charge:``,
    ``Ion_mode:``, a non-standard ``RetentionTime:`` line (seconds), and
    ``Num Peaks:`` before the peak rows; entries are separated by a blank
    line. MSP keywords are not mixed with MGF block keywords.

    Parameters
    ----------
    spectra:
        Iterable of Spectrum-like objects. Empty spectra emit
        ``Num Peaks: 0`` with no peak rows.
    output:
        Destination path or open writable stream; caller-owned streams are
        not closed.
    metadata:
        Optional run-level dict; ``instrument`` / ``instrument_type`` fills
        the ``Instrument_type:`` field.

    Returns
    -------
    int
        Number of spectra written.
    """
    run_metadata = metadata or {}
    count = 0
    with _destination(output) as (handle, _owned):
        instrument = _instrument(run_metadata)
        for spectrum in spectra:
            scan = _collect(spectrum)
            title = scan["scan_id"] or f"scan={scan['scan_no']}"
            handle.write(f"Name: {_clean_text(title)}\n")
            handle.write(f"DB#: {scan['scan_no']}\n")
            # Precursor fields are MS/MS semantics; MS1 scans must not leak
            # model-level precursor m/z/charge into the library entry.
            if scan["ms_level"] >= 2 and scan["precursor_mz"] is not None:
                handle.write(f"PrecursorMZ: {_fmt_mz(scan['precursor_mz'])}\n")
            charge = _charge_token(scan["precursor_charge"], scan["polarity"])
            if scan["ms_level"] >= 2 and charge is not None:
                handle.write(f"Charge: {charge}\n")
            if scan["polarity"] == "positive":
                handle.write("Ion_mode: Positive\n")
            elif scan["polarity"] == "negative":
                handle.write("Ion_mode: Negative\n")
            rt = _fmt_rt(scan["retention_time"])
            if rt is not None:
                handle.write(f"RetentionTime: {rt}\n")
            if instrument:
                handle.write(f"Instrument_type: {instrument}\n")
            handle.write(f"Num Peaks: {scan['mz'].size}\n")
            for row in _peak_rows(scan["mz"], scan["intensity"]):
                handle.write(row + "\n")
            handle.write("\n")
            count += 1
    return count


# --------------------------------------------------------------------------- #
# CSV long-format table
# --------------------------------------------------------------------------- #


def write_csv(
    spectra: Iterable[Any],
    output: PathOrStream,
    *,
    metadata: dict[str, Any] | None = None,
) -> int:
    """Write spectra as a long-format CSV, one row per peak.

    Columns: ``scan_id, index, ms_level, retention_time_sec, polarity,
    precursor_mz, precursor_charge, mz, intensity``. Missing precursor or
    retention-time values leave an empty field. An empty spectrum produces one
    sentinel row with empty ``mz`` and ``intensity`` fields so its scan identity
    and RT are not silently lost; the row is not counted as a peak. Comma and
    quote characters inside ``scan_id`` are escaped by the :mod:`csv` writer;
    CR/LF/tab and other C0 controls are sanitized to spaces before writing.

    Parameters
    ----------
    spectra:
        Iterable of Spectrum-like objects.
    output:
        Destination path or open writable stream; caller-owned streams are
        not closed.
    metadata:
        Accepted for signature parity with the other text writers; run-level
        metadata has no long-format column and is not written.

    Returns
    -------
    int
        Number of peak rows written (not the spectrum count).
    """
    point_count = 0
    with _destination(output) as (handle, _owned):
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(_CSV_COLUMNS)
        for spectrum in spectra:
            scan = _collect(spectrum)
            rt = _fmt_rt(scan["retention_time"])
            precursor = _fmt_mz(scan["precursor_mz"]) if scan["precursor_mz"] is not None else ""
            charge = "" if scan["precursor_charge"] is None else int(scan["precursor_charge"])
            mz_list = scan["mz"].tolist()
            intensity_list = scan["intensity"].tolist()
            if not mz_list:
                writer.writerow(
                    [
                        scan["scan_id"],
                        scan["index"],
                        scan["ms_level"],
                        rt if rt is not None else "",
                        scan["polarity"],
                        precursor,
                        charge,
                        "",
                        "",
                    ]
                )
                continue
            for mz_value, intensity_value in zip(mz_list, intensity_list):
                writer.writerow(
                    [
                        scan["scan_id"],
                        scan["index"],
                        scan["ms_level"],
                        rt if rt is not None else "",
                        scan["polarity"],
                        precursor,
                        charge,
                        _fmt_mz(mz_value),
                        _fmt_intensity(intensity_value),
                    ]
                )
                point_count += 1
    return point_count
