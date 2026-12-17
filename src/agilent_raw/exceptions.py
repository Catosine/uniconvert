"""Exception hierarchy for :mod:`agilent_raw`.

All public failure types inherit from :class:`AgilentRawError` so callers can
catch the whole family with a single ``except`` clause.
"""
from __future__ import annotations

__all__ = [
    "AgilentRawError",
    "UnsupportedFormatError",
    "FormatError",
    "DependencyError",
]


class AgilentRawError(Exception):
    """Base class for every failure raised by agilent-raw."""


class UnsupportedFormatError(AgilentRawError):
    """The source container is not recognised, or its variant is unsupported.

    Raised for unknown file extensions, unrecognised ``.d`` layouts, or output
    formats the installation has no writer for.
    """


class FormatError(AgilentRawError):
    """The acquisition is corrupt, truncated, or internally inconsistent.

    Examples: zero-byte input, mismatched spectrum array lengths, non-finite
    signal values, or a manifest that declares scans the data cannot hold.
    """


class DependencyError(AgilentRawError, ImportError):
    """An optional dependency required by a reader or writer is missing.

    Inherits :class:`ImportError` so code that already imports the optional
    dependency keeps working with plain ``except ImportError`` handling.
    """
