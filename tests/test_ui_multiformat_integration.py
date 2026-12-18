"""Real multi-format batch QA through :class:`TaskManager` + the worker adapter.

This suite exercises the ``add_batch`` contract against the real
:func:`uniconvert.convert` pipeline and checked-in opt-in rainbow fixtures.
No reader, writer, parser or validation backend is faked. Each batch expands
``inputs × output_formats`` into independent subtasks; subtask snapshots carry
``batch_id`` / ``sample_key`` / ``conflict``.

Coverage
--------
* Copper bundle, six formats (mzML / MS1 / MS2 / MGF / MSP / CSV) in one
  batch: every committed file exists, is non-empty, and its record count is
  checked with an independent reference parser or a text-level parse. The MS2
  subtask fails honestly: every committed fixture is MS1-only, so an MS2
  export has no MS/MS spectra to write (``FormatError``, ``error_kind=format``).
  That is a data-capability boundary, not a writer regression; the failure is
  asserted as-is rather than hidden by a green assertion.
* Gold bundle, mzML + ABF batch: the ABF main file and its paired sidecar JSON
  both land inside the ``abf`` format directory.
* Good bundle mixed with an empty directory: the batch is ``partial``; the
  good result is retained on disk and the failed input commits nothing.
* Two distinct directories sharing the same stem ``data.D`` (one Chinese +
  space path each): flat layout disambiguates the second as ``data__2.mzml``;
  the two outputs are independent files readable at the source spectrum count.
* A pre-existing destination is a conflict subtask: skipped, ``conflict=True``,
  ``error_kind="exists"``, never submitted to the worker, original bytes kept.
* Per-subtask cancel then retry: only the targeted subtask is cancelled and
  later re-run; sibling subtasks keep their first-run result untouched.
* Batch input validation rejects unknown formats, empty selections and an
  unknown layout without touching disk.

Missing fixtures skip via the shared ``real`` marker policy; missing optional
reference parsers skip explicitly. Nothing here synthesizes vendor data.
"""
from __future__ import annotations

import csv
import json
import shutil
import sys
import threading
import time
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from uniconvert.ui.tasks import (  # noqa: E402
    TERMINAL_STATUSES,
    BatchStatus,
    ConversionTask,
    TaskManager,
    TaskStatus,
)

FIXTURES = REPO_ROOT / "tests" / "fixtures"

_TERMINAL_WAIT = 15.0
_READER_OPTS = {"backend": "auto", "centroid": True}

# Canonical display-case by-format directory labels, mirrored from the backend
# layout. File suffixes stay lowercase; only the format subdirectory uses this
# casing (mzML / MS1 / MS2 / MGF / MSP / CSV / ABF).
_CANON_DIR: dict[str, str] = {
    "mzml": "mzML",
    "ms1": "MS1",
    "ms2": "MS2",
    "mgf": "MGF",
    "msp": "MSP",
    "csv": "CSV",
    "abf": "ABF",
}


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #


def _make_manager(
    tmp_path: Path, events: list[ConversionTask] | None = None
) -> TaskManager:
    """Manager isolated on a ``tmp_path`` state directory; no repo log written."""
    return TaskManager(
        on_event=events.append if events is not None else None,
        max_workers=2,
        state_dir=tmp_path / "ui-state",
        heartbeat_interval=0.05,
        stall_after=5.0,
    )


def _snapshot(manager: TaskManager, task_id: str) -> ConversionTask:
    snap = manager.get(task_id)
    assert snap is not None, f"task {task_id!r} disappeared"
    return snap


def _wait_status(
    manager: TaskManager,
    task_id: str,
    statuses: frozenset[TaskStatus],
    timeout: float = _TERMINAL_WAIT,
) -> ConversionTask:
    deadline = time.time() + timeout
    while time.time() < deadline:
        snap = _snapshot(manager, task_id)
        if snap.status in statuses:
            return snap
        time.sleep(0.01)
    raise AssertionError(f"task {task_id!r} did not reach {statuses} in time")


def _wait_batch_terminal(
    manager: TaskManager, batch_id: str, timeout: float = _TERMINAL_WAIT
) -> Any:
    """Block until every subtask of the batch is terminal; return the summary."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        summary = manager.get_batch(batch_id)
        assert summary is not None, f"batch {batch_id!r} disappeared"
        pending = [
            tid
            for tid in summary.task_ids
            if _snapshot(manager, tid).status not in TERMINAL_STATUSES
        ]
        if not pending:
            return summary
        time.sleep(0.01)
    raise AssertionError(f"batch {batch_id!r} did not settle in time")


def _index_by_format(manager: TaskManager, batch_id: str) -> dict[str, ConversionTask]:
    return {
        snap.output_format: snap
        for snap in manager.tasks()
        if snap.batch_id == batch_id
    }


def _drain_threads(timeout: float = 1.0) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        alive = [
            t for t in threading.enumerate()
            if t.name.startswith("uniconvert-ui") and t.is_alive()
        ]
        if not alive:
            return
        time.sleep(0.05)


def _read_mzml_spectra(pymzml: Any, path: Path) -> int:
    reader = pymzml.run.Reader(str(path))
    return sum(1 for _ in reader)


def _count_ms1_sections(path: Path) -> int:
    return sum(1 for line in path.read_text(encoding="utf-8").splitlines() if line.startswith("S "))


def _count_mgf_blocks(path: Path) -> int:
    return path.read_text(encoding="utf-8").count("BEGIN IONS")


def _count_msp_entries(path: Path) -> int:
    return sum(1 for line in path.read_text(encoding="utf-8").splitlines() if line.startswith("Name:"))


def _csv_scan_ids(path: Path) -> set[str]:
    with path.open(newline="", encoding="utf-8") as handle:
        return {row["scan_id"] for row in csv.DictReader(handle)}


# --------------------------------------------------------------------------- #
# Copper bundle: one batch, six output formats
# --------------------------------------------------------------------------- #


@pytest.mark.real
def test_copper_batch_six_formats_end_to_end(tmp_path: Path) -> None:
    """Copper.D across mzML/MS1/MS2/MGF/MSP/CSV; real counts, honest MS2 failure."""
    pymzml = pytest.importorskip(
        "pymzml", reason="pymzml reference reader not installed"
    )
    source = FIXTURES / "copper.D"
    if not source.is_dir():
        pytest.skip("opt-in real fixture absent: copper.D")

    events: list[ConversionTask] = []
    manager = _make_manager(tmp_path, events)
    out_dir = tmp_path / "out"
    out_dir.mkdir(parents=True, exist_ok=True)

    formats = ["mzml", "ms1", "ms2", "mgf", "msp", "csv"]
    summary = manager.add_batch(
        [str(source)],
        out_dir,
        formats,
        layout="by_format",
        reader_options=dict(_READER_OPTS),
    )

    # Pre-start batch bookkeeping: one input, six independent subtasks.
    assert summary.input_count == 1
    assert summary.subtask_count == 6
    assert summary.formats == tuple(formats)
    assert len(summary.task_ids) == 6
    assert summary.layout == "by_format"
    assert summary.status is BatchStatus.QUEUED

    manager.start()
    try:
        final = _wait_batch_terminal(manager, summary.batch_id)
        by_fmt = _index_by_format(manager, summary.batch_id)

        # Committed outputs land under the canonical format directory.
        for fmt in ("mzml", "ms1", "mgf", "msp", "csv"):
            assert by_fmt[fmt].result_path.parent == out_dir / _CANON_DIR[fmt]

        # ---- formats that commit real content ----------------------------- #
        mzml = by_fmt["mzml"]
        assert mzml.status is TaskStatus.SUCCEEDED, mzml.error
        assert mzml.result_path is not None and mzml.result_path.is_file()
        assert mzml.result_path.stat().st_size > 0
        assert _read_mzml_spectra(pymzml, mzml.result_path) == mzml.spectra_written

        ms1 = by_fmt["ms1"]
        assert ms1.status is TaskStatus.SUCCEEDED, ms1.error
        assert ms1.result_path is not None and ms1.result_path.is_file()
        assert ms1.result_path.stat().st_size > 0
        assert _count_ms1_sections(ms1.result_path) == ms1.spectra_written

        mgf = by_fmt["mgf"]
        assert mgf.status is TaskStatus.SUCCEEDED, mgf.error
        assert mgf.result_path is not None and mgf.result_path.is_file()
        assert mgf.result_path.stat().st_size > 0
        assert _count_mgf_blocks(mgf.result_path) == mgf.spectra_written

        msp = by_fmt["msp"]
        assert msp.status is TaskStatus.SUCCEEDED, msp.error
        assert msp.result_path is not None and msp.result_path.is_file()
        assert msp.result_path.stat().st_size > 0
        assert _count_msp_entries(msp.result_path) == msp.spectra_written

        csv_task = by_fmt["csv"]
        assert csv_task.status is TaskStatus.SUCCEEDED, csv_task.error
        assert csv_task.result_path is not None and csv_task.result_path.is_file()
        assert csv_task.result_path.stat().st_size > 0
        assert len(_csv_scan_ids(csv_task.result_path)) == csv_task.spectra_written

        # ---- MS2: committed fixtures are MS1-only, so MS2 has nothing to
        # export. This failure is asserted as-is; do not turn it green. ----- #
        ms2 = by_fmt["ms2"]
        assert ms2.status is TaskStatus.FAILED
        assert ms2.error_kind == "format"
        assert ms2.error, "failure must carry a readable message"
        assert ms2.result_path is None
        assert not ms2.output_path.exists(), "a failed subtask must not commit output"

        # Mixed result: five succeeded, one failed -> partial, never succeeded.
        assert final.succeeded == 5
        assert final.failed == 1
        assert final.cancelled == 0
        assert final.skipped == 0
        assert final.status is BatchStatus.PARTIAL
        assert len(final.result_paths) == 5
    finally:
        manager.shutdown()
        _drain_threads()


# --------------------------------------------------------------------------- #
# Gold bundle: mzML + ABF, sidecar inside the ABF directory
# --------------------------------------------------------------------------- #


@pytest.mark.real
def test_gold_batch_mzml_abf_sidecar_inside_abf_dir(tmp_path: Path) -> None:
    """Gold.D mzML + ABF: ABF main file and sidecar JSON share the abf/ dir."""
    pymzml = pytest.importorskip(
        "pymzml", reason="pymzml reference reader not installed"
    )
    pyabf = pytest.importorskip("pyabf", reason="pyabf reference reader not installed")
    source = FIXTURES / "gold.D"
    if not source.is_dir():
        pytest.skip("opt-in real fixture absent: gold.D")

    manager = _make_manager(tmp_path)
    out_dir = tmp_path / "out"
    out_dir.mkdir(parents=True, exist_ok=True)

    summary = manager.add_batch(
        [str(source)],
        out_dir,
        ["mzml", "abf"],
        layout="by_format",
        reader_options=dict(_READER_OPTS),
    )
    manager.start()
    try:
        final = _wait_batch_terminal(manager, summary.batch_id)
        by_fmt = _index_by_format(manager, summary.batch_id)

        mzml = by_fmt["mzml"]
        assert mzml.status is TaskStatus.SUCCEEDED, mzml.error
        assert mzml.result_path is not None
        assert mzml.result_path.parent == out_dir / _CANON_DIR["mzml"]
        assert _read_mzml_spectra(pymzml, mzml.result_path) == mzml.spectra_written

        abf = by_fmt["abf"]
        assert abf.status is TaskStatus.SUCCEEDED, abf.error
        assert abf.result_path is not None and abf.result_path.is_file()
        assert abf.result_path.parent == out_dir / _CANON_DIR["abf"]
        assert abf.chromatograms_written == 1

        sidecar = Path(str(abf.result_path) + ".json")
        assert sidecar.is_file(), "paired ABF sidecar must land beside the main"
        assert sidecar.parent == out_dir / _CANON_DIR["abf"]

        abf_reader = pyabf.ABF(str(abf.result_path))
        assert abf_reader.channelCount == abf.chromatograms_written
        assert abf_reader.sweepPointCount > 0

        report = json.loads(sidecar.read_text(encoding="utf-8"))
        assert len(report["channels"]) == abf.chromatograms_written
        assert report["sidecar"] == sidecar.name

        assert final.succeeded == 2
        assert final.failed == 0
        assert final.status is BatchStatus.SUCCEEDED
    finally:
        manager.shutdown()
        _drain_threads()


# --------------------------------------------------------------------------- #
# Good + empty input: partial keeps the good result
# --------------------------------------------------------------------------- #


@pytest.mark.real
def test_good_and_empty_batch_partial_keeps_good_output(tmp_path: Path) -> None:
    """One valid bundle, one empty directory: partial; good file retained."""
    source = FIXTURES / "copper.D"
    if not source.is_dir():
        pytest.skip("opt-in real fixture absent: copper.D")
    empty = tmp_path / "empty.d"
    empty.mkdir()

    manager = _make_manager(tmp_path)
    out_dir = tmp_path / "out"
    out_dir.mkdir(parents=True, exist_ok=True)

    summary = manager.add_batch(
        [str(source), str(empty)],
        out_dir,
        ["mzml"],
        layout="by_format",
        reader_options=dict(_READER_OPTS),
    )
    manager.start()
    try:
        final = _wait_batch_terminal(manager, summary.batch_id)
        subtasks = [
            snap for snap in manager.tasks() if snap.batch_id == summary.batch_id
        ]
        good, bad = sorted(
            subtasks, key=lambda t: Path(t.input_path).stem
        )

        assert good.status is TaskStatus.SUCCEEDED, good.error
        assert good.result_path is not None and good.result_path.is_file()
        assert good.result_path.stat().st_size > 0

        assert bad.status is TaskStatus.FAILED
        assert bad.error_kind == "format"
        assert bad.result_path is None
        assert not bad.output_path.exists(), "failed subtask commits nothing"

        # The good result survives; no second mzML was committed for the bad input.
        committed = list((out_dir / _CANON_DIR["mzml"]).glob("*.mzml"))
        assert committed == [good.result_path]

        assert final.succeeded == 1
        assert final.failed == 1
        assert final.status is BatchStatus.PARTIAL
        assert final.result_paths == (good.result_path,)
    finally:
        manager.shutdown()
        _drain_threads()


# --------------------------------------------------------------------------- #
# Same stem across Chinese/space directories: __2 disambiguation, independent
# --------------------------------------------------------------------------- #


@pytest.mark.real
def test_same_stem_chinese_space_dirs_disambiguated_and_independent(
    tmp_path: Path,
) -> None:
    """Two ``data.D`` bundles under Chinese+space dirs: ``data.mzml`` / ``data__2.mzml``."""
    pymzml = pytest.importorskip(
        "pymzml", reason="pymzml reference reader not installed"
    )
    source = FIXTURES / "copper.D"
    if not source.is_dir():
        pytest.skip("opt-in real fixture absent: copper.D")

    dir_a = tmp_path / "实验 样本一" / "data.D"
    dir_b = tmp_path / "采集 二 目录" / "data.D"
    shutil.copytree(source, dir_a)
    shutil.copytree(source, dir_b)

    manager = _make_manager(tmp_path)
    out_dir = tmp_path / "out"
    out_dir.mkdir(parents=True, exist_ok=True)

    summary = manager.add_batch(
        [str(dir_a), str(dir_b)],
        out_dir,
        ["mzml"],
        layout="flat",
        reader_options=dict(_READER_OPTS),
    )
    manager.start()
    try:
        final = _wait_batch_terminal(manager, summary.batch_id)
        subtasks = [
            snap for snap in manager.tasks() if snap.batch_id == summary.batch_id
        ]
        assert {snap.result_path.name for snap in subtasks} == {
            "data.mzml",
            "data__2.mzml",
        }

        by_name = {snap.result_path.name: snap for snap in subtasks}
        assert by_name["data.mzml"].sample_key != by_name["data__2.mzml"].sample_key
        for name, snap in by_name.items():
            assert snap.status is TaskStatus.SUCCEEDED, snap.error
            assert snap.result_path is not None and snap.result_path.is_file()
            assert snap.result_path.parent == out_dir, "flat layout has no format dir"
            assert _read_mzml_spectra(pymzml, snap.result_path) == snap.spectra_written

        # Outputs are two independent files; nothing overwrote the first.
        assert by_name["data.mzml"].output_path != by_name["data__2.mzml"].output_path
        listing = sorted(p.name for p in out_dir.glob("*.mzml"))
        assert listing == ["data.mzml", "data__2.mzml"]

        assert final.succeeded == 2
        assert final.status is BatchStatus.SUCCEEDED
    finally:
        manager.shutdown()
        _drain_threads()


# --------------------------------------------------------------------------- #
# Three same-family inputs: data.D, data.D, data__2.D -> data / data__2 / data__3
# --------------------------------------------------------------------------- #


@pytest.mark.real
def test_three_same_family_inputs_allocates_data_data2_data3(
    tmp_path: Path,
) -> None:
    """Two ``data.D`` plus one ``data__2.D`` share a batch: the third takes the
    next free ``__3`` slot; destinations stay distinct, nothing is overwritten."""
    pymzml = pytest.importorskip(
        "pymzml", reason="pymzml reference reader not installed"
    )
    source = FIXTURES / "copper.D"
    if not source.is_dir():
        pytest.skip("opt-in real fixture absent: copper.D")

    dir_a = tmp_path / "dir1" / "data.D"
    dir_b = tmp_path / "dir2" / "data.D"
    dir_c = tmp_path / "dir3" / "data__2.D"
    for bundle in (dir_a, dir_b, dir_c):
        shutil.copytree(source, bundle)

    manager = _make_manager(tmp_path)
    out_dir = tmp_path / "out"
    out_dir.mkdir(parents=True, exist_ok=True)

    summary = manager.add_batch(
        [str(dir_a), str(dir_b), str(dir_c)],
        out_dir,
        ["mzml"],
        layout="flat",
        reader_options=dict(_READER_OPTS),
    )
    manager.start()
    try:
        final = _wait_batch_terminal(manager, summary.batch_id)
        subtasks = [
            snap for snap in manager.tasks() if snap.batch_id == summary.batch_id
        ]

        names = sorted(snap.result_path.name for snap in subtasks)
        assert names == ["data.mzml", "data__2.mzml", "data__3.mzml"]

        by_name = {snap.result_path.name: snap for snap in subtasks}
        # Distinct sources map to distinct destinations: no path collision.
        assert len({snap.sample_key for snap in subtasks}) == 3
        assert len({snap.output_path for snap in subtasks}) == 3

        for snap in by_name.values():
            assert snap.status is TaskStatus.SUCCEEDED, snap.error
            assert snap.result_path is not None and snap.result_path.is_file()
            assert snap.result_path.parent == out_dir, "flat layout has no format dir"
            assert _read_mzml_spectra(pymzml, snap.result_path) == snap.spectra_written

        listing = sorted(p.name for p in out_dir.glob("*.mzml"))
        assert listing == ["data.mzml", "data__2.mzml", "data__3.mzml"]

        assert final.succeeded == 3
        assert final.status is BatchStatus.SUCCEEDED
    finally:
        manager.shutdown()
        _drain_threads()


# --------------------------------------------------------------------------- #
# Pre-existing destination: conflict skip, original bytes kept, no worker call
# --------------------------------------------------------------------------- #


@pytest.mark.real
def test_existing_destination_conflict_is_skipped_and_untouched(tmp_path: Path) -> None:
    """A pre-placed output becomes a conflict subtask; bytes are not overwritten."""
    source = FIXTURES / "copper.D"
    if not source.is_dir():
        pytest.skip("opt-in real fixture absent: copper.D")

    manager = _make_manager(tmp_path)
    out_dir = tmp_path / "out"
    dest_dir = out_dir / _CANON_DIR["mzml"]
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / "copper.mzml"
    marker = b"pre-existing marker\n"
    dest.write_bytes(marker)

    summary = manager.add_batch(
        [str(source)],
        out_dir,
        ["mzml"],
        layout="by_format",
        overwrite=False,
        reader_options=dict(_READER_OPTS),
    )
    manager.start()
    try:
        # A conflict subtask is terminal immediately; the worker never runs it.
        conflict = _snapshot(manager, summary.task_ids[0])
        assert conflict.status is TaskStatus.SKIPPED
        assert conflict.conflict is True
        assert conflict.error_kind == "exists"
        assert conflict.result_path is None
        assert conflict.started_at is None, "conflict is never submitted to the worker"

        assert dest.read_bytes() == marker, "pre-existing file must not be touched"

        final = manager.get_batch(summary.batch_id)
        assert final is not None
        assert final.skipped == 1
        assert final.succeeded == 0
        assert final.failed == 0
        assert final.status is BatchStatus.SKIPPED
    finally:
        manager.shutdown()
        _drain_threads()


# --------------------------------------------------------------------------- #
# Per-subtask cancel / retry: only the target moves
# --------------------------------------------------------------------------- #


@pytest.mark.real
def test_cancel_and_retry_affects_only_target_subtask(tmp_path: Path) -> None:
    """Cancel one queued subtask; retry it later; siblings stay untouched."""
    source = FIXTURES / "copper.D"
    if not source.is_dir():
        pytest.skip("opt-in real fixture absent: copper.D")

    manager = _make_manager(tmp_path)
    out_dir = tmp_path / "out"
    out_dir.mkdir(parents=True, exist_ok=True)

    summary = manager.add_batch(
        [str(source)],
        out_dir,
        ["mzml", "mgf", "msp"],
        layout="by_format",
        reader_options=dict(_READER_OPTS),
    )
    by_fmt = _index_by_format(manager, summary.batch_id)
    target = by_fmt["mgf"]
    siblings = [by_fmt["mzml"], by_fmt["msp"]]

    # Cancel the target while still queued: deterministic, no running race.
    assert manager.cancel(target.id) is True
    cancelled = _snapshot(manager, target.id)
    assert cancelled.status is TaskStatus.CANCELLED
    for sib in siblings:
        assert _snapshot(manager, sib.id).status is TaskStatus.QUEUED

    manager.start()
    try:
        for sib in siblings:
            done = _wait_status(manager, sib.id, TERMINAL_STATUSES)
            assert done.status is TaskStatus.SUCCEEDED, done.error
            assert done.result_path is not None and done.result_path.is_file()

        target_again = _snapshot(manager, target.id)
        assert target_again.status is TaskStatus.CANCELLED
        assert target_again.result_path is None

        # Record first-run markers for the siblings; retry must not re-run them.
        sibling_marks = {
            sib.id: (_snapshot(manager, sib.id).started_at, _snapshot(manager, sib.id).finished_at)
            for sib in siblings
        }

        assert manager.retry(target.id) is True
        requeued = _snapshot(manager, target.id)
        assert requeued.status is TaskStatus.QUEUED
        for sib in siblings:
            snap = _snapshot(manager, sib.id)
            assert snap.status is TaskStatus.SUCCEEDED
            assert (snap.started_at, snap.finished_at) == sibling_marks[sib.id]

        final_target = _wait_status(manager, target.id, TERMINAL_STATUSES)
        assert final_target.status is TaskStatus.SUCCEEDED, final_target.error
        assert final_target.result_path is not None and final_target.result_path.is_file()
        assert _count_mgf_blocks(final_target.result_path) == final_target.spectra_written

        # Siblings still hold their original results after the target re-ran.
        for sib in siblings:
            snap = _snapshot(manager, sib.id)
            assert (snap.started_at, snap.finished_at) == sibling_marks[sib.id]
            assert snap.result_path is not None and snap.result_path.is_file()

        final = _wait_batch_terminal(manager, summary.batch_id)
        assert final.succeeded == 3
        assert final.cancelled == 0
        assert final.status is BatchStatus.SUCCEEDED
    finally:
        manager.shutdown()
        _drain_threads()


# --------------------------------------------------------------------------- #
# Batch input validation (no disk write)
# --------------------------------------------------------------------------- #


def test_batch_rejects_unknown_format_and_empty_selection(tmp_path: Path) -> None:
    """Unknown format, empty inputs/formats and bad layout raise ValueError."""
    manager = _make_manager(tmp_path)
    out_dir = tmp_path / "out"
    out_dir.mkdir(parents=True, exist_ok=True)
    dummy = tmp_path / "anything.D"

    with pytest.raises(ValueError):
        manager.add_batch([str(dummy)], out_dir, ["zzz"])
    with pytest.raises(ValueError):
        manager.add_batch([str(dummy)], out_dir, [])
    with pytest.raises(ValueError):
        manager.add_batch([], out_dir, ["mzml"])
    with pytest.raises(ValueError):
        manager.add_batch([str(dummy)], out_dir, ["mzml"], layout="grid")

    manager.shutdown()
    _drain_threads()
