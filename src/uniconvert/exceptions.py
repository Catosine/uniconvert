"""Exception hierarchy for :mod:`uniconvert`.

All public failure types inherit from :class:`UniConvertError` so callers can
catch the whole family with a single ``except`` clause.
"""
from __future__ import annotations

__all__ = [
    "UniConvertError",
    "UnsupportedFormatError",
    "FormatError",
    "DependencyError",
    "OperationCancelledError",
]


class UniConvertError(Exception):
    """Base class for every failure raised by uniconvert."""


class UnsupportedFormatError(UniConvertError):
    """The source container is not recognised, or its variant is unsupported.

    Raised for unknown file extensions, unrecognised ``.d`` layouts, or output
    formats the installation has no writer for.
    """


class FormatError(UniConvertError):
    """The acquisition is corrupt, truncated, or internally inconsistent.

    Examples: zero-byte input, mismatched spectrum array lengths, non-finite
    signal values, or a manifest that declares scans the data cannot hold.
    """


class DependencyError(UniConvertError, ImportError):
    """An optional dependency required by a reader or writer is missing.

    Inherits :class:`ImportError` so code that already imports the optional
    dependency keeps working with plain ``except ImportError`` handling.
    """


class OperationCancelledError(UniConvertError):
    """Cooperative cancellation requested through the caller's predicate.

    Raised when the ``should_cancel`` callable supplied to
    :func:`uniconvert.convert` reports that the conversion must stop. The
    standard cleanup path removes the staged partial and rolls back any
    committed sidecar, so no half-written destination survives.
    """
