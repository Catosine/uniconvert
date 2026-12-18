"""Real Qt main window for the UniConvert batch conversion studio.

Layout:

* Top bar: brand, local-run marker, aggregate progress, and the always-visible
  feedback entry.
* Left queue panel: status filter chips, task list, aggregate progress and the
  queue actions (start / cancel / retry / clear / open / reveal / log).
* Right ``QStackedWidget``: batch overview, task detail, and error diagnosis;
  the detail and diagnosis pages can return to the overview.

Responsibilities: this module only arranges the UI and marshals worker
callbacks onto the main thread. Conversion, decoding and compatibility checks
live in the ``core`` package and the worker adapter; the window does not
reimplement them. Snapshot callbacks from worker/monitor threads reach the UI
through a Qt Signal. Result open/reveal go through the ``worker.py`` platform
helpers; paths containing Chinese characters or spaces are passed as an
argument list, never through a shell.

Public test API:

* :meth:`add_paths` — stage samples into ``_pending_inputs`` without
  enqueueing immediately.
* :meth:`start_conversion` — read the selected formats, enqueue the staged
  samples as a batch and start processing.
* :meth:`export_feedback` — open the local feedback dialog; failures stay
  visible.
* :meth:`feedback_ui_state` — aggregate the current UI state for diagnostics.
* ``task_manager`` / ``task_model`` / ``task_list`` (``task_table`` alias).
* ``overall_progress`` / ``summary_label`` / ``feedback_button``.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QStatusBar,
    QVBoxLayout,
    QWidget,
)

__all__ = ["MainWindow"]

# --- Status vocabulary (aligned with ``tasks.py`` TaskStatus) --------------

_STATUS_LABELS: dict[str, str] = {
    "queued": "排队",
    "reading": "读取中",
    "converting": "转换中",
    "writing": "写出中",
    "succeeded": "成功",
    "failed": "失败",
    "cancelled": "已取消",
    "skipped": "跳过",
}

_RUNNING_STATUSES = {"reading", "converting", "writing"}
_FINISHED_STATUSES = {"succeeded", "failed", "cancelled", "skipped"}

# Format registry (id → UI label), aligned with ``cli.py`` FORMATS.
_FORMATS: list[tuple[str, str]] = [
    ("mzml", "mzML 谱图"),
    ("ms1", "MS1 峰表"),
    ("ms2", "MS2 峰表"),
    ("mgf", "MGF 峰列表"),
    ("msp", "MSP 谱库"),
    ("csv", "CSV 峰表"),
    ("abf", "ABF1 色谱通道"),
]

# Canonical display-case subdirectory names (matches ``tasks._FORMAT_DIR``).
_FORMAT_DIR: dict[str, str] = {
    "mzml": "mzML",
    "ms1": "MS1",
    "ms2": "MS2",
    "mgf": "MGF",
    "msp": "MSP",
    "csv": "CSV",
    "abf": "ABF",
}

# File suffixes (all lowercase; matches ``tasks._FORMAT_SUFFIX``).
_FORMAT_SUFFIX: dict[str, str] = {
    "mzml": "mzml",
    "ms1": "ms1",
    "ms2": "ms2",
    "mgf": "mgf",
    "msp": "msp",
    "csv": "csv",
    "abf": "abf",
}

_FILTER_ITEMS: list[tuple[str, str]] = [
    ("all", "全部"),
    ("queued", "排队"),
    ("running", "运行中"),
    ("succeeded", "成功"),
    ("failed", "失败"),
    ("skipped", "跳过"),
    ("cancelled", "已取消"),
]

_ABF_WARNING = (
    "ABF1 是色谱通道导出，不保存质谱谱图；量化与重采样为有损变换。"
)


def _modifier() -> str:
    """Platform modifier label for shortcuts (Meta on macOS, Ctrl elsewhere)."""
    return "Meta" if sys.platform == "darwin" else "Ctrl"


def _status_value(task: Any) -> str:
    status = getattr(task, "status", "")
    return getattr(status, "value", status)


def _format_heartbeat_clock(value: Any) -> str:
    """Render an epoch heartbeat as a local clock time; ``—`` when missing/invalid."""
    try:
        ts = float(value)
    except (TypeError, ValueError):
        return "—"
    if ts <= 0:
        return "—"
    from datetime import datetime

    return datetime.fromtimestamp(ts).strftime("%H:%M:%S")


class _EventBridge(QObject):
    """Thread marshalling point: worker/monitor threads emit, UI slots run on the main thread."""

    task_changed = Signal(object)


class _PlainDropZone(QFrame):
    """Fallback drop zone used only when ``widgets.DropZone`` is absent.

    Exposes the contract signal ``pathsDropped(list)``.
    """

    pathsDropped = Signal(list)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.setFrameShape(QFrame.StyledPanel)
        self.setMinimumHeight(120)
        layout = QVBoxLayout(self)
        layout.setAlignment(Qt.AlignCenter)
        hint = QLabel("拖拽文件或目录到此处，或使用下方按钮添加")
        hint.setAlignment(Qt.AlignCenter)
        hint.setProperty("role", "caption")
        layout.addWidget(hint)

    def dragEnterEvent(self, event: Any) -> None:  # noqa: N802
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event: Any) -> None:  # noqa: N802
        paths: list[str] = []
        for url in event.mimeData().urls():
            local = url.toLocalFile()
            if local:
                paths.append(local)
        if paths:
            self.pathsDropped.emit(paths)
            event.acceptProposedAction()
        else:
            event.ignore()


class _FallbackFormatPicker(QWidget):
    """Multi-select fallback when ``widgets.FormatPicker`` is absent; same contract interface."""

    formatsChanged = Signal(list)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._checks: dict[str, QCheckBox] = {}
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        for format_id, label in _FORMATS:
            check = QCheckBox(label)
            check.toggled.connect(self._emit)
            self._checks[format_id] = check
            layout.addWidget(check)
        self._checks["mzml"].setChecked(True)

    def selected_formats(self) -> list[str]:
        return [fid for fid, box in self._checks.items() if box.isChecked()]

    def set_selected_formats(self, formats: list[str]) -> None:
        wanted = set(formats)
        for fid, box in self._checks.items():
            box.blockSignals(True)
            box.setChecked(fid in wanted)
            box.blockSignals(False)
        self.formatsChanged.emit(self.selected_formats())

    def _emit(self) -> None:
        self.formatsChanged.emit(self.selected_formats())


class MainWindow(QMainWindow):
    """Top-level batch conversion studio window."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)

        # Backend classes are resolved lazily so the module still compiles
        # and smokes if a parallel stage has not landed yet.
        self._TaskManager: Any = None
        self._DropZone: Any = None
        self._TaskListModel: Any = None
        self._TaskListView: Any = None
        self._FormatPicker: Any = None
        self._resolve_backend()

        self.task_manager: Any = None
        self.task_model: Any = None

        # Staged samples are only enqueued at start time under the formats
        # selected then, so changing formats after a drop still takes effect.
        self._pending_inputs: list[str] = []
        self._selected_task_id: str | None = None
        self._refresh_blocked = False
        self._filter = "all"

        self._bridge = _EventBridge()
        self._bridge.task_changed.connect(self._on_task_changed)

        self._build_ui()

        if self._TaskManager is not None:
            self.task_manager = self._TaskManager(
                on_event=lambda task: self._bridge.task_changed.emit(task),
                max_workers=self.concurrency_spin.value(),
            )
        else:
            self.task_manager = None

        self._wire_signals()
        self._refresh_pending()
        self._refresh_tasks()
        self._update_format_preview()
        self._apply_compact_layout()

    # ------------------------------------------------------------------ setup

    def _resolve_backend(self) -> None:
        try:
            from .tasks import TaskManager

            self._TaskManager = TaskManager
        except ImportError:
            self._TaskManager = None
        try:
            from . import widgets

            self._DropZone = getattr(widgets, "DropZone", None)
            self._FormatPicker = getattr(widgets, "FormatPicker", None)
            self._TaskListModel = getattr(
                widgets, "TaskListModel", getattr(widgets, "TaskTableModel", None)
            )
            self._TaskListView = getattr(widgets, "TaskListView", None)
        except ImportError:
            self._DropZone = None
            self._FormatPicker = None
            self._TaskListModel = None
            self._TaskListView = None

    def _build_ui(self) -> None:
        self.setWindowTitle("UniConvert")
        self.setMinimumSize(960, 600)
        self.setAccessibleName("UniConvert 主窗口")

        central = QWidget(self)
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(10)

        root.addWidget(self._build_top_bar())

        splitter = QSplitter(Qt.Horizontal, self)
        splitter.setObjectName("main_splitter")
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 0)
        task_panel = self._build_task_panel()
        task_panel.setMinimumWidth(420)
        splitter.addWidget(task_panel)
        inspector = self._build_stack_panel()
        inspector.setMinimumWidth(400)
        inspector.setMaximumWidth(440)
        splitter.addWidget(inspector)
        splitter.setSizes([760, 440])
        root.addWidget(splitter, 1)

        self.status_bar = QStatusBar(self)
        self.status_bar.setObjectName("status_bar")
        self.summary_label = QLabel("排队 0 · 运行 0 · 成功 0 · 失败 0")
        self.summary_label.setObjectName("summary_label")
        self.summary_label.setAccessibleName("队列状态汇总")
        self.status_bar.addWidget(self.summary_label, 1)
        self.status_concurrency_label = QLabel("并发 2")
        self.status_concurrency_label.setObjectName("status_concurrency_label")
        self.status_concurrency_label.setAccessibleName("实际并发")
        self.status_bar.addPermanentWidget(self.status_concurrency_label)
        # The local-run marker appears once, here in the status bar; the top
        # bar does not repeat it.
        self.local_marker_label = QLabel("本地运行 · 数据不出本机")
        self.local_marker_label.setObjectName("local_marker_label")
        self.local_marker_label.setAccessibleName("本地运行标记")
        self.local_marker_label.setProperty("role", "caption")
        self.status_bar.addPermanentWidget(self.local_marker_label)
        self.setStatusBar(self.status_bar)

    def _build_top_bar(self) -> QWidget:
        bar = QFrame(self)
        bar.setObjectName("top_bar")
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        version = ""
        try:
            from .. import __version__

            version = __version__
        except Exception:
            version = ""
        self.brand_label = QLabel("UniConvert" + (f"  {version}" if version else ""))
        self.brand_label.setObjectName("brand_label")
        self.brand_label.setAccessibleName("应用名称")
        font = self.brand_label.font()
        font.setBold(True)
        self.brand_label.setFont(font)
        layout.addWidget(self.brand_label)
        layout.addStretch(1)

        self.progress_label = QLabel("批次进度")
        self.progress_label.setObjectName("progress_label")
        self.progress_label.setAccessibleName("批次进度")
        self.progress_label.setProperty("role", "caption")
        layout.addWidget(self.progress_label)

        self.overall_progress = QProgressBar()
        self.overall_progress.setObjectName("overall_progress")
        self.overall_progress.setRange(0, 1)
        self.overall_progress.setValue(0)
        self.overall_progress.setTextVisible(True)
        self.overall_progress.setFixedWidth(180)
        self.overall_progress.setAccessibleName("总体进度")
        layout.addWidget(self.overall_progress)

        # Secondary log entry lives in the top bar; the empty overview no
        # longer carries a stack of disabled queue-action buttons.
        self.log_button = QPushButton("日志")
        self.log_button.setObjectName("log_button")
        self.log_button.setAccessibleName("查看日志")
        layout.addWidget(self.log_button)

        self.feedback_button = QPushButton("反馈")
        self.feedback_button.setObjectName("feedback_button")
        self.feedback_button.setAccessibleName("反馈")
        self.feedback_button.setToolTip(
            f"导出本地诊断反馈（{_modifier()}+Shift+F），不会上传数据"
        )
        layout.addWidget(self.feedback_button)

        return bar

    # --- Left queue panel ------------------------------------------------

    def _build_task_panel(self) -> QWidget:
        panel = QWidget(self)
        panel.setObjectName("task_panel")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        # The left panel swaps between two pages: an intake page while the queue
        # is empty, and a queue page once tasks exist. Public widgets (list,
        # filter chips, legacy action buttons) are retained on the queue page;
        # only their visibility changes with state.
        self.left_stack = QStackedWidget(panel)
        layout.addWidget(self.left_stack, 1)

        # ---- Intake page (empty / pending) ----------------------------------
        self.intake_page = QWidget(self.left_stack)
        intake_page = self.intake_page
        intake_layout = QVBoxLayout(intake_page)
        intake_layout.setContentsMargins(0, 0, 0, 0)
        intake_layout.setSpacing(10)

        self.intro_title = QLabel("添加采集样本")
        self.intro_title.setObjectName("intro_title")
        self.intro_title.setAccessibleName("添加样本标题")
        self.intro_title.setProperty("role", "section")
        intake_layout.addWidget(self.intro_title)

        self.intro_steps = QLabel("1  添加样本    →    2  选择格式    →    3  开始转换")
        self.intro_steps.setObjectName("intro_steps")
        self.intro_steps.setAccessibleName("转换步骤引导")
        self.intro_steps.setProperty("role", "step")
        intake_layout.addWidget(self.intro_steps)

        if self._DropZone is not None:
            self.drop_zone = self._DropZone(intake_page)
        else:
            self.drop_zone = _PlainDropZone(intake_page)
        self.drop_zone.setObjectName("drop_zone")
        self.drop_zone.setAccessibleName("拖放样本区")
        intake_layout.addWidget(self.drop_zone, 1)

        # Legacy browse-button aliases reused from the drop zone's own
        # file/folder buttons; no duplicate buttons are added.
        if hasattr(self.drop_zone, "add_button"):
            self.add_files_button = self.drop_zone.add_button()
            self.add_files_button.setObjectName("add_files_button")
            self.add_files_button.setAccessibleName("添加文件")
            self.add_dir_button = self.drop_zone.folder_button()
            self.add_dir_button.setObjectName("add_dir_button")
            self.add_dir_button.setAccessibleName("选择目录")
        else:
            self.add_files_button = QPushButton(intake_page)
            self.add_files_button.setObjectName("add_files_button")
            self.add_files_button.setAccessibleName("添加文件")
            self.add_files_button.clicked.connect(self._pick_files)
            self.add_dir_button = QPushButton(intake_page)
            self.add_dir_button.setObjectName("add_dir_button")
            self.add_dir_button.setAccessibleName("选择目录")
            self.add_dir_button.clicked.connect(self._pick_directory)

        # Staged inputs sit below the hero in normal flow, never overlaid on
        # the drop zone. In the empty state this is a single-line caption
        # (no group box border); the list expands only once samples are staged.
        self.pending_group = QWidget(intake_page)
        self.pending_group.setObjectName("pending_group")
        pending_layout = QVBoxLayout(self.pending_group)
        pending_layout.setContentsMargins(0, 0, 0, 0)
        pending_layout.setSpacing(6)
        self.pending_hint = QLabel("尚未添加样本：拖入文件或目录到上方拖放区。")
        self.pending_hint.setObjectName("pending_hint")
        self.pending_hint.setProperty("role", "caption")
        self.pending_hint.setMinimumHeight(20)
        self.pending_list = QListWidget()
        self.pending_list.setObjectName("pending_list")
        self.pending_list.setAccessibleName("待转换输入清单")
        self.pending_list.setMaximumHeight(120)
        pending_layout.addWidget(self.pending_hint)
        pending_layout.addWidget(self.pending_list)
        intake_layout.addWidget(self.pending_group)

        # Compatibility alias for the older intake card name.
        self.intro_card = self.intake_page

        self.left_stack.addWidget(intake_page)

        # ---- Queue page (tasks present) ------------------------------------
        self.queue_page = QWidget(self.left_stack)
        queue_page = self.queue_page
        queue_layout = QVBoxLayout(queue_page)
        queue_layout.setContentsMargins(0, 0, 0, 0)
        queue_layout.setSpacing(8)

        header = QHBoxLayout()
        header.setSpacing(6)
        self.task_title_label = QLabel("任务")
        self.task_title_label.setObjectName("task_title_label")
        self.task_title_label.setAccessibleName("任务面板标题")
        title_font = self.task_title_label.font()
        title_font.setBold(True)
        self.task_title_label.setFont(title_font)
        self.task_count_label = QLabel("0")
        self.task_count_label.setObjectName("task_count_label")
        self.task_count_label.setAccessibleName("任务数量")
        self.task_count_label.setProperty("role", "caption")
        header.addWidget(self.task_title_label)
        header.addWidget(self.task_count_label)
        header.addStretch(1)
        # Batch "clear finished" action lives in the queue header and appears
        # only once a terminal task exists; failures are retained.
        self.clear_finished_button = QPushButton("清空已完成")
        self.clear_finished_button.setObjectName("clear_finished_button")
        self.clear_finished_button.setAccessibleName("清空已完成任务")
        self.clear_finished_button.setToolTip(
            "仅移除成功 / 取消 / 跳过任务；失败项保留供复查"
        )
        self.clear_finished_button.hide()
        header.addWidget(self.clear_finished_button)
        queue_layout.addLayout(header)

        # Batch-level toolbar: visible only when at least one batch exists. It
        # acts on the selected subtask's batch (falling back to the first
        # batch), so cancel / retry-failed / remove work at batch scope.
        batch_row = QHBoxLayout()
        batch_row.setSpacing(8)
        self.batch_summary_label = QLabel("")
        self.batch_summary_label.setObjectName("batch_summary_label")
        self.batch_summary_label.setAccessibleName("批次汇总")
        self.batch_summary_label.setProperty("role", "caption")
        self.batch_cancel_button = QPushButton("取消批次")
        self.batch_cancel_button.setObjectName("batch_cancel_button")
        self.batch_cancel_button.setAccessibleName("取消整批任务")
        self.batch_retry_button = QPushButton("重试失败")
        self.batch_retry_button.setObjectName("batch_retry_button")
        self.batch_retry_button.setAccessibleName("重试批次内失败任务")
        self.batch_remove_button = QPushButton("移除批次")
        self.batch_remove_button.setObjectName("batch_remove_button")
        self.batch_remove_button.setAccessibleName("移除整批任务")
        batch_row.addWidget(self.batch_summary_label, 1)
        batch_row.addWidget(self.batch_cancel_button)
        batch_row.addWidget(self.batch_retry_button)
        batch_row.addWidget(self.batch_remove_button)
        self.batch_toolbar = QWidget(queue_page)
        self.batch_toolbar.setObjectName("batch_toolbar")
        self.batch_toolbar.setLayout(batch_row)
        self.batch_toolbar.hide()
        queue_layout.addWidget(self.batch_toolbar)

        # Status filter chips: one compact row, no wrap in a wide queue.
        chips_row = QHBoxLayout()
        chips_row.setSpacing(6)
        self._filter_chips: dict[str, QPushButton] = {}
        for filter_id, label in _FILTER_ITEMS:
            chip = QPushButton(label)
            chip.setCheckable(True)
            chip.setObjectName(f"filter_chip_{filter_id}")
            chip.setAccessibleName(f"筛选：{label}")
            chip.setProperty("filter", filter_id)
            chip.clicked.connect(lambda _checked=False, fid=filter_id: self._set_filter(fid))
            self._filter_chips[filter_id] = chip
            chips_row.addWidget(chip)
        chips_row.addStretch(1)
        queue_layout.addLayout(chips_row)

        if self._TaskListView is not None:
            self.task_list = self._TaskListView(parent=queue_page)
        else:
            from PySide6.QtWidgets import QListView

            self.task_list = QListView(queue_page)
        self.task_list.setObjectName("task_list")
        self.task_list.setAccessibleName("转换任务列表")
        self.task_list.setSelectionMode(
            QAbstractItemView.SelectionMode.SingleSelection
        )
        if self._TaskListModel is not None:
            self.task_model = self._TaskListModel(parent=self.task_list)
            self.task_list.setModel(self.task_model)
        else:
            self.task_model = None
        # Legacy public alias kept for references left by the table-view stage.
        self.task_table = self.task_list
        queue_layout.addWidget(self.task_list, 1)

        self.left_stack.addWidget(queue_page)

        # Hidden legacy aliases retained for existing dispatch paths and
        # accessible names; they are not shown as a disabled button wall.
        self.task_empty_label = QLabel("还没有转换任务")
        self.task_empty_label.setObjectName("task_empty_label")
        self.task_empty_label.setAccessibleName("空任务占位提示")
        self.task_empty_label.hide()

        self.panel_progress = QProgressBar()
        self.panel_progress.setObjectName("panel_progress")
        self.panel_progress.setRange(0, 1)
        self.panel_progress.setValue(0)
        self.panel_progress.setAccessibleName("队列进度")
        self.panel_progress.hide()

        self.legacy_actions = QWidget(panel)
        self.legacy_actions.setObjectName("legacy_actions")
        self.legacy_actions.hide()
        legacy_layout = QHBoxLayout(self.legacy_actions)
        legacy_layout.setContentsMargins(0, 0, 0, 0)
        legacy_layout.setSpacing(8)
        self.cancel_button = QPushButton("取消")
        self.cancel_button.setObjectName("cancel_button")
        self.cancel_button.setAccessibleName("取消选中任务")
        self.retry_button = QPushButton("重试")
        self.retry_button.setObjectName("retry_button")
        self.retry_button.setAccessibleName("重试选中任务")
        self.open_result_button = QPushButton("打开结果")
        self.open_result_button.setObjectName("open_result_button")
        self.open_result_button.setAccessibleName("打开选中结果")
        self.reveal_result_button = QPushButton("定位结果")
        self.reveal_result_button.setObjectName("reveal_result_button")
        self.reveal_result_button.setAccessibleName("在文件夹中定位结果")
        for legacy_button in (
            self.cancel_button,
            self.retry_button,
            self.open_result_button,
            self.reveal_result_button,
        ):
            legacy_layout.addWidget(legacy_button)

        return panel

    # --- Right stacked inspector views ----------------------------------

    def _build_stack_panel(self) -> QWidget:
        outer = QWidget(self)
        outer.setObjectName("inspector_panel")
        outer_layout = QVBoxLayout(outer)
        outer_layout.setContentsMargins(0, 0, 0, 0)
        outer_layout.setSpacing(8)

        scroll = QScrollArea(outer)
        scroll.setObjectName("inspector_scroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        self.inspector_scroll = scroll

        holder = QWidget(scroll)
        holder.setObjectName("stack_panel")
        stack_layout = QVBoxLayout(holder)
        stack_layout.setContentsMargins(0, 0, 0, 0)
        stack_layout.setSpacing(8)

        self.detail_stack = QStackedWidget(holder)
        self.detail_stack.setObjectName("detail_stack")
        self.overview_page = self._build_overview_page()
        self.detail_page = self._build_detail_page()
        self.diagnosis_page = self._build_diagnosis_page()
        self.detail_stack.addWidget(self.overview_page)
        self.detail_stack.addWidget(self.detail_page)
        self.detail_stack.addWidget(self.diagnosis_page)
        stack_layout.addWidget(self.detail_stack, 1)
        scroll.setWidget(holder)
        outer_layout.addWidget(scroll, 1)

        # Primary CTA is pinned below the scroll area, so it stays fully
        # visible in both window sizes even when the settings content scrolls.
        cta_row = QHBoxLayout()
        cta_row.setContentsMargins(0, 0, 0, 0)
        self.start_button = QPushButton("开始")
        self.start_button.setObjectName("start_button")
        self.start_button.setProperty("primary", "true")
        self.start_button.setAccessibleName("开始转换")
        self.start_button.setMinimumHeight(40)
        cta_row.addWidget(self.start_button)
        outer_layout.addLayout(cta_row)
        return outer

    def _build_overview_page(self) -> QWidget:
        """Right-hand inspector: output directory, formats, concurrency, and
        the collapsible advanced options.

        The primary start CTA is pinned outside the scroll area by
        :meth:`_build_stack_panel`. Sample intake (drop zone and pending list)
        lives in the left main panel.
        """
        page = QWidget(self)
        page.setObjectName("overview_page")
        form = QVBoxLayout(page)
        form.setContentsMargins(0, 0, 0, 0)
        form.setSpacing(12)

        # Output root directory.
        out_group = QGroupBox("输出根目录", page)
        out_layout = QGridLayout(out_group)
        out_layout.setSpacing(8)
        self.output_dir_edit = QLineEdit()
        self.output_dir_edit.setObjectName("output_dir_edit")
        self.output_dir_edit.setAccessibleName("输出目录")
        self.output_dir_edit.setPlaceholderText("留空则与首个源文件同目录")
        self.browse_output_button = QPushButton("浏览…")
        self.browse_output_button.setObjectName("browse_output_button")
        self.browse_output_button.setAccessibleName("浏览输出目录")
        out_layout.addWidget(QLabel("目录"), 0, 0)
        out_layout.addWidget(self.output_dir_edit, 0, 1)
        out_layout.addWidget(self.browse_output_button, 0, 2)
        form.addWidget(out_group)

        # Multi-select format picker and directory layout preview.
        format_group = QGroupBox("输出格式（可多选）", page)
        format_layout = QVBoxLayout(format_group)
        if self._FormatPicker is not None:
            self.format_picker = self._FormatPicker(self)
        else:
            self.format_picker = _FallbackFormatPicker(self)
        self.format_picker.setObjectName("format_picker")
        self.format_picker.setAccessibleName("输出格式选择")
        format_layout.addWidget(self.format_picker)

        self.format_preview_label = QLabel()
        self.format_preview_label.setObjectName("format_preview_label")
        self.format_preview_label.setAccessibleName("输出目录预览")
        self.format_preview_label.setWordWrap(True)
        self.format_preview_label.setProperty("role", "caption")
        format_layout.addWidget(self.format_preview_label)
        form.addWidget(format_group)

        # Concurrency.
        concur_row = QHBoxLayout()
        concur_row.addWidget(QLabel("并发任务数"))
        self.concurrency_spin = QSpinBox()
        self.concurrency_spin.setObjectName("concurrency_spin")
        self.concurrency_spin.setAccessibleName("并发任务数")
        self.concurrency_spin.setRange(1, 8)
        self.concurrency_spin.setValue(2)
        self.concurrency_spin.setToolTip("同时转换的任务数（启动时生效，运行后锁定）")
        concur_row.addWidget(self.concurrency_spin)
        concur_row.addStretch(1)
        form.addLayout(concur_row)

        # Collapsible advanced options: the checkable group header stays visible;
        # its controls live in a child container hidden until expanded, so the
        # folded group takes only its header height on the first screen.
        self.advanced_group = QGroupBox("高级选项", page)
        self.advanced_group.setCheckable(True)
        self.advanced_group.setChecked(False)
        self.advanced_group.setObjectName("advanced_group")
        self.advanced_group.setAccessibleName("高级选项")
        advanced_outer = QVBoxLayout(self.advanced_group)
        advanced_outer.setContentsMargins(8, 8, 8, 8)
        advanced_outer.setSpacing(8)
        self.advanced_content = QWidget(self.advanced_group)
        adv_layout = QGridLayout(self.advanced_content)
        adv_layout.setContentsMargins(0, 0, 0, 0)
        adv_layout.setSpacing(8)
        advanced_outer.addWidget(self.advanced_content)
        self.advanced_content.setVisible(False)

        self.centroid_check = QCheckBox("仅性质心谱")
        self.centroid_check.setObjectName("centroid_check")
        self.centroid_check.setAccessibleName("仅性质心谱")
        self.hrms_check = QCheckBox("高分辨采集提示")
        self.hrms_check.setObjectName("hrms_check")
        self.hrms_check.setAccessibleName("高分辨采集提示")
        self.overwrite_check = QCheckBox("覆盖已存在的输出文件")
        self.overwrite_check.setObjectName("overwrite_check")
        self.overwrite_check.setAccessibleName("覆盖已存在输出")
        adv_layout.addWidget(self.centroid_check, 0, 0)
        adv_layout.addWidget(self.hrms_check, 0, 1)
        adv_layout.addWidget(self.overwrite_check, 1, 0, 1, 2)

        self.compression_combo = _FormatCombo(
            [("zlib 压缩", "zlib"), ("不压缩", "none")], "compression_combo", "二进制压缩"
        )
        self.precision_combo = _FormatCombo(
            [("32 位", 32), ("64 位", 64)], "precision_combo", "数值精度"
        )
        adv_layout.addWidget(QLabel("mzML 压缩"), 2, 0)
        adv_layout.addWidget(self.compression_combo, 2, 1)
        adv_layout.addWidget(QLabel("mzML 精度"), 3, 0)
        adv_layout.addWidget(self.precision_combo, 3, 1)

        self.sampling_rate_spin = QSpinBox()
        self.sampling_rate_spin.setObjectName("sampling_rate_spin")
        self.sampling_rate_spin.setAccessibleName("采样率 Hz")
        self.sampling_rate_spin.setRange(0, 1_000_000)
        self.sampling_rate_spin.setSpecialValueText("默认")
        self.resample_check = QCheckBox("允许线性重采样（有损）")
        self.resample_check.setObjectName("resample_check")
        self.resample_check.setAccessibleName("允许线性重采样")
        self.num_points_spin = QSpinBox()
        self.num_points_spin.setObjectName("num_points_spin")
        self.num_points_spin.setAccessibleName("均匀点数")
        self.num_points_spin.setRange(0, 10_000_000)
        self.num_points_spin.setSpecialValueText("默认")
        adv_layout.addWidget(QLabel("ABF 采样率 (Hz)"), 4, 0)
        adv_layout.addWidget(self.sampling_rate_spin, 4, 1)
        adv_layout.addWidget(self.resample_check, 5, 0, 1, 2)
        adv_layout.addWidget(QLabel("ABF 均匀点数"), 6, 0)
        adv_layout.addWidget(self.num_points_spin, 6, 1)

        self.abf_warning = QLabel(_ABF_WARNING)
        self.abf_warning.setObjectName("abf_warning")
        self.abf_warning.setWordWrap(True)
        self.abf_warning.setProperty("role", "caption")
        adv_layout.addWidget(self.abf_warning, 7, 0, 1, 2)
        form.addWidget(self.advanced_group)

        form.addStretch(1)
        return page

    def _build_detail_page(self) -> QWidget:
        page = QWidget(self)
        page.setObjectName("detail_page")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        top = QHBoxLayout()
        self.detail_back_button = QPushButton("← 返回概览")
        self.detail_back_button.setObjectName("detail_back_button")
        self.detail_back_button.setAccessibleName("返回概览")
        self.detail_format_badge = QLabel("—")
        self.detail_format_badge.setObjectName("detail_format_badge")
        self.detail_format_badge.setAccessibleName("格式徽章")
        top.addWidget(self.detail_back_button)
        top.addWidget(self.detail_format_badge)
        top.addStretch(1)
        layout.addLayout(top)

        self.detail_title = QLabel("选择左侧任务查看详情")
        self.detail_title.setObjectName("detail_title")
        self.detail_title.setAccessibleName("任务标题")
        title_font = self.detail_title.font()
        title_font.setBold(True)
        self.detail_title.setFont(title_font)
        layout.addWidget(self.detail_title)

        self.detail_stage_label = QLabel("阶段：—")
        self.detail_stage_label.setObjectName("detail_stage_label")
        self.detail_stage_label.setAccessibleName("阶段步骤")
        layout.addWidget(self.detail_stage_label)

        self.detail_progress = QProgressBar()
        self.detail_progress.setObjectName("detail_progress")
        self.detail_progress.setRange(0, 1)
        self.detail_progress.setValue(0)
        self.detail_progress.setAccessibleName("任务进度")
        layout.addWidget(self.detail_progress)

        self.detail_meta_label = QLabel("")
        self.detail_meta_label.setObjectName("detail_meta_label")
        self.detail_meta_label.setWordWrap(True)
        self.detail_meta_label.setAccessibleName("计数速度与耗时")
        layout.addWidget(self.detail_meta_label)

        self.detail_input_label = QLabel("")
        self.detail_input_label.setObjectName("detail_input_label")
        self.detail_input_label.setWordWrap(True)
        self.detail_input_label.setProperty("role", "caption")
        layout.addWidget(self.detail_input_label)

        self.detail_output_label = QLabel("")
        self.detail_output_label.setObjectName("detail_output_label")
        self.detail_output_label.setWordWrap(True)
        self.detail_output_label.setProperty("role", "caption")
        layout.addWidget(self.detail_output_label)

        buttons = QHBoxLayout()
        self.detail_open_button = QPushButton("打开结果")
        self.detail_open_button.setObjectName("detail_open_button")
        self.detail_open_button.setAccessibleName("打开结果")
        self.detail_reveal_button = QPushButton("定位结果")
        self.detail_reveal_button.setObjectName("detail_reveal_button")
        self.detail_reveal_button.setAccessibleName("定位结果")
        self.detail_cancel_button = QPushButton("取消")
        self.detail_cancel_button.setObjectName("detail_cancel_button")
        self.detail_cancel_button.setAccessibleName("取消任务")
        self.detail_retry_button = QPushButton("重试")
        self.detail_retry_button.setObjectName("detail_retry_button")
        self.detail_retry_button.setAccessibleName("重试任务")
        buttons.addWidget(self.detail_open_button)
        buttons.addWidget(self.detail_reveal_button)
        buttons.addWidget(self.detail_cancel_button)
        buttons.addWidget(self.detail_retry_button)
        buttons.addStretch(1)
        layout.addLayout(buttons)
        layout.addStretch(1)
        return page

    def _build_diagnosis_page(self) -> QWidget:
        page = QWidget(self)
        page.setObjectName("diagnosis_page")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        top = QHBoxLayout()
        self.diag_back_button = QPushButton("← 返回概览")
        self.diag_back_button.setObjectName("diag_back_button")
        self.diag_back_button.setAccessibleName("返回概览")
        self.diag_badge = QLabel("诊断")
        self.diag_badge.setObjectName("diag_badge")
        top.addWidget(self.diag_back_button)
        top.addWidget(self.diag_badge)
        top.addStretch(1)
        layout.addLayout(top)

        self.diag_title = QLabel("任务未完成")
        self.diag_title.setObjectName("diag_title")
        self.diag_title.setAccessibleName("诊断标题")
        diag_font = self.diag_title.font()
        diag_font.setBold(True)
        self.diag_title.setFont(diag_font)
        layout.addWidget(self.diag_title)

        self.diag_message = QLabel("")
        self.diag_message.setObjectName("diag_message")
        self.diag_message.setWordWrap(True)
        self.diag_message.setAccessibleName("错误摘要")
        layout.addWidget(self.diag_message)

        tech_group = QGroupBox("技术细节（供反馈诊断）", page)
        tech_layout = QVBoxLayout(tech_group)
        self.error_summary_label = QLabel("")
        self.error_summary_label.setObjectName("error_summary_label")
        self.error_summary_label.setAccessibleName("错误摘要")
        self.error_detail_view = QPlainTextEdit()
        self.error_detail_view.setObjectName("error_detail_view")
        self.error_detail_view.setAccessibleName("错误详情")
        self.error_detail_view.setReadOnly(True)
        tech_layout.addWidget(self.error_summary_label)
        tech_layout.addWidget(self.error_detail_view)
        layout.addWidget(tech_group, 1)

        actions = QHBoxLayout()
        self.diag_retry_button = QPushButton("重试")
        self.diag_retry_button.setObjectName("diag_retry_button")
        self.diag_retry_button.setAccessibleName("重试失败任务")
        self.diag_log_button = QPushButton("查看日志")
        self.diag_log_button.setObjectName("diag_log_button")
        self.diag_log_button.setAccessibleName("查看日志")
        self.diag_feedback_button = QPushButton("报告此问题")
        self.diag_feedback_button.setObjectName("diag_feedback_button")
        self.diag_feedback_button.setAccessibleName("反馈此问题")
        actions.addWidget(self.diag_retry_button)
        actions.addWidget(self.diag_log_button)
        actions.addStretch(1)
        actions.addWidget(self.diag_feedback_button)
        layout.addLayout(actions)
        return page

    # ---------------------------------------------------------------- wiring

    def _wire_signals(self) -> None:
        self.add_files_button.clicked.connect(self._pick_files)
        self.add_dir_button.clicked.connect(self._pick_directory)
        self.browse_output_button.clicked.connect(self._pick_output_dir)
        self.drop_zone.pathsDropped.connect(self.add_paths)
        if hasattr(self.drop_zone, "browseRequested"):
            self.drop_zone.browseRequested.connect(self._pick_files)
        if hasattr(self.drop_zone, "folderBrowseRequested"):
            self.drop_zone.folderBrowseRequested.connect(self._pick_directory)

        self.output_dir_edit.textChanged.connect(self._update_format_preview)
        self.format_picker.formatsChanged.connect(lambda _f: self._update_format_preview())
        self.advanced_group.toggled.connect(self._toggle_advanced)

        self.start_button.clicked.connect(self.start_conversion)
        self.cancel_button.clicked.connect(self._cancel_selected)
        self.retry_button.clicked.connect(self._retry_selected)
        self.clear_finished_button.clicked.connect(self._clear_finished)
        self.batch_cancel_button.clicked.connect(self._cancel_batch)
        self.batch_retry_button.clicked.connect(self._retry_batch_failed)
        self.batch_remove_button.clicked.connect(self._remove_batch)
        self.open_result_button.clicked.connect(self._open_selected_result)
        self.reveal_result_button.clicked.connect(self._reveal_selected_result)
        self.log_button.clicked.connect(self._open_log)
        self.feedback_button.clicked.connect(self.export_feedback)

        self.detail_back_button.clicked.connect(self._go_overview)
        self.diag_back_button.clicked.connect(self._go_overview)
        self.detail_open_button.clicked.connect(self._open_selected_result)
        self.detail_reveal_button.clicked.connect(self._reveal_selected_result)
        self.detail_cancel_button.clicked.connect(self._cancel_selected)
        self.detail_retry_button.clicked.connect(self._retry_selected)
        self.diag_retry_button.clicked.connect(self._retry_selected)
        self.diag_log_button.clicked.connect(self._open_log)
        self.diag_feedback_button.clicked.connect(self.export_feedback)

        if self.task_list.selectionModel() is not None:
            self.task_list.selectionModel().currentChanged.connect(
                lambda _cur, _prev: self._on_selection_changed()
            )

        self._register_shortcuts()

    def _register_shortcuts(self) -> None:
        mod = _modifier()
        self._shortcut(f"{mod}+O", self._pick_files)
        self._shortcut(f"Shift+{mod}+O", self._pick_directory)
        self._shortcut(f"{mod}+R", self._retry_selected)
        self._shortcut("Delete", self._remove_selected)
        self._shortcut("Backspace", self._remove_selected)
        self._shortcut("Return", self._open_selected_result)
        self._shortcut(f"Shift+{mod}+R", self._reveal_selected_result)
        self._shortcut(f"{mod}+.", self._cancel_selected)
        self._shortcut(f"{mod}+B", self._go_overview)
        self._shortcut(f"Shift+{mod}+F", self.export_feedback)

    def _shortcut(self, sequence: str, slot: Any) -> None:
        sc = QShortcut(QKeySequence(sequence), self)
        sc.setContext(Qt.ApplicationShortcut)
        sc.activated.connect(slot)

    # ------------------------------------------------------------- settings

    def _selected_formats(self) -> list[str]:
        picker = self.format_picker
        if picker is None:
            return ["mzml"]
        try:
            return list(picker.selected_formats())
        except Exception:
            return []

    def _resolve_output_dir(self, inputs: list[str]) -> str:
        """Explicit output directory wins; when empty, resolve to the parent of
        the first input and fill it back into the field (never the CWD)."""
        text = self.output_dir_edit.text().strip()
        if text:
            return text
        first_parent = str(Path(str(inputs[0])).parent) if inputs else "."
        if first_parent in ("", "."):
            first_parent = "."
        self.output_dir_edit.setText(first_parent)
        return first_parent

    def _reader_options(self) -> dict[str, Any]:
        options: dict[str, Any] = {}
        if self.centroid_check.isChecked():
            options["centroid"] = True
        if self.hrms_check.isChecked():
            options["hrms"] = True
        return options

    def _writer_options_for(self, fmt: str) -> dict[str, Any]:
        options: dict[str, Any] = {}
        if self.overwrite_check.isChecked():
            options["overwrite"] = True
        if fmt == "mzml":
            compression = self.compression_combo.currentData()
            if compression:
                options["compression"] = compression
            precision = self.precision_combo.currentData()
            if precision is not None:
                options["precision"] = int(precision)
        elif fmt == "abf":
            rate = self.sampling_rate_spin.value()
            if rate > 0:
                options["sampling_rate"] = float(rate)
            if self.resample_check.isChecked():
                options["resample"] = True
                points = self.num_points_spin.value()
                if points > 0:
                    options["num_points"] = points
        return options

    def _writer_options(self) -> dict[str, Any]:
        """Legacy test API: return the writer options for the first selected format."""
        formats = self._selected_formats()
        return self._writer_options_for(formats[0] if formats else "mzml")

    def _toggle_advanced(self, checked: bool) -> None:
        # Show/hide the advanced controls container with the checkable group;
        # Qt only enables/disables the children otherwise, so the folded group
        # would still reserve its full height.
        if hasattr(self, "advanced_content"):
            self.advanced_content.setVisible(checked)

    def _update_format_preview(self) -> None:
        formats = self._selected_formats()
        root = self.output_dir_edit.text().strip() or "（源文件旁目录）"
        lines: list[str] = []
        for fmt in formats:
            dir_name = _FORMAT_DIR.get(fmt, fmt)
            suffix = _FORMAT_SUFFIX.get(fmt, fmt)
            lines.append(f"{root}/{dir_name}/<样本>.{suffix}")
        text = "输出布局（每种格式独立子目录）：\n" + "\n".join(lines)
        self.format_preview_label.setText(text)
        # The full layout description is retained as a tooltip even when the
        # label itself is hidden on a short window.
        self.format_preview_label.setToolTip(text)

    def _apply_compact_layout(self) -> None:
        """Short-window first-screen trim.

        Below 700px window height the multi-line output layout preview is
        hidden (its text survives in the label tooltip) so the concurrency
        row and the advanced-options header stay on the first screen. Tall
        windows keep the preview unchanged.
        """
        if not hasattr(self, "format_preview_label"):
            return
        self.format_preview_label.setVisible(self.height() >= 700)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._apply_compact_layout()

    # ------------------------------------------------------- public test API

    def add_paths(self, paths: list[str]) -> None:
        """Stage samples into the pending list; they are enqueued in a batch at
        start time using the formats selected then.

        Paths are kept as-is (safe for Chinese characters and spaces); decoding
        and existence checks stay in the worker layer.
        """
        cleaned = [str(p) for p in paths if p]
        if not cleaned:
            return
        for path in cleaned:
            if path not in self._pending_inputs:
                self._pending_inputs.append(path)
        self._refresh_pending()
        self.detail_stack.setCurrentWidget(self.overview_page)

    def start_conversion(self) -> None:
        """Enqueue the staged samples as a batch under the currently selected formats, then start processing."""
        if self.task_manager is None:
            self._show_inline("任务后端尚未就绪，无法启动。")
            return
        if not self._pending_inputs:
            self._show_inline("还没有待转换样本，请先添加文件或目录。")
            return

        formats = self._selected_formats()
        if not formats:
            self._show_inline("请至少选择一种输出格式。")
            return
        out_dir = self._resolve_output_dir(self._pending_inputs)
        reader = self._reader_options()
        writer_by_format = {f: self._writer_options_for(f) for f in formats}

        try:
            self._enqueue_pending(out_dir, formats, writer_by_format, reader)
        except Exception as exc:  # noqa: BLE001 — failure stays visible, never swallowed
            self._show_inline(f"加入队列失败：{exc}")
            return

        # Warn explicitly before starting when tasks conflict (overwrite off and
        # target already exists); do not continue silently.
        conflicts = self._conflicting_tasks()
        if conflicts and not self.overwrite_check.isChecked():
            sample = "\n".join(f"· {self._task_output(c)}" for c in conflicts[:5])
            more = "" if len(conflicts) <= 5 else f"\n… 另有 {len(conflicts) - 5} 个"
            confirm = QMessageBox.warning(
                self,
                "输出已存在",
                f"有 {len(conflicts)} 个输出已存在，且未开启覆盖：\n{sample}{more}\n\n"
                "是否仍要继续？继续后这些任务可能被跳过或报错。",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if confirm != QMessageBox.Yes:
                return

        set_workers = getattr(self.task_manager, "set_max_workers", None)
        if callable(set_workers):
            try:
                set_workers(self.concurrency_spin.value())
            except Exception as exc:  # noqa: BLE001
                self._show_inline(f"设置并发数失败：{exc}")
        try:
            self.task_manager.start()
        except Exception as exc:  # noqa: BLE001
            self._show_inline(f"启动转换失败：{exc}")
            return

        # Lock the concurrency spin once the pool has started.
        self.concurrency_spin.setEnabled(False)
        self._pending_inputs.clear()
        self._refresh_pending()
        self._refresh_tasks()

    def export_feedback(self) -> None:
        """Open the local feedback dialog; failures must stay visible."""
        try:
            from .feedback_dialog import FeedbackDialog

            FeedbackDialog(self, task_manager=self.task_manager).exec()
        except Exception as exc:  # noqa: BLE001 — feedback failure stays visible
            QMessageBox.critical(self, "反馈", f"反馈窗口无法打开：{exc}")

    def feedback_ui_state(self) -> dict[str, Any]:
        """Aggregate the current UI state for feedback diagnostics (no sensitive paths)."""
        state: dict[str, Any] = {
            "window_title": self.windowTitle(),
            "selected_formats": self._selected_formats(),
            "concurrency": self.concurrency_spin.value(),
            "filter": self._filter,
            "pending_inputs": len(self._pending_inputs),
            "active_page": self._page_name(),
        }
        if self.task_manager is not None:
            try:
                state["counts"] = self.task_manager.overall_progress()
            except Exception:
                state["counts"] = None
        return state

    # ------------------------------------------------------------- picking

    def _pick_files(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(self, "添加样本")
        if files:
            self.add_paths(files)

    def _pick_directory(self) -> None:
        directory = QFileDialog.getExistingDirectory(self, "选择采集目录")
        if directory:
            self.add_paths([directory])

    def _pick_output_dir(self) -> None:
        directory = QFileDialog.getExistingDirectory(self, "选择输出目录")
        if directory:
            self.output_dir_edit.setText(directory)

    # ---------------------------------------------------------- queue actions

    def _find_model_task(self, task_id: str) -> tuple[int | None, Any]:
        """Locate a task by id inside the current filtered model.

        Returns ``(row, task)``; ``(None, None)`` when the model no longer
        holds the record (it may be filtered out or mid-reset).
        """
        if self.task_model is None:
            return None, None
        for row in range(self.task_model.rowCount()):
            candidate = self.task_model.task_at(row)
            if getattr(candidate, "id", None) == task_id:
                return row, candidate
        return None, None

    def _selected_task(self) -> Any:
        """Resolve the intended selected task.

        A recorded task id always takes priority over the view's current row:
        after a model reset or filter change the current index can be invalid or
        point at a different row. The live manager record is read first so that
        action enablement and dispatch never act on a model snapshot that lags
        the terminal status (e.g. still QUEUED while the manager already marks
        the task FAILED). The matching model row, when present, is restored for
        the view; only when the manager no longer holds the record do we fall
        back to the model candidate, and finally to the current selection.
        """
        if self.task_model is None:
            return None

        if self._selected_task_id is not None:
            if self.task_manager is not None:
                record = self.task_manager.get(self._selected_task_id)
                if record is not None:
                    row, _candidate = self._find_model_task(self._selected_task_id)
                    if row is not None:
                        self.task_list.setCurrentIndex(self.task_model.index(row, 0))
                    return record
            row, candidate = self._find_model_task(self._selected_task_id)
            if candidate is not None:
                return candidate

        index = self.task_list.currentIndex()
        if index.isValid():
            try:
                candidate = self.task_model.task_at(index.row())
            except Exception:
                candidate = None
            if candidate is not None:
                return candidate
        return None

    def _cancel_selected(self) -> None:
        task = self._selected_task()
        if task is None or self.task_manager is None:
            return
        try:
            self.task_manager.cancel(getattr(task, "id", None))
        except Exception as exc:  # noqa: BLE001
            self._show_inline(f"取消任务失败：{exc}")
        self._refresh_tasks()

    def _retry_selected(self) -> None:
        task = self._selected_task()
        if task is None or self.task_manager is None:
            return
        try:
            self.task_manager.retry(getattr(task, "id", None))
        except Exception as exc:  # noqa: BLE001
            self._show_inline(f"重试任务失败：{exc}")
        self._refresh_tasks()

    def _remove_selected(self) -> None:
        task = self._selected_task()
        if task is None or self.task_manager is None:
            return
        try:
            self.task_manager.remove(getattr(task, "id", None))
        except Exception as exc:  # noqa: BLE001
            self._show_inline(f"移除任务失败：{exc}")
        self._refresh_tasks()

    def _clear_finished(self) -> None:
        if self.task_manager is None:
            return
        try:
            self.task_manager.clear_finished()
        except Exception as exc:  # noqa: BLE001
            self._show_inline(f"清空已完成任务失败：{exc}")
        self._refresh_tasks()

    # -------------------------------------------------------- results / logs

    def _worker_helpers(self) -> tuple[Any, Any]:
        """Look up ``open_local_path / reveal_in_file_manager`` from worker.py.

        When the helpers cannot be resolved (an older parallel-stage build),
        :meth:`_fallback_open` covers it.
        """
        try:
            from . import worker

            return (
                getattr(worker, "open_local_path", None),
                getattr(worker, "reveal_in_file_manager", None),
            )
        except ImportError:
            return None, None

    def _open_selected_result(self) -> None:
        task = self._selected_task()
        path = getattr(task, "result_path", None) if task else None
        if not path:
            self._show_inline("请先选择一个已成功的任务。")
            return
        self._open_path(Path(path), reveal=False)

    def _reveal_selected_result(self) -> None:
        task = self._selected_task()
        path = getattr(task, "result_path", None) if task else None
        if not path:
            self._show_inline("请先选择一个已成功的任务。")
            return
        self._open_path(Path(path), reveal=True)

    def _open_path(self, path: Path, *, reveal: bool) -> None:
        open_helper, reveal_helper = self._worker_helpers()
        try:
            if reveal and reveal_helper is not None:
                reveal_helper(path)
                return
            if not reveal and open_helper is not None:
                open_helper(path)
                return
            self._fallback_open(path, reveal)
        except Exception as exc:  # noqa: BLE001 — visible, not silent
            QMessageBox.critical(
                self,
                "无法定位结果" if reveal else "无法打开结果",
                f"路径：{path}\n错误：{exc}",
            )

    def _fallback_open(self, path: Path, reveal: bool) -> None:
        """stdlib fallback when the worker helpers are unavailable; no shell, arguments passed as a list."""
        import subprocess

        if reveal:
            if sys.platform == "darwin":
                subprocess.Popen(
                    ["open", "-R", str(path)], shell=False, close_fds=True
                )
            elif sys.platform == "win32":
                # The `/select,` flag and the path are separate argv entries;
                # a path containing spaces or Chinese characters must never be
                # concatenated into one argument.
                subprocess.Popen(
                    ["explorer.exe", "/select,", str(path)],
                    shell=False,
                    close_fds=True,
                )
            else:
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.parent)))
        else:
            if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
                raise OSError(f"系统未能打开：{path}")

    def _open_log(self) -> None:
        if self.task_manager is None:
            self._show_inline("任务后端尚未就绪，日志不可用。")
            return
        try:
            log_path = self.task_manager.log_path()
        except Exception as exc:  # noqa: BLE001
            self._show_inline(f"读取日志路径失败：{exc}")
            return
        if log_path is None:
            self._show_inline("日志尚未生成。")
            return
        log_file = Path(log_path)
        if not log_file.exists():
            self._show_inline("日志文件尚不存在。")
            return
        self._open_path(log_file, reveal=False)

    # -------------------------------------------------------- enqueue helpers

    def _enqueue_pending(
        self,
        out_dir: str,
        formats: list[str],
        writer_by_format: dict[str, dict[str, Any]],
        reader: dict[str, Any],
    ) -> list[Any]:
        manager = self.task_manager
        batch = getattr(manager, "add_batch", None)
        if callable(batch):
            # Real batch entrypoint: expand inputs × formats into an independent
            # subdirectory per format; the overwrite flag and per-format writer
            # options are handed to the manager together.
            batch(
                list(self._pending_inputs),
                output_dir=out_dir,
                output_formats=formats,
                layout="by_format",
                overwrite=self.overwrite_check.isChecked(),
                writer_options_by_format=writer_by_format,
                reader_options=reader,
            )
            return list(manager.tasks())
        snapshots: list[Any] = []
        for fmt in formats:
            snapshots.extend(
                manager.add(
                    list(self._pending_inputs),
                    output_dir=out_dir,
                    output_format=fmt,
                    writer_options=writer_by_format.get(fmt, {}),
                    reader_options=reader,
                )
            )
        return snapshots

    def _task_output(self, task: Any) -> str:
        return str(
            getattr(task, "result_path", None)
            or getattr(task, "output_path", None)
            or getattr(task, "input_path", None)
            or "<未知路径>"
        )

    def _conflicting_tasks(self) -> list[Any]:
        conflicts: list[Any] = []
        if self.task_manager is None:
            return conflicts
        for task in self.task_manager.tasks():
            if getattr(task, "conflict", False):
                conflicts.append(task)
                continue
            error_kind = getattr(task, "error_kind", None)
            if error_kind == "exists":
                conflicts.append(task)
                continue
            path = self._task_output(task)
            if path and path != "<未知路径>" and Path(path).exists():
                conflicts.append(task)
        return conflicts

    # ------------------------------------------------------------- pending

    def _refresh_pending(self) -> None:
        self.pending_list.clear()
        for path in self._pending_inputs:
            item = QListWidgetItem(path)
            item.setData(Qt.UserRole, path)
            self.pending_list.addItem(item)
        has_pending = bool(self._pending_inputs)
        self.pending_list.setVisible(has_pending)
        self.pending_hint.setVisible(not has_pending)
        self._refresh_start_state()

    def _refresh_start_state(self) -> None:
        """Enable the start button only when there are staged samples, or queued/running tasks remain."""
        has_pending = bool(self._pending_inputs)
        has_active = False
        if self.task_manager is not None:
            try:
                agg = self.task_manager.overall_progress()
                has_active = (
                    agg.get("queued", 0) > 0 or agg.get("running", 0) > 0
                )
            except Exception:
                has_active = False
        self.start_button.setEnabled(has_pending or has_active)

    def _refresh_action_state(self) -> None:
        """Enable/disable context action buttons from the selected task status, terminal queue states, and whether a result artifact exists."""
        task = self._selected_task()
        status = _status_value(task) if task is not None else ""
        can_cancel = task is not None and status in (_RUNNING_STATUSES | {"queued"})
        can_retry = task is not None and status in {"failed", "cancelled"}
        result = (
            getattr(task, "result_path", None) or getattr(task, "output_path", None)
            if task is not None
            else None
        )
        can_open = task is not None and status == "succeeded" and bool(result)

        self.cancel_button.setEnabled(can_cancel)
        self.retry_button.setEnabled(can_retry)
        self.open_result_button.setEnabled(can_open)
        self.reveal_result_button.setEnabled(can_open)
        self.detail_cancel_button.setEnabled(can_cancel)
        self.detail_retry_button.setEnabled(can_retry)
        self.detail_open_button.setEnabled(can_open)
        self.detail_reveal_button.setEnabled(can_open)

        has_finished = False
        if self.task_manager is not None:
            try:
                has_finished = any(
                    _status_value(t) in _FINISHED_STATUSES
                    for t in self.task_manager.tasks()
                )
            except Exception:
                has_finished = False
        self.clear_finished_button.setEnabled(has_finished)
        self.clear_finished_button.setVisible(has_finished)
        self._refresh_batch_bar()

    # ------------------------------------------------------------- batch actions

    def _current_batch_id(self) -> str | None:
        """Batch id of the selected subtask, falling back to the first batch."""
        task = self._selected_task()
        batch_id = getattr(task, "batch_id", None)
        if batch_id:
            return batch_id
        if self.task_manager is not None:
            try:
                batches = self.task_manager.batches()
            except Exception:
                batches = []
            if batches:
                return batches[0].batch_id
        return None

    def _refresh_batch_bar(self) -> None:
        if self.task_manager is None:
            self.batch_toolbar.hide()
            return
        try:
            batches = self.task_manager.batches()
        except Exception:
            batches = []
        if not batches:
            self.batch_toolbar.hide()
            return

        batch_id = self._current_batch_id()
        summary = (
            self.task_manager.get_batch(batch_id) if batch_id is not None else None
        )
        if summary is None and batches:
            summary = batches[0]

        self.batch_toolbar.show()
        if summary is None:
            self.batch_summary_label.setText(f"批次 {len(batches)} 组")
            self.batch_cancel_button.setEnabled(False)
            self.batch_retry_button.setEnabled(False)
            self.batch_remove_button.setEnabled(False)
            return

        formats = "、".join(summary.formats) if summary.formats else "—"
        text = (
            f"{summary.subtask_count} 项 · {formats} · "
            f"成功 {summary.succeeded} · 失败 {summary.failed}"
        )
        if summary.status.value == "partial":
            text += " · 部分完成"
        self.batch_summary_label.setText(text)

        active = summary.status.value in {"queued", "running"}
        retryable = summary.failed > 0 or summary.cancelled > 0
        settled = summary.status.value in {
            "succeeded", "partial", "failed", "cancelled", "skipped",
        }
        self.batch_cancel_button.setEnabled(active)
        self.batch_retry_button.setEnabled(retryable)
        self.batch_remove_button.setEnabled(settled)

    def _cancel_batch(self) -> None:
        batch_id = self._current_batch_id()
        if batch_id is None or self.task_manager is None:
            return
        try:
            if not self.task_manager.cancel_batch(batch_id):
                self._show_inline("批次不存在或已无法取消。")
        except Exception as exc:  # noqa: BLE001
            self._show_inline(f"取消批次失败：{exc}")
        self._refresh_tasks()

    def _retry_batch_failed(self) -> None:
        batch_id = self._current_batch_id()
        if batch_id is None or self.task_manager is None:
            return
        try:
            requeued = self.task_manager.retry_failed(batch_id)
        except Exception as exc:  # noqa: BLE001
            self._show_inline(f"重试批次失败：{exc}")
            return
        if requeued == 0:
            self._show_inline("批次内没有可重试的失败 / 取消任务。")
        self._refresh_tasks()

    def _remove_batch(self) -> None:
        batch_id = self._current_batch_id()
        if batch_id is None or self.task_manager is None:
            return
        try:
            removed = self.task_manager.remove_batch(batch_id)
        except Exception as exc:  # noqa: BLE001
            self._show_inline(f"移除批次失败：{exc}")
            return
        if not removed:
            self._show_inline("批次仍在运行或不存在：请先取消后再移除。")
        self._refresh_tasks()

    # ---------------------------------------------------------- task refresh

    def _on_task_changed(self, _task: Any = None) -> None:
        # worker/monitor threads return here through the queued Signal.
        self._refresh_tasks()

    def _set_filter(self, filter_id: str) -> None:
        self._filter = filter_id
        for fid, chip in self._filter_chips.items():
            chip.setChecked(fid == filter_id)
        self._refresh_tasks()

    def _matches_filter(self, task: Any) -> bool:
        status = _status_value(task)
        if self._filter == "all":
            return True
        if self._filter == "running":
            return status in _RUNNING_STATUSES
        return status == self._filter

    def _refresh_tasks(self) -> None:
        if self._refresh_blocked:
            return
        previous_id = self._selected_task_id or self._current_task_id()
        tasks = self.task_manager.tasks() if self.task_manager else []
        filtered = [t for t in tasks if self._matches_filter(t)]
        if self.task_model is not None:
            try:
                self.task_model.set_tasks(filtered)
                self.task_model.refresh()
            except Exception:
                pass
        self._update_summary(tasks)
        self._restore_selection(previous_id)
        self._show_selected_details()

    def _current_task_id(self) -> str | None:
        """Id of the view's current row, read directly to avoid recursion."""
        if self.task_model is None:
            return None
        index = self.task_list.currentIndex()
        if not index.isValid():
            return None
        try:
            task = self.task_model.task_at(index.row())
        except Exception:
            return None
        return getattr(task, "id", None)

    def _restore_selection(self, task_id: str | None) -> None:
        if task_id is None or self.task_model is None:
            return
        row, candidate = self._find_model_task(task_id)
        if candidate is not None:
            self.task_list.setCurrentIndex(self.task_model.index(row, 0))
            self._selected_task_id = task_id
            return
        # The record is hidden by the current filter but still alive in the
        # manager: keep its id so actions resolve it via the manager instead
        # of falling back to a different visible row.
        if self.task_manager is not None:
            if self.task_manager.get(task_id) is not None:
                self._selected_task_id = task_id

    def _update_summary(self, tasks: list[Any]) -> None:
        aggregate: dict[str, int] | None = None
        if self.task_manager is not None:
            try:
                aggregate = self.task_manager.overall_progress()
            except Exception:
                aggregate = None

        if aggregate is not None:
            queued = aggregate.get("queued", 0)
            running = aggregate.get("running", 0)
            succeeded = aggregate.get("succeeded", 0)
            failed = aggregate.get("failed", 0)
            skipped = aggregate.get("skipped", 0)
            cancelled = aggregate.get("cancelled", 0)
            total = aggregate.get("total", len(tasks))
            finished = aggregate.get("done", 0)
        else:
            queued = running = succeeded = failed = skipped = cancelled = 0
            finished = 0
            for task in tasks:
                status = _status_value(task)
                if status in _RUNNING_STATUSES:
                    running += 1
                elif status == "succeeded":
                    succeeded += 1
                elif status == "failed":
                    failed += 1
                elif status == "skipped":
                    skipped += 1
                elif status == "cancelled":
                    cancelled += 1
                else:
                    queued += 1
                if status in _FINISHED_STATUSES:
                    finished += 1
            total = len(tasks)

        summary = (
            f"排队 {queued} · 运行 {running} · "
            f"成功 {succeeded} · 失败 {failed} · 跳过 {skipped}"
        )
        if cancelled:
            summary += f" · 取消 {cancelled}"
        self.summary_label.setText(summary)
        self.task_count_label.setText(str(total))

        active_workers = running if aggregate is not None else running
        self.status_concurrency_label.setText(
            f"并发 {self.concurrency_spin.value()} · 运行 {active_workers}"
        )

        show_progress = total > 0
        self.progress_label.setVisible(show_progress)
        self.overall_progress.setVisible(show_progress)
        if show_progress:
            self.overall_progress.setRange(0, total)
            self.overall_progress.setValue(finished)
            self.overall_progress.setFormat(f"{finished} / {total}")
        else:
            self.overall_progress.setRange(0, 1)
            self.overall_progress.setValue(0)
            self.overall_progress.setFormat("—")

        row_count = self.task_model.rowCount() if self.task_model is not None else 0
        # Swap the left panel between the intake page and the queue page. The
        # empty queue shows the intake hero only; queue list and filter chrome
        # appear once tasks exist.
        if hasattr(self, "left_stack"):
            self.left_stack.setCurrentWidget(
                self.queue_page if row_count > 0 else self.intake_page
            )
        self._refresh_start_state()
        self._refresh_action_state()

    # ------------------------------------------------------- detail routing

    def _page_name(self) -> str:
        if self.detail_stack.currentWidget() is self.detail_page:
            return "detail"
        if self.detail_stack.currentWidget() is self.diagnosis_page:
            return "diagnosis"
        return "overview"

    def _go_overview(self) -> None:
        self.detail_stack.setCurrentWidget(self.overview_page)

    def _on_selection_changed(self) -> None:
        # A model reset can emit currentChanged against an empty/invalid row;
        # do not let that blank the recorded id, otherwise the next action
        # would resolve to no selection. Keep the last id until a real row
        # becomes current.
        current_id = self._current_task_id()
        if current_id is not None:
            self._selected_task_id = current_id
        self._show_selected_details()
        self._refresh_action_state()

    def _show_selected_details(self) -> None:
        task = self._selected_task()
        if task is None:
            return

        status = _status_value(task)
        if status in {"failed", "cancelled", "skipped"}:
            self._populate_diagnosis(task)
            self.detail_stack.setCurrentWidget(self.diagnosis_page)
        else:
            self._populate_detail(task)
            self.detail_stack.setCurrentWidget(self.detail_page)

    def _populate_detail(self, task: Any) -> None:
        status = _status_value(task)
        label = _STATUS_LABELS.get(status, status or "未知")
        fmt = getattr(task, "output_format", None) or "—"
        self.detail_format_badge.setText(str(fmt).upper())
        self.detail_title.setText(Path(str(getattr(task, "input_path", ""))).name or "任务")
        self.detail_stage_label.setText(f"阶段：{label}")

        current = getattr(task, "progress_current", None)
        total = getattr(task, "progress_total", None)
        if total:
            self.detail_progress.setRange(0, int(total))
            self.detail_progress.setValue(int(current or 0))
            self.detail_progress.setFormat(f"{current or 0} / {total}")
        elif current is not None:
            self.detail_progress.setRange(0, 1)
            self.detail_progress.setValue(0)
            self.detail_progress.setFormat(f"已处理 {current}")
        else:
            self.detail_progress.setRange(0, 1)
            self.detail_progress.setValue(0)
            self.detail_progress.setFormat("—")

        meta: list[str] = []
        spectra = getattr(task, "spectra_written", None)
        channels = getattr(task, "chromatograms_written", None)
        if spectra is not None:
            meta.append(f"谱图 {spectra}")
        if channels is not None:
            meta.append(f"通道 {channels}")
        speed = getattr(task, "speed", None)
        if speed:
            try:
                meta.append(f"速度 {float(speed):.1f} 条/秒")
            except (TypeError, ValueError):
                meta.append(f"速度 {speed}")
        elapsed = getattr(task, "elapsed_seconds", None)
        if elapsed is not None:
            meta.append(f"耗时 {elapsed:.3f} s" if isinstance(elapsed, float) else f"耗时 {elapsed}")
        eta = getattr(task, "eta_seconds", None)
        if eta is not None:
            meta.append(f"预计剩余 {eta:.1f} s" if isinstance(eta, float) else f"预计剩余 {eta}")
        heartbeat = getattr(task, "heartbeat_at", None)
        if heartbeat:
            meta.append(f"心跳 {_format_heartbeat_clock(heartbeat)}")
        if getattr(task, "stalled", False):
            meta.append("⚠ 心跳停滞")
        self.detail_meta_label.setText("　".join(meta) or "—")

        self.detail_input_label.setText(f"输入：{getattr(task, 'input_path', '')}")
        result = getattr(task, "result_path", None) or getattr(task, "output_path", None)
        self.detail_output_label.setText(f"输出：{result or '待写出'}")

    def _populate_diagnosis(self, task: Any) -> None:
        status = _status_value(task)
        label = _STATUS_LABELS.get(status, status or "未知")
        error = getattr(task, "error", None)
        error_kind = getattr(task, "error_kind", None)
        self.diag_badge.setText(label)
        self.diag_title.setText(Path(str(getattr(task, "input_path", ""))).name or "任务未完成")
        self.diag_message.setText(error or f"任务状态：{label}")
        self.error_summary_label.setText(
            f"类别：{error_kind or '未分类'}　·　状态：{label}"
        )
        detail_lines = [
            f"输入：{getattr(task, 'input_path', '')}",
            f"格式：{getattr(task, 'output_format', '') or '—'}",
        ]
        result = getattr(task, "result_path", None) or getattr(task, "output_path", None)
        if result:
            detail_lines.append(f"输出：{result}")
        if error_kind:
            detail_lines.append(f"错误类别：{error_kind}")
        if error:
            detail_lines.append(f"错误：{error}")
        self.error_detail_view.setPlainText("\n".join(detail_lines))

    def _show_inline(self, message: str) -> None:
        self.error_summary_label.setText(message)
        self.error_detail_view.setPlainText(message)

    # ------------------------------------------------- feedback redacted grab

    _PATH_TOKEN = re.compile(r"(~?/(?:[^\s,;，；\"]+)|[A-Za-z]:\\[^\s,;，；\"]+)")
    _NAME_TOKEN = re.compile(
        r"[^\s/\\,;，；\"]+\.(?:D|ms1|ms2|mgf|msp|csv|mzml|abf|RAW|raw)"
    )

    def grab_feedback_pixmap(
        self, redact_paths: bool = True, redact_names: bool = True
    ) -> QPixmap:
        """Temporarily redact paths/sample names before grabbing; ``finally`` restores the display and blocks event refresh."""
        saved = self._save_display_state()
        was_blocked = self._refresh_blocked
        self._refresh_blocked = True
        try:
            self._apply_redacted_display(redact_paths, redact_names)
            self.repaint()
            return self.grab()
        finally:
            self._restore_display_state(saved)
            self._refresh_blocked = was_blocked

    def _save_display_state(self) -> dict[str, Any]:
        tasks = self.task_model.tasks() if self.task_model is not None else []
        return {
            "output_dir": self.output_dir_edit.text(),
            "summary": self.error_summary_label.text(),
            "detail": self.error_detail_view.toPlainText(),
            "pending": list(self._pending_inputs),
            "pending_items": [
                self.pending_list.item(i).text() for i in range(self.pending_list.count())
            ],
            "tasks": list(tasks),
        }

    def _restore_display_state(self, saved: dict[str, Any]) -> None:
        self.output_dir_edit.setText(saved["output_dir"])
        self.error_summary_label.setText(saved["summary"])
        self.error_detail_view.setPlainText(saved["detail"])
        self._pending_inputs = list(saved["pending"])
        self.pending_list.clear()
        for text in saved["pending_items"]:
            self.pending_list.addItem(QListWidgetItem(text))
        self.pending_hint.setVisible(not self._pending_inputs)
        if self.task_model is not None:
            self.task_model.set_tasks(saved["tasks"])
            self.task_model.refresh()

    def _apply_redacted_display(
        self, redact_paths: bool, redact_names: bool
    ) -> None:
        if redact_paths:
            self.output_dir_edit.setText("")
        if redact_paths or redact_names:
            self.error_summary_label.setText("路径与详细错误已按反馈选项脱敏")
            self.error_detail_view.setPlainText("详细错误与路径请查看诊断 ZIP 中的脱敏文本。")
        # Replace the whole pending list column so free-text paths (with spaces)
        # cannot slip through unredacted.
        if redact_paths or redact_names:
            self.pending_list.clear()
            for index in range(len(self._pending_inputs)):
                self.pending_list.addItem(QListWidgetItem(f"样本 #{index + 1}"))
        if self.task_model is not None:
            redacted = [
                self._redacted_task(task, index, redact_paths, redact_names)
                for index, task in enumerate(self.task_model.tasks())
            ]
            self.task_model.set_tasks(redacted)
            self.task_model.refresh()

    def _redacted_task(
        self,
        task: Any,
        index: int,
        redact_paths: bool,
        redact_names: bool,
    ) -> dict[str, Any]:
        status = _status_value(task)
        record: dict[str, Any] = {
            "id": getattr(task, "id", None),
            "status": status,
            "output_format": getattr(task, "output_format", None),
            "phase_detail": getattr(task, "phase_detail", None),
            "progress_current": getattr(task, "progress_current", None),
            "progress_total": getattr(task, "progress_total", None),
            "spectra_written": getattr(task, "spectra_written", None),
            "chromatograms_written": getattr(task, "chromatograms_written", None),
            "elapsed_seconds": getattr(task, "elapsed_seconds", None),
            "speed": getattr(task, "speed", None),
            "eta_seconds": getattr(task, "eta_seconds", None),
            "stalled": getattr(task, "stalled", None),
            "error": (
                "<错误详情已脱敏>"
                if (redact_paths or redact_names) and getattr(task, "error", None)
                else self._redact_text(
                    str(getattr(task, "error", None) or ""), redact_paths, redact_names
                )
            ),
        }
        if redact_names:
            record["input_path"] = f"样本 #{index + 1}"
        elif redact_paths:
            record["input_path"] = "<本地路径>"
        else:
            record["input_path"] = getattr(task, "input_path", None)
        record["output_path"] = (
            "<输出路径>" if redact_paths else getattr(task, "output_path", None)
        )
        record["result_path"] = (
            "<输出路径>" if redact_paths else getattr(task, "result_path", None)
        )
        return record

    def _redact_text(
        self, text: str, redact_paths: bool, redact_names: bool
    ) -> str:
        if not text:
            return text
        out = text
        if redact_paths:
            out = self._PATH_TOKEN.sub("<本地路径>", out)
        if redact_names:
            out = self._NAME_TOKEN.sub("样本", out)
        return out

    # ------------------------------------------------------------- lifecycle

    def closeEvent(self, event: Any) -> None:  # noqa: N802
        if self.task_manager is not None:
            try:
                self.task_manager.shutdown(timeout=5.0)
            except Exception:
                pass
        super().closeEvent(event)


class _FormatCombo(QWidget):
    """Small fallback combo box: exposes ``currentData()`` and the interface shape legacy tests expect."""

    def __init__(
        self,
        items: list[tuple[str, Any]],
        object_name: str,
        accessible: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        from PySide6.QtWidgets import QComboBox

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self._combo = QComboBox(self)
        self._combo.setObjectName(object_name)
        self._combo.setAccessibleName(accessible)
        for label, data in items:
            self._combo.addItem(label, data)
        layout.addWidget(self._combo)

    def currentData(self) -> Any:
        return self._combo.currentData()
