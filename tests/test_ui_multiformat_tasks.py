"""Permanent regression tests for the multi-format batch UI backend.

Only the public task-layer contract (:meth:`TaskManager.add_batch` and the batch
query / cancel / retry / remove API) is exercised. The real core pipeline and
the :mod:`uniconvert.ui.worker` adapter are replaced by in-process stubs, so no
raw acquisition, optional backend or Qt binding is touched. Every manager uses
a ``tmp_path`` state directory: no repository log, report or fixture file is
written.

Coverage (contract: ``artifacts/ui-v2/multiformat-contract.md``):

* ``inputs × output_formats`` Cartesian expansion, format normalization and
  input deduplication;
* ``by_format`` / ``flat`` layouts; same-stem distinct inputs disambiguated;
* destination / ABF-sidecar conflicts skip without executing or overwriting;
  ``overwrite=True`` passes the flag down and still runs;
* :class:`BatchSummary` honest status derivation (succeeded / partial / failed /
  cancelled / skipped) and terminal progress accounting;
* ``cancel_batch`` / ``retry_failed`` / ``remove_batch`` scope limited to the
  explicit batch, with retry generation isolation;
* legacy :meth:`TaskManager.add` keeps no batch identity;
* bounded pool concurrency, Chinese / space path round-trip, options deep
  copy, feedback field exposure, and manager record isolation.
"""
from __future__ import annotations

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
from uniconvert.ui.feedback import _TASK_FIELDS  # noqa: E402
from uniconvert.ui.tasks import (  # noqa: E402
    TERMINAL_STATUSES,
    BatchStatus,
    ConversionTask,
    TaskManager,
    TaskStatus,
)

WORKER_ATTR = "execute_conversion"
_TERMINAL_WAIT = 1.5

# Valid core format ids, mirrored from ``uniconvert.convert.available_formats``.
# Kept local so this file fails loudly if the core format set changes.
ALL_FORMATS = ("mzml", "ms1", "ms2", "mgf", "msp", "csv", "abf")

# Canonical by-format directory name per core id (contract display casing).
CANONICAL_DIR: dict[str, str] = {
    "mzml": "mzML",
    "ms1": "MS1",
    "ms2": "MS2",
    "mgf": "MGF",
    "msp": "MSP",
    "csv": "CSV",
    "abf": "ABF",
}


# ---------------------------------------------------------------------------
# Stub workers and helpers
# ---------------------------------------------------------------------------


def _result(
    output_path: Path,
    *,
    spectra: int = 1,
    chromatograms: int = 0,
    elapsed: float = 0.02,
) -> Any:
    return types.SimpleNamespace(
        output_path=Path(output_path),
        spectra_written=spectra,
        chromatograms_written=chromatograms,
        elapsed_seconds=elapsed,
        output_format=getattr(output_path, "suffix", "").lstrip("."),
    )


def _install_stub(monkeypatch: pytest.MonkeyPatch, handler: Callable[..., Any]) -> None:
    monkeypatch.setattr(worker_mod, WORKER_ATTR, handler)


_MANAGERS: list[TaskManager] = []


@pytest.fixture(autouse=True)
def _finalize_managers() -> None:
    """Shut down and drain every manager, even after a failed test."""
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
    state_dir: Path | None = None,
    max_workers: int = 2,
    heartbeat_interval: float = 0.05,
    stall_after: float = 5.0,
) -> TaskManager:
    manager = TaskManager(
        on_event=events.append if events is not None else None,
        max_workers=max_workers,
        state_dir=state_dir if state_dir is not None else tmp_path / "state",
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


def _subtasks(manager: TaskManager, batch_id: str) -> list[ConversionTask]:
    return [t for t in manager.tasks() if t.batch_id == batch_id]


def _success_handler(
    task: ConversionTask,
    cancel_event: threading.Event,
    on_progress: Optional[Callable[[int, int | None], None]],
    on_phase: Optional[Callable[[str, Optional[str]], None]],
) -> Any:
    task.output_path.parent.mkdir(parents=True, exist_ok=True)
    task.output_path.write_text("converted", encoding="utf-8")
    return _result(task.output_path)


class _RecordingSuccess:
    """Success stub that records which subtasks the worker actually received."""

    def __init__(self) -> None:
        self.calls: list[str] = []

    def __call__(
        self,
        task: ConversionTask,
        cancel_event: threading.Event,
        on_progress: Optional[Callable[[int, int | None], None]],
        on_phase: Optional[Callable[[str, Optional[str]], None]],
    ) -> Any:
        self.calls.append(task.id)
        task.output_path.parent.mkdir(parents=True, exist_ok=True)
        task.output_path.write_text("converted", encoding="utf-8")
        return _result(task.output_path)


class _StemFail:
    """Fail subtasks whose input stem is in ``fail_stems``; succeed otherwise."""

    def __init__(self, fail_stems: set[str]) -> None:
        self.fail_stems = set(fail_stems)

    def __call__(
        self,
        task: ConversionTask,
        cancel_event: threading.Event,
        on_progress: Optional[Callable[[int, int | None], None]],
        on_phase: Optional[Callable[[str, Optional[str]], None]],
    ) -> Any:
        if task.input_path.stem in self.fail_stems:
            raise core_exc.FormatError("bad format")
        task.output_path.parent.mkdir(parents=True, exist_ok=True)
        task.output_path.write_text("converted", encoding="utf-8")
        return _result(task.output_path)


class _CountingStub:
    """Gate stub tracking peak concurrency for the pool-size test."""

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
            task.output_path.parent.mkdir(parents=True, exist_ok=True)
            task.output_path.write_text("converted", encoding="utf-8")
            return _result(task.output_path)
        finally:
            with self.lock:
                self.active -= 1


# ---------------------------------------------------------------------------
# Legacy regression
# ---------------------------------------------------------------------------


def test_legacy_add_keeps_no_batch_identity(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """``add`` legacy path: no batch id, empty sample key, conflict cleared."""
    _install_stub(monkeypatch, _success_handler)
    manager = _make_manager(tmp_path)

    snap = manager.add(["/tmp/legacy.D"], tmp_path / "out", "mzml")[0]
    assert snap.batch_id is None
    assert snap.sample_key == ""
    assert snap.conflict is False

    manager.start()
    final = _wait_status(manager, snap.id, TERMINAL_STATUSES)
    assert final.status is TaskStatus.SUCCEEDED
    assert final.batch_id is None
    manager.shutdown()
    _drain_threads()


# ---------------------------------------------------------------------------
# Expansion, normalization, layout and naming
# ---------------------------------------------------------------------------


def test_batch_expands_sample_by_format_cartesian(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Two inputs × three formats yield six independent subtasks."""
    _install_stub(monkeypatch, _success_handler)
    manager = _make_manager(tmp_path)

    inputs = ["/tmp/a.D", "/tmp/b.D"]
    summary = manager.add_batch(inputs, tmp_path / "out", ["mzml", "mgf", "csv"])

    assert summary.subtask_count == 6
    assert summary.input_count == 2
    assert len(summary.task_ids) == 6
    assert summary.formats == ("mzml", "mgf", "csv")

    subs = _subtasks(manager, summary.batch_id)
    assert len(subs) == 6
    sample_keys = {s.sample_key for s in subs}
    assert len(sample_keys) == 2
    for key in sample_keys:
        paired = [s for s in subs if s.sample_key == key]
        assert {s.output_format for s in paired} == {"mzml", "mgf", "csv"}
        assert len({s.id for s in paired}) == 3

    manager.start()
    for tid in summary.task_ids:
        _wait_status(manager, tid, TERMINAL_STATUSES)
    final = manager.get_batch(summary.batch_id)
    assert final is not None
    assert final.status is BatchStatus.SUCCEEDED
    assert final.succeeded == 6
    manager.shutdown()
    _drain_threads()


def test_by_format_layout_groups_output_in_format_dirs(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _install_stub(monkeypatch, _success_handler)
    manager = _make_manager(tmp_path)

    out = tmp_path / "out"
    summary = manager.add_batch(["/tmp/a.D"], out, ["mzml", "mgf"], layout="by_format")
    subs = _subtasks(manager, summary.batch_id)
    for sub in subs:
        assert sub.output_path.parent == out / CANONICAL_DIR[sub.output_format]
    manager.shutdown()


@pytest.mark.parametrize("fmt", ALL_FORMATS)
def test_by_format_directory_uses_canonical_name(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, fmt: str
) -> None:
    """Every format lands under its canonical display-named directory."""
    _install_stub(monkeypatch, _success_handler)
    manager = _make_manager(tmp_path)

    out = tmp_path / "out"
    summary = manager.add_batch(["/tmp/a.D"], out, [fmt], layout="by_format")
    sub = _subtasks(manager, summary.batch_id)[0]
    assert sub.output_path.parent == out / CANONICAL_DIR[fmt]
    manager.shutdown()


def test_flat_layout_writes_directly_under_output_dir(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _install_stub(monkeypatch, _success_handler)
    manager = _make_manager(tmp_path)

    out = tmp_path / "out"
    summary = manager.add_batch(["/tmp/a.D"], out, ["mzml", "csv"], layout="flat")
    subs = _subtasks(manager, summary.batch_id)
    for sub in subs:
        assert sub.output_path.parent == out
    manager.shutdown()


def test_identical_input_paths_are_deduplicated(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _install_stub(monkeypatch, _success_handler)
    manager = _make_manager(tmp_path)

    dup = str(tmp_path / "dup.D")
    summary = manager.add_batch([dup, dup], tmp_path / "out", ["mzml", "mgf"])

    assert summary.subtask_count == 2
    assert summary.input_count == 1
    subs = _subtasks(manager, summary.batch_id)
    assert {s.sample_key for s in subs} == {str(Path(dup).resolve()).casefold()}
    manager.shutdown()


def test_same_stem_distinct_inputs_are_disambiguated(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Two different directories holding the same stem get ``__2`` suffixes."""
    _install_stub(monkeypatch, _success_handler)
    manager = _make_manager(tmp_path)

    d1 = tmp_path / "dir1"
    d2 = tmp_path / "dir2"
    d1.mkdir()
    d2.mkdir()
    inputs = [str(d1 / "sample.D"), str(d2 / "sample.D")]

    summary = manager.add_batch(inputs, tmp_path / "flat", ["csv"], layout="flat")
    subs = _subtasks(manager, summary.batch_id)
    names = sorted(s.output_path.name for s in subs)
    assert names == ["sample.csv", "sample__2.csv"]
    # Distinct sample keys remain independent despite the shared stem.
    assert len({s.sample_key for s in subs}) == 2
    manager.shutdown()


def test_disambiguation_reserves_generated_suffixes_no_path_collision(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Two ``data.D`` plus one input already named ``data__2.D`` must not
    collide: the third destination takes the next free ``__3`` suffix."""
    _install_stub(monkeypatch, _success_handler)
    manager = _make_manager(tmp_path)

    dirs = [tmp_path / f"dir{i}" for i in (1, 2, 3)]
    for d in dirs:
        d.mkdir()
    inputs = [
        str(dirs[0] / "data.D"),
        str(dirs[1] / "data.D"),
        str(dirs[2] / "data__2.D"),
    ]

    summary = manager.add_batch(inputs, tmp_path / "flat", ["csv"], layout="flat")
    subs = _subtasks(manager, summary.batch_id)
    names = sorted(s.output_path.name for s in subs)

    # Generated suffixes are reserved, so the pre-existing ``data__2`` stem
    # cannot claim a name already handed out to a renamed peer.
    assert names == ["data.csv", "data__2.csv", "data__3.csv"]
    assert len({s.output_path for s in subs}) == 3  # no destination collision
    assert len({s.sample_key for s in subs}) == 3
    manager.shutdown()


def test_format_ids_are_normalized_and_deduplicated(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _install_stub(monkeypatch, _success_handler)
    manager = _make_manager(tmp_path)

    summary = manager.add_batch(
        ["/tmp/a.D"], tmp_path / "out", ["MZML", "mzml", "MGF"]
    )
    assert summary.formats == ("mzml", "mgf")
    assert summary.subtask_count == 2
    manager.shutdown()


@pytest.mark.parametrize(
    "inputs, formats, layout, format_label",
    [
        ([], ["mzml"], "by_format", "inputs"),
        (["/tmp/a.D"], [], "by_format", "formats"),
        (["/tmp/a.D"], ["mzml"], "sideways", "layout"),
        (["/tmp/a.D"], ["pdf"], "by_format", "format"),
    ],
)
def test_invalid_batch_requests_raise_value_error(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    inputs: list[str],
    formats: list[str],
    layout: str,
    format_label: str,
) -> None:
    _install_stub(monkeypatch, _success_handler)
    manager = _make_manager(tmp_path)
    with pytest.raises(ValueError):
        manager.add_batch(inputs, tmp_path / "out", formats, layout=layout)
    # Nothing was queued on a rejected request.
    assert manager.tasks() == []
    manager.shutdown()


# ---------------------------------------------------------------------------
# Conflict preflight and overwrite
# ---------------------------------------------------------------------------


def test_existing_destination_without_overwrite_skips_exists_and_keeps_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A pre-existing destination is skipped as ``exists``; the worker never
    receives that subtask, and the original bytes are preserved."""
    recording = _RecordingSuccess()
    _install_stub(monkeypatch, recording)
    manager = _make_manager(tmp_path)

    out = tmp_path / "out"
    target = out / CANONICAL_DIR["mzml"] / "a.mzml"
    target.parent.mkdir(parents=True)
    target.write_text("ORIGINAL", encoding="utf-8")

    summary = manager.add_batch(["/tmp/a.D"], out, ["mzml", "mgf"])
    subs = _subtasks(manager, summary.batch_id)
    conflicted = next(s for s in subs if s.output_format == "mzml")
    kept = next(s for s in subs if s.output_format == "mgf")

    assert conflicted.status is TaskStatus.SKIPPED
    assert conflicted.conflict is True
    assert conflicted.error_kind == "exists"
    assert conflicted.result_path is None
    assert "冲突" in conflicted.phase_detail
    assert kept.status is TaskStatus.QUEUED
    assert kept.conflict is False

    manager.start()
    _wait_status(manager, kept.id, TERMINAL_STATUSES)

    # The skipped subtask was never handed to the worker.
    assert conflicted.id not in recording.calls
    assert target.read_text(encoding="utf-8") == "ORIGINAL"

    final = manager.get_batch(summary.batch_id)
    assert final is not None
    assert final.skipped == 1
    assert final.succeeded == 1
    # Success mixed with a conflict skip is a partial batch; ``skipped`` is
    # reserved for a batch where every subtask was skipped.
    assert final.status is BatchStatus.PARTIAL
    manager.shutdown()
    _drain_threads()


def test_existing_abf_sidecar_conflicts_without_main_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """ABF sidecar ``<dest>.json`` existing alone still blocks the subtask."""
    _install_stub(monkeypatch, _success_handler)
    manager = _make_manager(tmp_path)

    out = tmp_path / "out"
    sidecar = out / CANONICAL_DIR["abf"] / "x.abf.json"
    sidecar.parent.mkdir(parents=True)
    sidecar.write_text("sidecar", encoding="utf-8")

    summary = manager.add_batch(["/tmp/x.D"], out, ["abf"])
    sub = _subtasks(manager, summary.batch_id)[0]

    assert sub.status is TaskStatus.SKIPPED
    assert sub.conflict is True
    assert sub.error_kind == "exists"
    assert sub.result_path is None
    # Main destination itself was left absent; no worker execution.
    assert not sub.output_path.exists()
    manager.shutdown()


def test_overwrite_true_passes_flag_and_still_runs(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _install_stub(monkeypatch, _success_handler)
    manager = _make_manager(tmp_path)

    out = tmp_path / "out"
    target = out / CANONICAL_DIR["mzml"] / "a.mzml"
    target.parent.mkdir(parents=True)
    target.write_text("ORIGINAL", encoding="utf-8")

    summary = manager.add_batch(
        ["/tmp/a.D"], out, ["mzml"], overwrite=True
    )
    sub = _subtasks(manager, summary.batch_id)[0]
    assert sub.conflict is False
    assert sub.writer_options is not None
    assert sub.writer_options.get("overwrite") is True

    manager.start()
    final = _wait_status(manager, sub.id, TERMINAL_STATUSES)
    assert final.status is TaskStatus.SUCCEEDED
    assert target.read_text(encoding="utf-8") == "converted"
    manager.shutdown()
    _drain_threads()


def test_overwrite_false_drops_overwrite_flag_from_options(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _install_stub(monkeypatch, _success_handler)
    manager = _make_manager(tmp_path)

    summary = manager.add_batch(
        ["/tmp/a.D"], tmp_path / "out", ["mzml"],
        writer_options={"bin_encoding": "64"},
    )
    sub = _subtasks(manager, summary.batch_id)[0]
    assert sub.writer_options == {"bin_encoding": "64"}
    assert "overwrite" not in (sub.writer_options or {})
    manager.shutdown()


# ---------------------------------------------------------------------------
# Batch summary status derivation
# ---------------------------------------------------------------------------


def test_all_succeeded_summary_is_succeeded(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _install_stub(monkeypatch, _success_handler)
    manager = _make_manager(tmp_path)

    summary = manager.add_batch(
        ["/tmp/a.D", "/tmp/b.D"], tmp_path / "out", ["mzml", "mgf"]
    )
    manager.start()
    for tid in summary.task_ids:
        _wait_status(manager, tid, TERMINAL_STATUSES)

    final = manager.get_batch(summary.batch_id)
    assert final is not None
    assert final.status is BatchStatus.SUCCEEDED
    assert final.succeeded == final.subtask_count == 4
    assert final.failed == 0
    assert final.cancelled == 0
    assert final.skipped == 0
    assert len(final.result_paths) == 4
    assert final.progress_current == 4
    assert final.progress_total == 4
    manager.shutdown()
    _drain_threads()


def test_mixed_success_failure_summary_is_partial(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _install_stub(monkeypatch, _StemFail({"b"}))
    manager = _make_manager(tmp_path)

    summary = manager.add_batch(["/tmp/a.D", "/tmp/b.D"], tmp_path / "out", ["mzml"])
    manager.start()
    for tid in summary.task_ids:
        _wait_status(manager, tid, TERMINAL_STATUSES)

    final = manager.get_batch(summary.batch_id)
    assert final is not None
    assert final.status is BatchStatus.PARTIAL
    assert final.succeeded == 1
    assert final.failed == 1
    # Successful result is retained; failed subtask keeps no result path.
    assert len(final.result_paths) == 1
    failed = next(s for s in _subtasks(manager, summary.batch_id) if s.status is TaskStatus.FAILED)
    assert failed.result_path is None
    manager.shutdown()
    _drain_threads()


def test_all_failed_summary_is_failed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _install_stub(monkeypatch, _StemFail({"a", "b"}))
    manager = _make_manager(tmp_path)

    summary = manager.add_batch(["/tmp/a.D", "/tmp/b.D"], tmp_path / "out", ["mzml"])
    manager.start()
    for tid in summary.task_ids:
        _wait_status(manager, tid, TERMINAL_STATUSES)

    final = manager.get_batch(summary.batch_id)
    assert final is not None
    assert final.status is BatchStatus.FAILED
    assert final.succeeded == 0
    assert final.failed == 2
    assert final.result_paths == ()
    manager.shutdown()
    _drain_threads()


def test_all_cancelled_summary_is_cancelled(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _install_stub(monkeypatch, _success_handler)
    manager = _make_manager(tmp_path)

    summary = manager.add_batch(["/tmp/a.D", "/tmp/b.D"], tmp_path / "out", ["mzml"])
    assert manager.cancel_batch(summary.batch_id) is True

    final = manager.get_batch(summary.batch_id)
    assert final is not None
    assert final.status is BatchStatus.CANCELLED
    assert final.cancelled == 2
    assert final.succeeded == 0
    manager.shutdown()


def test_all_skipped_summary_is_skipped(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _install_stub(monkeypatch, _success_handler)
    manager = _make_manager(tmp_path)

    out = tmp_path / "out"
    for fmt in ("mzml", "mgf"):
        (out / CANONICAL_DIR[fmt]).mkdir(parents=True)
    (out / CANONICAL_DIR["mzml"] / "a.mzml").write_text("x", encoding="utf-8")
    (out / CANONICAL_DIR["mgf"] / "a.mgf").write_text("x", encoding="utf-8")

    summary = manager.add_batch(["/tmp/a.D"], out, ["mzml", "mgf"])
    final = manager.get_batch(summary.batch_id)
    assert final is not None
    assert final.status is BatchStatus.SKIPPED
    assert final.skipped == 2
    manager.shutdown()


def test_progress_counts_terminal_not_successful(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A failed subtask still counts as terminal for progress accounting."""
    _install_stub(monkeypatch, _StemFail({"a"}))
    manager = _make_manager(tmp_path)

    summary = manager.add_batch(["/tmp/a.D"], tmp_path / "out", ["mzml"])
    manager.start()
    _wait_status(manager, summary.task_ids[0], TERMINAL_STATUSES)

    final = manager.get_batch(summary.batch_id)
    assert final is not None
    assert final.progress_current == 1
    assert final.progress_total == 1
    assert final.succeeded == 0
    manager.shutdown()
    _drain_threads()


def test_batch_summary_is_immutable(tmp_path: Path) -> None:
    manager = _make_manager(tmp_path)
    summary = manager.add_batch(["/tmp/a.D"], tmp_path / "out", ["mzml"])
    with pytest.raises(FrozenInstanceError):
        summary.status = BatchStatus.SUCCEEDED  # type: ignore[misc]
    manager.shutdown()


def test_batch_summary_counts_are_independent_copies(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Mutating a fetched summary's ``counts`` must not alias manager state or
    any other fetched summary."""
    _install_stub(monkeypatch, _success_handler)
    manager = _make_manager(tmp_path)

    summary = manager.add_batch(["/tmp/a.D", "/tmp/b.D"], tmp_path / "out", ["mzml"])
    baseline = dict(summary.counts)

    summary.counts["queued"] = 999
    summary.counts["succeeded"] = -1

    fresh = manager.get_batch(summary.batch_id)
    assert fresh is not None
    assert fresh.counts == baseline
    assert fresh.counts is not summary.counts

    # A second fetch does not share a dict with the first one either.
    again = manager.get_batch(summary.batch_id)
    assert again is not None
    assert again.counts is not fresh.counts
    again.counts["queued"] = 7
    assert fresh.counts == baseline
    manager.shutdown()


# ---------------------------------------------------------------------------
# Scope: cancel / retry / remove across batches
# ---------------------------------------------------------------------------


def test_cancel_batch_only_cancels_target_batch(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Cancelling batch A must not touch batch B; B still runs to success."""
    _install_stub(monkeypatch, _success_handler)
    manager = _make_manager(tmp_path)

    batch_a = manager.add_batch(["/tmp/a1.D", "/tmp/a2.D"], tmp_path / "out_a", ["mzml"])
    batch_b = manager.add_batch(["/tmp/b1.D", "/tmp/b2.D"], tmp_path / "out_b", ["mzml"])

    assert manager.cancel_batch(batch_a.batch_id) is True

    a_subs = _subtasks(manager, batch_a.batch_id)
    b_subs = _subtasks(manager, batch_b.batch_id)
    assert all(s.status is TaskStatus.CANCELLED for s in a_subs)
    assert all(s.status is TaskStatus.QUEUED for s in b_subs)

    manager.start()
    for sub in b_subs:
        _wait_status(manager, sub.id, TERMINAL_STATUSES)

    a_final = manager.get_batch(batch_a.batch_id)
    b_final = manager.get_batch(batch_b.batch_id)
    assert a_final is not None and a_final.status is BatchStatus.CANCELLED
    assert b_final is not None and b_final.status is BatchStatus.SUCCEEDED
    # A was not revived by B's execution.
    assert all(s.status is TaskStatus.CANCELLED for s in _subtasks(manager, batch_a.batch_id))
    manager.shutdown()
    _drain_threads()


def test_retry_failed_requeues_only_retryable_in_scope(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _install_stub(monkeypatch, _StemFail({"b"}))
    manager = _make_manager(tmp_path)

    summary = manager.add_batch(["/tmp/a.D", "/tmp/b.D"], tmp_path / "out", ["mzml"])
    manager.start()
    for tid in summary.task_ids:
        _wait_status(manager, tid, TERMINAL_STATUSES)

    success_sub = next(
        s for s in _subtasks(manager, summary.batch_id) if s.status is TaskStatus.SUCCEEDED
    )
    failed_sub = next(
        s for s in _subtasks(manager, summary.batch_id) if s.status is TaskStatus.FAILED
    )

    # Retry only the failed subtask; the succeeded one is untouched.
    _install_stub(monkeypatch, _success_handler)
    requeued = manager.retry_failed(summary.batch_id)
    assert requeued == 1
    assert manager.get(success_sub.id).status is TaskStatus.SUCCEEDED

    _wait_status(manager, failed_sub.id, TERMINAL_STATUSES)
    final = manager.get_batch(summary.batch_id)
    assert final is not None
    assert final.status is BatchStatus.SUCCEEDED
    assert final.succeeded == 2
    manager.shutdown()
    _drain_threads()


def test_retry_failed_requeues_cancelled_but_skips_success_and_conflict(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Cancelled subtasks are retryable; skipped conflicts and successes are not."""
    _install_stub(monkeypatch, _success_handler)
    manager = _make_manager(tmp_path)

    out = tmp_path / "out"
    (out / CANONICAL_DIR["mzml"]).mkdir(parents=True)
    (out / CANONICAL_DIR["mzml"] / "c.mzml").write_text("x", encoding="utf-8")  # skipped conflict

    summary = manager.add_batch(
        ["/tmp/ok.D", "/tmp/c.D", "/tmp/x.D"], out, ["mzml"], overwrite=False
    )
    ok_sub = next(s for s in _subtasks(manager, summary.batch_id) if s.input_path.stem == "ok")
    skip_sub = next(s for s in _subtasks(manager, summary.batch_id) if s.input_path.stem == "c")
    cancel_sub = next(s for s in _subtasks(manager, summary.batch_id) if s.input_path.stem == "x")

    # Cancel the third subtask before the pool starts; the other two stay queued.
    assert manager.cancel(cancel_sub.id) is True

    manager.start()
    _wait_status(manager, ok_sub.id, TERMINAL_STATUSES)
    assert manager.get(skip_sub.id).status is TaskStatus.SKIPPED
    assert manager.get(cancel_sub.id).status is TaskStatus.CANCELLED

    # Only the cancelled subtask is requeued; success and skipped are untouched.
    requeued = manager.retry_failed(summary.batch_id)
    assert requeued == 1
    assert manager.get(ok_sub.id).status is TaskStatus.SUCCEEDED
    assert manager.get(skip_sub.id).status is TaskStatus.SKIPPED

    _wait_status(manager, cancel_sub.id, TERMINAL_STATUSES)
    final = manager.get_batch(summary.batch_id)
    assert final is not None
    assert final.succeeded == 2
    assert final.skipped == 1
    # Success mixed with a conflict skip derives partial, not clean skipped.
    assert final.status is BatchStatus.PARTIAL
    manager.shutdown()
    _drain_threads()


def test_batch_scope_unknown_returns_false_or_zero(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _install_stub(monkeypatch, _success_handler)
    manager = _make_manager(tmp_path)

    assert manager.cancel_batch("does-not-exist") is False
    assert manager.retry_failed("does-not-exist") == 0
    assert manager.remove_batch("does-not-exist") is False
    assert manager.get_batch("does-not-exist") is None
    manager.shutdown()


def test_remove_batch_refuses_while_running_then_clears_settled(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    release = threading.Event()
    gate = _CountingStub(release)
    _install_stub(monkeypatch, gate)
    manager = _make_manager(tmp_path, max_workers=2)

    summary = manager.add_batch(["/tmp/a.D", "/tmp/b.D"], tmp_path / "out", ["mzml"])
    manager.start()

    # Wait until a worker is actually active.
    deadline = time.time() + 1.5
    while time.time() < deadline and gate.active == 0:
        time.sleep(0.02)
    assert gate.active > 0

    # A running batch cannot be removed yet.
    assert manager.remove_batch(summary.batch_id) is False
    release.set()
    for tid in summary.task_ids:
        _wait_status(manager, tid, TERMINAL_STATUSES)

    assert manager.remove_batch(summary.batch_id) is True
    assert manager.get_batch(summary.batch_id) is None
    assert _subtasks(manager, summary.batch_id) == []
    manager.shutdown()
    _drain_threads()


def test_retry_failed_generation_isolation_stale_callback_dropped(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Batch-level retry: a retired attempt's late callbacks cannot pollute the
    fresh attempt; READING snapshots carry no residual error."""
    events: list[ConversionTask] = []
    manager = _make_manager(tmp_path, events, max_workers=1, stall_after=5.0)

    def race_stub(
        task: ConversionTask,
        cancel_event: threading.Event,
        on_progress: Optional[Callable[[int, int | None], None]],
        on_phase: Optional[Callable[[str, Optional[str]], None]],
    ) -> Any:
        def late_callback() -> None:
            time.sleep(0.25)  # fires after failure and batch retry
            on_progress(99, 100)

        threading.Thread(target=late_callback, daemon=True).start()
        raise core_exc.FormatError("bad format")

    _install_stub(monkeypatch, race_stub)
    summary = manager.add_batch(["/tmp/race.D"], tmp_path / "out", ["mzml"])
    manager.start()

    first = _wait_status(manager, summary.task_ids[0], frozenset({TaskStatus.FAILED}))
    assert first.error_kind == "format"

    assert manager.retry_failed(summary.batch_id) == 1
    _wait_status(manager, summary.task_ids[0], frozenset({TaskStatus.FAILED}))
    time.sleep(0.4)  # let every stale side-thread callback fire

    final = manager.get(summary.task_ids[0])
    assert final is not None
    assert final.progress_current != 99
    leaked = [e for e in events if e.progress_current == 99]
    assert leaked == [], "stale progress event leaked into the retry"
    for reading in (e for e in events if e.status is TaskStatus.READING):
        assert reading.error is None
        assert reading.error_kind is None
    manager.shutdown()
    _drain_threads()


# ---------------------------------------------------------------------------
# Cross-cutting behavior
# ---------------------------------------------------------------------------


def test_batch_subtasks_respect_pool_concurrency(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    release = threading.Event()
    gate = _CountingStub(release)
    _install_stub(monkeypatch, gate)
    manager = _make_manager(tmp_path, max_workers=2)

    summary = manager.add_batch(
        ["/tmp/a.D", "/tmp/b.D"], tmp_path / "out", ["mzml", "mgf", "csv"]
    )
    manager.start()
    time.sleep(0.3)  # let workers climb toward the cap
    release.set()
    for tid in summary.task_ids:
        _wait_status(manager, tid, TERMINAL_STATUSES)

    assert gate.peak <= 2
    manager.shutdown()
    _drain_threads()


def test_chinese_and_space_paths_round_trip(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _install_stub(monkeypatch, _success_handler)
    manager = _make_manager(tmp_path)

    input_dir = tmp_path / "输入 目录"
    input_dir.mkdir()
    input_sample = input_dir / "实验 样本.D"
    out_dir = tmp_path / "输出 目录 2"

    summary = manager.add_batch([str(input_sample)], out_dir, ["mzml", "csv"])
    manager.start()
    for tid in summary.task_ids:
        _wait_status(manager, tid, TERMINAL_STATUSES)

    final = manager.get_batch(summary.batch_id)
    assert final is not None and final.status is BatchStatus.SUCCEEDED
    for sub in _subtasks(manager, summary.batch_id):
        rendered = str(sub.output_path)
        assert " " in rendered and "实验" in rendered
        assert sub.output_path.exists()
    manager.shutdown()
    _drain_threads()


def test_reader_writer_options_are_deep_copied(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _install_stub(monkeypatch, _success_handler)
    manager = _make_manager(tmp_path)

    reader_options: dict[str, Any] = {"meta": [1, 2], "tag": "keep"}
    writer_options: dict[str, Any] = {"nested": {"list": [9]}}

    summary = manager.add_batch(
        ["/tmp/a.D"], tmp_path / "out", ["mzml"],
        reader_options=reader_options,
        writer_options=writer_options,
    )
    # Mutate the caller's containers after the batch was built.
    reader_options["meta"].append(3)
    writer_options["nested"]["list"].append(10)
    reader_options["tag"] = "mutated"

    sub = _subtasks(manager, summary.batch_id)[0]
    assert sub.reader_options == {"meta": [1, 2], "tag": "keep"}
    assert sub.writer_options == {"nested": {"list": [9]}}
    # Summary-level options are independent copies too.
    assert summary.reader_options == {"meta": [1, 2], "tag": "keep"}
    assert summary.writer_options == {"nested": {"list": [9]}}
    manager.shutdown()


def test_batch_subtasks_expose_feedback_fields(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _install_stub(monkeypatch, _success_handler)
    manager = _make_manager(tmp_path)

    summary = manager.add_batch(["/tmp/a.D"], tmp_path / "out", ["mzml", "mgf"])
    subs = _subtasks(manager, summary.batch_id)
    # ``format_role`` is annotated by the feedback packaging layer, not stored
    # on the task snapshot; every other whitelist field must be present.
    snapshot_fields = [f for f in _TASK_FIELDS if f != "format_role"]
    for sub in subs:
        for field in snapshot_fields:
            assert hasattr(sub, field), f"subtask missing feedback field {field}"
        assert sub.batch_id == summary.batch_id
        assert sub.sample_key
        assert isinstance(sub.conflict, bool)
    manager.shutdown()


def test_overall_progress_reports_batch_aggregates(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _install_stub(monkeypatch, _StemFail({"b"}))
    manager = _make_manager(tmp_path)

    summary = manager.add_batch(["/tmp/a.D", "/tmp/b.D"], tmp_path / "out", ["mzml"])
    manager.start()
    for tid in summary.task_ids:
        _wait_status(manager, tid, TERMINAL_STATUSES)

    overall = manager.overall_progress()
    assert overall["batches"] == 1
    assert overall["batches_partial"] == 1
    assert overall["batches_running"] == 0

    # After the failed subtask is retried to success, the partial flag clears.
    _install_stub(monkeypatch, _success_handler)
    manager.retry_failed(summary.batch_id)
    for tid in summary.task_ids:
        _wait_status(manager, tid, TERMINAL_STATUSES)
    overall = manager.overall_progress()
    assert overall["batches_partial"] == 0
    manager.shutdown()
    _drain_threads()


def test_two_live_managers_do_not_share_batch_records(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _install_stub(monkeypatch, _success_handler)
    manager_a = _make_manager(tmp_path, state_dir=tmp_path / "state_a")
    manager_b = _make_manager(tmp_path, state_dir=tmp_path / "state_b")

    summary = manager_a.add_batch(["/tmp/a.D"], tmp_path / "out", ["mzml"])
    assert len(manager_a.batches()) == 1
    assert manager_b.batches() == []
    assert manager_b.tasks() == []
    assert manager_b.get_batch(summary.batch_id) is None
    manager_a.shutdown()
    manager_b.shutdown()
    _drain_threads()
