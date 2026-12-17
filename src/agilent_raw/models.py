"""Public data model exchanged between readers, the core API, and writers.

All time values are stored in **seconds** (not minutes). Spectra and
chromatograms carry :class:`numpy.ndarray` arrays cast to ``float64``; readers
validate shape and consistency as soon as the object is constructed so that
corrupt data fails loudly instead of leaking downstream.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from .exceptions import FormatError

__all__ = [
    "Spectrum",
    "Chromatogram",
    "RunMetadata",
    "ConversionResult",
]

POLARITIES = frozenset({"positive", "negative", "unknown"})
CHROMATOGRAM_KINDS = frozenset(
    {"TIC", "BPC", "UV", "FLD", "FID", "XIC", "other"}
)


def _as_float64_1d(value: Any, name: str) -> np.ndarray:
    """Coerce *value* to a one-dimensional ``float64`` array or raise."""
    try:
        arr = np.asarray(value, dtype=np.float64)
    except (TypeError, ValueError) as exc:
        raise FormatError(f"{name} cannot be converted to a numeric array: {exc}") from exc
    if arr.ndim != 1:
        raise FormatError(f"{name} must be one-dimensional, got {arr.ndim} dimensions")
    if not np.all(np.isfinite(arr)):
        raise FormatError(f"{name} contains non-finite (NaN/Inf) values")
    return arr


def _check_optional_float(value: Any, name: str, minimum: float = 0.0) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise FormatError(f"{name} must be a number or None")
    number = float(value)
    if not math.isfinite(number) or number < minimum:
        raise FormatError(f"{name} must be a finite number >= {minimum}")
    return number


def _check_optional_int(value: Any, name: str, minimum: int = 1) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise FormatError(f"{name} must be an integer or None")
    if value < minimum:
        raise FormatError(f"{name} must be >= {minimum}")
    return value


def _check_dict(value: Any, name: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise FormatError(f"{name} must be a dict")
    return value


@dataclass(slots=True, eq=False, repr=True)
class Spectrum:
    """A single mass spectrum.

    Attributes:
        scan_id: Native scan identifier from the acquisition.
        index: Zero-based acquisition order.
        retention_time: Scan retention time in seconds, or ``None`` when the
            source does not expose it.
        mz_array: Monoisotopic/centroid or profile m/z values, ``float64`` 1-D.
        intensity_array: Signal intensities aligned position-wise to
            :attr:`mz_array`, ``float64`` 1-D.
        ms_level: MS stage (1 for MS1, 2 for MS/MS, ...).
        polarity: Ion polarity; one of ``positive``, ``negative``, ``unknown``.
        centroid: ``True`` for centroid data, ``False`` for profile data.
        precursor_mz: Precursor m/z for MS/MS scans, otherwise ``None``.
        precursor_charge: Precursor charge state for MS/MS scans, otherwise ``None``.
        parent_scan_id: Native identifier of the linked precursor MS1 scan.
        isolation_target_mz: Isolation-window target m/z, when explicitly decoded.
        isolation_lower_offset: Lower isolation offset in m/z units.
        isolation_upper_offset: Upper isolation offset in m/z units.
        isolation_width: Native full isolation width; never substituted for offsets.
        collision_energy: Collision energy in the source-reported units.
        collision_energy_unit: Source-reported collision-energy unit, when known.
        activation_method: Native activation/dissociation label or PSI-MS accession.
        metadata: Free-form native fields (TIC/BPC, analyzer, MRM channel, ...).
    """

    scan_id: str
    index: int
    retention_time: float | None
    mz_array: np.ndarray
    intensity_array: np.ndarray
    ms_level: int = 1
    polarity: str = "unknown"
    centroid: bool = True
    precursor_mz: float | None = None
    precursor_charge: int | None = None
    parent_scan_id: str | None = None
    isolation_target_mz: float | None = None
    isolation_lower_offset: float | None = None
    isolation_upper_offset: float | None = None
    isolation_width: float | None = None
    collision_energy: float | None = None
    collision_energy_unit: str | None = None
    activation_method: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not isinstance(self.scan_id, str):
            raise FormatError("scan_id must be a string")
        if isinstance(self.index, bool) or not isinstance(self.index, int) or self.index < 0:
            raise FormatError("index must be a non-negative integer")
        self.retention_time = _check_optional_float(self.retention_time, "retention_time")

        self.mz_array = _as_float64_1d(self.mz_array, "mz_array")
        self.intensity_array = _as_float64_1d(self.intensity_array, "intensity_array")
        if self.mz_array.shape[0] != self.intensity_array.shape[0]:
            raise FormatError(
                "mz_array and intensity_array must have the same length: "
                f"{self.mz_array.shape[0]} vs {self.intensity_array.shape[0]}"
            )
        if np.any(self.mz_array < 0):
            raise FormatError("mz_array contains negative m/z values")

        if isinstance(self.ms_level, bool) or not isinstance(self.ms_level, int) or self.ms_level < 1:
            raise FormatError("ms_level must be a positive integer")
        if self.polarity not in POLARITIES:
            raise FormatError(f"polarity must be one of {sorted(POLARITIES)}")
        if not isinstance(self.centroid, bool):
            raise FormatError("centroid must be a boolean")
        self.precursor_mz = _check_optional_float(self.precursor_mz, "precursor_mz")
        self.precursor_charge = _check_optional_int(
            self.precursor_charge, "precursor_charge", minimum=1
        )
        if self.parent_scan_id is not None:
            if not isinstance(self.parent_scan_id, str) or not self.parent_scan_id.strip():
                raise FormatError("parent_scan_id must be a non-empty string or None")
            if self.ms_level < 2:
                raise FormatError("parent_scan_id is only valid for MS2+ spectra")
            self.parent_scan_id = self.parent_scan_id.strip()
        for field_name in (
            "isolation_target_mz",
            "isolation_lower_offset",
            "isolation_upper_offset",
            "isolation_width",
            "collision_energy",
        ):
            setattr(
                self,
                field_name,
                _check_optional_float(getattr(self, field_name), field_name),
            )
        if self.collision_energy_unit is not None:
            if (
                not isinstance(self.collision_energy_unit, str)
                or not self.collision_energy_unit.strip()
            ):
                raise FormatError(
                    "collision_energy_unit must be a non-empty string or None"
                )
            self.collision_energy_unit = self.collision_energy_unit.strip()
        if self.activation_method is not None:
            if not isinstance(self.activation_method, str) or not self.activation_method.strip():
                raise FormatError("activation_method must be a non-empty string or None")
            self.activation_method = self.activation_method.strip()
        self.metadata = _check_dict(self.metadata, "metadata")


@dataclass(slots=True, eq=False, repr=True)
class Chromatogram:
    """A chromatographic channel (TIC, BPC, UV, FLD, FID, XIC, ...).

    Times are stored in seconds. :attr:`times` and :attr:`intensities` are
    aligned position-wise and share the same length.
    """

    id: str
    times: np.ndarray
    intensities: np.ndarray
    kind: str = "other"
    wavelength: float | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not isinstance(self.id, str) or not self.id:
            raise FormatError("chromatogram id must be a non-empty string")
        self.times = _as_float64_1d(self.times, "times")
        self.intensities = _as_float64_1d(self.intensities, "intensities")
        if self.times.shape[0] != self.intensities.shape[0]:
            raise FormatError(
                "times and intensities must have the same length: "
                f"{self.times.shape[0]} vs {self.intensities.shape[0]}"
            )
        if self.kind not in CHROMATOGRAM_KINDS:
            raise FormatError(f"kind must be one of {sorted(CHROMATOGRAM_KINDS)}")
        self.wavelength = _check_optional_float(self.wavelength, "wavelength", minimum=0.0)
        self.metadata = _check_dict(self.metadata, "metadata")


@dataclass(slots=True, eq=False, repr=True)
class RunMetadata:
    """Acquisition-level metadata reported by a reader."""

    source: Path
    format_name: str
    instrument: str | None
    acquisition_time: str | None
    scan_count: int | None
    extra: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.source = Path(self.source)
        if not isinstance(self.format_name, str) or not self.format_name:
            raise FormatError("format_name must be a non-empty string")
        if self.instrument is not None and not isinstance(self.instrument, str):
            raise FormatError("instrument must be a string or None")
        if self.acquisition_time is not None and not isinstance(self.acquisition_time, str):
            raise FormatError("acquisition_time must be a string or None")
        self.scan_count = _check_optional_int(self.scan_count, "scan_count", minimum=0)
        self.extra = _check_dict(self.extra, "extra")


@dataclass(slots=True, eq=False, repr=True)
class ConversionResult:
    """Summary returned by :func:`agilent_raw.convert` after a streaming export."""

    input_path: Path
    output_path: Path
    output_format: str | None
    spectra_written: int
    chromatograms_written: int
    elapsed_seconds: float

    def __post_init__(self) -> None:
        self.input_path = Path(self.input_path)
        self.output_path = Path(self.output_path)
        if self.output_format is not None and not isinstance(self.output_format, str):
            raise FormatError("output_format must be a string or None")
        for count, name in (
            (self.spectra_written, "spectra_written"),
            (self.chromatograms_written, "chromatograms_written"),
        ):
            if isinstance(count, bool) or not isinstance(count, int) or count < 0:
                raise FormatError(f"{name} must be a non-negative integer")
        if isinstance(self.elapsed_seconds, bool) or not isinstance(
            self.elapsed_seconds, (int, float)
        ):
            raise FormatError("elapsed_seconds must be a number")
        self.elapsed_seconds = float(self.elapsed_seconds)
        if not math.isfinite(self.elapsed_seconds) or self.elapsed_seconds < 0:
            raise FormatError("elapsed_seconds must be a finite non-negative number")
