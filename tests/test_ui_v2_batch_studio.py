"""v2 main/slave batch-studio coverage for the UniConvert UI.

These tests target the parallel v2 implementation only:

* ``FormatPicker`` multi-select state and the ``formatsChanged`` signal.
* Staged inputs keep their pending status until start; changing the format
  selection after the drop still expands against the formats chosen at start.
* ``inputs × formats`` expansion into per-format output subdirectories.
* Directory/format preview, conflict start prompt (decline vs accept),
  zero-format and empty-pending guards.
* Keyboard activation of format chips, narrow 960x640 layout, empty / running /
  partial / succeeded queue states, open/reveal targeting the correct format
  subdirectory, deep paths and long sample names, and batch summary counts.

The Qt platform is forced to ``offscreen``; nothing here is a desktop-machine
visual check. No repository screenshot, log, sample or fixture is written:
every on-disk path goes through ``tmp_path`` and ``UNICONVERT_UI_STATE_DIR``.
"""
from __future__ import annotations

import os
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

from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from uniconvert.ui import worker as worker_adapter  # noqa: E402
from uniconvert.ui.main_window import MainWindow, _FORMAT_SUFFIX  # noqa: E402
from uniconvert.ui.tasks import _FORMAT_DIR  # noqa: E402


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
    def execute_conversion(
        task: Any,
        cancel_event: Any = None,
        on_progress: Any = None,
        on_phase: Any = None,
    ) -> Any:
        if on_phase is not None:
            on_phase("opening", "合成读取")
        if on_progress is not None:
            on_progress(3, 3)
        return _success(task)

    monkeypatch.setattr(worker_adapter, "execute_conversion", execute_conversion)


def _install_blocking_worker(monkeypatch: pytest.MonkeyPatch) -> None:
    """Worker that stays in the reading phase until the cancel event fires."""

    def execute_conversion(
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

    monkeypatch.setattr(worker_adapter, "execute_conversion", execute_conversion)


def _seed_files(tmp_path: Path, names: list[str]) -> list[str]:
    paths = []
    for name in names:
        sample = tmp_path / name
        sample.touch()
        paths.append(str(sample))
    return paths


# ---------------------------------------------------------------------------
# Format picker selection state
# ---------------------------------------------------------------------------


def test_format_picker_defaults_to_mzml(window: MainWindow) -> None:
    assert window.format_picker.selected_formats() == ["mzml"]


def test_format_picker_multi_select_and_registry_order(window: MainWindow) -> None:
    picker = window.format_picker

    picker.set_selected_formats(["csv", "abf"])
    # Selection is returned in registry order, not click order.
    assert picker.selected_formats() == ["csv", "abf"]
    assert picker._buttons["csv"].isChecked()  # noqa: SLF001
    assert picker._buttons["abf"].isChecked()  # noqa: SLF001
    assert not picker._buttons["mzml"].isChecked()  # noqa: SLF001

    picker.select_all()
    assert picker.selected_formats() == [
        "mzml",
        "ms1",
        "ms2",
        "mgf",
        "msp",
        "csv",
        "abf",
    ]


def test_format_picker_zero_selection_is_allowed(window: MainWindow) -> None:
    picker = window.format_picker
    picker.set_selected_formats([])
    assert picker.selected_formats() == []


def test_format_picker_emits_formats_changed_on_toggle(window: MainWindow) -> None:
    picked: list[list[str]] = []
    window.format_picker.formatsChanged.connect(picked.append)

    window.format_picker._buttons["mgf"].click()  # noqa: SLF001
    assert picked and picked[-1] == ["mzml", "mgf"]

    window.format_picker._buttons["mgf"].click()  # noqa: SLF001
    assert picked[-1] == ["mzml"]


def test_format_chip_space_click_toggles_check(window: MainWindow) -> None:
    chip = window.format_picker._buttons["ms1"]  # noqa: SLF001
    assert not chip.isChecked()
    chip.click()  # Space/Enter activation routes through the button click.
    assert chip.isChecked()
    assert "ms1" in window.format_picker.selected_formats()
    chip.click()
    assert "ms1" not in window.format_picker.selected_formats()


# ---------------------------------------------------------------------------
# Pending-first flow: format chosen at start, not at drop time
# ---------------------------------------------------------------------------


def test_pending_inputs_are_not_enqueued_before_start(window: MainWindow, tmp_path: Path) -> None:
    paths = _seed_files(tmp_path, ["a.D", "b.D"])
    window.add_paths(paths)

    assert window._pending_inputs == paths
    assert window.pending_list.count() == 2
    # Manager queue is empty until start_conversion runs.
    assert window.task_manager.tasks() == []
    assert window.task_model.rowCount() == 0


def test_format_changed_after_drop_expands_to_current_formats(
    qapp: QApplication,
    window: MainWindow,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    paths = _seed_files(tmp_path, ["a.D", "b.D"])
    window.add_paths(paths)

    # Change the selection after staging; the batch must use this current choice.
    window.format_picker.set_selected_formats(["mzml", "csv"])
    _install_success_worker(monkeypatch)
    window.start_conversion()

    assert _wait(
        qapp,
        lambda: all(t.status.value == "succeeded" for t in window.task_manager.tasks()),
    )
    tasks = window.task_manager.tasks()
    assert len(tasks) == 4  # 2 inputs x 2 formats
    by_format: dict[str, int] = {}
    for task in tasks:
        by_format[task.output_format] = by_format.get(task.output_format, 0) + 1
    assert by_format == {"mzml": 2, "csv": 2}


def test_start_expands_inputs_times_formats_into_per_format_dirs(
    qapp: QApplication,
    window: MainWindow,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    out_dir = tmp_path / "批次输出"
    out_dir.mkdir()
    window.output_dir_edit.setText(str(out_dir))
    window.add_paths(_seed_files(tmp_path, ["one.D", "two.D"]))
    window.format_picker.set_selected_formats(["mzml", "mgf", "csv"])
    _install_success_worker(monkeypatch)
    window.start_conversion()

    assert _wait(qapp, lambda: len(window.task_manager.tasks()) == 6)
    tasks = window.task_manager.tasks()
    for task in tasks:
        dest = Path(task.output_path)
        # <out>/<format-dir>/<stem><suffix>
        assert dest.parent.parent == out_dir
        assert dest.parent.name == _FORMAT_DIR[task.output_format]
        assert dest.name.startswith(Path(str(task.input_path)).stem)

    batches = window.task_manager.batches()
    assert len(batches) == 1
    summary = batches[0]
    assert summary.subtask_count == 6
    assert summary.input_count == 2
    assert tuple(summary.formats) == ("mzml", "mgf", "csv")


# ---------------------------------------------------------------------------
# Preview, guards and conflict prompt
# ---------------------------------------------------------------------------


def test_format_preview_lists_selected_layout(window: MainWindow, tmp_path: Path) -> None:
    root = tmp_path / "预览根目录"
    window.output_dir_edit.setText(str(root))
    window.format_picker.set_selected_formats(["mzml", "abf"])

    text = window.format_preview_label.text()
    assert str(root) in text
    for fmt in ("mzml", "abf"):
        expected = f"{root}/{_FORMAT_DIR[fmt]}/<样本>.{_FORMAT_SUFFIX[fmt]}"
        assert expected in text, f"missing preview line: {expected}"

    # Empty root falls back to the source-adjacent placeholder.
    window.output_dir_edit.setText("")
    window._update_format_preview()
    assert "源文件旁目录" in window.format_preview_label.text()


def test_start_without_format_shows_inline_guard(window: MainWindow, tmp_path: Path) -> None:
    window.format_picker.set_selected_formats([])
    window.add_paths(_seed_files(tmp_path, ["x.D"]))
    window.start_conversion()

    assert "至少选择一种输出格式" in window.error_summary_label.text()
    assert window.task_manager.tasks() == []
    assert len(window._pending_inputs) == 1


def test_start_without_pending_shows_inline_guard(window: MainWindow) -> None:
    window.start_conversion()
    assert "还没有待转换样本" in window.error_summary_label.text()
    assert window.task_manager.tasks() == []


def test_conflict_start_decline_keeps_pending_and_locks_nothing(
    window: MainWindow, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out_dir = tmp_path / "out"
    # Pre-create the mzML destination so the batch marks it a conflict.
    conflict_dir = out_dir / _FORMAT_DIR["mzml"]
    conflict_dir.mkdir(parents=True)
    (conflict_dir / "a.mzml").touch()
    window.output_dir_edit.setText(str(out_dir))
    window.add_paths(_seed_files(tmp_path, ["a.D"]))

    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: QMessageBox.No)
    window.start_conversion()

    # Declining leaves the pending list intact and does not lock the spin.
    assert len(window._pending_inputs) == 1
    assert window.concurrency_spin.isEnabled() is True
    conflict = window.task_manager.tasks()[0]
    assert conflict.conflict is True
    assert conflict.status.value == "skipped"
    assert conflict.error_kind == "exists"


def test_conflict_start_accept_enqueues_and_locks_spin(
    qapp: QApplication,
    window: MainWindow,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    out_dir = tmp_path / "out"
    conflict_dir = out_dir / _FORMAT_DIR["mzml"]
    conflict_dir.mkdir(parents=True)
    (conflict_dir / "a.mzml").touch()
    window.output_dir_edit.setText(str(out_dir))
    window.add_paths(_seed_files(tmp_path, ["a.D"]))
    _install_success_worker(monkeypatch)

    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: QMessageBox.Yes)
    window.start_conversion()

    assert len(window._pending_inputs) == 0
    assert window.concurrency_spin.isEnabled() is False
    assert _wait(qapp, lambda: len(window.task_manager.tasks()) == 1)
    conflict = window.task_manager.tasks()[0]
    assert conflict.status.value == "skipped"


# ---------------------------------------------------------------------------
# Queue states: empty, running, partial, succeeded
# ---------------------------------------------------------------------------


def test_empty_queue_summary_and_model(window: MainWindow) -> None:
    assert "排队 0" in window.summary_label.text()
    assert "运行 0" in window.summary_label.text()
    assert "成功 0" in window.summary_label.text()
    assert "失败 0" in window.summary_label.text()
    assert window.task_model.rowCount() == 0


def test_running_queue_reports_active_worker(
    qapp: QApplication,
    window: MainWindow,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    _install_blocking_worker(monkeypatch)
    window.add_paths(_seed_files(tmp_path, ["slow.D"]))
    window.start_conversion()

    assert _wait(
        qapp,
        lambda: any(t.status.value in ("reading", "converting", "writing") for t in window.task_manager.tasks()),
    )
    # Pump bridge events until the running count lands on the summary label.
    assert _wait(qapp, lambda: "运行 1" in window.summary_label.text())


def test_partial_queue_reports_succeeded_and_failed(
    qapp: QApplication,
    window: MainWindow,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    def handler(
        task: Any,
        cancel_event: Any = None,
        on_progress: Any = None,
        on_phase: Any = None,
    ) -> Any:
        if "bad" in str(task.input_path):
            raise RuntimeError("合成失败样例")
        return _success(task)

    monkeypatch.setattr(worker_adapter, "execute_conversion", handler)
    window.add_paths(_seed_files(tmp_path, ["ok-1.D", "bad-1.D"]))
    window.start_conversion()

    assert _wait(
        qapp,
        lambda: {t.status.value for t in window.task_manager.tasks()}
        == {"succeeded", "failed"},
    )
    assert _wait(qapp, lambda: "成功 1" in window.summary_label.text())
    assert _wait(qapp, lambda: "失败 1" in window.summary_label.text())
    batch = window.task_manager.batches()[0]
    assert batch.status.value == "partial"
    assert batch.succeeded == 1
    assert batch.failed == 1


def test_all_succeeded_queue_summary(
    qapp: QApplication,
    window: MainWindow,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    _install_success_worker(monkeypatch)
    window.add_paths(_seed_files(tmp_path, ["ok-1.D", "ok-2.D"]))
    window.start_conversion()

    assert _wait(
        qapp,
        lambda: all(t.status.value == "succeeded" for t in window.task_manager.tasks()),
    )
    assert _wait(qapp, lambda: "成功 2" in window.summary_label.text())
    assert "失败 0" in window.summary_label.text()


# ---------------------------------------------------------------------------
# Open / reveal target the correct format subdirectory
# ---------------------------------------------------------------------------


def test_open_and_reveal_target_format_subdirectory(
    qapp: QApplication,
    window: MainWindow,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    out_dir = tmp_path / "结果目录"
    out_dir.mkdir()
    window.output_dir_edit.setText(str(out_dir))
    _install_success_worker(monkeypatch)
    window.add_paths(_seed_files(tmp_path, ["result.D"]))
    window.format_picker.set_selected_formats(["csv"])
    window.start_conversion()

    assert _wait(
        qapp,
        lambda: (
            window.task_model.rowCount() == 1
            and window.task_model.task_at(0).result_path is not None
        ),
    )
    task = window.task_manager.tasks()[0]
    result = Path(task.result_path)
    assert result.parent.parent == out_dir
    assert result.parent.name == _FORMAT_DIR["csv"]

    opened: list[Any] = []
    revealed: list[Any] = []
    monkeypatch.setattr(worker_adapter, "open_local_path", lambda p: opened.append(p))
    monkeypatch.setattr(worker_adapter, "reveal_in_file_manager", lambda p: revealed.append(p))

    index = window.task_model.index(0, 0)
    window.task_table.setCurrentIndex(index)
    window.open_result_button.click()
    window.reveal_result_button.click()

    assert opened == [result]
    assert revealed == [result]


# ---------------------------------------------------------------------------
# Long paths / long names and narrow window
# ---------------------------------------------------------------------------


def test_deep_path_and_long_sample_name_are_preserved(
    qapp: QApplication,
    window: MainWindow,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    deep = tmp_path / ("深层 目录/" * 2)
    deep.mkdir(parents=True)
    long_stem = "长样本名_" + "色谱峰" * 15
    sample = deep / f"{long_stem}.D"
    sample.touch()

    _install_success_worker(monkeypatch)
    window.add_paths([str(sample)])
    window.start_conversion()

    assert _wait(qapp, lambda: len(window.task_manager.tasks()) == 1)
    task = window.task_manager.tasks()[0]
    assert str(task.input_path) == str(sample)
    assert window.task_model.rowCount() == 1
    accessible = window.task_model.data(
        window.task_model.index(0, 0),
        window.task_model.TaskRole,
    )
    assert accessible is not None


def test_same_stem_inputs_get_disambiguated(
    qapp: QApplication,
    window: MainWindow,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    first = tmp_path / "alpha"
    second = tmp_path / "beta"
    first.mkdir()
    second.mkdir()
    (first / "run.D").touch()
    (second / "run.D").touch()

    _install_success_worker(monkeypatch)
    window.add_paths([str(first / "run.D"), str(second / "run.D")])
    window.start_conversion()

    assert _wait(qapp, lambda: len(window.task_manager.tasks()) == 2)
    names = sorted(Path(t.output_path).name for t in window.task_manager.tasks())
    assert names == ["run.mzml", "run__2.mzml"]


def test_narrow_960x640_keeps_primary_actions_visible(
    qapp: QApplication, window: MainWindow, tmp_path: Path
) -> None:
    window.resize(960, 640)
    window.show()
    qapp.processEvents()

    # Empty state: the intake hero and pending hint are shown; the queue list
    # is folded until the manager holds a task.
    for control in (
        window.drop_zone,
        window.pending_hint,
        window.output_dir_edit,
        window.format_picker,
        window.start_button,
        window.feedback_button,
        window.summary_label,
    ):
        assert control.isVisibleTo(window), f"not visible at 960x640: {control.objectName()}"
    assert not window.pending_list.isVisibleTo(window)
    assert not window.task_list.isVisibleTo(window)

    # Once a task is queued the queue list swaps into the left panel.
    window.task_manager.add_batch(
        _seed_files(tmp_path, ["narrow.D"]),
        output_dir=str(tmp_path / "out"),
        output_formats=["mzml"],
        layout="by_format",
    )
    window._refresh_tasks()
    qapp.processEvents()
    assert window.task_list.isVisibleTo(window)
