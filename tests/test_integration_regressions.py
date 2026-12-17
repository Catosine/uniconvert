"""Integration regressions found by independent acceptance testing."""
from pathlib import Path

import numpy as np
import pytest

from agilent_raw import open_raw
from agilent_raw.base import RawReader
from agilent_raw.registry import load_reader_class

FIXTURES = Path(__file__).parent / "fixtures"


def test_masshunter_registry_exposes_raw_reader_contract():
    cls = load_reader_class("masshunter_openaraw")
    assert cls.__name__ == "MassHunterReader"
    assert issubclass(cls, RawReader)


def test_auxiliary_registry_exposes_raw_reader_contract():
    cls = load_reader_class("auxiliary")
    assert cls.__name__ == "AgilentChromatographyReader"
    assert issubclass(cls, RawReader)


@pytest.mark.real
def test_open_raw_real_acqdata_and_decode_first_scan():
    with open_raw(FIXTURES / "copper.D", backend="auto", centroid=True) as reader:
        assert isinstance(reader, RawReader)
        first = next(iter(reader))
        assert first.index == 0
        assert first.retention_time is not None
        assert first.mz_array.ndim == first.intensity_array.ndim == 1
        assert len(first.mz_array) == len(first.intensity_array)
        assert np.all(np.isfinite(first.mz_array))
        assert np.all(np.isfinite(first.intensity_array))


@pytest.mark.real
def test_open_raw_real_chemstation_ms():
    with open_raw(FIXTURES / "orange.D") as reader:
        assert isinstance(reader, RawReader)
        spectra = list(reader)
        assert spectra
        assert spectra[0].retention_time is not None
        assert sum(s.mz_array.size for s in spectra) > 0
