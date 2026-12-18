"""Real Qt main window for the UniConvert desktop interface.

Ownership (see ``ui_implementation_contract.md``): this module owns the main
window, settings controls, native dialogs, the Qt signal adapter and the
wire-up to the Qt-independent :class:`~uniconvert.ui.tasks.TaskManager`.
Conversion / decoding logic lives in the core package and the worker adapter;
this window never reimplements either.

Public helpers used by acceptance tests:

* :meth:`add_paths` — register raw files / directories into the queue.
* :meth:`start_conversion` — start the queued conversions.
* :meth:`export_feedback` — open the always-local feedback dialog.
* ``task_manager`` — the :class:`TaskManager` instance (``None`` if the
  backend module from a parallel stage is absent).
* ``task_table`` / ``task_model`` — queue view and its model.
* ``overall_progress`` — aggregate progress bar.
* ``feedback_button`` — the always-visible feedback entry.

Worker/monitor threads deliver immutable task snapshots through a Qt Signal so
every UI mutation happens on the main thread. Result open / reveal go through
``worker.py`` platform helpers; paths may contain Chinese characters and
spaces and are never passed through a shell.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QSplitter,
    QTableView,
    QVBoxLayout,
    QWidget,
)

__all__ = ["MainWindow"]

# --- Status vocabulary (mirrors ``tasks.py`` TaskStatus) ---------------------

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

# Format registry aligned with ``cli.py`` FORMATS; label is the UI-facing text.
_FORMATS: list[tuple[str, str]] = [
    ("mzml", "mzML 谱图"),
    ("ms1", "MS1 峰表"),
    ("ms2", "MS2 峰表"),
    ("mgf", "MGF 峰列表"),
    ("msp", "MSP 谱库"),
    ("csv", "CSV 峰表"),
    ("abf", "ABF1 色谱通道"),
]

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
    """Platform modifier label used for shortcuts (meta on macOS, ctrl elsewhere)."""
    return "Meta" if sys.platform == "darwin" else "Ctrl"


class _EventBridge(QObject):
    """Thread-safe marshalling point: worker/monitor threads emit, UI slots run.

    The TaskManager callback runs on a pool/monitor thread; emitting a Qt
    Signal from there is safe, and Qt queues the connection to the main
    thread's event loop.
    """

    task_changed = Signal(object)


class _PlainDropZone(QFrame):
    """Fallback drop zone used only if ``widgets.DropZone`` is absent.

    Mirrors the contract signal ``pathsDropped(list[str])`` so the rest of the
    window does not depend on which implementation supplied the widget.
    """

    pathsDropped = Signal(list)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.setFrameShape(QFrame.StyledPanel)
        self.setMinimumHeight(120)
        layout = QVBoxLayout(self)
        layout.setAlignment(Qt.AlignCenter)
        hint = QLabel("拖拽文件或目录到此处，或使用上方按钮添加")
        hint.setAlignment(Qt.AlignCenter)
        hint.setProperty("role", "caption")
        layout.addWidget(hint)

    def dragEnterEvent(self, event: Any) -> None:  # noqa: N802 (Qt naming)
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event: Any) -> None:  # noqa: N802 (Qt naming)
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


class MainWindow(QMainWindow):
    """Top-level conversion queue window."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)

        # Backend classes from parallel stages are resolved lazily so the
        # module still compiles when ``tasks.py`` / ``widgets.py`` land later.
        self._TaskManager: Any = None
        self._DropZone: Any = None
        self._TaskTableModel: Any = None
        self._resolve_backend()

        self.task_manager: Any = None
        self.task_model: Any = None

        # Selection is tracked by task id so a full model reset does not drop
        # the highlighted row. ``_refresh_blocked`` freezes UI repopulation
        # while a redacted feedback screenshot is being grabbed.
        self._selected_task_id: str | None = None
        self._refresh_blocked = False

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
        self._apply_format_options()
        self._refresh_tasks()

    # ------------------------------------------------------------------ setup

    def _resolve_backend(self) -> None:
        try:
            from .tasks import TaskManager

            self._TaskManager = TaskManager
        except ImportError:
            self._TaskManager = None
        try:
            from .widgets import DropZone, TaskTableModel, TaskTableView

            self._DropZone = DropZone
            self._TaskTableModel = TaskTableModel
            self._TaskTableView = TaskTableView
        except ImportError:
            self._DropZone = None
            self._TaskTableModel = None
            self._TaskTableView = None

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
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.addWidget(self._build_settings_panel())
        splitter.addWidget(self._build_queue_panel())
        splitter.setSizes([320, 640])
        root.addWidget(splitter, 1)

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
        font = self.brand_label.font()
        font.setBold(True)
        self.brand_label.setFont(font)
        self.brand_label.setAccessibleName("应用名称")
        layout.addWidget(self.brand_label)

        self.summary_label = QLabel("排队 0 · 运行 0 · 成功 0 · 失败 0 · 跳过 0")
        self.summary_label.setObjectName("summary_label")
        self.summary_label.setProperty("role", "caption")
        self.summary_label.setAccessibleName("队列状态汇总")
        layout.addWidget(self.summary_label, 1)

        self.overall_progress = QProgressBar()
        self.overall_progress.setObjectName("overall_progress")
        self.overall_progress.setRange(0, 1)
        self.overall_progress.setValue(0)
        self.overall_progress.setTextVisible(True)
        self.overall_progress.setFixedWidth(200)
        self.overall_progress.setAccessibleName("总体进度")
        layout.addWidget(self.overall_progress)

        self.feedback_button = QPushButton("反馈")
        self.feedback_button.setObjectName("feedback_button")
        self.feedback_button.setAccessibleName("反馈")
        self.feedback_button.setToolTip(
            f"导出本地诊断反馈（{_modifier()}+Shift+F），不会上传数据"
        )
        layout.addWidget(self.feedback_button)

        return bar

    def _build_settings_panel(self) -> QWidget:
        scroll = QScrollArea(self)
        scroll.setObjectName("settings_scroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)

        panel = QWidget(scroll)
        panel.setObjectName("settings_panel")
        form = QVBoxLayout(panel)
        form.setContentsMargins(0, 0, 0, 0)
        form.setSpacing(12)

        # Inputs: drop zone + file / directory pickers.
        input_group = QGroupBox("输入样本", panel)
        input_layout = QVBoxLayout(input_group)
        input_layout.setSpacing(8)

        if self._DropZone is not None:
            self.drop_zone = self._DropZone(self)
        else:
            self.drop_zone = _PlainDropZone(panel)
        self.drop_zone.setObjectName("drop_zone")
        self.drop_zone.setAccessibleName("拖放样本区")
        input_layout.addWidget(self.drop_zone)

        pick_row = QHBoxLayout()
        self.add_files_button = QPushButton("添加文件")
        self.add_files_button.setObjectName("add_files_button")
        self.add_files_button.setAccessibleName("添加文件")
        self.add_files_button.setToolTip(f"选择采集原始文件（{_modifier()}+O）")
        self.add_dir_button = QPushButton("选择目录")
        self.add_dir_button.setObjectName("add_dir_button")
        self.add_dir_button.setAccessibleName("选择目录")
        self.add_dir_button.setToolTip(f"选择采集目录（{_modifier()}+Shift+O）")
        pick_row.addWidget(self.add_files_button)
        pick_row.addWidget(self.add_dir_button)
        input_layout.addLayout(pick_row)
        form.addWidget(input_group)

        # Output directory.
        out_group = QGroupBox("输出位置", panel)
        out_layout = QGridLayout(out_group)
        out_layout.setSpacing(8)
        self.output_dir_edit = QLineEdit()
        self.output_dir_edit.setObjectName("output_dir_edit")
        self.output_dir_edit.setAccessibleName("输出目录")
        self.output_dir_edit.setPlaceholderText("留空则与源文件同目录")
        self.browse_output_button = QPushButton("浏览…")
        self.browse_output_button.setObjectName("browse_output_button")
        self.browse_output_button.setAccessibleName("浏览输出目录")
        out_layout.addWidget(QLabel("输出目录"), 0, 0)
        out_layout.addWidget(self.output_dir_edit, 0, 1)
        out_layout.addWidget(self.browse_output_button, 0, 2)
        form.addWidget(out_group)

        # Format + concurrency.
        conv_group = QGroupBox("转换设置", panel)
        conv_layout = QGridLayout(conv_group)
        conv_layout.setSpacing(8)

        self.format_combo = QComboBox()
        self.format_combo.setObjectName("format_combo")
        self.format_combo.setAccessibleName("输出格式")
        for format_id, label in _FORMATS:
            self.format_combo.addItem(label, format_id)
        conv_layout.addWidget(QLabel("输出格式"), 0, 0)
        conv_layout.addWidget(self.format_combo, 0, 1)

        self.concurrency_spin = QSpinBox()
        self.concurrency_spin.setObjectName("concurrency_spin")
        self.concurrency_spin.setAccessibleName("并发任务数")
        self.concurrency_spin.setRange(1, 8)
        self.concurrency_spin.setValue(2)
        self.concurrency_spin.setToolTip("同时转换的任务数（启动时生效）")
        conv_layout.addWidget(QLabel("并发数"), 1, 0)
        conv_layout.addWidget(self.concurrency_spin, 1, 1)

        self.centroid_check = QCheckBox("仅性质心谱")
        self.centroid_check.setObjectName("centroid_check")
        self.centroid_check.setAccessibleName("仅性质心谱")
        self.hrms_check = QCheckBox("高分辨采集提示")
        self.hrms_check.setObjectName("hrms_check")
        self.hrms_check.setAccessibleName("高分辨采集提示")
        conv_layout.addWidget(self.centroid_check, 2, 0, 1, 2)
        conv_layout.addWidget(self.hrms_check, 3, 0, 1, 2)
        form.addWidget(conv_group)

        # mzML writer options.
        self.mzml_group = QGroupBox("mzML 选项", panel)
        mzml_layout = QGridLayout(self.mzml_group)
        mzml_layout.setSpacing(8)
        self.compression_combo = QComboBox()
        self.compression_combo.setObjectName("compression_combo")
        self.compression_combo.setAccessibleName("二进制压缩")
        self.compression_combo.addItem("zlib 压缩", "zlib")
        self.compression_combo.addItem("不压缩", "none")
        self.precision_combo = QComboBox()
        self.precision_combo.setObjectName("precision_combo")
        self.precision_combo.setAccessibleName("数值精度")
        self.precision_combo.addItem("32 位", 32)
        self.precision_combo.addItem("64 位", 64)
        mzml_layout.addWidget(QLabel("二进制压缩"), 0, 0)
        mzml_layout.addWidget(self.compression_combo, 0, 1)
        mzml_layout.addWidget(QLabel("数值精度"), 1, 0)
        mzml_layout.addWidget(self.precision_combo, 1, 1)
        form.addWidget(self.mzml_group)

        # ABF writer options.
        self.abf_group = QGroupBox("ABF 选项", panel)
        abf_layout = QGridLayout(self.abf_group)
        abf_layout.setSpacing(8)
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
        abf_layout.addWidget(QLabel("采样率 (Hz)"), 0, 0)
        abf_layout.addWidget(self.sampling_rate_spin, 0, 1)
        abf_layout.addWidget(self.resample_check, 1, 0, 1, 2)
        abf_layout.addWidget(QLabel("均匀点数"), 2, 0)
        abf_layout.addWidget(self.num_points_spin, 2, 1)
        self.abf_warning = QLabel(_ABF_WARNING)
        self.abf_warning.setObjectName("abf_warning")
        self.abf_warning.setWordWrap(True)
        self.abf_warning.setProperty("role", "caption")
        abf_layout.addWidget(self.abf_warning, 3, 0, 1, 2)
        form.addWidget(self.abf_group)

        # Common overwrite.
        self.overwrite_check = QCheckBox("覆盖已存在的输出文件")
        self.overwrite_check.setObjectName("overwrite_check")
        self.overwrite_check.setAccessibleName("覆盖已存在输出")
        form.addWidget(self.overwrite_check)

        form.addStretch(1)
        scroll.setWidget(panel)
        return scroll

    def _build_queue_panel(self) -> QWidget:
        panel = QWidget(self)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        toolbar = QHBoxLayout()
        toolbar.setSpacing(8)

        self.filter_combo = QComboBox()
        self.filter_combo.setObjectName("filter_combo")
        self.filter_combo.setAccessibleName("状态筛选")
        for filter_id, label in _FILTER_ITEMS:
            self.filter_combo.addItem(label, filter_id)
        toolbar.addWidget(self.filter_combo)

        self.start_button = QPushButton("开始")
        self.start_button.setObjectName("start_button")
        self.start_button.setProperty("primary", "true")
        self.start_button.setAccessibleName("开始转换")
        self.cancel_button = QPushButton("取消")
        self.cancel_button.setObjectName("cancel_button")
        self.cancel_button.setAccessibleName("取消选中任务")
        self.retry_button = QPushButton("重试")
        self.retry_button.setObjectName("retry_button")
        self.retry_button.setAccessibleName("重试选中任务")
        self.clear_finished_button = QPushButton("清空已完成")
        self.clear_finished_button.setObjectName("clear_finished_button")
        self.clear_finished_button.setAccessibleName("清空已完成任务")
        toolbar.addWidget(self.start_button)
        toolbar.addWidget(self.cancel_button)
        toolbar.addWidget(self.retry_button)
        toolbar.addWidget(self.clear_finished_button)
        toolbar.addStretch(1)

        self.open_result_button = QPushButton("打开结果")
        self.open_result_button.setObjectName("open_result_button")
        self.open_result_button.setAccessibleName("打开选中结果")
        self.reveal_result_button = QPushButton("定位结果")
        self.reveal_result_button.setObjectName("reveal_result_button")
        self.reveal_result_button.setAccessibleName("在文件夹中定位结果")
        self.log_button = QPushButton("日志")
        self.log_button.setObjectName("log_button")
        self.log_button.setAccessibleName("查看日志")
        toolbar.addWidget(self.open_result_button)
        toolbar.addWidget(self.reveal_result_button)
        toolbar.addWidget(self.log_button)
        layout.addLayout(toolbar)

        # Vertical splitter: queue table above, error / detail panel below.
        right_splitter = QSplitter(Qt.Vertical, panel)
        right_splitter.setObjectName("right_splitter")
        right_splitter.setStretchFactor(0, 1)
        right_splitter.setStretchFactor(1, 0)

        if self._TaskTableView is not None:
            self.task_table = self._TaskTableView(parent=panel)
        else:
            self.task_table = QTableView()
        self.task_table.setObjectName("task_table")
        self.task_table.setAccessibleName("转换任务列表")
        self.task_table.setSelectionBehavior(QTableView.SelectRows)
        self.task_table.setSelectionMode(QTableView.SingleSelection)
        self.task_table.setSortingEnabled(False)
        if self._TaskTableModel is not None:
            self.task_model = self._TaskTableModel(parent=self.task_table)
            self.task_table.setModel(self.task_model)
        else:
            self.task_model = None
        right_splitter.addWidget(self.task_table)

        detail_box = QGroupBox("错误详情 / 结果摘要", panel)
        detail_layout = QVBoxLayout(detail_box)
        self.error_summary_label = QLabel("选中任务后显示状态、计数与错误信息")
        self.error_summary_label.setObjectName("error_summary_label")
        self.error_summary_label.setProperty("role", "caption")
        self.error_detail_view = QPlainTextEdit()
        self.error_detail_view.setObjectName("error_detail_view")
        self.error_detail_view.setAccessibleName("错误详情")
        self.error_detail_view.setReadOnly(True)
        self.error_detail_view.setPlaceholderText(
            "异常类别、完整错误文本与结果路径在此显示；失败样本不会隐藏。"
        )
        detail_layout.addWidget(self.error_summary_label)
        detail_layout.addWidget(self.error_detail_view)
        detail_box.setMaximumHeight(180)
        right_splitter.addWidget(detail_box)

        right_splitter.setSizes([380, 160])
        layout.addWidget(right_splitter, 1)
        return panel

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
        self.format_combo.currentIndexChanged.connect(self._apply_format_options)
        self.filter_combo.currentIndexChanged.connect(self._refresh_tasks)

        self.start_button.clicked.connect(self.start_conversion)
        self.cancel_button.clicked.connect(self._cancel_selected)
        self.retry_button.clicked.connect(self._retry_selected)
        self.clear_finished_button.clicked.connect(self._clear_finished)
        self.open_result_button.clicked.connect(self._open_selected_result)
        self.reveal_result_button.clicked.connect(self._reveal_selected_result)
        self.log_button.clicked.connect(self._open_log)
        self.feedback_button.clicked.connect(self.export_feedback)

        if self.task_table.selectionModel() is not None:
            self.task_table.selectionModel().currentChanged.connect(
                lambda _cur, _prev: self._show_selected_details()
            )

        self._register_shortcuts()

    def _register_shortcuts(self) -> None:
        mod = _modifier()
        self._shortcut(f"{mod}+O", self._pick_files)
        self._shortcut(f"Shift+{mod}+O", self._pick_directory)
        self._shortcut(f"{mod}+F", lambda: self.filter_combo.setFocus())
        self._shortcut(f"{mod}+R", self._retry_selected)
        self._shortcut("Delete", self._remove_selected)
        self._shortcut("Backspace", self._remove_selected)
        self._shortcut("Return", self._open_selected_result)
        self._shortcut(f"Shift+{mod}+R", self._reveal_selected_result)
        self._shortcut(f"{mod}+.", self._cancel_selected)
        self._shortcut(f"Shift+{mod}+F", self.export_feedback)

    def _shortcut(self, sequence: str, slot: Any) -> None:
        sc = QShortcut(QKeySequence(sequence), self)
        sc.setContext(Qt.ApplicationShortcut)
        sc.activated.connect(slot)

    # ------------------------------------------------------------- settings

    def _format_id(self) -> str:
        data = self.format_combo.currentData()
        return str(data) if data else "mzml"

    def _resolve_output_dir(self, inputs: list[str]) -> str:
        """Resolve the output directory for a batch.

        An explicit choice wins. When the field is empty the first input's
        parent directory is used (never the process CWD) and written back into
        the field so the choice stays visible to the user.
        """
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

    def _writer_options(self) -> dict[str, Any]:
        options: dict[str, Any] = {}
        if self.overwrite_check.isChecked():
            options["overwrite"] = True
        fmt = self._format_id()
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

    def _apply_format_options(self) -> None:
        fmt = self._format_id()
        self.mzml_group.setVisible(fmt == "mzml")
        self.abf_group.setVisible(fmt == "abf")

    # ------------------------------------------------------- public test API

    def add_paths(self, paths: list[str]) -> None:
        """Register raw files / directories into the conversion queue.

        Paths are passed through unchanged; the worker layer resolves them.
        Chinese characters and spaces are preserved.
        """
        cleaned = [str(p) for p in paths if p]
        if not cleaned:
            return
        if self.task_manager is None:
            self._show_inline("任务后端尚未就绪，无法加入队列。")
            return
        try:
            self.task_manager.add(
                cleaned,
                output_dir=self._resolve_output_dir(cleaned),
                output_format=self._format_id(),
                writer_options=self._writer_options(),
                reader_options=self._reader_options(),
            )
        except Exception as exc:  # noqa: BLE001 — visible failure, not silent
            self._show_inline(f"加入队列失败：{exc}")
        self._refresh_tasks()

    def start_conversion(self) -> None:
        """Start processing queued tasks through the TaskManager."""
        if self.task_manager is None:
            self._show_inline("任务后端尚未就绪。")
            return
        # Pool size applies before the run starts; the manager exposes
        # ``set_max_workers`` (tasks stage). Older managers without it keep
        # the value captured at construction.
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
        # Concurrency is fixed once the pool is running.
        self.concurrency_spin.setEnabled(False)
        self._refresh_tasks()

    def export_feedback(self) -> None:
        """Open the local feedback dialog. Failure must stay visible."""
        try:
            from .feedback_dialog import FeedbackDialog

            FeedbackDialog(self, task_manager=self.task_manager).exec()
        except Exception as exc:  # noqa: BLE001 — feedback failure visible
            QMessageBox.critical(self, "反馈", f"反馈窗口无法打开：{exc}")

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

    def _selected_task(self) -> Any:
        if self.task_model is None:
            return None
        index = self.task_table.currentIndex()
        if not index.isValid():
            return None
        try:
            return self.task_model.task_at(index.row())
        except Exception:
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
        """Return ``(open_local_path, reveal_in_file_manager)`` from worker.py.

        These are the adapter's platform helpers; when they do not resolve
        (older parallel-stage build), :meth:`_fallback_open` covers the
        unsupported path instead.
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
        """Stdlib fallback when worker.py helpers are unavailable.

        No shell is used; arguments are passed as a list so paths containing
        Chinese characters or spaces remain safe.
        """
        import subprocess

        if reveal:
            if sys.platform == "darwin":
                subprocess.Popen(["open", "-R", str(path)])
            elif sys.platform == "win32":
                subprocess.Popen(["explorer.exe", f"/select,{path}"])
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

    # --------------------------------------------------------- model refresh

    def _on_task_changed(self, _task: Any = None) -> None:
        # Worker/monitor thread reaches this via the queued Signal connection.
        self._refresh_tasks()

    def _matches_filter(self, task: Any) -> bool:
        filter_id = self.filter_combo.currentData()
        status = getattr(task, "status", "")
        status = getattr(status, "value", status)
        if filter_id == "all":
            return True
        if filter_id == "running":
            return status in _RUNNING_STATUSES
        return status == filter_id

    def _refresh_tasks(self) -> None:
        if self._refresh_blocked:
            return
        previous_id = self._current_task_id()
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
        task = self._selected_task()
        return getattr(task, "id", None)

    def _restore_selection(self, task_id: str | None) -> None:
        if task_id is None or self.task_model is None:
            return
        for row in range(self.task_model.rowCount()):
            candidate = self.task_model.task_at(row)
            if getattr(candidate, "id", None) == task_id:
                self.task_table.setCurrentIndex(self.task_model.index(row, 0))
                return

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
                status = getattr(task, "status", "")
                status = getattr(status, "value", status)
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

        if total:
            self.overall_progress.setRange(0, total)
            self.overall_progress.setValue(finished)
            self.overall_progress.setFormat(f"{finished} / {total}")
        else:
            self.overall_progress.setRange(0, 1)
            self.overall_progress.setValue(0)
            self.overall_progress.setFormat("—")

    def _show_selected_details(self) -> None:
        task = self._selected_task()
        if task is None:
            self.error_summary_label.setText("选中任务后显示状态、计数与错误信息")
            self.error_detail_view.setPlainText("")
            return

        status = getattr(task, "status", "")
        status = getattr(status, "value", status)
        label = _STATUS_LABELS.get(status, status or "未知")
        input_path = getattr(task, "input_path", "")
        result_path = getattr(task, "result_path", None) or getattr(
            task, "output_path", None
        )
        spectra = getattr(task, "spectra_written", None)
        channels = getattr(task, "chromatograms_written", None)
        elapsed = getattr(task, "elapsed_seconds", None)
        error = getattr(task, "error", None)
        phase = getattr(task, "phase_detail", None)

        parts = [f"状态：{label}"]
        if input_path:
            parts.append(f"输入：{input_path}")
        if result_path:
            parts.append(f"输出：{result_path}")
        if phase:
            parts.append(f"阶段：{phase}")
        if spectra is not None:
            parts.append(f"谱图：{spectra}")
        if channels is not None:
            parts.append(f"通道：{channels}")
        if elapsed is not None:
            parts.append(f"耗时：{elapsed:.3f} s" if isinstance(elapsed, float) else f"耗时：{elapsed}")
        self.error_summary_label.setText("　".join(parts[:3]))

        detail_lines: list[str] = []
        if error:
            detail_lines.append(f"错误：{error}")
        if not detail_lines and status == "succeeded":
            detail_lines.append("转换完成，产物已写出。")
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
        """Grab the window after temporarily redacting paths and sample names.

        The queue snapshots, output field and error texts are replaced by
        anonymized stand-ins before :meth:`grab`; originals are restored in
        ``finally``, and worker-driven refreshes stay blocked for the duration
        so a snapshot cannot repopulate leaked paths mid-grab.
        """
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
            "tasks": list(tasks),
        }

    def _restore_display_state(self, saved: dict[str, Any]) -> None:
        self.output_dir_edit.setText(saved["output_dir"])
        self.error_summary_label.setText(saved["summary"])
        self.error_detail_view.setPlainText(saved["detail"])
        if self.task_model is not None:
            self.task_model.set_tasks(saved["tasks"])
            self.task_model.refresh()

    def _apply_redacted_display(
        self, redact_paths: bool, redact_names: bool
    ) -> None:
        if redact_paths:
            self.output_dir_edit.setText("")
        if redact_paths or redact_names:
            # Pixel redaction cannot reliably remove every possible free-form
            # path (especially paths containing spaces).  Replace free-form
            # details wholesale instead of pretending a regex made them safe.
            self.error_summary_label.setText("路径与详细错误已按反馈选项脱敏")
            self.error_detail_view.setPlainText("详细错误与路径请查看诊断 ZIP 中的脱敏文本。")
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
        status = getattr(task, "status", "")
        status = getattr(status, "value", status)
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

    def closeEvent(self, event: Any) -> None:  # noqa: N802 (Qt naming)
        if self.task_manager is not None:
            try:
                self.task_manager.shutdown(timeout=5.0)
            except Exception:
                pass
        super().closeEvent(event)
