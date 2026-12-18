"""End-to-end integration: :class:`TaskManager` + real worker adapter.

Unlike :mod:`test_ui_tasks`, which drives the task layer with scripted stub
workers, this suite runs the real ``execute_conversion`` adapter and the real
:func:`uniconvert.convert` pipeline against checked-in opt-in fixtures. No
reader, writer or validation backend is faked.

Coverage
--------
* mzML export of a real MassHunter bundle: the committed file is re-read with
  the reference parser; spectrum count, progress events, terminal state and
  on-disk result path are checked.
* ABF export (derived TIC) of a real bundle: the committed ABF is re-read with
  pyABF; channel/point counts and the paired sidecar JSON are checked.
* A deterministic bad input reaches the FAILED terminal state; ``retry``
  re-queues it and it fails again on the same input.
* A queued task requested for cancellation finalizes as CANCELLED before it
  starts.

Missing fixtures skip via the shared ``real`` marker policy; missing optional
reference parsers skip explicitly. Nothing here synthesizes vendor data to
fill a missing fixture.
"""
from __future__ import annotations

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
    RUNNING_STATUSES,
    ConversionTask,
    TaskManager,
    TaskStatus,
)

FIXTURES = REPO_ROOT / "tests" / "fixtures"

_TERMINAL_WAIT = 15.0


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


def _wait_status(
    manager: TaskManager, task_id: str, statuses: frozenset[TaskStatus],
    timeout: float = _TERMINAL_WAIT,
) -> ConversionTask:
    deadline = time.time() + timeout
    while time.time() < deadline:
        snap = manager.get(task_id)
        if snap is not None and snap.status in statuses:
            return snap
        time.sleep(0.01)
    raise AssertionError(f"task {task_id!r} did not reach {statuses} in time")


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


# --------------------------------------------------------------------------- #
# Real mzML conversion through the manager worker pool
# --------------------------------------------------------------------------- #


@pytest.mark.real
def test_real_mzml_conversion_through_task_manager(
    tmp_path: Path,
) -> None:
    """Real copper.D -> mzML: readable output, count, progress, succeeded state."""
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

    snapshots = manager.add(
        [str(source)], out_dir, output_format="mzml",
        reader_options={"backend": "auto", "centroid": True},
    )
    task = snapshots[0]
    manager.start()

    try:
        final = _wait_status(manager, task.id, TERMINAL_STATUSES)

        assert final.status is TaskStatus.SUCCEEDED, final.error
        assert final.output_format == "mzml"
        assert final.result_path is not None and final.result_path.is_file()
        assert final.output_path == final.result_path
        assert final.spectra_written > 0
        assert final.error is None

        # Progress was reported at spectrum boundaries while running.
        progress_events = [
            e for e in events
            if e.status in RUNNING_STATUSES and e.progress_current > 0
        ]
        assert progress_events, "streaming progress should reach the manager"
        assert progress_events[-1].progress_current == final.spectra_written

        # The committed file is independently readable; spectrum count matches.
        reader = pymzml.run.Reader(str(final.result_path))
        parsed = sum(1 for _ in reader)
        assert parsed == final.spectra_written, (
            f"reference parser counted {parsed}, pipeline reported "
            f"{final.spectra_written}"
        )
    finally:
        manager.shutdown()
        _drain_threads()


# --------------------------------------------------------------------------- #
# Real ABF conversion through the manager worker pool
# --------------------------------------------------------------------------- #


@pytest.mark.real
def test_real_abf_conversion_through_task_manager(
    tmp_path: Path,
) -> None:
    """Real gold.D -> ABF (derived TIC): readable ABF, channel count, sidecar."""
    pyabf = pytest.importorskip(
        "pyabf", reason="pyabf reference reader not installed"
    )
    source = FIXTURES / "gold.D"
    if not source.is_dir():
        pytest.skip("opt-in real fixture absent: gold.D")

    events: list[ConversionTask] = []
    manager = _make_manager(tmp_path, events)
    out_dir = tmp_path / "out"
    out_dir.mkdir(parents=True, exist_ok=True)

    snapshots = manager.add(
        [str(source)], out_dir, output_format="abf",
        reader_options={"backend": "auto", "centroid": True},
    )
    task = snapshots[0]
    manager.start()

    try:
        final = _wait_status(manager, task.id, TERMINAL_STATUSES)

        assert final.status is TaskStatus.SUCCEEDED, final.error
        assert final.output_format == "abf"
        assert final.result_path is not None and final.result_path.is_file()
        # ABF exports chromatogram channels, not spectra.
        assert final.chromatograms_written == 1
        assert final.spectra_written == 0

        sidecar = Path(str(final.result_path) + ".json")
        assert sidecar.is_file(), "paired ABF sidecar must land beside the main"

        abf = pyabf.ABF(str(final.result_path))
        assert abf.channelCount == final.chromatograms_written
        assert abf.sweepPointCount > 0

        import json

        report = json.loads(sidecar.read_text(encoding="utf-8"))
        assert len(report["channels"]) == final.chromatograms_written
        assert report["sidecar"] == sidecar.name
    finally:
        manager.shutdown()
        _drain_threads()


# --------------------------------------------------------------------------- #
# Failure classification, retry re-queue, and queued cancellation
# --------------------------------------------------------------------------- #


def test_failed_task_terminates_and_retry_requeues_failed_again(
    tmp_path: Path,
) -> None:
    """A deterministic bad input fails once; retry re-queues and fails again."""
    bad_dir = tmp_path / "empty.d"
    bad_dir.mkdir()

    events: list[ConversionTask] = []
    manager = _make_manager(tmp_path, events)
    out_dir = tmp_path / "out"
    out_dir.mkdir(parents=True, exist_ok=True)

    snapshots = manager.add([str(bad_dir)], out_dir, output_format="mzml")
    task = snapshots[0]
    manager.start()

    try:
        failed = _wait_status(manager, task.id, TERMINAL_STATUSES)
        assert failed.status is TaskStatus.FAILED
        assert failed.error_kind == "format"
        assert failed.error, "failure must carry a readable message"
        assert failed.result_path is None

        # No destination was committed for the failed run.
        committed = list(out_dir.glob("*")) if out_dir.is_dir() else []
        assert committed == []

        assert manager.retry(task.id) is True
        requeued = manager.get(task.id)
        assert requeued is not None
        # A fast worker may leave QUEUED before this thread observes the
        # snapshot. A non-stale active state proves dispatch; if the second
        # attempt already failed, the terminal assertion below checks it.
        assert requeued.status in (
            {TaskStatus.QUEUED, TaskStatus.FAILED} | RUNNING_STATUSES
        )
        if requeued.status is TaskStatus.QUEUED:
            assert requeued.error is None
            assert requeued.progress_current == 0
        assert requeued.result_path is None

        retried = _wait_status(manager, task.id, TERMINAL_STATUSES)
        assert retried.status is TaskStatus.FAILED
        assert retried.error_kind == "format"
    finally:
        manager.shutdown()
        _drain_threads()


@pytest.mark.real
def test_cancel_queued_task_finalizes_before_start(tmp_path: Path) -> None:
    """Cancellation requested while queued finalizes CANCELLED, no output."""
    source = FIXTURES / "copper.D"
    if not source.is_dir():
        pytest.skip("opt-in real fixture absent: copper.D")

    events: list[ConversionTask] = []
    manager = _make_manager(tmp_path, events)
    out_dir = tmp_path / "out"
    out_dir.mkdir(parents=True, exist_ok=True)

    snapshots = manager.add([str(source)], out_dir, output_format="mzml")
    task = snapshots[0]

    # Cancel before ``start``: the queued entry finalizes immediately.
    assert manager.cancel(task.id) is True
    cancelled = manager.get(task.id)
    assert cancelled is not None
    assert cancelled.status is TaskStatus.CANCELLED
    assert cancelled.error_kind == "cancelled"
    assert cancelled.error
    assert cancelled.finished_at is not None

    manager.start()
    # The cancelled entry must not be resubmitted by start().
    still = manager.get(task.id)
    assert still is not None and still.status is TaskStatus.CANCELLED

    try:
        committed = list(out_dir.glob("*")) if out_dir.is_dir() else []
        assert committed == [], "cancelled task must produce no output"
    finally:
        manager.shutdown()
        _drain_threads()
