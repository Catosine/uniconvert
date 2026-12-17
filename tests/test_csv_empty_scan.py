"""CSV must not silently erase native empty acquisitions."""
import csv
import io

import numpy as np

from agilent_raw.models import Spectrum
from agilent_raw.writers.text import write_csv


def test_empty_scan_has_sentinel_row_but_zero_peak_count():
    empty = Spectrum(
        scan_id="copper:3",
        index=3,
        retention_time=2.37,
        ms_level=1,
        polarity="positive",
        mz_array=np.array([], dtype=np.float64),
        intensity_array=np.array([], dtype=np.float64),
    )
    output = io.StringIO()
    assert write_csv([empty], output) == 0
    rows = list(csv.DictReader(io.StringIO(output.getvalue())))
    assert len(rows) == 1
    assert rows[0]["scan_id"] == "copper:3"
    assert rows[0]["index"] == "3"
    assert float(rows[0]["retention_time_sec"]) == 2.37
    assert rows[0]["mz"] == ""
    assert rows[0]["intensity"] == ""


def test_empty_and_nonempty_scans_keep_distinct_identities():
    spectra = [
        Spectrum(scan_id="empty", index=0, retention_time=1.0,
                 mz_array=np.array([]), intensity_array=np.array([])),
        Spectrum(scan_id="peak", index=1, retention_time=2.0,
                 mz_array=np.array([100.0]), intensity_array=np.array([-1.0])),
    ]
    output = io.StringIO()
    assert write_csv(spectra, output) == 1
    rows = list(csv.DictReader(io.StringIO(output.getvalue())))
    assert [row["scan_id"] for row in rows] == ["empty", "peak"]
    assert rows[1]["intensity"] == "-1"
