"""Abstract reader interface shared by every input reader implementation."""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Iterator

from .models import Chromatogram, RunMetadata, Spectrum

__all__ = ["RawReader"]


class RawReader(ABC):
    """Context-managed, iterable source of spectra and chromatograms.

    Readers stream their contents lazily: :meth:`iter_spectra` and
    :meth:`iter_chromatograms` return iterators rather than materialised lists.
    The reader owns any open file handles and must release them through
    :meth:`close`; the context manager does so automatically.
    """

    @property
    @abstractmethod
    def metadata(self) -> RunMetadata:
        """Acquisition-level metadata for the opened source."""

    @abstractmethod
    def iter_spectra(self) -> Iterator[Spectrum]:
        """Yield spectra in acquisition order."""

    @abstractmethod
    def iter_chromatograms(self) -> Iterator[Chromatogram]:
        """Yield native chromatographic channels; may be empty."""

    def __iter__(self) -> Iterator[Spectrum]:
        """Iterable protocol aliases :meth:`iter_spectra`."""
        return self.iter_spectra()

    def close(self) -> None:
        """Release held resources. Default implementation is a no-op."""

    def __enter__(self) -> RawReader:
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.close()
