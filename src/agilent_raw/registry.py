"""Reader registry, container auto-detection, and the :func:`open_raw` factory.

Reader implementations live in :mod:`agilent_raw.readers.*` and are imported
lazily: this module never imports them at package load time, so the core API
remains importable while individual readers (and their optional dependencies)
are still being developed.

Container detection (evidence, checked in this order):

* Legacy ChemStation MSD data: standalone ``data.ms`` / ``MSD1.ms`` /
  ``dataSim.ms`` binaries, either next to a ``.d`` folder or as a single
  file. A top-level ``*.ms`` channel is legacy evidence and wins over a
  co-located ``AcqData/`` copy folder.
* MassHunter modern layout: a ``.d`` directory containing an ``AcqData/``
  folder with ``Contents.xml``, ``MSScan.bin``, ``MSPeak.bin``, ... — see
  https://github.com/Sigilweaver/OpenARaw/blob/main/docs/docs/format/overview.md
  — routed only when no legacy ``*.ms`` channel sits at the bundle top level.
* Auxiliary chromatography channels: ``.ch`` / ``.uv`` / ``.cg`` / ``.sp``
  binaries (UV / FLD / FID ...). They live inside a ``.d`` directory, but a
  loose standalone channel file also routes to the auxiliary reader, which
  opens the parent bundle through the backend and keeps only the requested
  target channel. MassHunter DAD descriptor companions ``.cd`` / ``.sd`` are
  layout metadata, not channels, and are rejected as loose targets.

Mixed bundles
-------------

Some real acquisitions (e.g. a GC-MS ``.D`` that keeps its legacy
``data.ms`` / ``dataSim.ms`` alongside a copied ``AcqData/`` folder) carry
both layouts. Default detection follows the legacy ``.ms`` layout, because
that is the original acquisition the vendor instrument wrote; the
``AcqData/`` copy may be a re-export with its own stride/compression
variants. When a caller deliberately needs the MassHunter reader for such a
mixed bundle, force the registered reader key explicitly::

    open_raw(path, reader="masshunter_openaraw")

``reader`` selects the container reader above; the MassHunter reader's own
``backend`` option (``auto`` / ``openaraw`` / ``rainbow``) is a separate,
reader-level engine choice and is forwarded as a normal reader option.
"""
from __future__ import annotations

import os
from importlib import import_module
from pathlib import Path
from typing import Any

from .base import RawReader
from .exceptions import (
    AgilentRawError,
    DependencyError,
    FormatError,
    UnsupportedFormatError,
)

__all__ = ["READER_ENTRY_POINTS", "detect_reader", "load_reader_class", "open_raw"]

#: MS payload files inside an ``AcqData/`` folder. Their presence marks a
#: modern MassHunter MS acquisition; a bundle without them may be a DAD-only
#: AcqData layout that belongs to the auxiliary reader.
_MS_PAYLOAD_FILES = {"msscan.bin", "mspeak.bin", "msprofile.bin"}

#: Decodable auxiliary channel extensions. rainbow exposes these as
#: ``DataFile`` entries: ChemStation ``.ch`` / ``.uv`` and MassHunter DAD
#: ``.cg`` (chromatogram signal) / ``.sp`` (spectra cube).
_AUX_CHANNEL_SUFFIXES = {".ch", ".uv", ".cg", ".sp"}

#: MassHunter DAD descriptor companions. A ``.cd`` indexes the signals in
#: the matching ``.cg``; an ``.sd`` indexes the records in the matching
#: ``.sp``. They are layout metadata, never channel data, and rainbow does
#: not list them as datafiles. They are rejected as loose targets rather
#: than routed to the auxiliary reader.
_AUX_DESCRIPTOR_SUFFIXES = {".cd", ".sd"}

#: Reader key -> (module path, class name). Resolved on first use.
READER_ENTRY_POINTS: dict[str, tuple[str, str]] = {
    "masshunter_openaraw": (
        "agilent_raw.readers.masshunter_openaraw",
        "MassHunterReader",
    ),
    "chemstation_ms": (
        "agilent_raw.readers.chemstation_ms",
        "ChemStationMSReader",
    ),
    "auxiliary": (
        "agilent_raw.readers.auxiliary",
        "AgilentChromatographyReader",
    ),
}


def _resolve_source(path: str | os.PathLike[str]) -> Path:
    source = Path(path)
    if not source.exists():
        raise AgilentRawError(f"Source path does not exist: {source}")
    return source


def _index_casefold_unique(source: Path) -> dict[str, Path]:
    """Index directory entries by :meth:`str.casefold`.

    Two on-disk entries that casefold to the same name are indistinguishable
    on a case-insensitive volume; the detector must not silently keep the last
    filesystem entry. A case-variant duplicate raises :class:`FormatError`.
    Matching is exact after casefold — no suffix/prefix fuzzy match.
    """
    grouped: dict[str, list[Path]] = {}
    for entry in source.iterdir():
        grouped.setdefault(entry.name.casefold(), []).append(entry)
    for matches in grouped.values():
        if len(matches) > 1:
            raise FormatError(
                f"Ambiguous {matches[0].name!r}: {len(matches)} case-variant "
                f"entries in {source}; expected exactly one"
            )
    return {key: matches[0] for key, matches in grouped.items()}


def detect_reader(path: str | os.PathLike[str]) -> str:
    """Identify the reader key for *path* without importing the reader.

    Raises:
        AgilentRawError: The path does not exist.
        FormatError: The source is an empty file or an empty directory.
        UnsupportedFormatError: The container shape is not recognised.
    """
    source = _resolve_source(path)

    if source.is_file():
        if source.stat().st_size == 0:
            raise FormatError(f"Source file is empty: {source}")
        suffix = source.suffix.lower()
        if suffix == ".ms":
            return "chemstation_ms"
        if suffix in _AUX_CHANNEL_SUFFIXES:
            # A loose channel file routes to the auxiliary reader, which
            # opens the parent bundle and keeps only this target channel.
            return "auxiliary"
        if suffix in _AUX_DESCRIPTOR_SUFFIXES:
            raise UnsupportedFormatError(
                f"{source.name!r} is a DAD descriptor companion "
                f"({suffix}), not a standalone auxiliary channel; open its "
                "matching .d bundle instead"
            )
        raise UnsupportedFormatError(
            f"Unsupported raw file {source.name!r} (extension {suffix or '<none>'!r})"
        )

    if source.is_dir():
        try:
            entries = _index_casefold_unique(source)
        except PermissionError as exc:
            raise FormatError(f"Cannot read directory {source}: {exc}") from exc
        if not entries:
            raise FormatError(f"Source directory is empty: {source}")

        # Legacy ChemStation MSD: one or more top-level .ms binaries
        # (data.ms / MSD1.ms / dataSim.ms ...). Legacy evidence wins even when
        # an AcqData copy folder coexists in the same mixed bundle.
        if any(
            entry.is_file() and entry.suffix.lower() == ".ms"
            for entry in entries.values()
        ):
            return "chemstation_ms"
        # MassHunter: AcqData manifest folder present, no legacy .ms above.
        # A DAD-only AcqData layout (e.g. bronze: DAD*.cg/.sp but no
        # MSScan.bin / MSProfile.bin / MSPeak.bin) routes to the auxiliary
        # reader; any MS payload keeps the MassHunter reader.
        acqdir = entries.get("acqdata")
        if acqdir is not None and acqdir.is_dir():
            try:
                acq_entries = list(acqdir.iterdir())
            except PermissionError as exc:
                raise FormatError(f"Cannot read directory {acqdir}: {exc}") from exc
            has_ms_payload = any(
                e.is_file() and e.name.casefold() in _MS_PAYLOAD_FILES
                for e in acq_entries
            )
            has_aux_evidence = any(
                e.is_file() and e.suffix.lower() in _AUX_CHANNEL_SUFFIXES
                for e in acq_entries
            )
            if has_ms_payload or not has_aux_evidence:
                return "masshunter_openaraw"
            return "auxiliary"
        # Auxiliary-only bundle: chromatography channel binaries.
        if any(
            entry.is_file() and entry.suffix.lower() in _AUX_CHANNEL_SUFFIXES
            for entry in entries.values()
        ):
            return "auxiliary"
        raise UnsupportedFormatError(
            f"Unrecognised acquisition container: {source} "
            "(expected AcqData/, data.ms, MSD1.ms, *.ms, or *.ch)"
        )

    raise UnsupportedFormatError(f"Source is neither a file nor a directory: {source}")


def load_reader_class(reader_key: str) -> type[RawReader]:
    """Import and return the reader class registered under *reader_key*."""
    if reader_key not in READER_ENTRY_POINTS:
        raise UnsupportedFormatError(f"Unknown reader key: {reader_key!r}")
    module_name, class_name = READER_ENTRY_POINTS[reader_key]
    try:
        module = import_module(module_name)
    except ImportError as exc:
        raise DependencyError(
            f"Reader {reader_key!r} is unavailable because its dependency could "
            f"not be imported: {exc}"
        ) from exc
    reader_cls = getattr(module, class_name, None)
    if reader_cls is None:
        raise DependencyError(
            f"Reader module {module_name!r} does not expose {class_name}"
        )
    return reader_cls


def open_raw(
    path: str | os.PathLike[str],
    *,
    reader: str | None = None,
    **options: Any,
) -> RawReader:
    """Open an Agilent acquisition, auto-detecting the container format.

    Args:
        path: ``.d`` directory, or a standalone ``.ms`` / ``.ch`` / ``.uv``
        channel file.
        reader: Force a registered reader key (``chemstation_ms``,
            ``masshunter_openaraw``, ``auxiliary``). Only needed for mixed
            bundles where the legacy-first detection rule does not match the
            caller's intent; detection runs automatically when ``None``.
        **options: Reader-specific options forwarded to the reader constructor.

    Returns:
        An opened :class:`~agilent_raw.base.RawReader` instance. Callers should
        use it as a context manager or :meth:`close` it explicitly.

    Raises:
        UnsupportedFormatError: ``reader`` names a key that is not registered.
    """
    source = _resolve_source(path)
    if reader is not None:
        if reader not in READER_ENTRY_POINTS:
            raise UnsupportedFormatError(f"Unknown reader key: {reader!r}")
        reader_key = reader
    else:
        reader_key = detect_reader(source)
    reader_cls = load_reader_class(reader_key)
    reader_instance = reader_cls(source, **options)
    if not isinstance(reader_instance, RawReader):
        raise DependencyError(
            f"Reader {reader_key!r} did not return a RawReader instance"
        )
    return reader_instance
