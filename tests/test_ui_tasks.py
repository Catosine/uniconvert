"""Unit tests for the Qt-independent UI task layer (:mod:`uniconvert.ui.tasks`).

The real core pipeline and the :mod:`uniconvert.ui.worker` adapter are replaced
by in-process stub workers, so no raw acquisition, optional backend or Qt
binding is touched. Every manager uses a ``tmp_path`` state directory: no
repository log, report or fixture file is written.

Coverage:

* ``add`` / ``start`` dispatch, including tasks added after the pool starts;
* bounded concurrency for a multi-task queue;
* immutable frozen snapshots delivered as fresh copies;
* trustworthy vs. unknown progress denominators;
* speed / elapsed / ETA derivation (ETA only behind a known total);
* heartbeat watchdog: stalled flag set after silence, cleared on activity;
* cooperative cancellation of queued and running tasks;
* failure classification taxonomy;
* retry reset and re-queue;
* removal rules and ``clear_finished`` retention of failed tasks;
* idempotent shutdown with worker-pool / monitor thread release;
* persistent rotating log under the (possibly missing) state directory;
* event-callback exceptions isolated from the worker thread;
* input/output paths carrying Chinese characters and spaces.

Regression locks for the hardened backend:

* options deep-copied so caller / cross-task mutable containers never alias;
* late progress after the writing phase keeps the writing status;
* per-instance child logger owns its handler; live managers do not fan out
  into each other's directory, and shutdown leaves no handler residue;
* ``set_max_workers`` validation and pre-start / running gating;
* retry generation isolation: retired-attempt callbacks and terminal-late
  progress cannot pollute the fresh attempt, and READING clears old errors.
"""
from __future__ import annotations

import logging
import sys
import threading
import time
import types
from dataclasses import FrozenInstanceError
from pathlib import Path
from typing import Any, Callable, Optional

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from uniconvert import exceptions as core_exc  # noqa: E402
import uniconvert.ui.worker as worker_mod  # noqa: E402
from uniconvert.ui.tasks import (  # noqa: E402
    ERROR_KINDS,
    RUNNING_STATUSES,
    TERMINAL_STATUSES,
    ConversionTask,
    TaskManager,
    TaskStatus,
    classify_error,
)

# Worker adapter is imported lazily inside each worker thread, so replacing the
# module attribute here is enough to stub the whole conversion boundary.
WORKER_ATTR = "execute_conversion"

_TERMINAL_WAIT = 1.5


# ---------------------------------------------------------------------------
# Stub workers and helpers
# ---------------------------------------------------------------------------


def _result(
    output_path: Path,
    spectra: int = 1,
    chromatograms: int = 0,
    elapsed: float = 0.05,
    output_format: str | None = "mzml",
) -> Any:
    return types.SimpleNamespace(
        output_path=Path(output_path),
        spectra_written=spectra,
        chromatograms_written=chromatograms,
        elapsed_seconds=elapsed,
        output_format=output_format,
    )


def _install_stub(monkeypatch: pytest.MonkeyPatch, handler: Callable[..., Any]) -> None:
    monkeypatch.setattr(worker_mod, WORKER_ATTR, handler)


_MANAGERS: list[TaskManager] = []


@pytest.fixture(autouse=True)
def _finalize_managers() -> None:
    """Shut down and drain every manager, even after a failed test.

    Without this, an assertion failing before ``manager.shutdown()`` would leave
    the monitor thread and pool threads alive for the rest of the session.
    """
    yield
    for manager in _MANAGERS:
        try:
            manager.shutdown(timeout=0.5)
        except Exception:  # noqa: BLE001 - best-effort teardown
            pass
    _MANAGERS.clear()
    deadline = time.time() + 1.0
    while time.time() < deadline and _alive_ui_threads():
        time.sleep(0.05)


def _make_manager(
    tmp_path: Path,
    events: list[ConversionTask] | None = None,
    *,
    state_subdir: str = "state",
    state_dir: Path | None = None,
    max_workers: int = 2,
    heartbeat_interval: float = 0.05,
    stall_after: float = 0.25,
) -> TaskManager:
    resolved_dir = state_dir if state_dir is not None else tmp_path / state_subdir
    manager = TaskManager(
        on_event=events.append if events is not None else None,
        max_workers=max_workers,
        state_dir=resolved_dir,
        heartbeat_interval=heartbeat_interval,
        stall_after=stall_after,
    )
    _MANAGERS.append(manager)
    return manager


def _wait_status(
    manager: TaskManager,
    task_id: str,
    statuses: frozenset[TaskStatus],
    timeout: float = _TERMINAL_WAIT,
) -> ConversionTask:
    deadline = time.time() + timeout
    while time.time() < deadline:
        snap = manager.get(task_id)
        if snap is not None and snap.status in statuses:
            return snap
        time.sleep(0.01)
    raise AssertionError(f"task {task_id!r} did not reach {statuses} in time")


def _alive_ui_threads() -> list[str]:
    return [
        t.name
        for t in threading.enumerate()
        if t.name.startswith("uniconvert-ui") and t.is_alive()
    ]


def _drain_threads(timeout: float = 1.0) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline and _alive_ui_threads():
        time.sleep(0.05)


class _ScriptedStub:
    """Deterministic stub worker.

    Parameters mirror the real adapter contract: the handler receives the task
    snapshot, the cooperative cancel event, ``on_progress(current, total)`` and
    ``on_phase(phase, detail)``.
    """

    def __init__(
        self,
        *,
        result: Any | None = None,
        exc: BaseException | None = None,
        progress: list[tuple[int, int | None]] | None = None,
        phases: list[tuple[str, str]] | None = None,
        pre_delay: float = 0.0,
        post_delay: float = 0.0,
        poll_cancel: bool = False,
    ) -> None:
        self.result = result
        self.exc = exc
        self.progress = progress or []
        self.phases = phases or []
        self.pre_delay = pre_delay
        self.post_delay = post_delay
        self.poll_cancel = poll_cancel
        self.calls: list[str] = []

    def __call__(
        self,
        task: ConversionTask,
        cancel_event: threading.Event,
        on_progress: Optional[Callable[[int, int | None], None]],
        on_phase: Optional[Callable[[str, Optional[str]], None]],
    ) -> Any:
        self.calls.append(str(getattr(task, "id", "")))
        if self.pre_delay:
            time.sleep(self.pre_delay)
        if self.poll_cancel:
            deadline = time.time() + 2.0
            while time.time() < deadline:
                if cancel_event.is_set():
                    raise core_exc.OperationCancelledError("conversion cancelled")
                time.sleep(0.02)
            raise core_exc.OperationCancelledError("cancel wait timed out")
        for phase, detail in self.phases:
            if on_phase is not None:
                on_phase(phase, detail)
        for current, total in self.progress:
            if on_progress is not None:
                on_progress(current, total)
        if self.post_delay:
            time.sleep(self.post_delay)
        if self.exc is not None:
            raise self.exc
        return self.result if self.result is not None else _result(task.output_path or "/tmp/out.mzml")


class _CountingStub:
    """Gate stub that tracks peak concurrent workers for the queue test."""

    def __init__(self, release: threading.Event) -> None:
        self.release = release
        self.lock = threading.Lock()
        self.active = 0
        self.peak = 0

    def __call__(
        self,
        task: ConversionTask,
        cancel_event: threading.Event,
        on_progress: Optional[Callable[[int, int | None], None]],
        on_phase: Optional[Callable[[str, Optional[str]], None]],
    ) -> Any:
        with self.lock:
            self.active += 1
            self.peak = max(self.peak, self.active)
        try:
            self.release.wait(timeout=2.0)
            return _result(task.output_path or "/tmp/out.mzml")
        finally:
            with self.lock:
                self.active -= 1


# ---------------------------------------------------------------------------
# add / start
# ---------------------------------------------------------------------------


def test_add_creates_queued_snapshots_and_start_dispatches(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    events: list[ConversionTask] = []
    stub = _ScriptedStub(
        result=_result(tmp_path / "a.mzml", spectra=3, chromatograms=1, elapsed=0.12)
    )
    _install_stub(monkeypatch, stub)

    manager = _make_manager(tmp_path, events)
    snapshots = manager.add(
        ["/tmp/a.D", "/tmp/b.D"], tmp_path / "out", output_format="mzml"
    )

    assert len(snapshots) == 2
    ids = {s.id for s in snapshots}
    assert len(ids) == 2  # unique 12-hex-char ids
    for snap in snapshots:
        assert snap.status is TaskStatus.QUEUED
        assert snap.created_at > 0
        assert snap.progress_current == 0
        assert snap.progress_total is None
        assert snap.result_path is None
        # mzml suffix hint resolved against the output directory
        assert snap.output_path is not None and snap.output_path.suffix == ".mzml"

    manager.start()
    final = [_wait_status(manager, s.id, TERMINAL_STATUSES) for s in snapshots]
    assert {s.status for s in final} == {TaskStatus.SUCCEEDED}
    assert all(s.spectra_written == 3 for s in final)
    assert all(s.chromatograms_written == 1 for s in final)
    manager.shutdown()
    _drain_threads()


def test_add_after_start_submits_immediately(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _install_stub(monkeypatch, _ScriptedStub())
    manager = _make_manager(tmp_path)
    manager.start()
    snap = manager.add(["/tmp/late.D"], tmp_path / "out")[0]
    assert snap.status is TaskStatus.QUEUED
    final = _wait_status(manager, snap.id, TERMINAL_STATUSES)
    assert final.status is TaskStatus.SUCCEEDED
    manager.shutdown()
    _drain_threads()


# ---------------------------------------------------------------------------
# Queue concurrency
# ---------------------------------------------------------------------------


def test_concurrency_capped_by_max_workers(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    release = threading.Event()
    stub = _CountingStub(release)
    _install_stub(monkeypatch, stub)

    manager = _make_manager(tmp_path, max_workers=2)
    snapshots = manager.add([f"/tmp/f{i}.D" for i in range(4)], tmp_path / "out")
    manager.start()

    time.sleep(0.35)  # fill the 2 slots; the other two stay queued
    assert stub.peak == 2

    release.set()
    for s in snapshots:
        final = _wait_status(manager, s.id, TERMINAL_STATUSES)
        assert final.status is TaskStatus.SUCCEEDED
    manager.shutdown()
    _drain_threads()


def test_overall_progress_aggregation(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _install_stub(monkeypatch, _ScriptedStub())
    manager = _make_manager(tmp_path, max_workers=1)
    a, b = manager.add(["/tmp/a.D", "/tmp/b.D"], tmp_path / "out")
    manager.start()
    _wait_status(manager, a.id, TERMINAL_STATUSES)
    agg = manager.overall_progress()
    assert agg["total"] == 2
    # b may already have finished on the single worker; only settled counts
    # are asserted, the in-flight bucket is either queued or running.
    assert agg["done"] in (1, 2)
    assert agg["succeeded"] == agg["done"]
    if agg["done"] == 1:
        assert agg["queued"] + agg["running"] == 1
    _wait_status(manager, b.id, TERMINAL_STATUSES)
    manager.shutdown()
    _drain_threads()


@pytest.mark.parametrize("bad", [0, -1, 2.5, "3", True, None])
def test_set_max_workers_rejects_invalid_values(
    tmp_path: Path, bad: Any
) -> None:
    manager = _make_manager(tmp_path, max_workers=1)
    with pytest.raises(ValueError):
        manager.set_max_workers(bad)  # type: ignore[arg-type]
    manager.shutdown()
    _drain_threads()


def test_set_max_workers_allowed_before_start(tmp_path: Path) -> None:
    manager = _make_manager(tmp_path, max_workers=1)
    manager.set_max_workers(4)
    assert manager._max_workers == 4  # noqa: SLF001 - internal pool size
    manager.shutdown()
    _drain_threads()


def test_set_max_workers_rejected_after_start_and_while_running(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    blocker = threading.Event()

    def blocking_stub(
        task: ConversionTask,
        cancel_event: threading.Event,
        on_progress: Optional[Callable[[int, int | None], None]],
        on_phase: Optional[Callable[[str, Optional[str]], None]],
    ) -> Any:
        blocker.wait(timeout=2.0)
        return _result(task.output_path or "/tmp/out.mzml")

    _install_stub(monkeypatch, blocking_stub)
    manager = _make_manager(tmp_path, max_workers=2)
    manager.add(["/tmp/mw.D"], tmp_path / "out")
    manager.start()
    time.sleep(0.1)

    # Pool already started: adjustment is rejected once the executor exists.
    with pytest.raises(RuntimeError):
        manager.set_max_workers(3)

    snap = manager.add(["/tmp/mw2.D"], tmp_path / "out")[0]
    _wait_status(manager, snap.id, frozenset(RUNNING_STATUSES))
    with pytest.raises(RuntimeError):
        manager.set_max_workers(2)  # task running
    blocker.set()
    manager.shutdown()
    _drain_threads()


# ---------------------------------------------------------------------------
# Immutable snapshots
# ---------------------------------------------------------------------------


def test_events_are_immutable_frozen_snapshots(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    events: list[ConversionTask] = []
    stub = _ScriptedStub(progress=[(10, 100), (40, 100)])
    _install_stub(monkeypatch, stub)

    manager = _make_manager(tmp_path, events)
    snap = manager.add(["/tmp/imm.D"], tmp_path / "out")[0]
    manager.start()
    final = _wait_status(manager, snap.id, TERMINAL_STATUSES)

    # Snapshot is a frozen dataclass: mutation raises and the record is untouched.
    with pytest.raises(FrozenInstanceError):
        final.status = TaskStatus.FAILED  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        final.progress_current = 999  # type: ignore[misc]

    # The early queued event must not be retroactively rewritten by later replaces.
    queued = events[0]
    assert queued.status is TaskStatus.QUEUED
    assert queued.progress_current == 0
    assert queued.progress_total is None

    # Later states are fresh copies, not the same mutable object handed around.
    later = [e for e in events if e.status is TaskStatus.CONVERTING]
    assert later
    assert later[-1] is not final
    assert manager.get(snap.id) == final
    manager.shutdown()
    _drain_threads()


def test_options_are_deep_copied_without_alias(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Regression: snapshot options must be deep copies, not shared references.

    Mutating the caller's nested containers after ``add``, or mutating one
    task's options, must not leak into another snapshot or the internal record.
    """
    reader = {"centroid": True, "tags": ["a", "b"], "nested": {"x": 1}}
    writer = {"compression": "zlib", "flags": [1, 2]}

    manager = _make_manager(tmp_path)
    first = manager.add(
        ["/tmp/deep.D"],
        tmp_path / "out",
        "mzml",
        writer_options=writer,
        reader_options=reader,
    )[0]
    second = manager.add(
        ["/tmp/deep2.D"],
        tmp_path / "out",
        "mzml",
        writer_options=dict(writer),
        reader_options=dict(reader),
    )[0]

    # Mutate the caller originals after add: the snapshots keep the old values.
    reader["tags"].append("MUTATED")
    reader["nested"]["x"] = 999
    writer["flags"].append(999)

    assert first.reader_options == {"centroid": True, "tags": ["a", "b"], "nested": {"x": 1}}
    assert first.writer_options == {"compression": "zlib", "flags": [1, 2]}
    # second copied the originals before the mutation too; no aliasing between tasks.
    assert second.reader_options["tags"] == ["a", "b"]
    assert second.reader_options["nested"]["x"] == 1
    assert second.writer_options["flags"] == [1, 2]
    manager.shutdown()
    _drain_threads()


# ---------------------------------------------------------------------------
# Progress denominator: trusted vs unknown
# ---------------------------------------------------------------------------


def test_trusted_total_is_reported(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    events: list[ConversionTask] = []
    stub = _ScriptedStub(progress=[(30, 100)])
    _install_stub(monkeypatch, stub)
    manager = _make_manager(tmp_path, events)
    snap = manager.add(["/tmp/known.D"], tmp_path / "out")[0]
    manager.start()
    _wait_status(manager, snap.id, TERMINAL_STATUSES)

    progress_events = [e for e in events if e.progress_total is not None]
    assert progress_events, "expected at least one trusted-progress event"
    latest = progress_events[-1]
    assert latest.progress_current == 30
    assert latest.progress_total == 100
    manager.shutdown()
    _drain_threads()


def test_unknown_total_stays_none(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    events: list[ConversionTask] = []
    stub = _ScriptedStub(progress=[(30, None)])
    _install_stub(monkeypatch, stub)
    manager = _make_manager(tmp_path, events)
    snap = manager.add(["/tmp/unknown.D"], tmp_path / "out")[0]
    manager.start()
    _wait_status(manager, snap.id, TERMINAL_STATUSES)

    progress_events = [e for e in events if e.progress_current == 30]
    assert progress_events
    latest = progress_events[-1]
    assert latest.progress_total is None  # no fabricated denominator
    assert latest.eta_seconds is None
    manager.shutdown()
    _drain_threads()


def test_negative_or_unparseable_total_coerced_to_none(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    events: list[ConversionTask] = []
    stub = _ScriptedStub(progress=[(10, -5), (20, "not-a-number")])  # type: ignore[list-item]
    _install_stub(monkeypatch, stub)
    manager = _make_manager(tmp_path, events)
    snap = manager.add(["/tmp/bad.D"], tmp_path / "out")[0]
    manager.start()
    _wait_status(manager, snap.id, TERMINAL_STATUSES)

    for event in events:
        if event.progress_current in (10, 20):
            assert event.progress_total is None
    manager.shutdown()
    _drain_threads()


def test_late_progress_after_writing_keeps_writing_status(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Regression: a late progress callback after the writing phase must not
    roll the status back to ``converting``."""
    events: list[ConversionTask] = []

    def phase_stub(
        task: ConversionTask,
        cancel_event: threading.Event,
        on_progress: Optional[Callable[[int, int | None], None]],
        on_phase: Optional[Callable[[str, Optional[str]], None]],
    ) -> Any:
        on_phase("converting", "解码中")
        on_progress(2, 5)
        on_phase("writing", "写出结果")
        on_progress(3, 5)  # late progress: status must stay writing
        return _result(task.output_path or "/tmp/out.mzml", spectra=3)

    _install_stub(monkeypatch, phase_stub)
    manager = _make_manager(tmp_path, events)
    snap = manager.add(["/tmp/phase.D"], tmp_path / "out")[0]
    manager.start()
    _wait_status(manager, snap.id, TERMINAL_STATUSES)

    writing_events = [e for e in events if e.status is TaskStatus.WRITING]
    assert writing_events, "expected a writing-phase event"
    late = [e for e in writing_events if e.progress_current == 3]
    assert late, "late progress while writing should be retained on the writing event"
    assert all(e.status is TaskStatus.WRITING for e in late)
    # No event regresses from writing back to converting.
    writing_seen = False
    for event in events:
        if event.status is TaskStatus.WRITING:
            writing_seen = True
        if writing_seen and event.status is TaskStatus.CONVERTING:
            pytest.fail(f"writing phase regressed to converting: {event}")
    manager.shutdown()
    _drain_threads()


# ---------------------------------------------------------------------------
# Speed / elapsed / ETA
# ---------------------------------------------------------------------------


def test_speed_and_eta_with_trusted_total(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    events: list[ConversionTask] = []
    stub = _ScriptedStub(pre_delay=0.05, progress=[(10, 100)])
    _install_stub(monkeypatch, stub)
    manager = _make_manager(tmp_path, events)
    snap = manager.add(["/tmp/rate.D"], tmp_path / "out")[0]
    manager.start()
    _wait_status(manager, snap.id, TERMINAL_STATUSES)

    running = [e for e in events if e.status in RUNNING_STATUSES and e.progress_current == 10]
    assert running
    rate = running[-1]
    assert rate.speed is not None and rate.speed > 0
    assert rate.eta_seconds is not None and rate.eta_seconds > 0
    # (total - current) / speed
    assert rate.eta_seconds == pytest.approx((100 - 10) / rate.speed, rel=1e-6)

    final = manager.get(snap.id)
    assert final is not None
    assert final.speed is None and final.eta_seconds is None  # cleared on terminal
    manager.shutdown()
    _drain_threads()


def test_no_eta_with_unknown_total_even_when_speed_exists(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    events: list[ConversionTask] = []
    stub = _ScriptedStub(pre_delay=0.05, progress=[(10, None)])
    _install_stub(monkeypatch, stub)
    manager = _make_manager(tmp_path, events)
    snap = manager.add(["/tmp/noeta.D"], tmp_path / "out")[0]
    manager.start()
    _wait_status(manager, snap.id, TERMINAL_STATUSES)

    running = [
        e for e in events if e.status in RUNNING_STATUSES and e.progress_current == 10
    ]
    assert running
    rate = running[-1]
    assert rate.speed is not None and rate.speed > 0
    assert rate.eta_seconds is None
    manager.shutdown()
    _drain_threads()


def test_zero_current_yields_no_rate(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    events: list[ConversionTask] = []
    stub = _ScriptedStub(progress=[(0, 100)])
    _install_stub(monkeypatch, stub)
    manager = _make_manager(tmp_path, events)
    snap = manager.add(["/tmp/zero.D"], tmp_path / "out")[0]
    manager.start()
    _wait_status(manager, snap.id, TERMINAL_STATUSES)
    for event in events:
        if event.progress_current == 0:
            assert event.speed is None
            assert event.eta_seconds is None
    manager.shutdown()
    _drain_threads()


# ---------------------------------------------------------------------------
# Heartbeat watchdog: stalled detection and recovery
# ---------------------------------------------------------------------------


def test_stalled_flag_set_after_silence_then_cleared_on_activity(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    events: list[ConversionTask] = []

    def slow_stub(
        task: ConversionTask,
        cancel_event: threading.Event,
        on_progress: Optional[Callable[[int, int | None], None]],
        on_phase: Optional[Callable[[str, Optional[str]], None]],
    ) -> Any:
        time.sleep(0.45)  # silent beyond stall_after: watchdog must flag stalled
        if on_progress is not None:
            on_progress(5, 50)  # activity clears the flag
        time.sleep(0.1)
        return _result(task.output_path or "/tmp/out.mzml")

    _install_stub(monkeypatch, slow_stub)
    manager = _make_manager(tmp_path, events, stall_after=0.2)
    snap = manager.add(["/tmp/slow.D"], tmp_path / "out")[0]
    manager.start()
    final = _wait_status(manager, snap.id, TERMINAL_STATUSES)

    stalled_events = [e for e in events if e.stalled]
    assert stalled_events, "watchdog should have flagged a stalled task"
    assert all(e.status in RUNNING_STATUSES for e in stalled_events)

    # The watchdog fills elapsed seconds and heartbeat stamps while running.
    running_events = [e for e in events if e.status in RUNNING_STATUSES]
    assert any(e.elapsed_seconds is not None for e in running_events)
    assert all(e.heartbeat_at is not None for e in running_events)

    recovered = [e for e in events if not e.stalled and e.progress_current == 5]
    assert recovered, "activity should clear the stalled flag"
    assert final.stalled is False
    assert final.heartbeat_at is not None
    manager.shutdown()
    _drain_threads()


# ---------------------------------------------------------------------------
# Cancellation
# ---------------------------------------------------------------------------


def test_cancel_queued_task_finalizes_immediately(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _install_stub(monkeypatch, _ScriptedStub(pre_delay=0.3))
    manager = _make_manager(tmp_path, max_workers=1)
    a, b = manager.add(["/tmp/a.D", "/tmp/b.D"], tmp_path / "out")
    manager.start()
    time.sleep(0.15)  # a occupies the single slot; b stays queued

    assert manager.cancel(b.id) is True
    cancelled = manager.get(b.id)
    assert cancelled is not None
    assert cancelled.status is TaskStatus.CANCELLED
    assert cancelled.error_kind == "cancelled"
    assert cancelled.error
    assert cancelled.finished_at is not None

    # a still runs to completion; the cancelled entry is terminal and removable.
    final_a = _wait_status(manager, a.id, TERMINAL_STATUSES)
    assert final_a.status is TaskStatus.SUCCEEDED
    manager.shutdown()
    _drain_threads()


def test_cancel_running_task_is_cooperative(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    stub = _ScriptedStub(poll_cancel=True)
    _install_stub(monkeypatch, stub)
    manager = _make_manager(tmp_path, max_workers=1)
    snap = manager.add(["/tmp/run.D"], tmp_path / "out")[0]
    manager.start()
    time.sleep(0.15)

    assert manager.cancel(snap.id) is True
    final = _wait_status(manager, snap.id, TERMINAL_STATUSES)
    assert final.status is TaskStatus.CANCELLED
    assert final.error_kind == "cancelled"
    manager.shutdown()
    _drain_threads()


def test_cancel_terminal_task_is_noop(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _install_stub(monkeypatch, _ScriptedStub())
    manager = _make_manager(tmp_path)
    snap = manager.add(["/tmp/done.D"], tmp_path / "out")[0]
    manager.start()
    _wait_status(manager, snap.id, TERMINAL_STATUSES)

    assert manager.cancel(snap.id) is False
    assert manager.cancel("does-not-exist") is False
    manager.shutdown()
    _drain_threads()


# ---------------------------------------------------------------------------
# Failure classification
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "exc,expected_kind",
    [
        (FileExistsError("out.mzml"), "exists"),
        (FileNotFoundError("missing.raw"), "missing"),
        (NotADirectoryError("no dir"), "missing"),
        (TimeoutError("read timed out"), "timeout"),
        (core_exc.UnsupportedFormatError("weird container"), "unsupported"),
        (core_exc.DependencyError("openaraw missing"), "dependency"),
        (core_exc.FormatError("truncated arrays"), "format"),
        (core_exc.UniConvertError("base family"), "unexpected"),
        (OSError("device io"), "missing"),
        (ValueError("plain value"), "unexpected"),
    ],
)
def test_failure_classification(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    exc: BaseException,
    expected_kind: str,
) -> None:
    events: list[ConversionTask] = []
    _install_stub(monkeypatch, _ScriptedStub(exc=exc))
    manager = _make_manager(tmp_path, events)
    snap = manager.add(["/tmp/err.D"], tmp_path / "out")[0]
    manager.start()
    final = _wait_status(manager, snap.id, TERMINAL_STATUSES)

    assert final.status is TaskStatus.FAILED
    assert final.error_kind == expected_kind
    assert final.error is not None
    assert type(exc).__name__ in final.error
    # Message carries class name + text only: no traceback frames or array dump.
    assert "\n" not in final.error
    assert expected_kind in ERROR_KINDS
    manager.shutdown()
    _drain_threads()


def test_cancelled_exception_classifies_as_cancelled(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _install_stub(
        monkeypatch,
        _ScriptedStub(exc=core_exc.OperationCancelledError("stop")),
    )
    manager = _make_manager(tmp_path)
    snap = manager.add(["/tmp/c.D"], tmp_path / "out")[0]
    manager.start()
    final = _wait_status(manager, snap.id, TERMINAL_STATUSES)
    assert final.status is TaskStatus.CANCELLED
    assert final.error_kind == "cancelled"
    manager.shutdown()
    _drain_threads()


def test_classify_error_message_contains_class_name_only() -> None:
    kind, message = classify_error(FileNotFoundError("acquisition missing"))
    assert kind == "missing"
    assert message == "FileNotFoundError: acquisition missing"
    kind2, message2 = classify_error(ValueError("x"))
    assert kind2 == "unexpected"
    assert message2 == "ValueError: x"


# ---------------------------------------------------------------------------
# Retry
# ---------------------------------------------------------------------------


def test_retry_requeues_failed_task_and_resets_progress(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    fail_stub = _ScriptedStub(exc=FileNotFoundError("missing"))
    release = threading.Event()

    def gated_ok(task, cancel_event, on_progress, on_phase):
        assert release.wait(timeout=2.0), "timed out waiting to finish retry"
        return _result(tmp_path / "retry.mzml", spectra=2)

    _install_stub(monkeypatch, fail_stub)

    events: list[ConversionTask] = []
    manager = _make_manager(tmp_path, events)
    snap = manager.add(["/tmp/retry.D"], tmp_path / "out")[0]
    manager.start()
    failed = _wait_status(manager, snap.id, TERMINAL_STATUSES)
    assert failed.status is TaskStatus.FAILED
    assert failed.error_kind == "missing"

    # Install the succeeding worker before retry: a fast pool may dispatch the
    # fresh attempt before retry() returns.  Assert the synchronous QUEUED event
    # rather than racing that valid transition with a get() on the live record.
    _install_stub(monkeypatch, gated_ok)
    assert manager.retry(snap.id) is True
    requeued = next(
        event for event in reversed(events) if event.status is TaskStatus.QUEUED
    )
    assert requeued.error is None
    assert requeued.error_kind is None
    assert requeued.progress_current == 0
    assert requeued.progress_total is None
    assert requeued.result_path is None
    assert requeued.started_at is None

    release.set()
    final = _wait_status(manager, snap.id, TERMINAL_STATUSES)
    assert final.status is TaskStatus.SUCCEEDED
    assert final.spectra_written == 2
    manager.shutdown()
    _drain_threads()


def test_retry_rejects_non_retryable_states(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _install_stub(monkeypatch, _ScriptedStub())
    manager = _make_manager(tmp_path)
    queued = manager.add(["/tmp/q.D"], tmp_path / "out")[0]
    assert manager.retry(queued.id) is False  # still queued, not failed/cancelled

    manager.start()
    done = _wait_status(manager, queued.id, TERMINAL_STATUSES)
    assert manager.retry(done.id) is False  # succeeded is not retryable
    assert manager.retry("unknown-id") is False
    manager.shutdown()
    _drain_threads()


def test_stale_attempt_callbacks_do_not_pollute_new_attempt(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Regression: a retired attempt's late callbacks must not touch the retry.

    The first attempt fails and spawns a side thread that reports progress only
    after the retry has re-queued the task. Generation tagging drops that stale
    progress; the fresh attempt's READING snapshot carries no residual error,
    and a progress callback arriving after the attempt is terminal is ignored.
    """
    events: list[ConversionTask] = []
    manager = _make_manager(
        tmp_path, events, max_workers=1, heartbeat_interval=0.02, stall_after=5.0
    )

    def race_stub(
        task: ConversionTask,
        cancel_event: threading.Event,
        on_progress: Optional[Callable[[int, int | None], None]],
        on_phase: Optional[Callable[[str, Optional[str]], None]],
    ) -> Any:
        def late_callback() -> None:
            time.sleep(0.25)  # fires after the first attempt has failed and retried
            on_progress(99, 100)

        threading.Thread(target=late_callback, daemon=True).start()
        raise core_exc.FormatError("bad format")

    _install_stub(monkeypatch, race_stub)
    snap = manager.add(["/tmp/race.D"], tmp_path / "out", "mzml")[0]
    manager.start()

    first = _wait_status(manager, snap.id, frozenset({TaskStatus.FAILED}))
    assert first.status is TaskStatus.FAILED
    assert first.error_kind == "format"

    assert manager.retry(snap.id) is True
    second = _wait_status(manager, snap.id, frozenset({TaskStatus.FAILED}))
    assert second.status is TaskStatus.FAILED
    assert second.error_kind == "format"
    assert manager._records[snap.id].generation == 1  # noqa: SLF001

    time.sleep(0.4)  # let every stale side-thread callback fire

    final = manager.get(snap.id)
    assert final is not None
    # Stale 99/100 progress never lands on the fresh attempt.
    assert final.progress_current != 99
    assert final.error_kind == "format"
    leaked = [e for e in events if e.progress_current == 99]
    assert leaked == [], f"stale progress event leaked: {leaked}"

    # No READING snapshot from either attempt carries a residual error.
    for reading in (e for e in events if e.status is TaskStatus.READING):
        assert reading.error is None
        assert reading.error_kind is None
    manager.shutdown()
    _drain_threads()


# ---------------------------------------------------------------------------
# Removal / clear finished
# ---------------------------------------------------------------------------


def test_remove_rules(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    blocker = threading.Event()

    def blocking_stub(
        task: ConversionTask,
        cancel_event: threading.Event,
        on_progress: Optional[Callable[[int, int | None], None]],
        on_phase: Optional[Callable[[str, Optional[str]], None]],
    ) -> Any:
        blocker.wait(timeout=2.0)
        return _result(task.output_path or "/tmp/out.mzml")

    _install_stub(monkeypatch, blocking_stub)
    manager = _make_manager(tmp_path, max_workers=1)
    running, spare = manager.add(["/tmp/run.D", "/tmp/queued.D"], tmp_path / "out")
    manager.start()
    time.sleep(0.15)

    # A running task cannot be removed before cancellation; a queued one can.
    assert manager.remove(running.id) is False
    assert manager.remove(spare.id) is True
    assert manager.get(spare.id) is None

    blocker.set()
    _wait_status(manager, running.id, TERMINAL_STATUSES)
    assert manager.remove(running.id) is True  # terminal: removable
    assert manager.remove(running.id) is False  # already gone
    manager.shutdown()
    _drain_threads()


def test_clear_finished_drops_terminal_but_keeps_failed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _install_stub(monkeypatch, _ScriptedStub(exc=FileNotFoundError("missing")))
    manager = _make_manager(tmp_path)
    failed = manager.add(["/tmp/fail.D"], tmp_path / "out")[0]
    manager.start()
    _wait_status(manager, failed.id, TERMINAL_STATUSES)

    # Synthesize succeeded / cancelled siblings directly through the public API
    # path: run one to success, cancel one while queued.
    _install_stub(monkeypatch, _ScriptedStub())
    succeeded = manager.add(["/tmp/ok.D"], tmp_path / "out")[0]
    manager.start()
    _wait_status(manager, succeeded.id, TERMINAL_STATUSES)

    _install_stub(monkeypatch, _ScriptedStub(pre_delay=0.3))
    cancelled = manager.add(["/tmp/cancel.D"], tmp_path / "out")[0]
    manager.start()
    time.sleep(0.1)
    manager.cancel(cancelled.id)
    _wait_status(manager, cancelled.id, TERMINAL_STATUSES)

    removed = manager.clear_finished()
    assert removed == 2  # succeeded + cancelled
    remaining = {t.id: t.status for t in manager.tasks()}
    assert remaining == {failed.id: TaskStatus.FAILED}
    manager.shutdown()
    _drain_threads()


# ---------------------------------------------------------------------------
# Shutdown: idempotent, releases pool and monitor threads
# ---------------------------------------------------------------------------


def test_shutdown_is_idempotent_and_releases_threads(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def cancelling_stub(
        task: ConversionTask,
        cancel_event: threading.Event,
        on_progress: Optional[Callable[[int, int | None], None]],
        on_phase: Optional[Callable[[str, Optional[str]], None]],
    ) -> Any:
        # Cooperative worker: stops as soon as the shutdown cancel event is set.
        while not cancel_event.wait(timeout=0.05):
            pass
        raise core_exc.OperationCancelledError("shutting down")

    _install_stub(monkeypatch, cancelling_stub)
    manager = _make_manager(tmp_path, max_workers=2)
    snapshots = manager.add([f"/tmp/s{i}.D" for i in range(3)], tmp_path / "out")
    manager.start()
    time.sleep(0.2)

    manager.shutdown(timeout=1.0)
    manager.shutdown(timeout=1.0)  # second call must be a safe no-op

    # Bounded worker-thread join happens inside shutdown: no ui thread residue
    # remains before any external drain.
    assert _alive_ui_threads() == []
    _drain_threads(timeout=1.0)
    assert _alive_ui_threads() == []
    # State after shutdown: no executor reference left dangling.
    assert manager._executor is None  # noqa: SLF001 - internal teardown inspection
    for snap in snapshots:
        assert manager.get(snap.id) is None or manager.get(snap.id).status in (
            TaskStatus.CANCELLED,
            TaskStatus.FAILED,
        )


# ---------------------------------------------------------------------------
# Persistent log
# ---------------------------------------------------------------------------


def test_log_persisted_under_state_dir_and_dir_created(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    events: list[ConversionTask] = []
    nested = tmp_path / "状态目录" / "嵌套"  # missing parents, non-ascii
    manager = _make_manager(
        tmp_path,
        events,
        state_subdir=str(Path("状态目录") / "嵌套"),
        max_workers=1,
    )
    assert nested.is_dir()  # state directory created on demand

    stub = _ScriptedStub(result=_result(nested / "out.mzml", spectra=1))
    _install_stub(monkeypatch, stub)
    snap = manager.add(["/tmp/log.D"], str(nested / "输出"))[0]
    manager.start()
    final = _wait_status(manager, snap.id, TERMINAL_STATUSES)
    assert final.status is TaskStatus.SUCCEEDED

    log_file = manager.log_path()
    assert log_file.parent == nested
    assert log_file.exists()
    text = log_file.read_text(encoding="utf-8")
    assert snap.id in text
    assert "succeeded" in text
    # Only metadata / counts are logged: no raw array payload marker.
    assert "mz_array" not in text
    manager.shutdown()
    _drain_threads()


def test_handlers_are_per_instance_and_do_not_residue_after_shutdown(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Regression: each manager owns a dedicated child logger and its rotating
    handler bound to its own state directory. Two live managers must not write
    into each other's log file; records still propagate up the hierarchy, and
    shutdown detaches/closes the instance handler with no residue on the shared
    UI or core loggers."""
    parent_ui = logging.getLogger("uniconvert.ui.tasks")
    core_log = logging.getLogger("uniconvert")
    baseline_ui = set(parent_ui.handlers)
    baseline_core = set(core_log.handlers)

    dir_a = tmp_path / "alpha"
    dir_b = tmp_path / "beta"
    m1 = _make_manager(tmp_path, state_dir=dir_a)
    m2 = _make_manager(tmp_path, state_dir=dir_b)

    # Per-instance child logger ``uniconvert.ui.tasks.<hex>``; propagation on.
    assert m1._logger.name.startswith("uniconvert.ui.tasks.")  # noqa: SLF001
    assert m2._logger.name.startswith("uniconvert.ui.tasks.")  # noqa: SLF001
    assert m1._logger.name != m2._logger.name  # noqa: SLF001
    assert m1._logger.propagate is True  # noqa: SLF001

    # Each instance handler is bound to its own log file only.
    m1_files = [Path(h.baseFilename) for h in m1._logger.handlers]  # noqa: SLF001
    m2_files = [Path(h.baseFilename) for h in m2._logger.handlers]  # noqa: SLF001
    assert m1_files == [dir_a / "uniconvert-ui.log"]
    assert m2_files == [dir_b / "uniconvert-ui.log"]

    # Shared parent / core loggers carry no per-instance file handler.
    assert set(parent_ui.handlers) == baseline_ui
    assert set(core_log.handlers) == baseline_core

    # A and B coexist: records do not cross state directories.
    m1._logger.info("MARKER-A-UNIQUE")  # noqa: SLF001
    m2._logger.info("MARKER-B-UNIQUE")  # noqa: SLF001
    text_a = (dir_a / "uniconvert-ui.log").read_text(encoding="utf-8")
    text_b = (dir_b / "uniconvert-ui.log").read_text(encoding="utf-8")
    assert "MARKER-A-UNIQUE" in text_a and "MARKER-B-UNIQUE" not in text_a
    assert "MARKER-B-UNIQUE" in text_b and "MARKER-A-UNIQUE" not in text_b

    # Propagation: the record still reaches the ancestor chain (pytest caplog).
    with caplog.at_level(logging.INFO, logger=m1._logger.name):  # noqa: SLF001
        m1._logger.info("PROPAGATE-A")  # noqa: SLF001
    assert any(r.getMessage() == "PROPAGATE-A" for r in caplog.records)

    m1.shutdown()
    m2.shutdown()

    # No residue handlers on instance child loggers or shared ancestors.
    assert m1._logger.handlers == []  # noqa: SLF001
    assert m2._logger.handlers == []  # noqa: SLF001
    assert set(parent_ui.handlers) == baseline_ui
    assert set(core_log.handlers) == baseline_core
    # Persisted files remain on disk even though their handlers are closed.
    assert (dir_a / "uniconvert-ui.log").exists()
    assert (dir_b / "uniconvert-ui.log").exists()


def test_missing_input_surfaces_as_missing_logged_failure(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    manager = _make_manager(tmp_path)
    _install_stub(monkeypatch, _ScriptedStub(exc=FileNotFoundError("acquisition absent")))
    snap = manager.add(["/tmp/absent.D"], tmp_path / "out")[0]
    manager.start()
    final = _wait_status(manager, snap.id, TERMINAL_STATUSES)
    assert final.status is TaskStatus.FAILED
    assert final.error_kind == "missing"
    text = manager.log_path().read_text(encoding="utf-8")
    assert snap.id in text and "missing" in text
    manager.shutdown()
    _drain_threads()


# ---------------------------------------------------------------------------
# Callback isolation
# ---------------------------------------------------------------------------


def test_event_callback_exception_does_not_break_task(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    delivered: list[ConversionTask] = []

    def flaky_callback(event: ConversionTask) -> None:
        delivered.append(event)
        raise RuntimeError("UI bridge exploded")

    manager = _make_manager(tmp_path, max_workers=1)
    manager._on_event = flaky_callback  # noqa: SLF001 - inject flaky callback
    _install_stub(monkeypatch, _ScriptedStub())
    snap = manager.add(["/tmp/cb.D"], tmp_path / "out")[0]
    manager.start()

    final = _wait_status(manager, snap.id, TERMINAL_STATUSES)
    assert final.status is TaskStatus.SUCCEEDED
    assert delivered, "events were still delivered before the callback failed"
    # The callback failure is recorded on the instance's own child logger,
    # not propagated as an exception into the worker thread.
    assert manager._logger.handlers  # noqa: SLF001 - instance owns its handler
    log_text = manager.log_path().read_text(encoding="utf-8")
    assert "event callback failed" in log_text
    assert "UI bridge exploded" in log_text
    manager.shutdown()
    _drain_threads()


# ---------------------------------------------------------------------------
# Non-ASCII paths with spaces
# ---------------------------------------------------------------------------


def test_chinese_and_space_paths_round_trip(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    events: list[ConversionTask] = []
    input_path = "实验 样本 一.D"
    out_dir = tmp_path / "输出 目录"

    def stub(
        task: ConversionTask,
        cancel_event: threading.Event,
        on_progress: Optional[Callable[[int, int | None], None]],
        on_phase: Optional[Callable[[str, Optional[str]], None]],
    ) -> Any:
        target = out_dir / "实验 样本 一.mzml"
        out_dir.mkdir(parents=True, exist_ok=True)
        target.write_text("placeholder", encoding="utf-8")
        return _result(target, spectra=1)

    _install_stub(monkeypatch, stub)
    manager = _make_manager(tmp_path, events)
    snap = manager.add([input_path], str(out_dir), output_format="mzml")[0]
    manager.start()
    final = _wait_status(manager, snap.id, TERMINAL_STATUSES)

    assert final.status is TaskStatus.SUCCEEDED
    assert "实验" in str(final.input_path)
    assert " " in str(final.input_path)
    assert final.result_path is not None
    assert "输出 目录" in str(final.result_path)
    assert final.result_path.exists()
    manager.shutdown()
    _drain_threads()
