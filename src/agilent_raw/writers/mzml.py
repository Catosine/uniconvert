"""Streaming mzML 1.1.0 writer.

Writes a non-indexed mzML document one spectrum at a time so that large
acquisitions do not have to be held in memory. The document uses the default
PSI-MS namespace, emits PSI-MS / UO CV terms, and encodes the m/z and
intensity arrays as little-endian floats (32 or 64 bit), optionally zlib
compressed, then base64 encoded.

CV accessions were verified against the HUPO-PSI MS ontology:
https://raw.githubusercontent.com/HUPO-PSI/psi-ms-CV/master/psi-ms.obo

mzML 1.1.0 mapping rules (PeptideAtlas mirror of the spec):
https://www.peptideatlas.org/tmp/mzML1.1.0_plain.html

Unit note: ``UO:0000010`` is ``second``; ``UO:0000031`` is ``minute``.
Retention times in this package are stored in seconds, so scan start time is
annotated with ``UO:0000010``.
"""

from __future__ import annotations

import base64
import re
import zlib
from pathlib import Path
from typing import Any, BinaryIO, Iterable, Mapping
from xml.sax.saxutils import escape

import numpy as np

try:  # pragma: no cover - depends on whether the shared package skeleton exists yet
    from agilent_raw.exceptions import (
        AgilentRawError,
        FormatError,
        UnsupportedFormatError,
    )
except ImportError:  # pragma: no cover - fallback for standalone use / early tests
    class AgilentRawError(Exception):
        """Base error for agilent-raw."""

    class FormatError(AgilentRawError):
        """Input data does not match the expected format."""

    class UnsupportedFormatError(AgilentRawError):
        """Requested variant is not supported by this writer."""


__all__ = ["write_mzml"]

# ---------------------------------------------------------------------------
# CV term tables (accession, display name), verified against psi-ms.obo
# ---------------------------------------------------------------------------

_MS_LEVEL = ("MS:1000511", "ms level")
_MS1_SPECTRUM = ("MS:1000579", "MS1 spectrum")
_MSN_SPECTRUM = ("MS:1000580", "MSn spectrum")
_POSITIVE_SCAN = ("MS:1000130", "positive scan")
_NEGATIVE_SCAN = ("MS:1000129", "negative scan")
_CENTROID_SPECTRUM = ("MS:1000127", "centroid spectrum")
_PROFILE_SPECTRUM = ("MS:1000128", "profile spectrum")
_TIC = ("MS:1000285", "total ion current")
_BASE_PEAK_MZ = ("MS:1000504", "base peak m/z")
_BASE_PEAK_INTENSITY = ("MS:1000505", "base peak intensity")
_SCAN_START_TIME = ("MS:1000016", "scan start time")
_SELECTED_ION_MZ = ("MS:1000744", "selected ion m/z")
_CHARGE_STATE = ("MS:1000041", "charge state")
_NO_COMBINATION = ("MS:1000795", "no combination")
_DISSOCIATION_METHOD = ("MS:1000044", "dissociation method")
_COLLISION_ENERGY = ("MS:1000045", "collision energy")
_ISOLATION_TARGET = ("MS:1000827", "isolation window target m/z")
_ISOLATION_LOWER = ("MS:1000828", "isolation window lower offset")
_ISOLATION_UPPER = ("MS:1000829", "isolation window upper offset")
_MZ_ARRAY = ("MS:1000514", "m/z array")
_INTENSITY_ARRAY = ("MS:1000515", "intensity array")
_CONVERSION_TO_MZML = ("MS:1000544", "Conversion to mzML")
_AGILENT_FORMAT = ("MS:1001509", "Agilent MassHunter format")
_AGILENT_NATIVE_ID = ("MS:1001508", "Agilent MassHunter nativeID format")
_CUSTOM_SOFTWARE = ("MS:1000799", "custom unreleased software tool")
_INSTRUMENT_MODEL = ("MS:1000031", "instrument model")

_SOFTWARE_ID = "agilent_raw"
_INSTRUMENT_CONFIG_ID = "IC1"
_SOFTWARE_VERSION = "0.1.0"

# UO:0000010 = second; UO:0000031 = minute (do not swap these).
_UNIT_SECOND = ("UO:0000010", "second")
_UNIT_MZ = ("MS:1000040", "m/z")
_UNIT_ENERGY = ("UO:0000266", "electronvolt")

# Only accessions whose exact PSI-MS names are known may be emitted as CV
# terms. A native/free-text label remains a userParam instead of being guessed.
_ACTIVATION_ACCESSIONS = {
    "MS:1000133": "collision-induced dissociation",
}

_PRECISION_TERMS: dict[int, tuple[str, str]] = {
    32: ("MS:1000521", "32-bit float"),
    64: ("MS:1000523", "64-bit float"),
}

_COMPRESSION_TERMS: dict[str, tuple[str, str]] = {
    "zlib": ("MS:1000574", "zlib compression"),
    "none": ("MS:1000576", "no compression"),
}

_COUNT_SLOT_WIDTH = 12
_COUNT_MARKER = "{COUNT}"


def _esc(value: Any) -> str:
    """XML-escape an attribute/text value."""
    return escape(str(value), {'"': "&quot;"})


def _portable_source_location(path: Path) -> str:
    """Return a stable, non-absolute directory reference for ``sourceFile``.

    The mzML ``location`` attribute must not embed a checkout/home absolute
    path: exports produced from the same input bundle checked out under two
    different roots must stay byte-identical. A source supplied relatively
    keeps its POSIX parent; an absolute source is reduced to the neutral
    relative URI ``./``. The source bundle itself is still identified by the
    ``name`` attribute, which this helper does not touch.
    """
    if not path.is_absolute():
        parent = path.parent.as_posix()
        return parent if parent not in ("", ".") else "./"
    return "./"


def _fmt_float(value: float) -> str:
    return repr(float(value))


def _coerce_1d_float(value: Any, name: str) -> np.ndarray:
    """Coerce *value* to a 1-D ``float64`` array, raising :class:`FormatError`."""
    try:
        arr = np.asarray(value, dtype=np.float64)
    except (TypeError, ValueError) as exc:
        raise FormatError(
            f"{name} cannot be converted to a numeric array: {exc}"
        ) from exc
    if arr.ndim != 1:
        raise FormatError(
            f"{name} must be one-dimensional, got {arr.ndim} dimensions"
        )
    return arr


def _coerce_optional_float(
    value: Any, name: str, *, non_negative: bool = False
) -> float | None:
    """Coerce an optional scalar to a finite float, raising :class:`FormatError`."""
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise FormatError(f"{name} must be a finite number") from exc
    if not np.isfinite(number):
        raise FormatError(f"{name} must be a finite number")
    if non_negative and number < 0:
        raise FormatError(f"{name} must be >= 0")
    return number


def _coerce_optional_int(value: Any, name: str, *, minimum: int = 1) -> int | None:
    """Coerce an optional scalar to an integer, raising :class:`FormatError`."""
    if value is None:
        return None
    if isinstance(value, bool):
        raise FormatError(f"{name} must be an integer")
    try:
        number = int(value)
    except (TypeError, ValueError) as exc:
        raise FormatError(f"{name} must be an integer >= {minimum}") from exc
    if isinstance(value, float) and not float(value).is_integer():
        raise FormatError(f"{name} must be an integer >= {minimum}")
    if number < minimum:
        raise FormatError(f"{name} must be an integer >= {minimum}")
    return number


def _normalize_datetime(value: Any) -> str | None:
    """Normalize a ``YYYY-MM-DD HH:MM[:SS]`` stamp to an xs:dateTime ``T`` form."""
    if value is None:
        return None
    text = str(value)
    if re.fullmatch(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}(:\d{2})?.*", text):
        return text.replace(" ", "T", 1)
    return text


def _meta_value(metadata: Any, key: str, default: Any = None) -> Any:
    if metadata is None:
        return default
    if isinstance(metadata, Mapping):
        return metadata.get(key, default)
    return getattr(metadata, key, default)


def _spectrum_meta(spectrum: Any, key: str, default: Any = None) -> Any:
    md = getattr(spectrum, "metadata", None)
    if isinstance(md, Mapping):
        return md.get(key, default)
    return default


def _open_output(output: str | Path | BinaryIO) -> tuple[BinaryIO, bool]:
    """Return ``(stream, owns_stream)``. Caller-owned streams are never closed."""
    if isinstance(output, (str, Path)):
        return open(output, "wb"), True
    if hasattr(output, "write"):
        return output, False
    raise TypeError("output must be a path or a writable binary file object")


class _MzmlWriter:
    """One-spectrum-at-a-time mzML writer.

    Seekable sinks are streamed straight through; the spectrum count
    placeholder is patched in place on close. Non-seekable sinks (pipes,
    sockets) are buffered until close and flushed as one document.
    """

    def __init__(
        self,
        stream: BinaryIO,
        *,
        compression: str,
        precision: int,
        source: Any,
        metadata: Any,
    ) -> None:
        self._stream = stream
        self._compression = compression
        self._precision = precision
        self._count = 0
        # Seekable sinks are written straight through; the count placeholder
        # is patched in place on close. Non-seekable sinks (pipes, sockets)
        # cannot be patched, so the header and body are buffered until close
        # and flushed as one document with the count filled in.
        self._seekable = bool(stream.seekable())
        self._header_text: str | None = None
        self._chunks: list[str] = []
        self._count_slot_pos: int | None = None
        self._precision_term = _PRECISION_TERMS[precision]
        self._compression_term = _COMPRESSION_TERMS[compression]
        self._np_dtype = np.dtype("<f4" if precision == 32 else "<f8")
        self._write_header(source, metadata)

    # -- low level ---------------------------------------------------------

    def _write(self, text: str) -> None:
        if self._seekable:
            self._stream.write(text.encode("utf-8"))
        else:
            self._chunks.append(text)

    def _cvparam(
        self,
        term: tuple[str, str],
        value: Any = "",
        *,
        unit: tuple[str, str] | None = None,
    ) -> str:
        accession, name = term
        attrs = (
            f'cvRef="MS" accession="{accession}" name="{_esc(name)}" '
            f'value="{_esc(value)}"'
        )
        if unit is not None:
            unit_cv, unit_name = unit
            unit_ref = "UO" if unit_cv.startswith("UO:") else "MS"
            attrs += (
                f' unitCvRef="{unit_ref}" unitAccession="{unit_cv}" '
                f'unitName="{_esc(unit_name)}"'
            )
        return f"          <cvParam {attrs}/>\n"

    # -- header / footer ---------------------------------------------------

    def _write_header(self, source: Any, metadata: Any) -> None:
        acquisition_time = _normalize_datetime(
            _meta_value(metadata, "acquisition_time")
        )
        source_path = source if source is not None else _meta_value(metadata, "source")

        parts: list[str] = [
            '<?xml version="1.0" encoding="utf-8"?>\n',
            '<mzML xmlns="http://psi.hupo.org/ms/mzml" '
            'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
            'version="1.1.0" '
            'xsi:schemaLocation="http://psi.hupo.org/ms/mzml '
            'http://psidev.info/files/ms/mzML/xsd/mzML1.1.0.xsd">\n',
            '  <cvList count="2">\n',
            '    <cv id="MS" fullName="Proteomics Standards Initiative Mass '
            'Spectrometry Ontology" '
            'URI="https://raw.githubusercontent.com/HUPO-PSI/psi-ms-CV/master/psi-ms.obo"/>\n',
            '    <cv id="UO" fullName="Units of Measurement Ontology" '
            'URI="https://raw.githubusercontent.com/bio-ontology-research-group/unit-ontology/master/unit.obo"/>\n',
            '  </cvList>\n',
            "  <fileDescription>\n",
            "    <fileContent>\n",
            self._cvparam(_MS1_SPECTRUM),
            self._cvparam(_MSN_SPECTRUM),
            "    </fileContent>\n",
        ]

        if source_path is not None:
            path = Path(str(source_path))
            location = _portable_source_location(path)
            parts.append("    <sourceFileList count=\"1\">\n")
            parts.append(
                f'      <sourceFile id="sf1" name="{_esc(path.name)}" '
                f'location="{_esc(location)}">\n'
            )
            parts.append(self._cvparam(_AGILENT_FORMAT))
            parts.append(self._cvparam(_AGILENT_NATIVE_ID))
            parts.append("      </sourceFile>\n")
            parts.append("    </sourceFileList>\n")

        instrument = _meta_value(metadata, "instrument")
        parts.extend(
            [
                "  </fileDescription>\n",
                '  <softwareList count="1">\n',
                f'    <software id="{_SOFTWARE_ID}" version="{_SOFTWARE_VERSION}">\n',
                self._cvparam(_CUSTOM_SOFTWARE, "agilent-raw"),
                "    </software>\n",
                "  </softwareList>\n",
                '  <instrumentConfigurationList count="1">\n',
                f'    <instrumentConfiguration id="{_INSTRUMENT_CONFIG_ID}">\n',
                self._cvparam(_INSTRUMENT_MODEL, instrument or "unknown"),
                "    </instrumentConfiguration>\n",
                "  </instrumentConfigurationList>\n",
                '  <dataProcessingList count="1">\n',
                '    <dataProcessing id="dp1">\n',
                f'      <processingMethod order="0" softwareRef="{_SOFTWARE_ID}">\n',
                self._cvparam(_CONVERSION_TO_MZML),
                "      </processingMethod>\n",
                "    </dataProcessing>\n",
                "  </dataProcessingList>\n",
            ]
        )

        run_attrs = (
            f'id="run1" defaultInstrumentConfigurationRef="{_INSTRUMENT_CONFIG_ID}"'
        )
        if acquisition_time is not None:
            run_attrs += f' startTimeStamp="{_esc(acquisition_time)}"'
        parts.append(f"  <run {run_attrs}>\n")
        parts.append(
            '    <spectrumList count="'
            + _COUNT_MARKER
            + '" defaultDataProcessingRef="dp1">\n'
        )
        header = "".join(parts)

        placeholder = "0" * _COUNT_SLOT_WIDTH
        if self._seekable:
            # Write up to the placeholder in one step so its byte offset can
            # be recorded exactly; the placeholder is patched in place on
            # close.
            prefix, suffix = header.split(_COUNT_MARKER, 1)
            self._stream.write(prefix.encode("utf-8"))
            self._stream.flush()
            self._count_slot_pos = self._stream.tell()
            self._stream.write((placeholder + suffix).encode("utf-8"))
        else:
            # Non-seekable sink: hold the header and body until close, then
            # substitute the count and emit the whole document at once.
            self._header_text = header.replace(_COUNT_MARKER, placeholder)

    def close(self) -> None:
        digits = f"{self._count:0{_COUNT_SLOT_WIDTH}d}"
        if len(digits) > _COUNT_SLOT_WIDTH:
            raise AgilentRawError(
                f"spectrum count {self._count} exceeds the fixed count slot "
                f"({_COUNT_SLOT_WIDTH} digits)"
            )
        footer = "    </spectrumList>\n  </run>\n</mzML>\n"

        if self._seekable:
            self._stream.seek(self._count_slot_pos)
            self._stream.write(digits.encode("ascii"))
            self._stream.seek(0, 2)
            self._write(footer)
        else:
            assert self._header_text is not None
            document = (
                self._header_text.replace(
                    "0" * _COUNT_SLOT_WIDTH, digits, 1
                )
                + "".join(self._chunks)
                + footer
            )
            self._stream.write(document.encode("utf-8"))
        self._stream.flush()

    # -- spectrum ----------------------------------------------------------

    def _encode_array(self, arr: np.ndarray) -> tuple[str, int]:
        raw = arr.astype(self._np_dtype, copy=False).tobytes()
        if self._compression == "zlib":
            raw = zlib.compress(raw)
        b64 = base64.b64encode(raw).decode("ascii")
        return b64, len(b64)

    def _array_block(
        self,
        array_term: tuple[str, str],
        b64: str,
        encoded_length: int,
        *,
        unit: tuple[str, str] | None = None,
    ) -> str:
        prec_acc, prec_name = self._precision_term
        comp_acc, comp_name = self._compression_term
        lines = [
            f'          <binaryDataArray encodedLength="{encoded_length}">\n',
            self._cvparam(array_term, unit=unit),
            f'            <cvParam cvRef="MS" accession="{prec_acc}" '
            f'name="{_esc(prec_name)}" value=""/>\n',
            f'            <cvParam cvRef="MS" accession="{comp_acc}" '
            f'name="{_esc(comp_name)}" value=""/>\n',
            f"            <binary>{b64}</binary>\n",
            "          </binaryDataArray>\n",
        ]
        return "".join(lines)

    def _isolation_block(
        self, spectrum: Any, precursor_meta: Mapping[Any, Any]
    ) -> str:
        """Render decoded isolation fields without inventing a window width."""
        names = (
            "isolation_target_mz",
            "isolation_lower_offset",
            "isolation_upper_offset",
        )
        values: dict[str, float | None] = {}
        for name in names:
            value = getattr(spectrum, name, None)
            if value is None:
                value = precursor_meta.get(name)
            values[name] = _coerce_optional_float(
                value, name, non_negative=True
            )
        if all(values[name] is None for name in names):
            return ""
        target = values["isolation_target_mz"]
        lower = values["isolation_lower_offset"]
        upper = values["isolation_upper_offset"]
        if target is None:
            raise FormatError(
                "mzML isolationWindow offsets require an isolation target; "
                "an isolation width alone is not expanded"
            )
        if (lower is None) != (upper is None):
            raise FormatError(
                "mzML isolationWindow requires lower and upper offsets together"
            )
        lines = [
            "          <isolationWindow>\n",
            self._cvparam(
                _ISOLATION_TARGET,
                _fmt_float(target),
                unit=_UNIT_MZ,
            ),
        ]
        if lower is not None and upper is not None:
            lines.extend(
                (
                    self._cvparam(
                        _ISOLATION_LOWER,
                        _fmt_float(lower),
                        unit=_UNIT_MZ,
                    ),
                    self._cvparam(
                        _ISOLATION_UPPER,
                        _fmt_float(upper),
                        unit=_UNIT_MZ,
                    ),
                )
            )
        lines.append("          </isolationWindow>\n")
        return "".join(lines)

    def _activation_block(
        self, spectrum: Any, precursor_meta: Mapping[Any, Any]
    ) -> str:
        """Render the ``<activation>`` element.

        The schema requires the element to exist for a precursor. The
        dissociation-method parent term (MS:1000044) is always emitted; a
        concrete method accession/name and a collision energy are added when
        the source metadata supplies them.
        """
        lines = ["          <activation>\n"]
        lines.append(self._cvparam(_DISSOCIATION_METHOD, ""))

        activation = precursor_meta.get("activation")
        if activation is None:
            activation = getattr(spectrum, "activation_method", None)
        if activation is None:
            activation = _spectrum_meta(spectrum, "activation")
        if isinstance(activation, str) and activation:
            if re.fullmatch(r"MS:\d+", activation):
                name = _ACTIVATION_ACCESSIONS.get(activation)
                if name is None:
                    raise FormatError(
                        f"unknown PSI-MS activation accession {activation!r}; "
                        "refusing to emit a guessed controlled-vocabulary name"
                    )
                lines.append(self._cvparam((activation, name), ""))
            else:
                lines.append(
                    f'            <userParam name="{_esc(activation)}" '
                    f'value=""/>\n'
                )

        energy = precursor_meta.get("collision_energy")
        energy_unit = precursor_meta.get("collision_energy_unit")
        energies = precursor_meta.get("collision_energies")
        if isinstance(energies, list) and energies:
            first = energies[0]
            if isinstance(first, Mapping):
                energy = first.get("value", energy)
                if energy_unit is None:
                    energy_unit = first.get("unit", first.get("unit_name"))
        if energy is None:
            energy = getattr(spectrum, "collision_energy", None)
        if energy is None:
            energy = _spectrum_meta(spectrum, "collision_energy")
        if energy_unit is None:
            energy_unit = getattr(spectrum, "collision_energy_unit", None)
        if energy_unit is None:
            energy_unit = _spectrum_meta(spectrum, "collision_energy_unit")
        energy_number: float | None = None
        if energy is not None:
            try:
                energy_number = float(energy)
            except (TypeError, ValueError):
                energy_number = None
        if energy_number is not None and np.isfinite(energy_number):
            unit_text = (
                energy_unit.strip()
                if isinstance(energy_unit, str) and energy_unit.strip()
                else None
            )
            if unit_text is not None and unit_text.casefold() in {
                "ev",
                "electronvolt",
                "electron volt",
            }:
                lines.append(
                    self._cvparam(
                        _COLLISION_ENERGY,
                        _fmt_float(energy_number),
                        unit=_UNIT_ENERGY,
                    )
                )
            else:
                # PSI-MS collision energy has an electronvolt unit. Preserve
                # unknown/non-eV source values without falsely labelling them
                # as the standard eV quantity.
                lines.append(
                    '            <userParam name="source collision energy" '
                    f'value="{_esc(_fmt_float(energy_number))}"/>\n'
                )
                lines.append(
                    '            <userParam name="source collision energy unit" '
                    f'value="{_esc(unit_text or "unknown")}"/>\n'
                )

        lines.append("          </activation>\n")
        return "".join(lines)

    def write_spectrum(self, spectrum: Any) -> None:
        if spectrum is None:
            raise FormatError("spectrum record must not be None")
        mz = _coerce_1d_float(getattr(spectrum, "mz_array"), "mz_array")
        intensity = _coerce_1d_float(
            getattr(spectrum, "intensity_array"), "intensity_array"
        )

        if mz.shape[0] != intensity.shape[0]:
            raise FormatError(
                f"m/z array length {mz.shape[0]} does not match intensity "
                f"array length {intensity.shape[0]}"
            )
        if not np.all(np.isfinite(mz)):
            raise FormatError("mz_array contains non-finite (NaN/Inf) values")
        if not np.all(np.isfinite(intensity)):
            raise FormatError("intensity_array contains non-finite (NaN/Inf) values")
        if np.any(mz < 0):
            raise FormatError("mz_array contains negative m/z values")

        raw_level = getattr(spectrum, "ms_level", 1) or 1
        try:
            ms_level = int(raw_level)
        except (TypeError, ValueError) as exc:
            raise FormatError("ms_level must be a positive integer") from exc
        if ms_level < 1:
            raise FormatError("ms_level must be a positive integer")

        polarity = getattr(spectrum, "polarity", "unknown") or "unknown"
        centroid = bool(getattr(spectrum, "centroid", True))
        retention_time = _coerce_optional_float(
            getattr(spectrum, "retention_time", None), "retention_time"
        )
        precursor_mz = _coerce_optional_float(
            getattr(spectrum, "precursor_mz", None),
            "precursor_mz",
            non_negative=True,
        )
        precursor_charge = _coerce_optional_int(
            getattr(spectrum, "precursor_charge", None), "precursor_charge"
        )
        parent_scan_id = getattr(spectrum, "parent_scan_id", None)
        if parent_scan_id is not None:
            if not isinstance(parent_scan_id, str) or not parent_scan_id.strip():
                raise FormatError("parent_scan_id must be a non-empty string or None")
            if ms_level < 2:
                raise FormatError("parent_scan_id is only valid for MS2+ spectra")
            parent_scan_id = parent_scan_id.strip()
        if ms_level >= 2 and precursor_mz is None:
            raise FormatError(
                f"MS{ms_level} spectrum {getattr(spectrum, 'scan_id', '<unknown>')!r} "
                "has no precursor m/z; refusing to serialize an MSn spectrum "
                "without precursor identity"
            )

        index = getattr(spectrum, "index", None)
        if index is None:
            index = self._count
        scan_id = getattr(spectrum, "scan_id", None) or f"scan={index}"

        n_peaks = int(mz.shape[0])
        cv_lines: list[str] = [
            self._cvparam(_MS_LEVEL, ms_level),
            self._cvparam(_MS1_SPECTRUM if ms_level == 1 else _MSN_SPECTRUM),
        ]

        if polarity == "positive":
            cv_lines.append(self._cvparam(_POSITIVE_SCAN))
        elif polarity == "negative":
            cv_lines.append(self._cvparam(_NEGATIVE_SCAN))
        # "unknown" polarity is omitted, as the schema has no neutral term.

        cv_lines.append(
            self._cvparam(_CENTROID_SPECTRUM if centroid else _PROFILE_SPECTRUM)
        )

        # TIC / base peak: honour metadata overrides, otherwise compute from
        # the decoded peaks. Nothing is emitted for an empty spectrum unless
        # the reader explicitly reported a TIC.
        tic = _spectrum_meta(spectrum, "tic", None)
        if n_peaks > 0:
            if tic is None:
                tic = float(np.sum(intensity))
            else:
                tic = _coerce_optional_float(tic, "tic")
            base_idx = int(np.argmax(intensity))
            base_peak_mz = _coerce_optional_float(
                _spectrum_meta(spectrum, "base_peak_mz", float(mz[base_idx])),
                "base_peak_mz",
                non_negative=True,
            )
            base_peak_intensity = _coerce_optional_float(
                _spectrum_meta(
                    spectrum, "base_peak_intensity", float(intensity[base_idx])
                ),
                "base_peak_intensity",
            )
            cv_lines.append(self._cvparam(_TIC, _fmt_float(tic)))
            cv_lines.append(
                self._cvparam(_BASE_PEAK_MZ, _fmt_float(base_peak_mz), unit=_UNIT_MZ)
            )
            cv_lines.append(
                self._cvparam(
                    _BASE_PEAK_INTENSITY, _fmt_float(base_peak_intensity)
                )
            )
        elif tic is not None:
            cv_lines.append(
                self._cvparam(
                    _TIC, _fmt_float(_coerce_optional_float(tic, "tic"))
                )
            )

        scan_block = ""
        if retention_time is not None:
            scan_block = (
                "      <scanList count=\"1\">\n"
                "        <scan>\n"
                + self._cvparam(_NO_COMBINATION)
                + self._cvparam(
                    _SCAN_START_TIME,
                    _fmt_float(float(retention_time)),
                    unit=_UNIT_SECOND,
                )
                + "        </scan>\n"
                "      </scanList>\n"
            )

        precursor_block = ""
        if ms_level >= 2 and precursor_mz is not None:
            precursor_meta = _spectrum_meta(spectrum, "precursor")
            if not isinstance(precursor_meta, Mapping):
                precursor_meta = {}
            precursor_ref = (
                f' spectrumRef="{_esc(parent_scan_id)}"'
                if parent_scan_id is not None else ""
            )
            precursor_block = (
                "      <precursorList count=\"1\">\n"
                f"        <precursor{precursor_ref}>\n"
                + self._isolation_block(spectrum, precursor_meta)
                + "          <selectedIonList count=\"1\">\n"
                "            <selectedIon>\n"
                + self._cvparam(
                    _SELECTED_ION_MZ,
                    _fmt_float(float(precursor_mz)),
                    unit=_UNIT_MZ,
                )
            )
            if precursor_charge is not None:
                precursor_block += self._cvparam(
                    _CHARGE_STATE, int(precursor_charge)
                )
            precursor_block += (
                "            </selectedIon>\n"
                "          </selectedIonList>\n"
                + self._activation_block(spectrum, precursor_meta)
                + "        </precursor>\n"
                "      </precursorList>\n"
            )

        if n_peaks > 0:
            mz_b64, mz_len = self._encode_array(mz)
            int_b64, int_len = self._encode_array(intensity)
            binary_block = (
                "        <binaryDataArrayList count=\"2\">\n"
                + self._array_block(_MZ_ARRAY, mz_b64, mz_len, unit=_UNIT_MZ)
                + self._array_block(_INTENSITY_ARRAY, int_b64, int_len)
                + "        </binaryDataArrayList>\n"
            )
        else:
            # An empty spectrum carries no arrays; the binaryDataArrayList
            # element is omitted rather than two empty binary arrays.
            binary_block = ""

        spectrum_block = (
            f'      <spectrum index="{index}" id="{_esc(scan_id)}" '
            f'defaultArrayLength="{n_peaks}">\n'
            + "".join(cv_lines)
            + scan_block
            + precursor_block
            + binary_block
            + "      </spectrum>\n"
        )
        self._write(spectrum_block)
        self._count += 1


def write_mzml(
    spectra: Iterable[Any],
    output: str | Path | BinaryIO,
    *,
    source: Any = None,
    metadata: Any = None,
    compression: str = "zlib",
    precision: int = 64,
) -> int:
    """Write ``spectra`` to mzML and return the number of spectra written.

    Args:
        spectra: Iterable of spectrum records exposing the contract
            attributes (``mz_array``, ``intensity_array``, ``ms_level`` and
            friends). Consumed one at a time.
        output: Filesystem path or a writable binary stream. A caller-owned
            stream is flushed but never closed.
        source: Optional source file path recorded in ``sourceFileList``. Only the
            source name is preserved verbatim; the directory is written as a
            stable relative URI so exports do not depend on the checkout root.
        metadata: Optional ``RunMetadata``-like object or mapping; recognised
            keys: ``source``, ``instrument``, ``acquisition_time``.
        compression: ``"zlib"`` or ``"none"``.
        precision: ``32`` or ``64`` bit float arrays.

    Raises:
        UnsupportedFormatError: Unsupported compression or precision.
        FormatError: Non-numeric or inconsistent peak arrays, non-finite or
            negative m/z, or invalid scalar fields (RT, precursor m/z,
            charge, reported TIC / base peak).
    """
    if compression not in _COMPRESSION_TERMS:
        raise UnsupportedFormatError(
            f"unsupported compression: {compression!r} "
            f"(expected one of {sorted(_COMPRESSION_TERMS)})"
        )
    if precision not in _PRECISION_TERMS:
        raise UnsupportedFormatError(
            f"unsupported precision: {precision!r} "
            f"(expected one of {sorted(_PRECISION_TERMS)})"
        )

    stream, owned = _open_output(output)
    writer = _MzmlWriter(
        stream,
        compression=compression,
        precision=precision,
        source=source,
        metadata=metadata,
    )
    try:
        for spectrum in spectra:
            writer.write_spectrum(spectrum)
    except Exception:
        if owned:
            stream.close()
        raise

    writer.close()
    if owned:
        stream.close()
    return writer._count
