"""Offscreen tests for the reusable UI widgets in ``uniconvert.ui.widgets``.

Scope (kept independent of the main window):

* :class:`DropZone` — native MIME directory/file drag-and-drop, remote/URL
  rejection, keyboard activation, accessible metadata.
* :class:`TaskTableModel` — column schema, snapshot rendering, status/tooltip/
  accessible roles, dict + Enum defensive reads, determinate vs indeterminate
  progress, refresh signal.
* :class:`TaskTableView` — delegate wiring.
* A 500-row model refresh/data-read baseline.

The Qt platform is forced to ``offscreen``; nothing here is a desktop-machine
visual check. No repository fixture, log, screenshot or sample is written:
every on-disk path goes through ``tmp_path``.
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path
from typing import Any

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from PySide6.QtCore import (  # noqa: E402
    QMimeData,
    QPointF,
    Qt,
    QUrl,
)
from PySide6.QtGui import QDropEvent, QKeyEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from uniconvert.ui.tasks import ConversionTask, TaskStatus  # noqa: E402
from uniconvert.ui.widgets import (  # noqa: E402
    DropZone,
    ProgressDelegate,
    StatusBadgeDelegate,
    TaskListModel,
    TaskTableModel,
    TaskTableView,
)


# ---------------------------------------------------------------------------
# Fixtures / helpers
# ---------------------------------------------------------------------------


@pytest.fixture(scope="session")
def qapp() -> QApplication:
    """Reuse one offscreen QApplication for the whole session."""
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    yield app


def _drop_event(paths: list[str], *, include_remote: bool = False) -> QDropEvent:
    mime = QMimeData()
    urls = [QUrl.fromLocalFile(p) for p in paths]
    if include_remote:
        urls.append(QUrl("https://example.com/remote.D"))
    mime.setUrls(urls)
    event = QDropEvent(
        QPointF(0, 0),
        Qt.DropAction.CopyAction,
        mime,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    # QDropEvent does not take ownership of the MIME data; keep the Python
    # wrapper alive on the event so the C++ object is not collected early.
    event._mime_data = mime  # type: ignore[attr-defined]
    return event


def _record(index: int, status: str = "queued", **over: Any) -> ConversionTask:
    # Plain string status: the model's documented tolerant path. The
    # TaskStatus Enum path is covered in ``test_model_accepts_taskstatus_enum_value``.
    base: dict[str, Any] = dict(
        id=f"t{index:04d}",
        input_path=Path(f"/data/sample-{index}.D"),
        output_path=Path(f"/out/sample-{index}.mzml"),
        output_format="mzml",
        status=status,
        progress_current=3,
        progress_total=10,
        phase_detail="转换中",
        spectra_written=3,
        chromatograms_written=1,
        elapsed_seconds=1.23,
        speed=2.5,
        eta_seconds=4.0,
        error=None,
        result_path=Path(f"/out/sample-{index}.mzml"),
    )
    base.update(over)
    return ConversionTask(**base)


# ---------------------------------------------------------------------------
# DropZone: native MIME drag and drop
# ---------------------------------------------------------------------------


def test_dropzone_accepts_local_files_and_directories(
    qapp: QApplication, tmp_path: Path
) -> None:
    zone = DropZone()
    received: list[list[str]] = []
    zone.pathsDropped.connect(received.append)

    directory = tmp_path / "批次 样本.D"
    directory.mkdir()
    sample = tmp_path / "scan 1.ms1"
    sample.touch()

    zone.dropEvent(_drop_event([str(directory), str(sample)]))

    assert received, "local drop must emit pathsDropped"
    dropped = received[0]
    assert [os.path.normpath(p) for p in dropped] == [
        os.path.normpath(str(directory)),
        os.path.normpath(str(sample)),
    ]


def test_dropzone_ignores_remote_urls_and_payloads_without_urls(
    qapp: QApplication,
) -> None:
    zone = DropZone()
    received: list[list[str]] = []
    zone.pathsDropped.connect(received.append)

    # A remote-only URL payload is not a local acquisition: ignore it.
    zone.dropEvent(_drop_event([], include_remote=True))
    assert received == []

    # A payload with no URLs at all (e.g. text drag) is ignored.
    bare = QMimeData()
    bare.setText("not a file")
    event = QDropEvent(
        QPointF(0, 0),
        Qt.DropAction.CopyAction,
        bare,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    zone.dropEvent(event)
    assert received == []


def test_dropzone_drag_enter_accepts_only_local_urls(qapp: QApplication) -> None:
    zone = DropZone()

    local_event = _drop_event(["/data/sample.D"])
    zone.dragEnterEvent(local_event)
    assert local_event.isAccepted() is True
    assert zone._drag_active is True

    remote_event = _drop_event([], include_remote=True)
    zone.dragEnterEvent(remote_event)
    assert remote_event.isAccepted() is False
    # A rejected payload must clear the hover highlight, not leave it stuck on.
    assert zone._drag_active is False


def test_dropzone_keyboard_activation(qapp: QApplication) -> None:
    zone = DropZone()
    zone.setFocus()
    browse: list[int] = []
    folder: list[int] = []
    zone.browseRequested.connect(lambda: browse.append(1))
    zone.folderBrowseRequested.connect(lambda: folder.append(1))

    for key in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
        zone.keyPressEvent(
            QKeyEvent(QKeyEvent.Type.KeyPress, key, Qt.KeyboardModifier.NoModifier)
        )
    assert len(browse) == 3

    zone.folder_button().click()
    assert folder == [1]


def test_dropzone_accessible_metadata(qapp: QApplication) -> None:
    zone = DropZone()
    assert zone.acceptDrops() is True
    assert zone.focusPolicy() == Qt.FocusPolicy.StrongFocus
    assert zone.accessibleName() == "样本拖放区"
    assert zone.accessibleDescription()
    assert zone.add_button().text()
    assert zone.folder_button().text()


# ---------------------------------------------------------------------------
# TaskTableModel: schema and rendering
# ---------------------------------------------------------------------------


def test_model_has_nine_columns_with_header_labels(qapp: QApplication) -> None:
    model = TaskTableModel()
    assert model.columnCount() == 9
    headers = [
        model.headerData(i, Qt.Orientation.Horizontal, Qt.ItemDataRole.DisplayRole)
        for i in range(model.columnCount())
    ]
    assert headers == ["状态", "样本", "阶段", "进度", "速度", "耗时", "ETA", "输出位置", "错误摘要"]


def test_model_renders_succeeded_record(qapp: QApplication) -> None:
    model = TaskTableModel([_record(0, "succeeded")])
    assert model.rowCount() == 1

    def cell(col: int) -> Any:
        return model.data(model.index(0, col), Qt.ItemDataRole.DisplayRole)

    assert cell(0) == "成功"
    assert cell(1) == "sample-0.D"
    assert cell(2) == "已完成"
    assert cell(3) == "3/10"
    # Terminal states carry no live rate or ETA: both collapse to "—".
    assert cell(4) == "—"
    assert cell(5) == "1.2s"
    assert cell(6) == "—"
    assert cell(7) == "sample-0.mzml"
    assert cell(8) == "—"


def test_terminal_states_suppress_pending_metrics(qapp: QApplication) -> None:
    # Failed / cancelled / skipped: no "计算中…" / "估算中…", speed and ETA
    # are "—", and the phase column shows the terminal copy.
    cases = {
        "failed": ("失败", "失败"),
        "cancelled": ("已取消", "已取消"),
        "skipped": ("已跳过", "跳过"),
    }
    for status, (stage_label, badge_label) in cases.items():
        model = TaskTableModel([_record(0, status, phase_detail="解码中")])
        row = 0
        assert model.data(model.index(row, 0), Qt.ItemDataRole.DisplayRole) == badge_label
        assert model.data(model.index(row, 2), Qt.ItemDataRole.DisplayRole) == stage_label
        assert model.data(model.index(row, 4), Qt.ItemDataRole.DisplayRole) == "—"
        assert model.data(model.index(row, 6), Qt.ItemDataRole.DisplayRole) == "—"

    terminal_without_total = TaskTableModel(
        [_record(2, "succeeded", progress_total=None)]
    )
    assert terminal_without_total.data(
        terminal_without_total.index(0, 3), Qt.ItemDataRole.DisplayRole
    ) == "—"

    # Active states still show their pending placeholders when metrics are absent.
    active = TaskTableModel(
        [_record(1, "reading", speed=None, eta_seconds=None, progress_total=None)]
    )
    assert "计算中" in active.data(active.index(0, 4), Qt.ItemDataRole.DisplayRole)
    assert "估算中" in active.data(active.index(0, 6), Qt.ItemDataRole.DisplayRole)


def test_model_error_is_shortened_in_cell_but_full_in_tooltip(qapp: QApplication) -> None:
    long_error = "FormatError: " + "细节" * 60
    model = TaskTableModel(
        [_record(0, "failed", error=long_error, output_format="abf")]
    )

    cell_text = model.data(model.index(0, 8), Qt.ItemDataRole.DisplayRole)
    assert len(cell_text) <= 80
    assert cell_text.endswith("…")

    tooltip = model.data(model.index(0, 8), Qt.ItemDataRole.ToolTipRole)
    assert tooltip == long_error

    output_tooltip = model.data(model.index(0, 7), Qt.ItemDataRole.ToolTipRole)
    assert "abf" in output_tooltip


def test_model_exposes_status_fullpath_and_accessible_roles(qapp: QApplication) -> None:
    model = TaskTableModel([_record(0, "succeeded", error="boom")])
    index = model.index(0, 0)

    from uniconvert.ui.widgets import RoleFullPath, RoleStatus

    assert model.data(index, RoleStatus) == "succeeded"
    assert model.data(model.index(0, 1), RoleFullPath) == "/data/sample-0.D"

    accessible = model.data(index, Qt.ItemDataRole.AccessibleTextRole)
    assert "状态：成功" in accessible
    assert "样本：/data/sample-0.D" in accessible
    assert "错误：boom" in accessible


def test_model_accepts_plain_dict_and_string_status(qapp: QApplication) -> None:
    record: dict[str, Any] = {
        "id": "d1",
        "input_path": "/data/dict-sample.D",
        "output_path": "/out/dict-sample.mzml",
        "output_format": "mzml",
        "status": "failed",
        "phase_detail": "读取元数据",
        "progress_current": 1,
        "progress_total": 4,
        "error": "dict 错误",
    }
    model = TaskTableModel([record])
    assert model.rowCount() == 1
    assert model.data(model.index(0, 0), Qt.ItemDataRole.DisplayRole) == "失败"
    assert model.data(model.index(0, 1), Qt.ItemDataRole.DisplayRole) == "dict-sample.D"
    assert model.data(model.index(0, 8), Qt.ItemDataRole.DisplayRole) == "dict 错误"


def test_model_accepts_taskstatus_enum_value(qapp: QApplication) -> None:
    # ``TaskStatus`` is a ``(str, Enum)`` subclass; the model must unwrap
    # ``.value`` before the str check so the label lookup sees ``succeeded``.
    record = ConversionTask(
        id="e1",
        input_path=Path("/data/enum.D"),
        output_path=Path("/out/enum.mzml"),
        output_format="mzml",
        status=TaskStatus.SUCCEEDED,
    )
    model = TaskTableModel([record])
    status_text = model.data(model.index(0, 0), Qt.ItemDataRole.DisplayRole)
    assert status_text == "成功"


def test_progress_indeterminate_when_total_unknown(qapp: QApplication) -> None:
    from uniconvert.ui.widgets import RoleFraction, RoleIndeterminate

    pending = TaskTableModel(
        [_record(0, "reading", progress_total=None, progress_current=0)]
    )
    pindex = pending.index(0, 3)
    assert bool(pending.data(pindex, RoleIndeterminate)) is True
    assert pending.data(pindex, RoleFraction) is None
    assert "计算中" in pending.data(pindex, Qt.ItemDataRole.DisplayRole)

    known = TaskTableModel([_record(1, "converting")])
    kindex = known.index(0, 3)
    assert bool(known.data(kindex, RoleIndeterminate)) is False
    fraction = known.data(kindex, RoleFraction)
    assert fraction is not None and abs(fraction - 0.3) < 1e-9


def test_refresh_emits_datachanged_over_existing_rows(qapp: QApplication) -> None:
    model = TaskTableModel([_record(0, "queued")])
    emitted: list[tuple[int, int]] = []

    def _on_change(top: Any, bottom: Any) -> None:
        emitted.append((top.row(), bottom.row()))

    model.dataChanged.connect(_on_change)
    model.refresh()
    assert emitted == [(0, 0)]

    empty = TaskTableModel()
    empty.refresh()  # no-op must not raise


# ---------------------------------------------------------------------------
# View delegate wiring
# ---------------------------------------------------------------------------


def test_view_wires_status_and_progress_delegates(qapp: QApplication) -> None:
    view = TaskTableView()
    model = TaskTableModel([_record(0, "succeeded")])
    view.setModel(model)

    assert isinstance(view.itemDelegateForColumn(0), StatusBadgeDelegate)
    assert isinstance(view.itemDelegateForColumn(3), ProgressDelegate)
    assert view.verticalHeader().defaultSectionSize() == 32


# ---------------------------------------------------------------------------
# 500-row model performance baseline (offscreen; no painting)
# ---------------------------------------------------------------------------


def test_500_row_model_refresh_and_read_baseline(qapp: QApplication) -> None:
    records = [_record(i, "converting") for i in range(500)]
    model = TaskTableModel()

    started = time.perf_counter()
    model.set_tasks(records)
    model.refresh()
    for row in range(model.rowCount()):
        for col in range(model.columnCount()):
            index = model.index(row, col)
            model.data(index, Qt.ItemDataRole.DisplayRole)
            model.data(index, Qt.ItemDataRole.ToolTipRole)
    elapsed = time.perf_counter() - started

    assert model.rowCount() == 500
    # Generous ceiling for an offscreen CI interpreter; the point of the test is
    # a reproducible baseline, not a tight benchmark gate.
    assert elapsed < 2.0, f"500-row model refresh + full read took {elapsed:.3f}s"
    # Per-row cost recorded here so regressions are visible in the assertion.
    assert elapsed / 500 < 0.004, f"per-row cost {elapsed / 500:.4f}s"


def test_500_row_list_model_refresh_and_read_baseline(qapp: QApplication) -> None:
    """v2 list view model: same 500-row refresh + read baseline."""
    records = [_record(i, "converting") for i in range(500)]
    model = TaskListModel()

    started = time.perf_counter()
    model.set_tasks(records)
    model.refresh()
    for row in range(model.rowCount()):
        index = model.index(row, 0)
        model.data(index, Qt.ItemDataRole.DisplayRole)
        model.data(index, model.TaskRole)
    elapsed = time.perf_counter() - started

    assert model.rowCount() == 500
    assert elapsed < 2.0, f"500-row list model refresh + full read took {elapsed:.3f}s"
    assert elapsed / 500 < 0.004, f"per-row cost {elapsed / 500:.4f}s"
