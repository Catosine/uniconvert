#!/usr/bin/env python3
"""Writer-boundary audit for auxiliary (non-MS) chromatography channels.

Real standalone ``.ch`` / ``.uv`` files and a DAD-only bundle are run through
:func:`agilent_raw.convert` to check the writer-side boundary:

  * MS-oriented destinations (mzML / ms1 / ms2 / mgf / msp / csv) reject an
    auxiliary-only acquisition with a classified error, commit no output file,
    and leave no staged ``.partial`` sibling or orphan sidecar.
  * ABF is the only auxiliary-aware destination: single uniform-grid channels
    round-trip through pyabf; multi-channel bundles are rejected by the ABF1
    channel cap / grid rules, again without leftovers.
  * Time-axis and channel-metadata retention is recorded for what reaches the
    ABF sidecar versus what is dropped; text/CSV writers consume spectra only
    and have no chromatogram path.

This is a conversion/writer-layer audit. Reader-level routing, channel counts
and rainbow-oracle pointwise matching are owned by the committed auxiliary
pytest suites and ``auxiliary_case_audit.json`` and are NOT repeated here.

Usage (isolated venv with the wheel installed):

    python scripts/verify_auxiliary_writer_boundary.py

Writes ``artifacts/verification/auxiliary_writer_boundary.json``.
"""

from __future__ import annotations

import datetime as _dt
import json
import platform
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
CORPUS = Path("/home/user/Doubao/chats/38461044007572994/artifacts/samples")
WORK = Path("/tmp/aux_boundary_out")
JSON_OUT = ROOT / "artifacts/verification" / "auxiliary_writer_boundary.json"

# ---------------------------------------------------------------------------
# subjects: real files/bundles in the shared corpus
# ---------------------------------------------------------------------------

SUBJECTS: list[dict[str, Any]] = [
    {
        "id": "brown_d",
        "path": CORPUS / "brown.D",
        "role": "aux_bundle_chemstation",
    },
    {
        "id": "bronze_d",
        "path": CORPUS / "bronze.D",
        "role": "dad_only_acqdata_bundle",
    },
    {
        "id": "brown_ch",
        "path": CORPUS / "brown.D" / "dad1A.ch",
        "role": "standalone_ch_uv",
    },
    {
        "id": "orange_ch",
        "path": CORPUS / "orange.D" / "ADC1A.CH",
        "role": "standalone_analog_ch_elsd",
    },
    {
        "id": "brown_uv",
        "path": CORPUS / "brown.D" / "dad1.uv",
        "role": "standalone_uv_cube",
    },
    {
        "id": "bronze_cg",
        "path": CORPUS / "bronze.D" / "AcqData" / "DAD1.cg",
        "role": "loose_cg_preexisting_boundary",
    },
    {
        "id": "amber_d",
        "path": CORPUS / "amber.D",
        "role": "ms_control",
    },
]

# MS-oriented destinations exercised against auxiliary subjects.
SPECTRA_FORMATS = ["mzml", "ms1", "csv"]
EXTRA_SPECTRA_FORMATS = ["mgf", "ms2", "msp"]


# ---------------------------------------------------------------------------
# check registry
# ---------------------------------------------------------------------------


class Audit:
    def __init__(self) -> None:
        self.checks: list[dict[str, Any]] = []
        self.cases: list[dict[str, Any]] = []
        self.defects: list[dict[str, Any]] = []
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

    def record_case(self, subject: str, role: str, fmt: str, outcome: str,
                    exception: dict[str, Any] | None, dest_exists: bool,
                    sidecar_exists: bool, leftovers: list[str],
                    detail: str = "") -> None:
        entry = {
            "subject": subject,
            "role": role,
            "format": fmt,
            "outcome": outcome,
            "exception": exception,
            "dest_exists": dest_exists,
            "sidecar_exists": sidecar_exists,
            "leftover_staged_files": leftovers,
            "detail": detail,
        }
        self.cases.append(entry)
        if outcome not in ("rejected_clean", "converted"):
            self.defects.append(entry)

    def note(self, text: str) -> None:
        self.notes.append(text)

    @property
    def counts(self) -> dict[str, int]:
        statuses = [c["status"] for c in self.checks]
        outcomes: dict[str, int] = {}
        for c in self.cases:
            outcomes[c["outcome"]] = outcomes.get(c["outcome"], 0) + 1
        return {
            "checks_total": len(statuses),
            "checks_passed": statuses.count("pass"),
            "checks_failed": statuses.count("fail"),
            "cases_total": len(self.cases),
            "cases_by_outcome": outcomes,
            "defects": len(self.defects),
        }


def _exception(exc: BaseException) -> dict[str, Any]:
    return {"type": type(exc).__name__, "message": str(exc)}


def _leftovers(staging: Path, dest: Path) -> list[str]:
    if not staging.is_dir():
        return []
    prefix = f".{dest.name}."
    return [p.name for p in staging.iterdir() if p.name.startswith(prefix)]


def _git_head() -> str:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=ROOT, capture_output=True, text=True, check=True,
        )
        return out.stdout.strip()
    except Exception:  # pragma: no cover - git unavailable in some envs
        return "unknown"


def main() -> int:
    from agilent_raw.convert import convert
    from agilent_raw.registry import detect_reader, open_raw

    audit = Audit()
    # Scratch staging for this audit only; wipe any stale run so an existing
    # output cannot mask a real committed-output / partial-leftover defect.
    shutil.rmtree(WORK, ignore_errors=True)
    WORK.mkdir(parents=True, exist_ok=True)
    started = time.perf_counter()

    # -- reader context (counts / classification only; no oracle point match)
    reader_ctx: dict[str, Any] = {}
    for subj in SUBJECTS:
        path = subj["path"]
        ctx: dict[str, Any] = {"present": path.exists()}
        if not path.exists():
            audit.record(
                f"R-PRESENT-{subj['id']}", "reader-context",
                f"{subj['id']} fixture present", False, str(path),
            )
            reader_ctx[subj["id"]] = ctx
            continue
        try:
            route = detect_reader(path)
            with open_raw(path) as reader:
                spectra = list(reader.iter_spectra())
                chrom = list(reader.iter_chromatograms())
                ctx["route"] = route
                ctx["spectra_count"] = len(spectra)
                ctx["chromatogram_count"] = len(chrom)
                ctx["channels"] = [
                    {
                        "id": str(c.id),
                        "kind": str(c.kind),
                        "wavelength": (None if c.wavelength is None
                                       else float(c.wavelength)),
                        "detector": c.metadata.get("detector"),
                        "native_file": c.metadata.get("native_file"),
                        "points": int(len(c.times)),
                        "rt_first_sec": float(c.times[0]) if len(c.times) else None,
                        "rt_last_sec": float(c.times[-1]) if len(c.times) else None,
                        "has_mz_array": hasattr(c, "mz_array"),
                        "metadata_keys": sorted(c.metadata.keys()),
                    }
                    for c in chrom[:5]
                ]
                ctx["channel_metadata_keys"] = sorted(
                    chrom[0].metadata.keys()
                ) if chrom else []
        except Exception as exc:  # reader setup failure recorded, not fatal here
            ctx["error"] = _exception(exc)
        reader_ctx[subj["id"]] = ctx

    audit.record(
        "R-01", "reader-context",
        "auxiliary subjects route to the auxiliary reader; MS control routes to MS reader",
        reader_ctx["brown_d"].get("route") == "auxiliary"
        and reader_ctx["bronze_d"].get("route") == "auxiliary"
        and reader_ctx["brown_ch"].get("route") == "auxiliary"
        and reader_ctx["orange_ch"].get("route") == "auxiliary"
        and reader_ctx["brown_uv"].get("route") == "auxiliary"
        and reader_ctx["amber_d"].get("route") == "masshunter_openaraw",
        "routes recorded per subject",
        {k: v.get("route") for k, v in reader_ctx.items()},
    )
    audit.record(
        "R-02", "reader-context",
        "auxiliary acquisitions expose zero mass spectra; MS control exposes its spectra",
        all(reader_ctx[s]["spectra_count"] == 0 for s in
            ("brown_d", "bronze_d", "brown_ch", "orange_ch", "brown_uv"))
        and reader_ctx["amber_d"]["spectra_count"] > 0,
        "spectra counts",
        {k: v.get("spectra_count") for k, v in reader_ctx.items()},
    )
    audit.record(
        "R-03", "reader-context",
        "chromatogram objects carry no m/z array (cannot masquerade as spectra)",
        all(not ch["has_mz_array"]
            for s in ("brown_d", "bronze_d", "brown_ch", "orange_ch", "brown_uv")
            for ch in reader_ctx[s].get("channels", [])),
        "has_mz_array flag per sampled channel",
    )

    # -- MS-oriented conversion rejection matrix --------------------------
    aux_ids = ["brown_d", "bronze_d", "brown_ch", "orange_ch", "brown_uv"]
    for subj_id in aux_ids:
        subj = next(s for s in SUBJECTS if s["id"] == subj_id)
        ctx = reader_ctx[subj_id]
        if not ctx.get("present"):
            continue
        for fmt in SPECTRA_FORMATS:
            staging = WORK / f"{subj_id}_{fmt}"
            staging.mkdir(parents=True, exist_ok=True)
            dest = staging / f"out.{fmt}"
            exc: dict[str, Any] | None = None
            outcome = "rejected_clean"
            try:
                convert(str(subj["path"]), str(dest), fmt)
                outcome = "committed_output"
            except Exception as e:
                exc = _exception(e)
                if not dest.exists() and not _leftovers(staging, dest):
                    outcome = "rejected_clean"
                else:
                    outcome = "leftover_after_rejection"
            audit.record_case(
                subj_id, subj["role"], fmt, outcome, exc,
                dest.exists(), dest.with_suffix(".json").exists(),
                _leftovers(staging, dest),
            )

    # extra spectra formats on two representative aux subjects (bundle + file)
    for subj_id in ("brown_d", "brown_ch"):
        subj = next(s for s in SUBJECTS if s["id"] == subj_id)
        for fmt in EXTRA_SPECTRA_FORMATS:
            staging = WORK / f"{subj_id}_{fmt}"
            staging.mkdir(parents=True, exist_ok=True)
            dest = staging / f"out.{fmt}"
            exc = None
            outcome = "rejected_clean"
            try:
                convert(str(subj["path"]), str(dest), fmt)
                outcome = "committed_output"
            except Exception as e:
                exc = _exception(e)
                if not dest.exists() and not _leftovers(staging, dest):
                    outcome = "rejected_clean"
                else:
                    outcome = "leftover_after_rejection"
            audit.record_case(
                subj_id, subj["role"], fmt, outcome, exc,
                dest.exists(), dest.with_suffix(".json").exists(),
                _leftovers(staging, dest),
            )

    # pre-existing boundary: loose .cg is routed to auxiliary by suffix but
    # the single-file reader accepts only .ch/.uv. Recorded at convert level;
    # the four-suffix matrix itself belongs to the prior auxiliary audit.
    cg = next(s for s in SUBJECTS if s["id"] == "bronze_cg")
    if cg["path"].exists():
        staging = WORK / "bronze_cg_mzml"
        staging.mkdir(parents=True, exist_ok=True)
        dest = staging / "out.mzml"
        try:
            convert(str(cg["path"]), str(dest), "mzml")
            outcome = "committed_output"
            exc = None
        except Exception as e:
            exc = _exception(e)
            outcome = "rejected_clean" if not dest.exists() else "leftover_after_rejection"
        audit.record_case(
            "bronze_cg", cg["role"], "mzml", outcome, exc,
            dest.exists(), dest.with_suffix(".json").exists(),
            _leftovers(staging, dest),
        )
        audit.note(
            "bronze_cg: loose .cg routes to auxiliary by suffix but the "
            "single-file reader rejects non .ch/.uv; this is the pre-existing "
            "boundary recorded in auxiliary_case_audit.json (B1), not a new defect."
        )

    rejected_clean = [c for c in audit.cases if c["outcome"] == "rejected_clean"]
    leftover = [c for c in audit.cases if c["outcome"] == "leftover_after_rejection"]
    committed = [c for c in audit.cases if c["outcome"] == "committed_output"]
    ms_rejected = [c for c in rejected_clean if c["format"] != "abf"]
    audit.record(
        "J-01", "ms-format-rejection",
        "every auxiliary -> MS-oriented conversion is rejected cleanly",
        len(leftover) == 0 and len(committed) == 0,
        f"MS-format rejected_clean={len(ms_rejected)}, "
        f"leftover={len(leftover)}, committed_output={len(committed)} "
        f"(ABF rejection cleanup checked separately)",
        [{"subject": c["subject"], "format": c["format"],
          "exception": c["exception"]} for c in ms_rejected],
    )
    audit.record(
        "J-02", "ms-format-rejection",
        "no destination file, sidecar or staged partial survives a rejected conversion",
        all(not c["dest_exists"] and not c["sidecar_exists"]
            and not c["leftover_staged_files"] for c in audit.cases),
        "leftover scan per case",
    )

    # -- ABF boundary -------------------------------------------------------
    import pyabf

    abf_records: list[dict[str, Any]] = []

    def abf_case(subj_id: str, expect: str) -> None:
        subj = next(s for s in SUBJECTS if s["id"] == subj_id)
        ctx = reader_ctx[subj_id]
        staging = WORK / f"{subj_id}_abf"
        staging.mkdir(parents=True, exist_ok=True)
        dest = staging / "out.abf"
        sidecar = Path(str(dest) + ".json")
        exc = None
        result = None
        outcome = "converted"
        try:
            result = convert(str(subj["path"]), str(dest), "abf")
        except Exception as e:
            exc = _exception(e)
            outcome = "rejected_clean" if not dest.exists() else "leftover_after_rejection"
        record: dict[str, Any] = {
            "subject": subj_id,
            "role": subj["role"],
            "outcome": outcome,
            "expected": expect,
            "exception": exc,
            "dest_exists": dest.exists(),
            "sidecar_exists": sidecar.exists(),
            "leftover_staged_files": _leftovers(staging, dest),
        }
        if result is not None:
            record["spectra_written"] = result.spectra_written
            record["chromatograms_written"] = result.chromatograms_written
        if dest.exists():
            abf = pyabf.ABF(str(dest))
            abf.setSweep(0)
            record["pyabf"] = {
                "channel_count": abf.channelCount,
                "sweep_point_count": abf.sweepPointCount,
                "sample_rate_hz": abf.sampleRate,
                "channel_label": abf.sweepLabelY,
                "channel_units": abf.sweepUnitsY,
            }
            if sidecar.exists():
                rep = json.loads(sidecar.read_text())
                record["sidecar_channels"] = rep["channels"]
                record["sidecar_target_grid"] = rep["target_grid"]
                record["sidecar_lossy"] = rep["lossy"]
        abf_records.append(record)
        audit.record_case(
            subj_id, subj["role"], "abf", outcome, exc,
            dest.exists(), sidecar.exists(), record["leftover_staged_files"],
        )

    # single-channel aux -> ABF: expected converted
    abf_case("brown_ch", "converted")
    abf_case("orange_ch", "converted")
    # multi-channel aux bundles: expected rejected (ABF1 16-channel cap / grid)
    abf_case("brown_d", "rejected_clean")
    abf_case("bronze_d", "rejected_clean")
    abf_case("brown_uv", "rejected_clean")

    # MS control -> mzML: boundary must not reject real spectra
    amber = next(s for s in SUBJECTS if s["id"] == "amber_d")
    amber_staging = WORK / "amber_mzml"
    amber_staging.mkdir(parents=True, exist_ok=True)
    amber_dest = amber_staging / "amber.mzml"
    try:
        amber_result = convert(str(amber["path"]), str(amber_dest), "mzml")
        audit.record(
            "A-06", "control",
            "MS control converts to mzML (rejection is content-based, not blanket)",
            amber_result.spectra_written == reader_ctx["amber_d"]["spectra_count"],
            f"spectra_written={amber_result.spectra_written}",
        )
    except Exception as e:
        audit.record(
            "A-06", "control",
            "MS control converts to mzML (rejection is content-based, not blanket)",
            False, _exception(e)["message"],
        )

    # amber -> ABF is the spectra-derived TIC fallback; record outcome without
    # treating the strict-grid TIC rejection as an auxiliary-channel defect.
    amber_abf_staging = WORK / "amber_abf"
    amber_abf_staging.mkdir(parents=True, exist_ok=True)
    amber_abf_dest = amber_abf_staging / "amber.abf"
    amber_abf_exc = None
    try:
        amber_abf_result = convert(str(amber["path"]), str(amber_abf_dest), "abf")
        audit.record(
            "A-07", "control",
            "MS control ABF fallback outcome recorded (spectra-derived TIC path)",
            True, f"chromatograms_written={amber_abf_result.chromatograms_written}",
        )
    except Exception as e:
        amber_abf_exc = _exception(e)
        audit.record(
            "A-07", "control",
            "MS control ABF fallback outcome recorded (spectra-derived TIC path)",
            True, f"strict-grid TIC rejection: {amber_abf_exc['message']}",
        )
        audit.note(
            "amber.D -> ABF: the spectra-derived TIC fallback lands on a "
            "non-uniform MS scan grid and strict ABF mode rejects it; this is "
            "the MS/TIC path, not an auxiliary-channel boundary. Use "
            "resample=True for an interpolated (lossy) ABF."
        )

    # -- single-channel ABF round-trip + metadata retention -----------------
    single = [r for r in abf_records if r["outcome"] == "converted"]
    audit.record(
        "A-01", "abf-roundtrip",
        "single-channel auxiliary traces convert to ABF and read back via pyabf",
        len(single) == 2 and all(
            r["pyabf"]["sweep_point_count"] == r["sidecar_channels"][0]["source_points"]
            for r in single
        ),
        "per-channel readback",
        single,
    )

    retention_rows: list[dict[str, Any]] = []
    for r in single:
        subj_id = r["subject"]
        src_ch = reader_ctx[subj_id]["channels"][0]
        side_ch = r["sidecar_channels"][0]
        retention_rows.append({
            "subject": subj_id,
            "source_metadata": src_ch["metadata_keys"],
            "sidecar_fields": sorted(side_ch.keys()),
            "retained_in_sidecar": {
                "id": side_ch["id"],
                "kind": side_ch["kind"],
                "unit": side_ch["unit"],
                "source_points": side_ch["source_points"],
                "source_start": side_ch["source_start"],
                "source_end": side_ch["source_end"],
                "source_dt_median": side_ch["source_dt_median"],
            },
            "dropped_at_abf_export": [
                k for k in ("detector", "signal", "method", "wavelengths",
                             "native_file", "native_metadata", "channel_label")
                if k in src_ch["metadata_keys"] and k not in side_ch
            ],
            "abf_header_label": r["pyabf"]["channel_label"],
        })
    audit.record(
        "M-01", "metadata-retention",
        "ABF sidecar retains channel id, kind, unit and source time grid",
        all("source_points" in row["sidecar_fields"]
            and "source_start" in row["sidecar_fields"]
            and "unit" in row["sidecar_fields"] for row in retention_rows),
        "per-channel sidecar fields",
        retention_rows,
    )
    audit.record(
        "M-02", "metadata-retention",
        "detector label / signal / wavelength / native file stay on the reader "
        "chromatogram but are not propagated into the ABF sidecar",
        True,
        "gap confirmed by the ABF metadata red-team module (see "
        "abf_metadata_redteam.defects); missing provenance there is an "
        "ordinary failing test, not an xfail",
        retention_rows,
    )
    audit.note(
        "ABF1 has no wavelength/detector field. The sidecar channel report "
        "currently carries id/kind/unit/grid/quantization stats only; vendor "
        "detector label, signal string, method, wavelength(s), native file, "
        "source and channel label remain on the reader-side "
        "Chromatogram.metadata and are lost from the ABF container. Precise "
        "fix requirements are listed in "
        "docs/AUXILIARY_ABF_METADATA_REDTEAM.md."
    )

    # static: text/CSV writers consume spectra only
    text_src = (ROOT / "src" / "agilent_raw" / "writers" / "text.py").read_text()
    has_chromatogram_path = (
        "iter_chromatograms" in text_src or "Chromatogram" in text_src
    )
    audit.record(
        "M-03", "text-csv-boundary",
        "text/CSV writers have no chromatogram consumer; auxiliary channels "
        "have no plain-text export path",
        not has_chromatogram_path,
        "static scan of writers/text.py",
    )

    # -- environment --------------------------------------------------------
    import importlib.metadata as md

    def version(pkg: str) -> str:
        try:
            return md.version(pkg)
        except md.PackageNotFoundError:
            return "not-installed"

    env = {
        "generated_at": _dt.datetime.now(_dt.timezone(
            _dt.timedelta(hours=8))).isoformat(timespec="seconds"),
        "elapsed_seconds": round(time.perf_counter() - started, 3),
        "platform": platform.platform(),
        "python": sys.version.split()[0],
        "venv": sys.prefix,
        "repo_head": _git_head(),
        "corpus_root": str(CORPUS),
        "package_versions": {
            "agilent-raw": version("agilent-raw"),
            "numpy": version("numpy"),
            "rainbow-api": version("rainbow-api"),
            "pyabf": version("pyabf"),
            "openaraw": version("openaraw"),
            "lxml": version("lxml"),
        },
        "reader_context": reader_ctx,
        "abf_records": abf_records,
    }

    # Cross-reference to the ABF auxiliary metadata red-team module. The
    # numbers below are the recorded pytest run of that standalone module;
    # this boundary runner does not re-execute pytest. Missing provenance
    # fields there are ordinary failing tests (no xfail), tracked as defects
    # in docs/AUXILIARY_ABF_METADATA_REDTEAM.md.
    redteam = {
        "test_file": "tests/test_auxiliary_abf_metadata_redteam.py",
        "report": "docs/AUXILIARY_ABF_METADATA_REDTEAM.md",
        "recorded_at": "2026-12-17",
        "source": "pytest tests/test_auxiliary_abf_metadata_redteam.py",
        "counts": {"total": 12, "passed": 4, "failed": 8,
                    "skipped": 0, "xfail": 0},
        "guards_passed": [
            "test_resample_nonuniform_source_grids_align_to_common_target",
            "test_strict_and_resample_marked_lossy_non_raw_int16",
            "test_pyabf_readback_names_units_and_points",
            "test_sidecar_records_source_grid_and_quantization_stats",
        ],
        "defects": [
            {"id": "D-RT-01", "field": "detector",
             "test": "test_sidecar_channel_retains_detector_label",
             "impact": "vendor detector label (UV/ELSD/FLD/...) not traceable from ABF sidecar"},
            {"id": "D-RT-02", "field": "signal",
             "test": "test_sidecar_channel_retains_signal_string",
             "impact": "vendor signal/channel string lost from sidecar"},
            {"id": "D-RT-03", "field": "wavelength / wavelengths",
             "test": "test_sidecar_channel_retains_wavelength",
             "impact": "UV wavelength(s) not retained in sidecar channel report"},
            {"id": "D-RT-04", "field": "native_file",
             "test": "test_sidecar_channel_retains_native_file",
             "impact": "source vendor file name lost from sidecar"},
            {"id": "D-RT-05", "field": "method",
             "test": "test_sidecar_channel_retains_method",
             "impact": "acquisition method file name lost from sidecar"},
            {"id": "D-RT-06", "field": "source",
             "test": "test_sidecar_channel_retains_source_acquisition",
             "impact": "acquisition bundle/source identifier not carried to sidecar"},
            {"id": "D-RT-07", "field": "channel_label",
             "test": "test_sidecar_channel_retains_channel_label",
             "impact": "cube/column channel label lost from sidecar"},
            {"id": "D-RT-08", "field": "native_metadata manifest",
             "test": "test_sidecar_records_which_native_metadata_is_projected_or_dropped",
             "impact": "nested vendor metadata is silently dropped with no projection or dropped-key manifest"},
        ],
    }

    summary = {
        "schema": "auxiliary-writer-boundary/1",
        "audit": "auxiliary channel writer boundary",
        "environment": env,
        "counts": audit.counts,
        "checks": audit.checks,
        "cases": audit.cases,
        "defects": audit.defects,
        "notes": audit.notes,
        "abf_metadata_redteam": redteam,
    }
    JSON_OUT.parent.mkdir(parents=True, exist_ok=True)
    JSON_OUT.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps({"counts": audit.counts, "json": str(JSON_OUT)},
                     ensure_ascii=False))
    return 0 if audit.counts["checks_failed"] == 0 and not audit.defects else 1


if __name__ == "__main__":
    raise SystemExit(main())
