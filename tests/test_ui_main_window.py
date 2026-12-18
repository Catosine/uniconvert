"""Offscreen tests for the real :class:`~uniconvert.ui.main_window.MainWindow`.

These tests prove the v2 main/slave batch-studio window is a real queue
implementation, not a placeholder shell: seven output formats, path
registration into the pending list, native MIME directory drop, output
directory, a real :class:`~uniconvert.ui.tasks.TaskManager` driven by a quick
synthetic worker adapter, overall/per-task status, cancel/retry, status
filtering, error details, result-open helper dispatch, feedback entry, mzML/
ABF option toggles, shortcuts and accessible names, the 960x600 minimum size,
and the ``--smoke-seconds`` / real screenshot PNG entry point.

v2 flow: :meth:`MainWindow.add_paths` first stages samples in the pending list
(no enqueue yet); :meth:`MainWindow.start_conversion` expands the staged inputs
against the currently selected formats via ``TaskManager.add_batch``.

The Qt platform is forced to ``offscreen``; results here are not a macOS or
desktop visual check. No repository screenshot, log, sample or fixture is
written: every path under test goes through ``tmp_path``, and the UI state
directory is redirected there via ``UNICONVERT_UI_STATE_DIR``.
"""
from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from PySide6.QtCore import QMimeData, QPointF, QRect, Qt, QUrl  # noqa: E402
from PySide6.QtGui import (  # noqa: E402
    QDropEvent,
    QKeySequence,
    QPixmap,
    QShortcut,
)
from PySide6.QtWidgets import QApplication, QPushButton, QWidget  # noqa: E402

from uniconvert.ui import worker as worker_adapter  # noqa: E402
from uniconvert.ui.main_window import MainWindow  # noqa: E402
from uniconvert.ui.tasks import TaskManager, _FORMAT_DIR  # noqa: E402
from uniconvert.ui.widgets import (  # noqa: E402
    DropZone,
    TaskListModel,
    TaskListView,
)

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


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
    """Redirect the persistent UI log/state directory into ``tmp_path``."""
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


def _drop_event(paths: list[str]) -> QDropEvent:
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(p) for p in paths])
    event = QDropEvent(
        QPointF(0, 0),
        Qt.DropAction.CopyAction,
        mime,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    # QDropEvent does not own the MIME data; keep the wrapper alive on the event.
    event._mime_data = mime  # type: ignore[attr-defined]
    return event


def _install_worker(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    handler: Callable[[Any], Any],
) -> list[str]:
    """Replace the worker adapter's ``execute_conversion`` with a synthetic one.

    The real :class:`TaskManager` thread pool still runs; only the core pipeline
    call is swapped for an in-process synthetic result. ``handler`` returns a
    result namespace or raises to simulate a failure.
    """
    calls: list[str] = []

    def execute_conversion(
        task: Any,
        cancel_event: Any = None,
        on_progress: Any = None,
        on_phase: Any = None,
    ) -> Any:
        calls.append(str(task.input_path))
        if on_phase is not None:
            on_phase("opening", "合成读取")
        if on_progress is not None:
            on_progress(3, 3)
        if on_phase is not None:
            on_phase("writing", "合成写出")
        return handler(task)

    monkeypatch.setattr(worker_adapter, "execute_conversion", execute_conversion)
    return calls


def _success_handler(_out_dir: Path) -> Callable[[Any], Any]:
    def _handler(task: Any) -> SimpleNamespace:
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

    return _handler


def _select_row(win: MainWindow, row: int = 0) -> None:
    index = win.task_model.index(row, 0)
    win.task_table.setCurrentIndex(index)


def _record_field(record: Any, name: str) -> Any:
    if isinstance(record, dict):
        return record.get(name)
    return getattr(record, name, None)


def _stage_inputs(win: MainWindow, paths: list[str]) -> None:
    """Add paths to the pending list without starting the queue."""
    win.add_paths(paths)


# ---------------------------------------------------------------------------
# Window identity: real implementation, not a placeholder shell
# ---------------------------------------------------------------------------


def test_window_is_real_implementation(window: MainWindow) -> None:
    assert type(window) is MainWindow
    assert isinstance(window.task_manager, TaskManager)
    assert isinstance(window.task_model, TaskListModel)
    assert isinstance(window.task_table, TaskListView)
    assert isinstance(window.drop_zone, DropZone)

    for name in (
        "add_files_button",
        "add_dir_button",
        "browse_output_button",
        "output_dir_edit",
        "format_picker",
        "concurrency_spin",
        "advanced_group",
        "start_button",
        "cancel_button",
        "retry_button",
        "clear_finished_button",
        "open_result_button",
        "reveal_result_button",
        "log_button",
        "feedback_button",
        "summary_label",
        "overall_progress",
        "error_summary_label",
        "error_detail_view",
    ):
        assert getattr(window, name, None) is not None, f"missing control: {name}"

    # Status filter is a chip row, not a legacy combo.
    assert set(window._filter_chips) == {
        "all",
        "queued",
        "running",
        "succeeded",
        "failed",
        "skipped",
        "cancelled",
    }


def test_seven_output_formats(window: MainWindow) -> None:
    picker = window.format_picker
    picker.select_all()
    assert picker.selected_formats() == ["mzml", "ms1", "ms2", "mgf", "msp", "csv", "abf"]
    for fmt_id in ("mzml", "ms1", "ms2", "mgf", "msp", "csv", "abf"):
        chip = picker._buttons[fmt_id]  # noqa: SLF001 - chip registry for test
        assert chip.objectName() == f"format_{fmt_id}"
        assert chip.isChecked()
        assert chip.text().strip()


# ---------------------------------------------------------------------------
# Queue registration: paths, native MIME drop, output directory
# ---------------------------------------------------------------------------


def test_add_paths_goes_to_pending_then_start_enqueues(
    qapp: QApplication,
    window: MainWindow,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    sample_dir = tmp_path / "样本 一.D"
    sample_dir.mkdir()
    sample_file = tmp_path / "scan 2.ms1"
    sample_file.touch()

    window.add_paths([str(sample_dir), str(sample_file)])

    # v2: staging lands in the pending list; the manager queue stays empty until
    # start_conversion runs.
    pending = [os.path.normpath(p) for p in window._pending_inputs]
    assert pending == [
        os.path.normpath(str(sample_dir)),
        os.path.normpath(str(sample_file)),
    ]
    assert window.pending_list.count() == 2
    assert window.task_manager.tasks() == []

    _install_worker(monkeypatch, tmp_path, _success_handler(tmp_path / "out"))
    window.start_conversion()

    assert _wait(
        qapp,
        lambda: all(t.status.value in ("succeeded", "failed", "cancelled") for t in window.task_manager.tasks()),
    )
    inputs = [os.path.normpath(str(t.input_path)) for t in window.task_manager.tasks()]
    assert os.path.normpath(str(sample_dir)) in inputs
    assert os.path.normpath(str(sample_file)) in inputs
    assert window.task_model.rowCount() == 2


def test_directory_drop_uses_native_mime_urls(
    qapp: QApplication,
    window: MainWindow,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    directory = tmp_path / "采集目录.D"
    directory.mkdir()

    window.drop_zone.dropEvent(_drop_event([str(directory)]))

    assert os.path.normpath(window._pending_inputs[0]) == os.path.normpath(str(directory))

    _install_worker(monkeypatch, tmp_path, _success_handler(tmp_path / "out"))
    window.start_conversion()
    assert _wait(qapp, lambda: len(window.task_manager.tasks()) == 1)
    task = window.task_manager.tasks()[0]
    assert os.path.normpath(str(task.input_path)) == os.path.normpath(str(directory))


def test_output_directory_is_passed_to_tasks(
    qapp: QApplication,
    window: MainWindow,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    out_dir = tmp_path / "输出目录"
    out_dir.mkdir()
    window.output_dir_edit.setText(str(out_dir))

    _install_worker(monkeypatch, tmp_path, _success_handler(out_dir))
    window.add_paths([str(tmp_path / "x.D")])
    window.start_conversion()

    assert _wait(qapp, lambda: len(window.task_manager.tasks()) == 1)
    task = window.task_manager.tasks()[0]
    # by_format layout: <out>/<format-dir>/<stem><suffix>
    assert Path(task.output_path).parent.parent == out_dir
    assert Path(task.output_path).parent.name == _FORMAT_DIR[task.output_format]


def test_empty_output_dir_backfills_first_parent(
    qapp: QApplication,
    window: MainWindow,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    source_dir = tmp_path / "批次 样本"
    source_dir.mkdir()
    sample = source_dir / "run.ms1"
    sample.touch()

    # Field left empty: the first input's parent is resolved and written back
    # into the field (never the process CWD) when the batch is enqueued.
    assert window.output_dir_edit.text() == ""
    _install_worker(monkeypatch, tmp_path, _success_handler(source_dir))
    window.add_paths([str(sample)])
    window.start_conversion()

    assert os.path.normpath(window.output_dir_edit.text()) == os.path.normpath(
        str(source_dir)
    )
    assert _wait(qapp, lambda: len(window.task_manager.tasks()) == 1)
    task = window.task_manager.tasks()[0]
    assert Path(task.output_path).parent.parent == source_dir


# ---------------------------------------------------------------------------
# Real TaskManager + synthetic worker: start, overall and per-task status
# ---------------------------------------------------------------------------


def test_start_runs_real_manager_with_synthetic_worker(
    qapp: QApplication,
    window: MainWindow,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    calls = _install_worker(monkeypatch, tmp_path, _success_handler(tmp_path / "out"))
    window.add_paths([str(tmp_path / "ok-1.D"), str(tmp_path / "ok-2.D")])

    window.start_button.click()

    finished = _wait(
        qapp,
        lambda: all(
            t.status.value in ("succeeded", "failed", "cancelled")
            for t in window.task_manager.tasks()
        ),
    )
    assert finished, "tasks did not reach a terminal state"
    assert len(calls) == 2, "real worker pool did not execute the synthetic adapter"

    states = [t.status.value for t in window.task_manager.tasks()]
    assert states == ["succeeded", "succeeded"]
    # Pump queued bridge events so the summary/progress refresh lands on the UI.
    assert _wait(qapp, lambda: "成功 2" in window.summary_label.text())
    assert window.overall_progress.maximum() == 2
    assert _wait(qapp, lambda: window.overall_progress.value() == 2)


def test_single_task_snapshot_fields_after_success(
    qapp: QApplication,
    window: MainWindow,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    _install_worker(monkeypatch, tmp_path, _success_handler(tmp_path / "out"))
    window.add_paths([str(tmp_path / "one.D")])
    window.start_conversion()

    assert _wait(
        qapp,
        lambda: all(t.status.value == "succeeded" for t in window.task_manager.tasks()),
    )
    task = window.task_manager.tasks()[0]
    assert task.spectra_written == 3
    assert task.chromatograms_written == 1
    assert task.error is None
    assert task.elapsed_seconds is not None
    assert task.result_path is not None
    assert Path(task.result_path).exists()
    assert _wait(qapp, lambda: window.overall_progress.format() == "1 / 1")


def test_start_applies_concurrency_and_locks_spin(
    qapp: QApplication,
    window: MainWindow,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    window.concurrency_spin.setValue(3)
    _install_worker(monkeypatch, tmp_path, _success_handler(tmp_path / "out"))
    window.add_paths([str(tmp_path / "a.D"), str(tmp_path / "b.D")])

    window.start_conversion()

    # Pool size is pushed to the manager before the pool starts; the spin is
    # then disabled for the run.
    assert window.task_manager._max_workers == 3
    assert window.concurrency_spin.isEnabled() is False


def test_cancel_selected_button_marks_task_cancelled(window: MainWindow, tmp_path: Path) -> None:
    # Queue is populated directly so a queued task can be cancelled before the
    # pool picks it up; the button still dispatches through the window action.
    (tmp_path / "to-cancel.D").touch()
    window.task_manager.add_batch(
        [str(tmp_path / "to-cancel.D")],
        output_dir=str(tmp_path / "out"),
        output_formats=["mzml"],
        layout="by_format",
    )
    window._refresh_tasks()
    _select_row(window)

    window.cancel_button.click()

    task = window.task_manager.tasks()[0]
    assert task.status.value == "cancelled"
    assert task.error_kind == "cancelled"
    assert "已取消" in (task.error or "")


def test_retry_failed_task_requeues_and_succeeds(
    qapp: QApplication,
    window: MainWindow,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    attempts: dict[str, int] = {}

    def handler(task: Any) -> SimpleNamespace:
        attempts[task.id] = attempts.get(task.id, 0) + 1
        if attempts[task.id] == 1:
            raise RuntimeError("合成失败样例：无法读取采集")
        return _success_handler(tmp_path / "out")(task)

    _install_worker(monkeypatch, tmp_path, handler)
    window.add_paths([str(tmp_path / "flaky.D")])
    window.start_conversion()

    assert _wait(
        qapp,
        lambda: window.task_manager.tasks()[0].status.value == "failed",
    )
    failed = window.task_manager.tasks()[0]
    assert failed.error and "合成失败样例" in failed.error

    _select_row(window)
    # Settle the queued bridge refresh: the list snapshot and the retry action
    # must reflect the live failed record before the button is pressed. This
    # polls the UI action state over the event loop rather than sleeping.
    assert _wait(
        qapp,
        lambda: window.retry_button.isEnabled()
        and window._selected_task() is not None
        and window._selected_task().status.value == "failed",
    )
    window.retry_button.click()

    assert _wait(
        qapp,
        lambda: window.task_manager.tasks()[0].status.value == "succeeded",
    )
    retried = window.task_manager.tasks()[0]
    assert retried.error is None
    assert retried.result_path is not None
    assert attempts[failed.id] == 2


# ---------------------------------------------------------------------------
# Filtering and error details
# ---------------------------------------------------------------------------


def test_terminal_status_filtering(
    qapp: QApplication,
    window: MainWindow,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    def handler(task: Any) -> Any:
        if "bad" in str(task.input_path):
            raise RuntimeError("合成失败样例")
        return _success_handler(tmp_path / "out")(task)

    _install_worker(monkeypatch, tmp_path, handler)
    window.add_paths([str(tmp_path / "ok-1.D"), str(tmp_path / "bad-1.D")])
    window.start_conversion()
    assert _wait(
        qapp,
        lambda: {t.status.value for t in window.task_manager.tasks()}
        == {"succeeded", "failed"},
    )

    window._set_filter("succeeded")
    assert window._filter_chips["succeeded"].isChecked()
    assert window.task_model.rowCount() == 1

    window._set_filter("failed")
    assert window.task_model.rowCount() == 1

    window._set_filter("all")
    assert window.task_model.rowCount() == 2

    window._set_filter("queued")
    assert window.task_model.rowCount() == 0


def test_queued_filter_before_start(window: MainWindow, tmp_path: Path) -> None:
    (tmp_path / "q-1.D").touch()
    (tmp_path / "q-2.D").touch()
    window.task_manager.add_batch(
        [str(tmp_path / "q-1.D"), str(tmp_path / "q-2.D")],
        output_dir=str(tmp_path / "out"),
        output_formats=["mzml"],
        layout="by_format",
    )
    window._refresh_tasks()
    window._set_filter("queued")
    assert window.task_model.rowCount() == 2


def test_selection_survives_model_refresh(
    window: MainWindow, tmp_path: Path
) -> None:
    (tmp_path / "keep.D").touch()
    (tmp_path / "other.D").touch()
    window.task_manager.add_batch(
        [str(tmp_path / "keep.D"), str(tmp_path / "other.D")],
        output_dir=str(tmp_path / "out"),
        output_formats=["mzml"],
        layout="by_format",
    )
    window._refresh_tasks()
    first_id = window.task_manager.tasks()[0].id
    _select_row(window, 0)
    assert window._selected_task().id == first_id

    # A full model reset on refresh must keep the highlighted row, matched by
    # task id rather than row index.
    window._refresh_tasks()
    selected = window._selected_task()
    assert selected is not None
    assert selected.id == first_id


def test_error_detail_panel_shows_failure(
    qapp: QApplication,
    window: MainWindow,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    def handler(task: Any) -> Any:
        raise RuntimeError("合成失败样例：无法读取采集")

    _install_worker(monkeypatch, tmp_path, handler)
    window.add_paths([str(tmp_path / "broken.D")])
    window.start_conversion()

    assert _wait(
        qapp,
        lambda: window.task_manager.tasks()[0].status.value == "failed",
    )
    assert _wait(
        qapp,
        lambda: (
            window.task_model.rowCount() == 1
            and window.task_model.task_at(0).error
        ),
    )
    _select_row(window)

    detail = window.error_detail_view.toPlainText()
    assert "错误：" in detail
    assert "合成失败样例" in detail
    assert "失败" in window.error_summary_label.text()


# ---------------------------------------------------------------------------
# Result open / reveal helper dispatch
# ---------------------------------------------------------------------------


def test_open_result_calls_worker_helpers(
    qapp: QApplication,
    window: MainWindow,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    _install_worker(monkeypatch, tmp_path, _success_handler(tmp_path / "out"))
    window.add_paths([str(tmp_path / "result.D")])
    window.start_conversion()
    assert _wait(
        qapp,
        lambda: window.task_manager.tasks()[0].status.value == "succeeded",
    )
    # Let the queued bridge refresh reach the model snapshot before selecting.
    assert _wait(
        qapp,
        lambda: (
            window.task_model.rowCount() == 1
            and window.task_model.task_at(0).result_path is not None
        ),
    )
    task = window.task_manager.tasks()[0]

    opened: list[Any] = []
    revealed: list[Any] = []
    # The window resolves the adapter's real helpers ``open_local_path`` /
    # ``reveal_in_file_manager``; replace them with spies to prove dispatch.
    monkeypatch.setattr(
        worker_adapter, "open_local_path", lambda p: opened.append(p)
    )
    monkeypatch.setattr(
        worker_adapter, "reveal_in_file_manager", lambda p: revealed.append(p)
    )

    _select_row(window)
    window.open_result_button.click()
    window.reveal_result_button.click()

    assert opened == [Path(task.result_path)]
    assert revealed == [Path(task.result_path)]


def test_open_result_without_selection_shows_inline_message(window: MainWindow) -> None:
    window._open_selected_result()
    assert "已成功" in window.error_summary_label.text()


def test_worker_helpers_resolve_to_adapter_functions(window: MainWindow) -> None:
    open_helper, reveal_helper = window._worker_helpers()
    assert open_helper is worker_adapter.open_local_path
    assert reveal_helper is worker_adapter.reveal_in_file_manager


def test_fallback_reveal_windows_keeps_path_as_separate_argv(
    window: MainWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The explorer fallback must split ``/select,`` and the path into separate
    argv entries; a path with spaces or Chinese characters must not be glued
    onto the flag argument.
    """
    import subprocess

    import uniconvert.ui.main_window as mw

    monkeypatch.setattr(mw.sys, "platform", "win32")
    captured: list[tuple[list[str], dict[str, Any]]] = []

    class _FakePopen:
        def __init__(self, argv: list[str], **kwargs: Any) -> None:
            captured.append((list(argv), dict(kwargs)))

    monkeypatch.setattr(subprocess, "Popen", _FakePopen)

    samples = [
        "C:/结果 目录/样本 一.mzml",
        "C:/Program Files/result file.csv",
    ]
    for raw in samples:
        window._fallback_open(Path(raw), reveal=True)

    assert [argv[2] for argv, _ in captured] == samples
    for argv, kwargs in captured:
        assert argv == ["explorer.exe", "/select,", argv[2]]
        assert kwargs.get("shell") is False


# ---------------------------------------------------------------------------
# Feedback entry
# ---------------------------------------------------------------------------


def test_feedback_button_is_reachable_and_wired(
    window: MainWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert window.feedback_button.isVisibleTo(window)
    assert window.feedback_button.isEnabled()
    assert window.feedback_button.accessibleName() == "反馈"

    class _FakeDialog:
        instances: list[_FakeDialog] = []

        def __init__(self, parent: Any = None, task_manager: Any = None) -> None:
            self.parent = parent
            self.task_manager = task_manager
            self.exec_called = False
            type(self).instances.append(self)

        def exec(self) -> int:
            self.exec_called = True
            return 0

    monkeypatch.setattr(
        "uniconvert.ui.feedback_dialog.FeedbackDialog", _FakeDialog
    )
    window.feedback_button.click()

    assert len(_FakeDialog.instances) == 1
    dialog = _FakeDialog.instances[0]
    assert dialog.parent is window
    assert dialog.task_manager is window.task_manager
    assert dialog.exec_called is True


def test_real_feedback_dialog_builds_preview(window: MainWindow) -> None:
    from uniconvert.ui.feedback_dialog import FeedbackDialog

    dialog = FeedbackDialog(window, task_manager=window.task_manager)
    assert dialog._manifest_tree.columnCount() == 3
    assert dialog._manifest_tree.minimumHeight() >= 210
    assert dialog._category.count() == 4
    # The standard Cancel button is localized explicitly rather than relying on Qt.
    assert any(button.text() == "取消" for button in dialog.findChildren(QPushButton))


def test_grab_feedback_pixmap_redacts_then_restores(
    window: MainWindow, tmp_path: Path
) -> None:
    secret_dir = tmp_path / "copper.D"
    secret_dir.mkdir()
    sample = secret_dir / "run.ms1"
    sample.touch()

    # Populate the queue directly so the model holds a snapshot to redact.
    window.task_manager.add_batch(
        [str(sample)],
        output_dir=str(tmp_path / "out"),
        output_formats=["mzml"],
        layout="by_format",
    )
    window._refresh_tasks()
    # A pending free-text path is staged as well; the pending list is redacted
    # as a whole column and restored afterwards.
    pending_secret = tmp_path / "pending-copper.D"
    pending_secret.mkdir()
    window.add_paths([str(pending_secret / "x.ms1")])
    _select_row(window)
    window.error_detail_view.setPlainText(f"失败：{sample} copper.D 泄漏")

    original_output = window.output_dir_edit.text()
    original_detail = window.error_detail_view.toPlainText()
    original_records = window.task_model.tasks()
    original_input = _record_field(original_records[0], "input_path")
    original_result = _record_field(original_records[0], "result_path")
    original_pending = list(window._pending_inputs)

    captured: dict[str, Any] = {}
    original_grab = window.grab

    def fake_grab() -> QPixmap:
        # Inspect the display state at grab time, while redaction is applied.
        captured["output_dir"] = window.output_dir_edit.text()
        captured["detail"] = window.error_detail_view.toPlainText()
        record = window.task_model.tasks()[0]
        captured["input"] = _record_field(record, "input_path")
        captured["result"] = _record_field(record, "result_path")
        captured["pending"] = [
            window.pending_list.item(i).text()
            for i in range(window.pending_list.count())
        ]
        return original_grab()

    window.grab = fake_grab  # type: ignore[method-assign]

    assert window._refresh_blocked is False
    pixmap = window.grab_feedback_pixmap(redact_paths=True, redact_names=True)

    assert not pixmap.isNull()
    # Mid-grab: output field, paths and sample names are anonymized.
    assert captured["output_dir"] == ""
    assert str(captured["input"]).startswith("样本 #")
    assert captured["result"] == "<输出路径>"
    assert "copper.D" not in captured["detail"]
    assert str(sample) not in captured["detail"]
    # Pending free-text paths are replaced by numbered placeholders.
    assert captured["pending"] == [f"样本 #{i + 1}" for i in range(len(original_pending))]
    assert all("pending-copper" not in text for text in captured["pending"])

    # finally: originals are restored and worker refreshes are unblocked.
    assert window._refresh_blocked is False
    assert window.output_dir_edit.text() == original_output
    assert window.error_detail_view.toPlainText() == original_detail
    restored = window.task_model.tasks()
    assert str(_record_field(restored[0], "input_path")) == str(original_input)
    assert _record_field(restored[0], "result_path") == original_result
    assert window._pending_inputs == original_pending
    restored_pending = [
        window.pending_list.item(i).text() for i in range(window.pending_list.count())
    ]
    assert restored_pending == original_pending


# ---------------------------------------------------------------------------
# mzML / ABF options (advanced group; per-format writer options)
# ---------------------------------------------------------------------------


def test_advanced_options_present_for_mzml_and_abf(window: MainWindow) -> None:
    # v2 keeps all reader/writer options under one checkable advanced group; the
    # legacy per-format visible groups are gone.
    assert window.advanced_group is not None
    for control in (
        window.centroid_check,
        window.hrms_check,
        window.overwrite_check,
        window.compression_combo,
        window.precision_combo,
        window.sampling_rate_spin,
        window.resample_check,
        window.num_points_spin,
        window.abf_warning,
    ):
        assert control is not None, "missing advanced option control"


def test_writer_options_map_per_format(window: MainWindow) -> None:
    # mzML defaults: zlib compression, 32-bit precision.
    mzml_options = window._writer_options_for("mzml")
    assert mzml_options["compression"] == "zlib"
    assert mzml_options["precision"] == 32

    window.format_picker.set_selected_formats(["abf"])
    window.sampling_rate_spin.setValue(10)
    window.resample_check.setChecked(True)
    window.num_points_spin.setValue(5)

    abf_options = window._writer_options_for("abf")
    assert abf_options["sampling_rate"] == 10.0
    assert abf_options["resample"] is True
    assert abf_options["num_points"] == 5

    # The window-level helper follows the first selected format.
    assert window._writer_options() == abf_options


# ---------------------------------------------------------------------------
# Shortcuts, accessible names, minimum size and visible actions
# ---------------------------------------------------------------------------


def test_keyboard_shortcuts_registered(window: MainWindow) -> None:
    expected = {
        QKeySequence("Ctrl+O"),
        QKeySequence("Shift+Ctrl+O"),
        QKeySequence("Ctrl+R"),
        QKeySequence("Delete"),
        QKeySequence("Backspace"),
        QKeySequence("Return"),
        QKeySequence("Shift+Ctrl+R"),
        QKeySequence("Ctrl+."),
        QKeySequence("Ctrl+B"),
        QKeySequence("Shift+Ctrl+F"),
    }
    shortcuts = window.findChildren(QShortcut)
    bound = {sc.key() for sc in shortcuts}
    missing = [seq.toString() for seq in expected if seq not in bound]
    assert not missing, f"shortcuts missing: {missing}"


def test_key_controls_have_accessible_names(window: MainWindow) -> None:
    controls = [
        window.add_files_button,
        window.add_dir_button,
        window.browse_output_button,
        window.output_dir_edit,
        window.format_picker,
        window.concurrency_spin,
        window.start_button,
        window.cancel_button,
        window.retry_button,
        window.open_result_button,
        window.reveal_result_button,
        window.log_button,
        window.feedback_button,
        window.task_table,
        window.error_detail_view,
        window.drop_zone,
    ]
    for control in controls:
        assert control.accessibleName(), f"missing accessibleName: {control.objectName()}"

    for chip in window._filter_chips.values():
        assert chip.accessibleName(), f"missing accessibleName: {chip.objectName()}"


def test_minimum_size_960x600_and_actions_visible(
    qapp: QApplication, window: MainWindow, tmp_path: Path
) -> None:
    assert window.minimumSize().width() >= 960
    assert window.minimumSize().height() >= 600

    window.resize(960, 600)
    window.show()
    qapp.processEvents()

    for control in (
        window.start_button,
        window.drop_zone,
        window.format_picker,
        window.feedback_button,
        window.output_dir_edit,
    ):
        assert control.isVisibleTo(window), f"not visible: {control.objectName()}"

    # The queue list and filter chips live on the queue page, folded onto the
    # intake hero while the queue is empty; they appear once a task exists.
    assert not any(chip.isVisibleTo(window) for chip in window._filter_chips.values())

    window.task_manager.add_batch(
        [str(tmp_path / "layout.D")],
        output_dir=str(tmp_path / "out"),
        output_formats=["mzml"],
        layout="by_format",
    )
    window._refresh_tasks()
    qapp.processEvents()
    assert window.task_table.isVisibleTo(window)


def _global_rect(win: MainWindow, widget: QWidget) -> QRect:
    top_left = widget.mapTo(win, widget.rect().topLeft())
    return QRect(top_left, widget.size())


def test_intake_geometry_no_overlap_at_gate_sizes(
    qapp: QApplication, window: MainWindow
) -> None:
    """Empty-state geometry gate: drop zone and pending caption must not
    intersect at either size; the start CTA stays fully inside the viewport;
    the queue list stays hidden until tasks exist.
    """
    for width, height in ((1200, 760), (960, 600)):
        window.resize(width, height)
        window.show()
        qapp.processEvents()

        drop_rect = _global_rect(window, window.drop_zone)
        pending_rect = _global_rect(window, window.pending_group)
        assert not drop_rect.intersects(pending_rect), (
            f"drop zone overlaps pending row at {width}x{height}"
        )

        cta_rect = _global_rect(window, window.start_button)
        viewport_bottom = window.centralWidget().height()
        assert cta_rect.top() >= 0, f"CTA above viewport at {width}x{height}"
        assert cta_rect.bottom() <= viewport_bottom, (
            f"CTA clipped below viewport at {width}x{height}"
        )

        assert not window.task_list.isVisibleTo(window)
        assert window.pending_hint.height() >= 20


def test_short_window_keeps_concurrency_and_advanced_first_screen(
    qapp: QApplication, window: MainWindow
) -> None:
    """960x600 compact trim: the multi-line layout preview is hidden (its text
    survives in the tooltip) so the concurrency row and advanced-options header
    stay fully on the first screen. The 1200x760 layout keeps the preview.
    """
    window.resize(960, 600)
    window.show()
    qapp.processEvents()

    assert not window.format_preview_label.isVisibleTo(window)
    assert window.format_preview_label.toolTip()

    viewport_bottom = window.centralWidget().height()
    for control in (window.concurrency_spin, window.advanced_group):
        rect = _global_rect(window, control)
        assert rect.top() >= 0, f"{control.objectName()} above viewport"
        assert rect.bottom() <= viewport_bottom, (
            f"{control.objectName()} off the first screen at 960x600"
        )

    window.resize(1200, 760)
    qapp.processEvents()
    assert window.format_preview_label.isVisibleTo(window)


def test_batch_toolbar_actions_drive_batch_api(
    qapp: QApplication, window: MainWindow, tmp_path: Path
) -> None:
    """Batch cancel / retry-failed / remove buttons call the batch-scoped
    manager API with the current batch id; the toolbar appears only once a
    batch exists.
    """
    assert not window.batch_toolbar.isVisibleTo(window)

    window.task_manager.add_batch(
        [str(tmp_path / "a.D")],
        output_dir=str(tmp_path / "out"),
        output_formats=["mzml", "ms1"],
        layout="by_format",
    )
    window._refresh_tasks()
    qapp.processEvents()

    assert window.batch_toolbar.isVisibleTo(window)
    batch_id = window._current_batch_id()
    assert batch_id is not None
    summary = window.task_manager.get_batch(batch_id)
    assert summary is not None and summary.subtask_count == 2

    window.batch_cancel_button.click()
    assert all(t.status.value == "cancelled" for t in window.task_manager.tasks())

    window.batch_retry_button.click()
    assert all(t.status.value == "queued" for t in window.task_manager.tasks())

    window.batch_cancel_button.click()
    window.batch_remove_button.click()
    assert window.task_manager.tasks() == []


# ---------------------------------------------------------------------------
# Entry point: --smoke-seconds and a real screenshot PNG
# ---------------------------------------------------------------------------


def test_entrypoint_smoke_run_writes_real_png(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = tmp_path / "state"
    state.mkdir()
    screenshot = tmp_path / "smoke" / "window.png"

    env = dict(os.environ)
    env["QT_QPA_PLATFORM"] = "offscreen"
    env["UNICONVERT_UI_STATE_DIR"] = str(state)
    env["PYTHONPATH"] = str(SRC_DIR)

    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "uniconvert.ui.app",
            "--smoke-seconds",
            "0",
            "--screenshot",
            str(screenshot),
        ],
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc.returncode == 0, f"stdout={proc.stdout}\nstderr={proc.stderr}"
    assert screenshot.exists(), "screenshot PNG was not written"
    data = screenshot.read_bytes()
    assert data[:8] == PNG_MAGIC
    assert len(data) > 10_000, "screenshot PNG is suspiciously small"


def test_entrypoint_smoke_timer_quits_without_screenshot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = tmp_path / "state"
    state.mkdir()

    env = dict(os.environ)
    env["QT_QPA_PLATFORM"] = "offscreen"
    env["UNICONVERT_UI_STATE_DIR"] = str(state)
    env["PYTHONPATH"] = str(SRC_DIR)

    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "uniconvert.ui.app",
            "--smoke-seconds",
            "0.3",
        ],
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc.returncode == 0, f"stdout={proc.stdout}\nstderr={proc.stderr}"
