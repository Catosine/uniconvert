"""Auxiliary (non-MS) chromatogram reader for Agilent ``.d`` directories.

Scope
-----
This module reads the auxiliary chromatographic channels carried inside an
Agilent ``.d`` bundle: UV/DAD (``.ch`` / ``.uv`` / ``.cg`` / ``.sp``),
fluorescence (FLD), flame ionization (FID), CAD, ELSD and RID traces, and
maps them onto the shared :class:`Chromatogram` model (retention time in
**seconds**, intensity, kind, wavelength, metadata).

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
import re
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

#: Standalone channel extensions the reader accepts as a single-file
#: target. MassHunter DAD ``.cg`` (chromatogram) and ``.sp`` (spectra cube)
#: join the ChemStation ``.ch`` / ``.uv`` traces rainbow decodes.
_AUX_FILE_SUFFIXES = {".ch", ".uv", ".cg", ".sp"}

#: MassHunter DAD descriptor companions (``.cd`` indexes the matching
#: ``.cg``; ``.sd`` indexes the matching ``.sp``). They are layout metadata,
#: not channel data, and are rejected as loose targets with the same
#: :class:`UnsupportedFormatError` the registry raises for them.
_AUX_DESCRIPTOR_SUFFIXES = {".cd", ".sd"}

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


def _nearest_vendor_bundle(target: Path) -> Path:
    """Locate the vendor bundle directory that owns a loose channel file.

    ChemStation channels sit next to the bundle root, but MassHunter DAD
    channels live one level deeper under ``AcqData/``; the backend reads the
    ``.d`` bundle, not the inner AcqData folder. Walk up to the nearest
    ancestor whose directory name carries a ``.d`` suffix. If no such
    ancestor exists (e.g. an injected fake-backend test layout), fall back
    to the immediate parent, preserving the original behavior.
    """
    parent = target.parent
    if parent.suffix.lower() == ".d":
        return parent
    for ancestor in parent.parents:
        if ancestor.suffix.lower() == ".d":
            return ancestor
    return parent


def _parse_axis_label(
    label: Any, *, name: str, index: int, detector: Optional[str]
) -> Optional[float]:
    """Parse one vendor y-axis label to a wavelength number.

    FID, ELSD, CAD, RID and bare analog channels carry no wavelength;
    rainbow reports their y-axis as an empty-string array (``np.array([''])``).
    A missing/blank label therefore means "no axis value" and resolves to
    ``None`` instead of being coerced to float. A non-empty label that does
    not convert to a finite number is a corrupt/inconsistent acquisition and
    raises :class:`FormatError` (the classified error family); no bare
    ``ValueError`` leaks out of the reader.
    """
    if label is None:
        return None
    text = str(label).strip()
    if not text:
        return None
    try:
        value = float(text)
    except (TypeError, ValueError) as exc:
        raise FormatError(
            f"{name}: y-label {index} ({label!r}) is not a numeric axis value "
            f"for detector {detector or 'unstated'}"
        ) from exc
    if not np.isfinite(value):
        raise FormatError(
            f"{name}: y-label {index} ({label!r}) is not a finite axis value"
        )
    return value


class AgilentChromatographyReader(RawReader):
    """Reader for non-MS auxiliary channels of an Agilent ``.d`` directory.

    The backend is opened eagerly in the constructor (same lifecycle as the
    other readers): the path is validated and the bundle decoded before the
    reader is handed out. After :meth:`close`, every read access raises.

    Parameters
    ----------
    path:
        Path to the Agilent ``.d`` directory, or a standalone ``.ch`` /
        ``.uv`` / ``.cg`` / ``.sp`` channel file. In the single-file case the
        reader opens the parent bundle through the backend and decodes only
        the requested target channel; :attr:`metadata.source` keeps the
        original file path.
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
        self._single_file = self._path.is_file()
        self._target: Optional[Path] = None
        self._target_files: list[Any] = []
        self._datadir: Any = self._open_backend()
        self._metadata = self._build_metadata()

    # -- lifecycle ---------------------------------------------------------

    def _open_backend(self) -> Any:
        """Validate the path and decode the bundle through the backend."""
        if self._single_file:
            suffix = self._path.suffix.lower()
            if suffix in _AUX_DESCRIPTOR_SUFFIXES:
                raise UnsupportedFormatError(
                    f"{self._path.name!r} is a DAD descriptor companion "
                    f"({suffix}), not a standalone auxiliary channel; open "
                    "its matching .d bundle instead"
                )
            if suffix not in _AUX_FILE_SUFFIXES:
                raise UnsupportedFormatError(
                    f"not an auxiliary channel file: {self._path!s}; "
                    "expected a .ch/.uv/.cg/.sp file or a .d directory"
                )
            bundle = _nearest_vendor_bundle(self._path)
            self._target = self._path
        else:
            bundle = self._path

        if self._backend is None and not bundle.is_dir():
            raise UnsupportedFormatError(
                f"not a directory: {bundle!s}; Agilent auxiliary channels "
                "live inside a .d directory"
            )

        if self._backend is None:
            rb = _import_rainbow()
            self._rb_module = rb
            try:
                datadir = rb.read(str(bundle))
            except (UnsupportedFormatError, FormatError):
                raise
            except Exception as exc:  # rainbow decode failure / unsupported variant
                raise FormatError(
                    f"rainbow could not parse {bundle!s}: {exc}"
                ) from exc
        else:
            try:
                datadir = self._backend(str(bundle))
            except (UnsupportedFormatError, FormatError):
                raise
            except Exception as exc:
                raise FormatError(
                    f"backend could not parse {bundle!s}: {exc}"
                ) from exc

        if datadir is None:
            raise FormatError(
                f"backend returned no data directory for {bundle!s}"
            )

        if self._single_file:
            self._target_files = self._select_target_files(datadir)
        return datadir

    def _select_target_files(self, datadir: Any) -> list[Any]:
        """Match the standalone channel against the bundle's datafiles.

        Exact, case-insensitive match on the resolved ``datafile.path`` when
        present (preferred), otherwise on ``datafile.name``. The rainbow
        1.10.0 ``DataFile`` exposes only ``name``; ``path`` is matched if a
        backend variant provides it.

        MassHunter DAD ``.cg`` files hold one block per signal on disk;
        rainbow exposes each block as a derived ``<stem><letter>.cg`` file.
        A loose ``<stem>.cg`` therefore also matches those per-signal derived
        names, and several matches are expected rather than ambiguous.
        A zero match, or a multi match outside that DAD per-signal rule,
        raises :class:`FormatError`.
        """
        assert self._target is not None
        target = self._target
        try:
            target_resolved = target.resolve()
        except OSError:
            target_resolved = target
        target_name = target.name.lower()
        target_suffix = target.suffix.lower()

        cg_derived: Optional[re.Pattern[str]] = None
        if target_suffix == ".cg":
            cg_derived = re.compile(
                rf"^{re.escape(target.stem.lower())}[A-Za-z]\.cg$"
            )

        path_matches: list[Any] = []
        name_matches: list[Any] = []
        seen: set[int] = set()
        for datafile in getattr(datadir, "datafiles", []) or []:
            if id(datafile) in seen:
                continue
            file_path = getattr(datafile, "path", None)
            if file_path:
                # A backend-provided path is matched by resolved path only;
                # the name fallback applies to path-less files (rainbow 1.10.0).
                try:
                    matched = (
                        Path(str(file_path)).resolve() == target_resolved
                    )
                except OSError:
                    matched = False
                if matched:
                    seen.add(id(datafile))
                    path_matches.append(datafile)
                continue
            df_name = str(getattr(datafile, "name", "")).lower()
            if df_name == target_name or (
                cg_derived is not None and cg_derived.match(df_name)
            ):
                seen.add(id(datafile))
                name_matches.append(datafile)
        # Resolved-path evidence wins; name matching is the fallback for
        # backends (rainbow 1.10.0) that do not expose ``DataFile.path``.
        matches = path_matches or name_matches

        if not matches:
            raise FormatError(
                f"no channel file matching {target.name!r} was found in "
                f"bundle {target.parent}"
            )
        # One loose DAD ``.cg`` legitimately serves several per-signal derived
        # files; every other multi match is ambiguous.
        derived_cg = target_suffix == ".cg" and cg_derived is not None and all(
            cg_derived.match(str(getattr(m, "name", "")).lower())
            for m in matches
        )
        if len(matches) > 1 and not derived_cg:
            names = [str(getattr(f, "name", "?")) for f in matches]
            raise FormatError(
                f"ambiguous match for {target.name!r}: {names}"
            )
        return matches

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
        if self._single_file:
            scope_files = self._target_files
        else:
            scope_files = list(getattr(self._datadir, "datafiles", []) or [])
        detectors = sorted(
            {
                _normalize_detector(getattr(f, "detector", None))
                for f in scope_files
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
        if self._single_file:
            datafiles = list(self._target_files)
        else:
            datafiles = list(getattr(self._datadir, "datafiles", []) or [])

        yielded = 0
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

            for chromatogram in self._chromatograms_from_file(datafile, detector):
                yielded += 1
                yield chromatogram

        if self._single_file and yielded == 0:
            assert self._target is not None
            raise FormatError(
                f"no auxiliary channel decoded from {self._target.name!r}"
            )

    # -- internal mapping -------------------------------------------------

    def _chromatograms_from_file(
        self, datafile: Any, detector: Optional[str]
    ) -> Iterator[Chromatogram]:
        name = str(getattr(datafile, "name", getattr(datafile, "path", "channel")))

        xlabels = np.asarray(getattr(datafile, "xlabels", None), dtype=np.float64)
        ylabels_raw = getattr(datafile, "ylabels", None)
        # Read y-labels as objects first: non-optical channels (FID/ELSD/CAD/
        # RID/bare analog) carry an empty vendor string instead of a wavelength.
        # Numeric coercion happens per label, only where an axis value is
        # expected; an empty label is not a parse failure.
        ylabels = np.atleast_1d(np.asarray(ylabels_raw, dtype=object))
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
        parsed_labels: list[Optional[float]] = [
            _parse_axis_label(label, name=name, index=j, detector=detector)
            for j, label in enumerate(ylabels)
        ]

        for j, (label_raw, label_num) in enumerate(
            zip(ylabels, parsed_labels)
        ):
            intensities = data[:, j]
            wavelength: Optional[float] = None
            if detector == "UV":
                if label_num is None:
                    raise FormatError(
                        f"{name}: UV channel carries an empty y-label; "
                        "a wavelength is required"
                    )
                wavelength = label_num
            # FLD: Ex/Em live in metadata; the single scalar `wavelength`
            # field is left unset rather than guessing which axis it is.
            # FID/ELSD/CAD/RID/analog: the empty vendor label is tolerated;
            # the trace keeps wavelength=None and the detector/signal labels
            # stay in metadata.

            if multi_column:
                if label_num is not None:
                    suffix = f"{label_num:g}"
                else:
                    suffix = str(label_raw).strip() or f"col{j}"
                chrom_id = f"{name}:{suffix}"
            else:
                chrom_id = name

            metadata = dict(base_metadata)
            metadata["wavelengths"] = [
                num if num is not None else raw
                for num, raw in zip(parsed_labels, ylabels)
            ]
            if multi_column:
                metadata["channel_label"] = (
                    label_num if label_num is not None else label_raw
                )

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
