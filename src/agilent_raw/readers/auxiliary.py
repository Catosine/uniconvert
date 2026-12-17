"""Auxiliary (non-MS) chromatogram reader for Agilent ``.d`` directories.

Scope
-----
This module reads the auxiliary chromatographic channels carried inside an
Agilent ``.d`` bundle: UV/DAD (``.ch`` / ``.uv``), fluorescence (FLD), flame
ionization (FID), CAD, ELSD and RID traces, and maps them onto the shared
:class:`Chromatogram` model (retention time in **seconds**, intensity, kind,
wavelength, metadata).

It is *not* a mass-spectrometry decoder. MS channels (``.ms``,
``MSProfile.bin``, ``MSPeak.bin``) stay with the main MS reader; this module
never fabricates m/z arrays, and :meth:`iter_spectra` yields nothing for an
auxiliary-only acquisition.

Backend
-------
The optional backend is ``rainbow-api`` (``pip install rainbow-api``). If it is
not installed, opening a run raises :class:`DependencyError` instead of
silently returning an empty acquisition.

Backend evidence (rainbow-api 1.10.0, verified 2026-12-17):

- PyPI: https://pypi.org/project/rainbow-api/
- Documentation: https://rainbow-api.readthedocs.io/en/latest/
- API reference: https://rainbow-api.readthedocs.io/en/latest/api.html
- DataFile: https://rainbow-api.readthedocs.io/en/latest/api/rainbow.datafile.DataFile.html
- DataDirectory: https://rainbow-api.readthedocs.io/en/latest/api/rainbow.datadirectory.DataDirectory.html
- Tutorial: https://rainbow-api.readthedocs.io/en/latest/tutorial.html
- Source repository: https://github.com/evanyeyeye/rainbow

Actual rainbow API used
~~~~~~~~~~~~~~~~~~~~~~~
- ``import rainbow as rb``
- ``datadir = rb.read(path)`` -> ``DataDirectory``
- ``DataDirectory.datafiles``: list of ``DataFile``; ``.metadata``: dict;
  ``.path``; ``.name``
- ``DataFile.name``; ``.detector`` in ``{UV, MS, FID, CAD, ELSD, RID, FLD, None}``;
  ``.xlabels``: 1D retention-time array in **minutes**; ``.ylabels``: y-axis
  labels (wavelength in nm, etc.); ``.data``: 2D array, rows = retention
  times, columns = ylabels; ``.metadata``: vendor-dependent dict.

Detector caveats recorded by rainbow itself
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
- A ChemStation ``.ch`` 179/181 container holds either FID or DAD data; the
  detector is read from the channel signal string, not the file version. The
  181 layout has no signal offset, so rainbow always reads a 181 file as FID.
- ELSD data is occasionally mislabeled as CAD by the vendor file; the
  detector label in ``metadata`` is the vendor's own label, not a re-analysis.
  See https://rainbow-api.readthedocs.io/en/latest/api/rainbow.agilent.chemstation.html
"""

from __future__ import annotations

import importlib
from pathlib import Path
from typing import Any, Callable, Iterator, Optional

import numpy as np

from ..base import RawReader
from ..exceptions import (
    DependencyError,
    FormatError,
    UnsupportedFormatError,
)
from ..models import Chromatogram, RunMetadata, Spectrum


# ---------------------------------------------------------------------------
# Channel classification
# ---------------------------------------------------------------------------

#: Detectors this auxiliary reader maps onto the shared model. MS is excluded:
#: mass spectra are the main MS reader's responsibility.
_KNOWN_AUX_DETECTORS = {"UV", "FLD", "FID", "CAD", "ELSD", "RID"}

#: Contract kinds: TIC, BPC, UV, FLD, FID, XIC, other.
#: CAD / ELSD / RID have no dedicated contract kind, so they land in ``other``
#: while the vendor detector label is preserved in ``metadata``.
_DETECTOR_TO_KIND = {
    "UV": "UV",
    "FLD": "FLD",
    "FID": "FID",
    "CAD": "other",
    "ELSD": "other",
    "RID": "other",
}

_SECONDS_PER_MINUTE = 60.0

RAINBOW_EVIDENCE: dict[str, str] = {
    "pypi": "https://pypi.org/project/rainbow-api/",
    "docs": "https://rainbow-api.readthedocs.io/en/latest/",
    "api": "https://rainbow-api.readthedocs.io/en/latest/api.html",
    "datafile": "https://rainbow-api.readthedocs.io/en/latest/api/rainbow.datafile.DataFile.html",
    "datadirectory": "https://rainbow-api.readthedocs.io/en/latest/api/rainbow.datadirectory.DataDirectory.html",
    "tutorial": "https://rainbow-api.readthedocs.io/en/latest/tutorial.html",
    "repository": "https://github.com/evanyeyeye/rainbow",
    "chemstation": "https://rainbow-api.readthedocs.io/en/latest/api/rainbow.agilent.chemstation.html",
}


def _import_rainbow():
    """Import the optional rainbow backend, raising :class:`DependencyError`.

    The import is lazy so that environments without rainbow can still import
    this module and use the spectrum-derived TIC/BPC helpers.
    """
    try:
        return importlib.import_module("rainbow")
    except ImportError as exc:
        raise DependencyError(
            "rainbow-api is required to read Agilent auxiliary chromatogram "
            "channels (.ch/.uv, FLD/FID/CAD/ELSD). Install it with "
            "`pip install rainbow-api` "
            f"({RAINBOW_EVIDENCE['pypi']})."
        ) from exc


def _normalize_detector(detector: Optional[str]) -> Optional[str]:
    if detector is None:
        return None
    return str(detector).strip().upper() or None


class AgilentChromatographyReader(RawReader):
    """Reader for non-MS auxiliary channels of an Agilent ``.d`` directory.

    The backend is opened eagerly in the constructor (same lifecycle as the
    other readers): the path is validated and the bundle decoded before the
    reader is handed out. After :meth:`close`, every read access raises.

    Parameters
    ----------
    path:
        Path to the Agilent ``.d`` directory.
    backend:
        Optional injectable factory ``backend(path_str) -> DataDirectory-like``.
        Production callers leave this ``None``; it exists so tests can supply
        a fake rainbow object graph without installing rainbow.
    detectors:
        Optional allowlist of vendor detector labels to include (e.g.
        ``{"UV", "FID"}``). Case-insensitive. Defaults to every known
        auxiliary detector.
    include_unstated:
        Include files whose detector rainbow leaves as ``None`` (unstated
        analog traces). Off by default; those are emitted as ``other``.
    """

    format_name = "agilent-d-auxiliary"

    def __init__(
        self,
        path: str | Path,
        *,
        backend: Optional[Callable[[str], Any]] = None,
        detectors: Optional[set[str]] = None,
        include_unstated: bool = False,
    ) -> None:
        self._path = Path(path)
        self._backend = backend
        self._include_unstated = include_unstated
        self._detector_filter: Optional[set[str]] = (
            {d.upper() for d in detectors} if detectors else None
        )
        self._closed = False
        self._rb_module: Any = None
        self._datadir: Any = self._open_backend()
        self._metadata = self._build_metadata()

    # -- lifecycle ---------------------------------------------------------

    def _open_backend(self) -> Any:
        """Validate the path and decode the bundle through the backend."""
        if self._backend is None and not self._path.is_dir():
            raise UnsupportedFormatError(
                f"not a directory: {self._path!s}; Agilent auxiliary channels "
                "live inside a .d directory"
            )

        if self._backend is None:
            rb = _import_rainbow()
            self._rb_module = rb
            try:
                datadir = rb.read(str(self._path))
            except (UnsupportedFormatError, FormatError):
                raise
            except Exception as exc:  # rainbow decode failure / unsupported variant
                raise FormatError(
                    f"rainbow could not parse {self._path!s}: {exc}"
                ) from exc
        else:
            try:
                datadir = self._backend(str(self._path))
            except (UnsupportedFormatError, FormatError):
                raise
            except Exception as exc:
                raise FormatError(
                    f"backend could not parse {self._path!s}: {exc}"
                ) from exc

        if datadir is None:
            raise FormatError(
                f"backend returned no data directory for {self._path!s}"
            )
        return datadir

    def _ensure_open(self) -> None:
        if self._closed:
            raise FormatError(f"reader for {self._path!s} is closed")

    def close(self) -> None:
        self._closed = True
        self._datadir = None

    def __enter__(self) -> "AgilentChromatographyReader":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()

    # -- contract readers --------------------------------------------------

    def _build_metadata(self) -> RunMetadata:
        native_meta: dict[str, Any] = dict(
            getattr(self._datadir, "metadata", None) or {}
        )
        detectors = sorted(
            {
                _normalize_detector(getattr(f, "detector", None))
                for f in getattr(self._datadir, "datafiles", [])
            }
            - {None}
        )
        instrument = native_meta.get("instrument")
        acquisition_time = (
            native_meta.get("date") or native_meta.get("acquisition_time")
        )

        extra: dict[str, Any] = {
            "backend": "rainbow-api",
            "backend_version": getattr(self._rb_module, "__version__", "unknown")
            if self._backend is None
            else "injected-fake-backend",
            "vendor": native_meta.get("vendor"),
            "technique": native_meta.get("technique"),
            "detectors": detectors,
            "native_metadata": native_meta,
            "evidence": dict(RAINBOW_EVIDENCE),
        }
        return RunMetadata(
            source=self._path,
            format_name=self.format_name,
            instrument=instrument,
            acquisition_time=acquisition_time,
            scan_count=None,
            extra=extra,
        )

    @property
    def metadata(self) -> RunMetadata:
        self._ensure_open()
        return self._metadata

    def iter_spectra(self) -> Iterator[Spectrum]:
        """Yield auxiliary-channel spectra.

        Auxiliary detectors (UV/FLD/FID/CAD/ELSD/RID) carry no mass spectra,
        so this iterator is always empty. No m/z array is ever synthesized for
        a chromatographic trace. MS spectra are owned by the main MS reader.
        """
        self._ensure_open()
        return iter(())

    def __iter__(self) -> Iterator[Spectrum]:
        return self.iter_spectra()

    def iter_chromatograms(self) -> Iterator[Chromatogram]:
        self._ensure_open()
        datafiles = list(getattr(self._datadir, "datafiles", []) or [])

        for datafile in datafiles:
            detector = _normalize_detector(getattr(datafile, "detector", None))

            # MS is out of scope for this auxiliary reader; MS-only bundles
            # are handled by the main MS reader and yield no channels here.
            if detector == "MS":
                continue
            if detector is None and not self._include_unstated:
                continue
            if (
                self._detector_filter is not None
                and detector not in self._detector_filter
            ):
                continue

            yield from self._chromatograms_from_file(datafile, detector)

    # -- internal mapping -------------------------------------------------

    def _chromatograms_from_file(
        self, datafile: Any, detector: Optional[str]
    ) -> Iterator[Chromatogram]:
        name = str(getattr(datafile, "name", getattr(datafile, "path", "channel")))

        xlabels = np.asarray(getattr(datafile, "xlabels", None), dtype=np.float64)
        ylabels_raw = getattr(datafile, "ylabels", None)
        ylabels = np.atleast_1d(np.asarray(ylabels_raw, dtype=np.float64))
        data = np.asarray(getattr(datafile, "data", None), dtype=np.float64)

        if xlabels.ndim != 1:
            raise FormatError(f"{name}: retention-time axis must be 1D")
        if data.ndim == 1:
            data = data.reshape(-1, 1)
        if data.ndim != 2:
            raise FormatError(f"{name}: signal data must be 1D or 2D")
        if xlabels.size != data.shape[0]:
            raise FormatError(
                f"{name}: {xlabels.size} retention times but "
                f"{data.shape[0]} signal rows"
            )
        if ylabels.size != data.shape[1]:
            raise FormatError(
                f"{name}: {ylabels.size} y-labels but {data.shape[1]} signal columns"
            )

        # rainbow stores retention times in minutes; the contract uses seconds.
        times = xlabels * _SECONDS_PER_MINUTE

        native_meta: dict[str, Any] = dict(getattr(datafile, "metadata", None) or {})
        kind = _DETECTOR_TO_KIND.get(detector, "other")

        base_metadata: dict[str, Any] = {
            "native_file": name,
            "detector": detector,
            "time_unit": "seconds",
            "native_time_unit": "minutes",
            "signal": native_meta.get("signal"),
            "unit": native_meta.get("unit"),
            "method": native_meta.get("method"),
            "native_metadata": native_meta,
        }
        # FLD Ex/Em wavelengths, when the vendor signal string carries them.
        for key in ("excitation_wavelength", "emission_wavelength"):
            if key in native_meta:
                base_metadata[key] = native_meta[key]

        multi_column = ylabels.size > 1
        for j, ylabel in enumerate(ylabels):
            intensities = data[:, j]
            wavelength: Optional[float] = None
            if detector == "UV":
                wavelength = float(ylabel)
            # FLD: Ex/Em live in metadata; the single scalar `wavelength`
            # field is left unset rather than guessing which axis it is.

            chrom_id = name if not multi_column else f"{name}:{ylabel:g}"
            metadata = dict(base_metadata)
            metadata["wavelengths"] = [float(y) for y in ylabels]
            if multi_column:
                metadata["channel_label"] = float(ylabel)

            yield Chromatogram(
                id=chrom_id,
                times=times,
                intensities=intensities,
                kind=kind,
                wavelength=wavelength,
                metadata=metadata,
            )


# Backwards-compatible public name used by the initial reader implementation.
AuxiliaryAgilentReader = AgilentChromatographyReader


# ---------------------------------------------------------------------------
# Spectrum-derived TIC / BPC helpers (reused by ABF export and converters)
# ---------------------------------------------------------------------------


def _ion_chromatogram(
    spectra: Iterator[Spectrum] | list[Spectrum],
    mode: str,
) -> Chromatogram:
    """Build a TIC or BPC chromatogram from an iterable of spectra.

    Parameters
    ----------
    spectra:
        Spectrum objects exposing ``scan_id``, ``index``, ``retention_time``
        (seconds), ``mz_array`` and ``intensity_array``.
    mode:
        ``"TIC"`` (sum of intensities per scan) or ``"BPC"`` (base peak,
        max intensity per scan).

    Raises
    ------
    FormatError
        If the input is empty, a spectrum has mismatched m/z and intensity
        lengths, or no retention time.
    """
    if mode not in ("TIC", "BPC"):
        raise ValueError(f"unknown chromatogram mode: {mode!r}")

    times: list[float] = []
    intensities: list[float] = []
    scan_ids: list[str] = []
    indices: list[int] = []

    for spectrum in spectra:
        mz = np.asarray(spectrum.mz_array, dtype=np.float64)
        inten = np.asarray(spectrum.intensity_array, dtype=np.float64)
        if mz.shape != inten.shape:
            raise FormatError(
                f"spectrum {getattr(spectrum, 'scan_id', '?')}: m/z array "
                f"length {mz.size} does not match intensity length {inten.size}"
            )
        if spectrum.retention_time is None:
            raise FormatError(
                f"spectrum {getattr(spectrum, 'scan_id', '?')}: retention time "
                "is missing; cannot place it on the chromatographic time axis"
            )

        if inten.size == 0:
            value = 0.0
        elif mode == "TIC":
            value = float(inten.sum())
        else:
            value = float(inten.max())

        times.append(float(spectrum.retention_time))
        intensities.append(value)
        scan_ids.append(str(spectrum.scan_id))
        indices.append(int(spectrum.index))

    if not times:
        raise FormatError(f"no spectra provided; cannot build a {mode} chromatogram")

    return Chromatogram(
        id=mode,
        times=np.asarray(times, dtype=np.float64),
        intensities=np.asarray(intensities, dtype=np.float64),
        kind=mode,
        wavelength=None,
        metadata={
            "source": "spectra",
            "scan_ids": scan_ids,
            "scan_indices": indices,
            "time_unit": "seconds",
        },
    )


def tic_from_spectra(spectra: Iterator[Spectrum] | list[Spectrum]) -> Chromatogram:
    """Total ion current: summed intensity per scan, in acquisition order."""
    return _ion_chromatogram(spectra, "TIC")


def bpc_from_spectra(spectra: Iterator[Spectrum] | list[Spectrum]) -> Chromatogram:
    """Base peak chromatogram: maximum intensity per scan, in acquisition order."""
    return _ion_chromatogram(spectra, "BPC")
