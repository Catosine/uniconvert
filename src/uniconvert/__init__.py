"""Core public API for reading and converting Agilent raw acquisitions.

The public surface is split into:

* :mod:`uniconvert.models` — :class:`Spectrum`, :class:`Chromatogram`,
  :class:`RunMetadata`, :class:`ConversionResult`.
* :mod:`uniconvert.base` — :class:`RawReader` reader interface.
* :mod:`uniconvert.registry` — :func:`open_raw` container auto-detection.
* :mod:`uniconvert.convert` — high-level streaming conversion; its lightweight
  dispatcher is loaded with the package, while all writers remain lazy.
"""
from __future__ import annotations

import sys
from typing import Any

from .base import RawReader
from .exceptions import (
    UniConvertError,
    DependencyError,
    FormatError,
    OperationCancelledError,
    UnsupportedFormatError,
)
from .models import Chromatogram, ConversionResult, RunMetadata, Spectrum
from .registry import open_raw
# Loading this lightweight dispatcher does not import any writer. Define the
# public wrapper below afterwards, so it wins over the same-named submodule
# attribute installed by Python's import machinery.
from .convert import convert as _default_convert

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
    "UniConvertError",
    "UnsupportedFormatError",
    "FormatError",
    "DependencyError",
    "OperationCancelledError",
    "convert",
]

__version__ = "0.2.0rc1"


def convert(*args: Any, **kwargs: Any) -> ConversionResult:
    """Call the current converter module without exposing it as the public API.

    Looking up ``sys.modules`` on every call preserves normal monkeypatching and
    lazy-delegation tests. The module was already loaded above, so later imports
    cannot replace this function with a module object between calls.
    """
    module = sys.modules.get(__name__ + ".convert")
    implementation = getattr(module, "convert", _default_convert)
    return implementation(*args, **kwargs)
