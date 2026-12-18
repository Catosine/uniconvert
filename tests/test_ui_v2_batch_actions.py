"""Follow-up Qt QA: batch-level actions, selection preservation, and detail text.

Covers the v2 batch-studio surface audited in ``artifacts/release-v2/initial-audit.md``
section 1:

* Batch toolbar actions wired to the real ``TaskManager`` batch API:
  ``cancel_batch``, ``retry_failed``, ``remove_batch``, resolved from the selected
  subtask's ``batch_id`` (first batch as fallback).
* Selection kept across the model reset that follows a terminal snapshot:
  retry / cancel / open / remove act on the same task even when the current
  index is cleared between refreshes.
* Detail meta rendering: speed carries a unit, heartbeat renders as a clock
  time rather than a raw epoch float.

The Qt platform is forced to ``offscreen``; this is not a desktop-machine visual
check. Only tests are modified; no ``src/`` file is touched, and no repository
artifact is written. Paths go through ``tmp_path`` and ``UNICONVERT_UI_STATE_DIR``.
"""
from __future__ import annotations

import os
import sys
import time
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from PySide6.QtWidgets import QApplication  # noqa: E402

from uniconvert.ui import worker as worker_adapter  # noqa: E402
from uniconvert.ui.main_window import MainWindow  # noqa: E402
from uniconvert.ui.tasks import ConversionTask, TaskStatus  # noqa: E402


# ---------------------------------------------------------------------------
# Fixtures / helpers
# ---------------------------------------------------------------------------


@pytest.fixture(scope="session")
def qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    yield app


@pytest.fixture
def state_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    directory = tmp_path / "ui-state"
    directory.mkdir()
    monkeypatch.setenv("UNICONVERT_UI_STATE_DIR", str(directory))
    return directory


@pytest.fixture
def window(qapp: QApplication, state_dir: Path) -> MainWindow:
    win = MainWindow()
    win.show()
    qapp.processEvents()
    yield win
    try:
        if win.task_manager is not None:
            win.task_manager.shutdown(timeout=2.0)
    except Exception:
        pass
    win.close()
    qapp.processEvents()


def _wait(qapp: QApplication, predicate: Callable[[], bool], timeout: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        qapp.processEvents()
        if predicate():
            return True
        time.sleep(0.02)
        qapp.processEvents()
    return False


def _seed(tmp_path: Path, names: list[str]) -> list[str]:
    paths = []
    for name in names:
        sample = tmp_path / name
        sample.touch()
        paths.append(str(sample))
    return paths


def _success(task: Any) -> SimpleNamespace:
    out = Path(str(task.output_path))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.touch()
    return SimpleNamespace(
        output_path=str(out),
        spectra_written=3,
        chromatograms_written=1,
        elapsed_seconds=0.02,
        output_format=task.output_format,
    )


def _install_success_worker(monkeypatch: pytest.MonkeyPatch) -> None:
    def execute(
        task: Any,
        cancel_event: Any = None,
        on_progress: Any = None,
        on_phase: Any = None,
    ) -> Any:
        return _success(task)

    monkeypatch.setattr(worker_adapter, "execute_conversion", execute)


def _install_fail_once_worker(
    monkeypatch: pytest.MonkeyPatch, fail_marker: str
) -> dict[str, int]:
    """First attempt fails for samples carrying ``fail_marker``; later attempts succeed."""
    attempts: dict[str, int] = {}

    def execute(
        task: Any,
        cancel_event: Any = None,
        on_progress: Any = None,
        on_phase: Any = None,
    ) -> Any:
        attempts[task.id] = attempts.get(task.id, 0) + 1
        if fail_marker in str(task.input_path) and attempts[task.id] == 1:
            raise RuntimeError("合成失败样例")
        return _success(task)

    monkeypatch.setattr(worker_adapter, "execute_conversion", execute)
    return attempts


def _install_fail_all_worker(monkeypatch: pytest.MonkeyPatch) -> None:
    def execute(
        task: Any,
        cancel_event: Any = None,
        on_progress: Any = None,
        on_phase: Any = None,
    ) -> Any:
        raise RuntimeError("合成失败样例")

    monkeypatch.setattr(worker_adapter, "execute_conversion", execute)


def _install_blocking_worker(monkeypatch: pytest.MonkeyPatch) -> None:
    def execute(
        task: Any,
        cancel_event: Any = None,
        on_progress: Any = None,
        on_phase: Any = None,
    ) -> Any:
        if on_phase is not None:
            on_phase("reading", "合成读取中")
        while cancel_event is not None and not cancel_event.is_set():
            time.sleep(0.02)
        raise RuntimeError("已取消")

    monkeypatch.setattr(worker_adapter, "execute_conversion", execute)


def _queue_batch(
    window: MainWindow, paths: list[str], out_dir: Path, formats: list[str] | None = None
) -> None:
    """Enqueue a batch directly (pool not started) and refresh the list."""
    window.task_manager.add_batch(
        paths,
        output_dir=str(out_dir),
        output_formats=formats or ["mzml"],
        layout="by_format",
    )
    window._refresh_tasks()


def _select_row(window: MainWindow, row: int = 0) -> None:
    window.task_list.setCurrentIndex(window.task_model.index(row, 0))


# ---------------------------------------------------------------------------
# Batch toolbar: presence and summary
# ---------------------------------------------------------------------------


def test_batch_toolbar_appears_with_batch_and_shows_summary(
    window: MainWindow, tmp_path: Path
) -> None:
    _queue_batch(window, _seed(tmp_path, ["a.D", "b.D"]), tmp_path / "out")

    assert window.batch_toolbar.isVisibleTo(window)
    batches = window.task_manager.batches()
    assert len(batches) == 1
    summary = batches[0]

    label = window.batch_summary_label.text()
    assert str(summary.subtask_count) in label
    assert summary.formats[0] in label

    # Batch id resolves from the selected subtask's batch_id.
    _select_row(window, 0)
    assert window._current_batch_id() == summary.batch_id


# ---------------------------------------------------------------------------
# Batch-level actions wired to the real manager API
# ---------------------------------------------------------------------------


def test_batch_cancel_cancels_whole_selected_batch(
    window: MainWindow, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _queue_batch(window, _seed(tmp_path, ["a.D", "b.D"]), tmp_path / "out")
    _select_row(window, 0)
    batch_id = window._current_batch_id()

    cancelled: list[str] = []
    original_cancel = window.task_manager.cancel_batch

    def spy_cancel(bid: str) -> bool:
        cancelled.append(bid)
        return original_cancel(bid)

    monkeypatch.setattr(window.task_manager, "cancel_batch", spy_cancel)

    window.batch_cancel_button.click()

    assert cancelled == [batch_id]
    for task in window.task_manager.tasks():
        assert task.status.value == "cancelled"


def test_batch_retry_failed_requeues_only_retryable(
    qapp: QApplication,
    window: MainWindow,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    attempts = _install_fail_once_worker(monkeypatch, "bad")
    window.add_paths(_seed(tmp_path, ["ok.D", "bad.D"]))
    window.start_conversion()

    assert _wait(
        qapp,
        lambda: {t.status.value for t in window.task_manager.tasks()}
        == {"succeeded", "failed"},
    )

    retried: list[str] = []
    original_retry = window.task_manager.retry_failed

    def spy_retry(bid: str) -> int:
        retried.append(bid)
        return original_retry(bid)

    monkeypatch.setattr(window.task_manager, "retry_failed", spy_retry)

    failed = next(t for t in window.task_manager.tasks() if t.status.value == "failed")
    row = [t.id for t in window.task_manager.tasks()].index(failed.id)
    _select_row(window, row)
    assert _wait(qapp, lambda: window.batch_retry_button.isEnabled())
    window.batch_retry_button.click()

    assert retried == [window._current_batch_id()]
    # The succeeded subtask is untouched; the failed one is re-queued and, on
    # the second pass, succeeds.
    assert _wait(
        qapp,
        lambda: all(t.status.value == "succeeded" for t in window.task_manager.tasks()),
    )
    assert attempts[failed.id] == 2


def test_batch_remove_clears_settled_batch(
    qapp: QApplication,
    window: MainWindow,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    _install_success_worker(monkeypatch)
    window.add_paths(_seed(tmp_path, ["x.D"]))
    window.start_conversion()
    assert _wait(
        qapp,
        lambda: window.task_manager.tasks()
        and all(t.status.value == "succeeded" for t in window.task_manager.tasks()),
    )
    _select_row(window, 0)
    assert _wait(qapp, lambda: window.batch_remove_button.isEnabled())
    batch_id = window._current_batch_id()

    removed: list[str] = []
    original_remove = window.task_manager.remove_batch

    def spy_remove(bid: str) -> bool:
        removed.append(bid)
        return original_remove(bid)

    monkeypatch.setattr(window.task_manager, "remove_batch", spy_remove)

    window.batch_remove_button.click()

    assert removed == [batch_id]
    assert window.task_manager.batches() == []
    assert window.task_manager.tasks() == []


def test_batch_remove_refused_while_running(
    qapp: QApplication,
    window: MainWindow,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    _install_blocking_worker(monkeypatch)
    window.add_paths(_seed(tmp_path, ["slow.D"]))
    window.start_conversion()

    assert _wait(
        qapp,
        lambda: any(
            t.status.value in ("reading", "converting", "writing")
            for t in window.task_manager.tasks()
        ),
    )
    _select_row(window, 0)

    # Running batch: the remove action is disabled and the manager refuses to
    # drop an active batch.
    assert not window.batch_remove_button.isEnabled()
    assert window.task_manager.remove_batch(window._current_batch_id()) is False
    assert len(window.task_manager.tasks()) == 1


# ---------------------------------------------------------------------------
# Selection preservation across terminal-state model resets (D4)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("round_index", range(10))
def test_selection_survives_terminal_refresh(
    window: MainWindow, tmp_path: Path, round_index: int
) -> None:
    _queue_batch(window, _seed(tmp_path, ["a.D", "b.D"]), tmp_path / "out")
    _select_row(window, 0)
    selected_id = window._selected_task().id

    # A full model refresh must restore the selection by task id, not drop it.
    window._refresh_tasks()

    restored = window._selected_task()
    assert restored is not None
    assert restored.id == selected_id


def test_retry_selected_after_failure_keeps_selection(
    qapp: QApplication,
    window: MainWindow,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    _install_fail_all_worker(monkeypatch)
    window.add_paths(_seed(tmp_path, ["bad.D"]))
    window.start_conversion()

    assert _wait(
        qapp,
        lambda: window.task_manager.tasks()
        and window.task_manager.tasks()[0].status.value == "failed",
    )
    _select_row(window, 0)
    # Settle the terminal refresh so the action enablement is recomputed for
    # the selected failed task before the retry button is pressed.
    assert _wait(qapp, lambda: window.retry_button.isEnabled())
    failed_id = window._selected_task().id

    retried: list[str] = []
    original_retry = window.task_manager.retry

    def spy_retry(task_id: str) -> bool:
        retried.append(task_id)
        return original_retry(task_id)

    monkeypatch.setattr(window.task_manager, "retry", spy_retry)

    window.retry_button.click()

    # The action dispatches on the selected task, and the selection survives
    # the refresh that follows the retry.
    assert retried == [failed_id]
    assert _wait(qapp, lambda: window._selected_task() is not None)
    assert window._selected_task().id == failed_id


def test_cancel_selected_queued_task_keeps_selection(
    qapp: QApplication, window: MainWindow, tmp_path: Path
) -> None:
    _queue_batch(window, _seed(tmp_path, ["a.D"]), tmp_path / "out")
    _select_row(window, 0)
    assert _wait(qapp, lambda: window.cancel_button.isEnabled())
    selected_id = window._selected_task().id

    window.cancel_button.click()

    cancelled = window.task_manager.tasks()[0]
    assert cancelled.status.value == "cancelled"
    assert window._selected_task().id == selected_id


def test_open_selected_after_success_keeps_selection(
    qapp: QApplication,
    window: MainWindow,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    _install_success_worker(monkeypatch)
    window.add_paths(_seed(tmp_path, ["ok.D"]))
    window.start_conversion()
    assert _wait(
        qapp,
        lambda: window.task_manager.tasks()
        and window.task_manager.tasks()[0].result_path is not None,
    )
    _select_row(window, 0)
    assert _wait(qapp, lambda: window.open_result_button.isEnabled())
    selected_id = window._selected_task().id

    opened: list[Any] = []
    monkeypatch.setattr(worker_adapter, "open_local_path", lambda p: opened.append(p))

    window.open_result_button.click()

    assert opened == [Path(window.task_manager.tasks()[0].result_path)]
    assert window._selected_task().id == selected_id


def test_remove_selected_terminal_task_drops_record(
    qapp: QApplication,
    window: MainWindow,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    _install_success_worker(monkeypatch)
    window.add_paths(_seed(tmp_path, ["ok.D"]))
    window.start_conversion()
    assert _wait(
        qapp,
        lambda: window.task_manager.tasks()
        and window.task_manager.tasks()[0].status.value == "succeeded",
    )
    _select_row(window, 0)
    task_id = window._selected_task().id

    window._remove_selected()

    assert window.task_manager.get(task_id) is None
    assert window.task_manager.tasks() == []


# ---------------------------------------------------------------------------
# Selection id fallback across a model reset and a status filter (D4 timing)
# ---------------------------------------------------------------------------
#
# The terminal refresh rebuilds the list model with begin/endResetModel, which
# clears the current index. The selection must be recovered from the recorded
# task id: first from the repopulated model, then from the live manager record
# when the row is filtered out or the snapshot is mid-reset. These tests drive
# that fallback through the real event loop and settle on the UI action state,
# not on an arbitrary sleep.


def _settle_selected_failed(qapp: QApplication, window: MainWindow) -> str:
    """Wait until the selected record is a live failed task and retry is armed."""
    assert _wait(
        qapp,
        lambda: window.retry_button.isEnabled()
        and window._selected_task() is not None
        and window._selected_task().status.value == "failed",
    )
    selected = window._selected_task()
    assert selected is not None
    # The view snapshot must not lag the live manager record on status.
    live = window.task_manager.get(selected.id)
    assert live is not None
    assert selected.status.value == live.status.value
    return selected.id


@pytest.mark.parametrize("round_index", range(20))
def test_retry_after_model_reset_falls_back_by_id(
    qapp: QApplication,
    window: MainWindow,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    round_index: int,
) -> None:
    _install_fail_all_worker(monkeypatch)
    window.add_paths(_seed(tmp_path, ["bad.D"]))
    window.start_conversion()

    assert _wait(
        qapp,
        lambda: window.task_manager.tasks()
        and window.task_manager.tasks()[0].status.value == "failed",
    )
    _select_row(window, 0)
    failed_id = window._selected_task().id

    # Force a bare model reset (clears the current index), then rebuild the
    # snapshot. The recorded id must re-resolve the same task.
    window.task_model.set_tasks([])
    window._refresh_tasks()

    resolved_id = _settle_selected_failed(qapp, window)
    assert resolved_id == failed_id

    retried: list[str] = []
    original_retry = window.task_manager.retry

    def spy_retry(task_id: str) -> bool:
        retried.append(task_id)
        return original_retry(task_id)

    monkeypatch.setattr(window.task_manager, "retry", spy_retry)

    window.retry_button.click()

    assert retried == [failed_id]
    assert window._selected_task().id == failed_id


def test_retry_after_filter_hide_and_restore_falls_back_by_id(
    qapp: QApplication,
    window: MainWindow,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    _install_fail_all_worker(monkeypatch)
    window.add_paths(_seed(tmp_path, ["bad.D"]))
    window.start_conversion()

    assert _wait(
        qapp,
        lambda: window.task_manager.tasks()
        and window.task_manager.tasks()[0].status.value == "failed",
    )
    _select_row(window, 0)
    failed_id = window._selected_task().id

    # Filter to succeeded: the failed row leaves the model, so the list has no
    # current row for it. The manager-record fallback must still resolve it.
    window._set_filter("succeeded")
    assert window.task_model.rowCount() == 0

    hidden = window._selected_task()
    assert hidden is not None
    assert hidden.id == failed_id
    assert hidden.status.value == "failed"
    assert window._selected_task_id == failed_id

    # Restore the full list; the row comes back and the retry action dispatches
    # to the same selected task.
    window._set_filter("all")
    resolved_id = _settle_selected_failed(qapp, window)
    assert resolved_id == failed_id

    retried: list[str] = []
    original_retry = window.task_manager.retry

    def spy_retry(task_id: str) -> bool:
        retried.append(task_id)
        return original_retry(task_id)

    monkeypatch.setattr(window.task_manager, "retry", spy_retry)

    window.retry_button.click()

    assert retried == [failed_id]
    assert window._selected_task().id == failed_id


# ---------------------------------------------------------------------------
# Detail meta text: speed unit and clock-formatted heartbeat
# ---------------------------------------------------------------------------


def _detail_task(**over: Any) -> ConversionTask:
    base: dict[str, Any] = dict(
        id="t-detail",
        input_path=Path("/data/sample.D"),
        output_path=Path("/out/sample.mzml"),
        output_format="mzml",
        status=TaskStatus.READING,
        spectra_written=12,
        chromatograms_written=2,
    )
    base.update(over)
    return ConversionTask(**base)


def test_detail_speed_renders_with_unit(window: MainWindow) -> None:
    task = _detail_task(speed=2.5)
    window._populate_detail(task)

    meta = window.detail_meta_label.text()
    assert "2.5 条/秒" in meta
    # The rendered speed segment must carry the rate unit, not a bare number.
    speed_segment = next(part for part in meta.split("　") if part.startswith("速度"))
    assert "条/秒" in speed_segment


def test_detail_heartbeat_renders_clock_not_epoch(window: MainWindow) -> None:
    epoch = 1_734_567_890.0
    task = _detail_task(heartbeat_at=epoch)
    window._populate_detail(task)

    meta = window.detail_meta_label.text()
    expected_clock = datetime.fromtimestamp(epoch).strftime("%H:%M:%S")
    assert expected_clock in meta
    # The raw epoch float must not appear in the visible meta text.
    assert f"{epoch:.0f}" not in meta
    assert "1734567890" not in meta
