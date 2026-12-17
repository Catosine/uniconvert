"""Core public API for reading and converting Agilent raw acquisitions.

The public surface is split into:

* :mod:`agilent_raw.models` — :class:`Spectrum`, :class:`Chromatogram`,
  :class:`RunMetadata`, :class:`ConversionResult`.
* :mod:`agilent_raw.base` — :class:`RawReader` reader interface.
* :mod:`agilent_raw.registry` — :func:`open_raw` container auto-detection.
* :mod:`agilent_raw.convert` — high-level streaming conversion, imported lazily
  on first call so the core package does not pull in writers at load time.
"""
from __future__ import annotations

from typing import Any

from .base import RawReader
from .exceptions import (
    AgilentRawError,
    DependencyError,
    FormatError,
    UnsupportedFormatError,
)
from .models import Chromatogram, ConversionResult, RunMetadata, Spectrum
from .registry import open_raw
# The conversion module itself lazy-loads all writers. Importing this thin
# function eagerly avoids Python replacing ``agilent_raw.convert`` with the
# same-named submodule after the first call.
from .convert import convert

__all__ = [
    # Data model
    "Spectrum",
    "Chromatogram",
    "RunMetadata",
    "ConversionResult",
    # Reader interface
    "RawReader",
    # Factory
    "open_raw",
    # Errors
    "AgilentRawError",
    "UnsupportedFormatError",
    "FormatError",
    "DependencyError",
    "convert",
]

__version__ = "0.1.0"
