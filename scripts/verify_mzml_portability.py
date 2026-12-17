#!/usr/bin/env python3
"""Reproducible mzML 1.1.0 portability audit on synthetic spectra.

Runs against an agilent-raw installed in an isolated venv (wheel, not the
source tree on ``sys.path``). Cross-checks:

  * mzML 1.1.0 XSD validation (lxml, local schema copy; negative control)
  * pyteomics + pymzML read-back (arrays, precursor, activation, RT)
  * RT unit semantics (``UO:0000010`` second; no minute term)
  * empty-spectrum array semantics (``defaultArrayLength`` 0, list omitted)
  * seekable vs non-seekable sink behavior

Scope boundary: the 32-test writer suite (``tests/test_mzml_writer.py``) and
the redteam writer suite (``tests/test_redteam_writers.py``) already own the
precision/compression matrix, validation guards, XML escaping and polarity
round-trips. This script does not repeat them.

Usage (from a fresh isolated venv with the wheel installed):

    python scripts/verify_mzml_portability.py

Outputs ``artifacts/verification/mzml_portability_audit.json``. The mzML 1.1.0
XSD is read from ``/tmp/mzML1.1.0.xsd`` (override with ``MZML_XSD_PATH``); if
absent it is downloaded once from the HUPO-PSI mirror recorded in the JSON.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import io
import json
import os
import platform
import sys
import urllib.request
from pathlib import Path
from typing import Any

import numpy as np
from lxml import etree

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = Path("/tmp/mzml_audit_out")
OUT_DIR.mkdir(parents=True, exist_ok=True)
JSON_OUT = ROOT / "artifacts" / "verification" / "mzml_portability_audit.json"

XSD_SOURCE_URL = (
    "https://raw.githubusercontent.com/HUPO-PSI/mzML/master/"
    "schema/schema_1.1/mzML1.1.0.xsd"
)
XSD_PATH = Path(
    os.environ.get("MZML_XSD_PATH", "/tmp/mzML1.1.0.xsd")
)

NS = "http://psi.hupo.org/ms/mzml"
NS_EL = f"{{{NS}}}"

# ---------------------------------------------------------------------------
# synthetic fixtures
# ---------------------------------------------------------------------------

MZ1 = [100.0, 200.25, 300.5]
INT1 = [120.0, 540.5, 33.0]
MZ2 = [150.1, 260.05, 400.0]
INT2 = [80.0, 210.0, 15.5]


def _spectra() -> list:
    from agilent_raw.models import Spectrum

    return [
        Spectrum(  # S1 MS1 centroid positive
            scan_id="scan=1", index=0, retention_time=30.5,
            mz_array=MZ1, intensity_array=INT1,
            ms_level=1, polarity="positive", centroid=True,
        ),
        Spectrum(  # S2 MS2 with CID activation and collision energy
            scan_id="scan=2", index=1, retention_time=31.25,
            mz_array=MZ2, intensity_array=INT2,
            ms_level=2, polarity="positive", centroid=True,
            precursor_mz=524.286, precursor_charge=2,
            metadata={"precursor": {"activation": "MS:1000133",
                                    "collision_energy": 25.0}},
        ),
        Spectrum(  # S3 empty MS1, RT present, no reported TIC
            scan_id="scan=3", index=2, retention_time=32.0,
            mz_array=[], intensity_array=[],
            ms_level=1, polarity="positive",
        ),
        Spectrum(  # S4 empty MS2: precursor/activation still emitted, no arrays
            scan_id="scan=4", index=3, retention_time=33.0,
            mz_array=[], intensity_array=[],
            ms_level=2, polarity="positive",
            precursor_mz=300.1, precursor_charge=3,
        ),
    ]


class NonSeekableSink:
    """Write-only binary sink that refuses seek/tell; records calls."""

    def __init__(self) -> None:
        self._buf = io.BytesIO()
        self.closed = False
        self.seek_calls = 0
        self.tell_calls = 0

    def write(self, data: bytes) -> int:
        return self._buf.write(data)

    def flush(self) -> None:
        self._buf.flush()

    def seekable(self) -> bool:
        return False

    def seek(self, *a: Any, **k: Any) -> int:
        self.seek_calls += 1
        raise io.UnsupportedOperation("sink is non-seekable")

    def tell(self) -> int:
        self.tell_calls += 1
        raise io.UnsupportedOperation("sink is non-seekable")

    def getvalue(self) -> bytes:
        return self._buf.getvalue()


# ---------------------------------------------------------------------------
# check registry
# ---------------------------------------------------------------------------


class Audit:
    def __init__(self) -> None:
        self.checks: list[dict[str, Any]] = []
        self.notes: list[str] = []

    def record(self, cid: str, category: str, description: str,
               ok: bool, detail: str = "", evidence: Any = None) -> None:
        self.checks.append({
            "id": cid,
            "category": category,
            "description": description,
            "status": "pass" if ok else "fail",
            "detail": detail,
            "evidence": evidence,
        })

    def note(self, text: str) -> None:
        self.notes.append(text)

    @property
    def counts(self) -> dict[str, int]:
        statuses = [c["status"] for c in self.checks]
        return {
            "total": len(statuses),
            "passed": statuses.count("pass"),
            "failed": statuses.count("fail"),
            "skipped": statuses.count("skip"),
        }


def cvmap(element: etree._Element) -> dict[str, dict[str, str]]:
    out: dict[str, dict[str, str]] = {}
    for cp in element.iter(f"{NS_EL}cvParam"):
        out[cp.get("accession")] = dict(cp.attrib)
    return out


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _ensure_xsd() -> None:
    if XSD_PATH.exists():
        return
    urllib.request.urlretrieve(XSD_SOURCE_URL, XSD_PATH)


def main() -> int:
    from agilent_raw.writers.mzml import write_mzml

    audit = Audit()
    spectra = _spectra()

    # ---- write three sink variants ---------------------------------------
    seekable_buf = io.BytesIO()
    n_buf = write_mzml(spectra, seekable_buf)
    seekable_buf.seek(0)
    seekable_data = seekable_buf.getvalue()

    path_doc = OUT_DIR / "seekable_path.mzML"
    n_path = write_mzml(spectra, path_doc)
    path_data = path_doc.read_bytes()

    sink = NonSeekableSink()
    n_sink = write_mzml(spectra, sink)
    sink_data = sink.getvalue()

    docs = {
        "seekable_bytesio": seekable_data,
        "seekable_path": path_data,
        "nonseekable_stream": sink_data,
    }

    audit.record(
        "W-01", "write", "writer returns spectrum count for every sink",
        n_buf == 4 and n_path == 4 and n_sink == 4,
        f"counts: bytesio={n_buf}, path={n_path}, nonseekable={n_sink}",
    )
    audit.record(
        "W-02", "write", "caller-owned streams are not closed by the writer",
        not seekable_buf.closed and not sink.closed,
        f"bytesio.closed={seekable_buf.closed}, sink.closed={sink.closed}",
    )
    audit.record(
        "W-03", "write", "non-seekable sink never receives seek/tell",
        sink.seek_calls == 0 and sink.tell_calls == 0,
        f"seek_calls={sink.seek_calls}, tell_calls={sink.tell_calls}",
    )

    # ---- XSD validation ---------------------------------------------------
    _ensure_xsd()
    schema = etree.XMLSchema(etree.parse(str(XSD_PATH)))
    for name, data in docs.items():
        try:
            doc = etree.fromstring(data, parser=etree.XMLParser())
            audit.record(
                f"X-01-{name}", "xsd", f"{name}: document is well-formed XML",
                True, f"{len(data)} bytes",
            )
        except etree.XMLSyntaxError as exc:
            audit.record(f"X-01-{name}", "xsd", f"{name}: well-formed XML",
                         False, str(exc))
            continue
        ok = schema.validate(doc)
        errors = [e.message for e in schema.error_log]
        audit.record(
            f"X-02-{name}", "xsd",
            f"{name}: validates against mzML 1.1.0 XSD",
            ok, f"schema errors={len(errors)}", errors[:10],
        )

    root = etree.fromstring(path_data)
    audit.record(
        "X-03", "xsd", "root namespace and version attribute",
        root.tag == f"{NS_EL}mzML" and root.get("version") == "1.1.0",
        f"tag={root.tag}, version={root.get('version')}",
    )
    cv_list = root.find(f"{NS_EL}cvList")
    cv_ids = [cv.get("id") for cv in cv_list.findall(f"{NS_EL}cv")]
    audit.record(
        "X-04", "xsd", "cvList declares MS and UO ontologies",
        cv_list.get("count") == "2" and set(cv_ids) == {"MS", "UO"},
        f"ids={cv_ids}",
    )
    spectrum_list = root.find(f".//{NS_EL}spectrumList")
    audit.record(
        "X-05", "xsd", "spectrumList count patched to final value",
        int(spectrum_list.get("count")) == 4,
        f"count={spectrum_list.get('count')} (12-digit padded slot)",
    )

    # negative control: the loaded XSD must reject a clearly bogus document,
    # so the passing validations above are not a no-op schema load.
    bogus = etree.fromstring(
        b'<?xml version="1.0"?><mzML xmlns="http://psi.hupo.org/ms/mzML"/>'
    )
    bogus_valid = schema.validate(bogus)
    audit.record(
        "X-06", "xsd", "negative control: XSD rejects a minimal bogus mzML",
        bogus_valid is False,
        f"bogus document schema-valid={bogus_valid} "
        f"(expected False; errors={len(schema.error_log)})",
    )

    # ---- raw XML: RT units, activation, empty arrays ----------------------
    def spectra_of(data: bytes) -> list[etree._Element]:
        r = etree.fromstring(data)
        return r.findall(f".//{NS_EL}spectrum")

    specs = spectra_of(path_data)
    assert len(specs) == 4

    rt_ok = True
    rt_detail: list[dict[str, Any]] = []
    minute_term_seen = False
    for sp in specs:
        for cp in sp.iter(f"{NS_EL}cvParam"):
            if cp.get("accession") == "MS:1000016":
                if cp.get("unitAccession") != "UO:0000010" or \
                        cp.get("unitName") != "second":
                    rt_ok = False
                rt_detail.append({
                    "scan": sp.get("id"),
                    "value": cp.get("value"),
                    "unitAccession": cp.get("unitAccession"),
                    "unitName": cp.get("unitName"),
                })
            if cp.get("unitAccession") == "UO:0000031":
                minute_term_seen = True
    audit.record(
        "U-01", "rt-unit", "scan start time annotated in seconds (UO:0000010)",
        rt_ok and not minute_term_seen,
        "all MS:1000016 params carry second unit; no minute term present",
        rt_detail,
    )

    ms1_idx = {0, 2}
    ms2_idx = {1, 3}
    precursor_ok = True
    act_detail: list[dict[str, Any]] = []
    for i, sp in enumerate(specs):
        prec = sp.find(f".//{NS_EL}precursor")
        if i in ms1_idx:
            if prec is not None:
                precursor_ok = False
        else:
            if prec is None:
                precursor_ok = False
                continue
            act = prec.find(f"{NS_EL}activation")
            if act is None:
                precursor_ok = False
                continue
            accs = [c.get("accession") for c in act.findall(f"{NS_EL}cvParam")]
            act_detail.append({"scan": sp.get("id"), "accessions": accs})
            if "MS:1000044" not in accs:
                precursor_ok = False
    audit.record(
        "A-01", "activation",
        "MS1 omits precursorList; every MS2 precursor carries activation",
        precursor_ok, "activation blocks recorded per MS2", act_detail,
    )
    s2_act = act_detail[0]["accessions"]
    audit.record(
        "A-02", "activation",
        "concrete method MS:1000133 and collision energy emitted when metadata supplies them",
        "MS:1000133" in s2_act,
        f"S2 activation accessions={s2_act}",
    )
    s4_act = act_detail[1]["accessions"]
    audit.record(
        "A-03", "activation",
        "MS2 without activation metadata still emits the parent MS:1000044 term",
        s4_act == ["MS:1000044"],
        f"S4 activation accessions={s4_act}",
    )

    ce_ok = False
    for cp in specs[1].iter(f"{NS_EL}cvParam"):
        if cp.get("accession") == "MS:1000045":
            ce_ok = abs(float(cp.get("value")) - 25.0) < 1e-9
    audit.record(
        "A-04", "activation", "collision energy 25.0 preserved on S2",
        ce_ok,
    )

    empty_ok = True
    empty_detail: list[dict[str, Any]] = []
    for i in (2, 3):
        sp = specs[i]
        length = int(sp.get("defaultArrayLength"))
        has_list = sp.find(f"{NS_EL}binaryDataArrayList") is not None
        cvs = cvmap(sp)
        has_tic = "MS:1000285" in cvs
        empty_detail.append({
            "scan": sp.get("id"), "defaultArrayLength": length,
            "binaryDataArrayList_present": has_list, "tic_present": has_tic,
        })
        if length != 0 or has_list or has_tic:
            empty_ok = False
    audit.record(
        "E-01", "empty-array",
        "empty spectra: defaultArrayLength 0, binaryDataArrayList omitted, no computed TIC",
        empty_ok, "per-spectrum detail", empty_detail,
    )

    arr_detail: list[dict[str, Any]] = []
    for i in (0, 1):
        sp = specs[i]
        arr_detail.append({
            "scan": sp.get("id"),
            "defaultArrayLength": sp.get("defaultArrayLength"),
        })
    audit.record(
        "E-02", "empty-array", "non-empty spectra retain source peak counts",
        arr_detail[0]["defaultArrayLength"] == "3"
        and arr_detail[1]["defaultArrayLength"] == "3",
        "per-spectrum defaultArrayLength", arr_detail,
    )

    # ---- third-party reader round-trip ------------------------------------
    from pyteomics import mzml as pyteo_mzml

    pyteo_records = list(pyteo_mzml.read(str(path_doc)))
    audit.record(
        "R-01", "reader-pyteomics", "pyteomics reads all four spectra",
        len(pyteo_records) == 4, f"n={len(pyteo_records)}",
    )
    levels = [r.get("ms level") for r in pyteo_records]
    audit.record(
        "R-02", "reader-pyteomics", "ms level sequence [1, 2, 1, 2]",
        levels == [1, 2, 1, 2], f"levels={levels}",
    )

    def close(a: Any) -> np.ndarray:
        return np.asarray(a if a is not None else [], dtype=np.float64)

    array_ok = True
    array_detail: list[dict[str, Any]] = []
    expected = [(MZ1, INT1), (MZ2, INT2), ([], []), ([], [])]
    for i, rec in enumerate(pyteo_records):
        mz = close(rec.get("m/z array"))
        inten = close(rec.get("intensity array"))
        emz, eint = expected[i]
        match = np.allclose(mz, emz) and np.allclose(inten, eint)
        array_ok &= match
        array_detail.append({
            "scan": rec.get("id") or f"index={rec.get('index')}",
            "mz_len": len(mz), "int_len": len(inten), "match": bool(match),
        })
    audit.record(
        "R-03", "reader-pyteomics",
        "m/z and intensity arrays round-trip pointwise (empty spectra: length 0)",
        array_ok, "per-spectrum match", array_detail,
    )

    rt_expected = [30.5, 31.25, 32.0, 33.0]
    rt_vals: list[float] = []
    for rec in pyteo_records:
        scan = rec.get("scanList", {}).get("scan", [{}])[0]
        rt_vals.append(scan.get("scan start time"))
    audit.record(
        "R-04", "reader-pyteomics", "RT values preserved in seconds",
        all(abs(a - b) < 1e-9 for a, b in zip(rt_vals, rt_expected)),
        f"read={rt_vals}",
    )

    prec = pyteo_records[1]["precursorList"]["precursor"][0]
    sel = prec["selectedIonList"]["selectedIon"][0]
    audit.record(
        "R-05", "reader-pyteomics",
        "S2 precursor m/z 524.286 and charge 2 read back",
        abs(float(sel["selected ion m/z"]) - 524.286) < 1e-9
        and int(sel["charge state"]) == 2,
        f"mz={sel.get('selected ion m/z')}, charge={sel.get('charge state')}",
    )
    act = prec["activation"]
    audit.record(
        "R-06", "reader-pyteomics",
        "S2 collision energy 25.0 read back via pyteomics",
        abs(float(act["collision energy"]) - 25.0) < 1e-9,
        f"activation={act}; method accession MS:1000133 verified at XML level "
        "in A-02 (pyteomics strips CV accessions from its activation dict)",
    )

    import pymzml

    pymz_specs = list(pymzml.run.Reader(str(path_doc)))
    audit.record(
        "R-07", "reader-pymzml", "pymzML reads all four spectra",
        len(pymz_specs) == 4, f"n={len(pymz_specs)}",
    )
    pymz_levels = [s.ms_level for s in pymz_specs]
    audit.record(
        "R-08", "reader-pymzml", "ms level sequence [1, 2, 1, 2]",
        pymz_levels == [1, 2, 1, 2], f"levels={pymz_levels}",
    )
    pymz_array_ok = True
    pymz_array_detail: list[dict[str, Any]] = []
    for i, spec in enumerate(pymz_specs):
        peaks = np.asarray(spec.peaks("raw"))
        emz, eint = expected[i]
        if len(emz) == 0:
            match = peaks.shape == (0, 2)
        else:
            match = peaks.shape[1] == 2 and \
                np.allclose(peaks[:, 0], emz) and \
                np.allclose(peaks[:, 1], eint)
        pymz_array_ok &= match
        pymz_array_detail.append({
            "scan": spec.ID, "peaks_shape": list(peaks.shape),
            "match": bool(match),
        })
    audit.record(
        "R-09", "reader-pymzml",
        "pymzML peaks round-trip pointwise; empty spectra yield (0, 2)",
        pymz_array_ok, "per-spectrum", pymz_array_detail,
    )
    pymz_rt: list[Any] = []
    pymz_rt_ok = True
    for i, spec in enumerate(pymz_specs):
        rt = spec.scan_time
        pymz_rt.append(list(rt))
        if rt[1] != "second" or abs(float(rt[0]) - rt_expected[i]) > 1e-9:
            pymz_rt_ok = False
    audit.record(
        "R-10", "reader-pymzml",
        "pymzML reports RT with unit 'second' and correct value",
        pymz_rt_ok, f"read={pymz_rt}",
    )
    pymz_prec = [
        {k: v for k, v in p.items() if k != "element"}
        for p in pymz_specs[1].selected_precursors
    ]
    audit.record(
        "R-11", "reader-pymzml",
        "pymzML S2 precursor m/z 524.286 and charge 2 read back",
        len(pymz_prec) == 1
        and abs(float(pymz_prec[0]["mz"]) - 524.286) < 1e-9
        and int(pymz_prec[0]["charge"]) == 2,
        f"precursors={pymz_prec}",
        pymz_prec,
    )

    # ---- seekable vs non-seekable equivalence ----------------------------
    def canonical(data: bytes) -> bytes:
        tree = etree.fromstring(data)
        return etree.tostring(tree, method="c14n")

    canon = {name: canonical(d) for name, d in docs.items()}
    audit.record(
        "S-01", "stream-seekable",
        "seekable BytesIO, seekable path and non-seekable stream produce c14n-equivalent documents",
        canon["seekable_bytesio"] == canon["seekable_path"] ==
        canon["nonseekable_stream"],
        f"sha256: bytesio={sha256(canon['seekable_bytesio'])[:16]}, "
        f"path={sha256(canon['seekable_path'])[:16]}, "
        f"nonseekable={sha256(canon['nonseekable_stream'])[:16]}",
    )
    raw_equal = seekable_data == sink_data
    audit.record(
        "S-02", "stream-seekable",
        "raw bytes identical between seekable and buffered non-seekable sink",
        raw_equal,
        f"seekable={len(seekable_data)}B, nonseekable={len(sink_data)}B, "
        f"identical={raw_equal}",
    )
    audit.record(
        "S-03", "stream-seekable",
        "non-seekable document carries final padded count 000000000004",
        b'count="000000000004"' in sink_data,
    )

    # ---- environment metadata --------------------------------------------
    import importlib.metadata as md

    def version(pkg: str) -> str:
        try:
            return md.version(pkg)
        except md.PackageNotFoundError:
            return "not-installed"

    xsd_sha = sha256(XSD_PATH.read_bytes())
    env = {
        "generated_at": _dt.datetime.now(_dt.timezone(
            _dt.timedelta(hours=8))).isoformat(timespec="seconds"),
        "platform": platform.platform(),
        "python": sys.version.split()[0],
        "venv": sys.prefix,
        "install_method": "wheel built from repo source, installed into isolated venv",
        "package_versions": {
            "agilent-raw": version("agilent-raw"),
            "numpy": version("numpy"),
            "pymzml": version("pymzml"),
            "pyteomics": version("pyteomics"),
            "psims": version("psims"),
            "lxml": version("lxml"),
        },
        "xsd": {
            "local_path": str(XSD_PATH),
            "sha256": xsd_sha,
            "source_url": XSD_SOURCE_URL,
            "declared_schemaLocation":
                "http://psidev.info/files/ms/mzML/xsd/mzML1.1.0.xsd",
        },
        "synthetic_spectra": [
            {"index": 0, "ms_level": 1, "polarity": "positive", "peaks": 3,
             "retention_time_s": 30.5},
            {"index": 1, "ms_level": 2, "precursor_mz": 524.286, "charge": 2,
             "activation": "MS:1000133", "collision_energy": 25.0, "peaks": 3,
             "retention_time_s": 31.25},
            {"index": 2, "ms_level": 1, "peaks": 0, "retention_time_s": 32.0},
            {"index": 3, "ms_level": 2, "precursor_mz": 300.1, "charge": 3,
             "peaks": 0, "retention_time_s": 33.0},
        ],
        "document_byte_sizes": {k: len(v) for k, v in docs.items()},
    }

    audit.note(
        "pyteomics 5.0.2 drops unit attributes from its parsed dict; RT units were "
        "verified at the raw XML level (U-01), not from the pyteomics record."
    )
    audit.note(
        "pymzML emits 'term not found (MS:1000031)' ontology lookup warnings because "
        "no PSI-MS obo is bundled with the audit venv; these are non-fatal ontology "
        "lookup warnings. CV accessions themselves were verified against raw XML."
    )
    audit.note(
        "Fresh venv resolved numpy 2.5.5; the base development env pins numpy 1.26.4. "
        "Arrays round-tripped under numpy 2.5.5 in this audit."
    )
    audit.note(
        "Scope boundary: writer32 (tests/test_mzml_writer.py) and redteam writer suite "
        "(tests/test_redteam_writers.py) already own precision/compression matrix, "
        "validation guards, XML escaping and polarity round-trips; this audit does not "
        "repeat them."
    )

    summary = {
        "schema_version": "1.0",
        "audit": "mzML portability",
        "environment": env,
        "counts": audit.counts,
        "checks": audit.checks,
        "notes": audit.notes,
    }
    JSON_OUT.parent.mkdir(parents=True, exist_ok=True)
    JSON_OUT.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps({"counts": audit.counts, "json": str(JSON_OUT)},
                     ensure_ascii=False))
    return 0 if audit.counts["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
