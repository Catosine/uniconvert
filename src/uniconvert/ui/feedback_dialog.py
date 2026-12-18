"""Feedback dialog: collect a local diagnostic ZIP from the running session.

:class:`FeedbackDialog` is the always-reachable frontend over the
Qt-independent :mod:`uniconvert.ui.feedback` backend. It offers:

* problem category, free-text description and optional reproduction notes;
* redaction toggles (default on) and optional log / screenshot inclusion;
* a live manifest preview with every entry and its size;
* a native save picker with a timestamped, non-overwriting filename;
* clear success / failure feedback.

The dialog never uploads anything. Screenshot capture is best effort: the
window's optional ``grab_feedback_pixmap(redact_paths, redact_names)`` hook is
used when available so the pixmap itself is painted redacted; otherwise a plain
widget grab is taken. Any grab failure degrades to a text-only package and
does not block the dialog.

The optional ``feedback_ui_state()`` window hook contributes pending inputs,
selected formats, output root and selected batch/task identifiers; the merged
state is still sanitized by the backend before packaging.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import QBuffer, Qt
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from . import feedback as backend
from .feedback import CATEGORIES, MAX_FEEDBACK_CHARS, FeedbackError, FeedbackOptions

# Stable category keys mapped to Chinese labels; the backend stores the keys.
_CATEGORY_LABELS: tuple[tuple[str, str], ...] = (
    ("crash", "崩溃 / 异常"),
    ("format_issue", "格式 / 转换问题"),
    ("suggestion", "功能建议"),
    ("other", "其他"),
)

_STATUS_LABELS = {"included": "包含", "unavailable": "不可用", "excluded": "不包含"}


def _format_size(size: int) -> str:
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} KiB"
    return f"{size / 1024 / 1024:.1f} MiB"


class FeedbackDialog(QDialog):
    """Local feedback / diagnostic ZIP export dialog.

    Args:
        parent: owning window; its widget grab is used for the screenshot.
        task_manager: UI task manager exposing ``tasks()`` and ``log_path()``.
    """

    def __init__(
        self,
        parent: QWidget | None = None,
        task_manager: Any = None,
    ) -> None:
        super().__init__(parent)
        self._task_manager = task_manager
        self._screenshot_bytes: bytes | None = None
        self._chosen_path: Path | None = None

        self.setWindowTitle("反馈与诊断包")
        self.setMinimumSize(660, 720)
        self._build_ui()

        # Best-effort grab; failure leaves the screenshot unavailable and does
        # not block opening the dialog.
        self._screenshot_bytes = self._grab_screenshot()
        self._refresh_preview()

    # --- UI construction -----------------------------------------------------

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        intro = QLabel(
            "反馈仅在本地生成诊断压缩包，不会自动上传。发送前请确认内容不含受限数据。"
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)

        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        form.setSpacing(8)

        self._category = QComboBox()
        for key, label in _CATEGORY_LABELS:
            self._category.addItem(label, userData=key)
        form.addRow("问题类别", self._category)

        self._description = QPlainTextEdit()
        self._description.setPlaceholderText(
            "描述遇到的问题、期望行为与实际行为（必填）"
        )
        self._description.setMinimumHeight(90)
        self._description.textChanged.connect(self._update_char_count)
        form.addRow("反馈描述", self._description)

        self._char_count = QLabel("0 / %d" % MAX_FEEDBACK_CHARS)
        self._char_count.setAlignment(Qt.AlignmentFlag.AlignRight)
        form.addRow("", self._char_count)

        self._repro = QPlainTextEdit()
        self._repro.setPlaceholderText("复现步骤、涉及的格式或样本情况（可选）")
        self._repro.setMinimumHeight(70)
        form.addRow("复现信息", self._repro)

        layout.addLayout(form)

        # --- Packaging options ------------------------------------------------

        options_group = QGroupBox("打包内容")
        options_layout = QVBoxLayout(options_group)
        self._chk_log = QCheckBox("包含运行日志")
        self._chk_log.setChecked(True)
        self._chk_log.toggled.connect(self._refresh_preview)
        self._chk_screenshot = QCheckBox("包含窗口截图")
        self._chk_screenshot.setChecked(True)
        self._chk_screenshot.toggled.connect(self._refresh_preview)
        options_layout.addWidget(self._chk_log)
        options_layout.addWidget(self._chk_screenshot)

        locked_raw = QCheckBox("不含原始采集数据（始终排除）")
        locked_raw.setChecked(True)
        locked_raw.setEnabled(False)
        locked_output = QCheckBox("不含本次导出产物（始终排除）")
        locked_output.setChecked(True)
        locked_output.setEnabled(False)
        options_layout.addWidget(locked_raw)
        options_layout.addWidget(locked_output)
        layout.addWidget(options_group)

        redact_group = QGroupBox("脱敏")
        redact_layout = QVBoxLayout(redact_group)
        self._chk_redact_paths = QCheckBox("屏蔽本地绝对路径")
        self._chk_redact_paths.setChecked(True)
        self._chk_redact_paths.toggled.connect(self._refresh_preview)
        self._chk_redact_names = QCheckBox("替换样本与目录名为匿名编号")
        self._chk_redact_names.setChecked(True)
        self._chk_redact_names.toggled.connect(self._refresh_preview)
        redact_layout.addWidget(self._chk_redact_paths)
        redact_layout.addWidget(self._chk_redact_names)
        layout.addWidget(redact_group)

        # --- Manifest preview -------------------------------------------------

        preview_label = QLabel("清单预览")
        layout.addWidget(preview_label)
        self._manifest_tree = QTreeWidget()
        self._manifest_tree.setColumnCount(3)
        self._manifest_tree.setHeaderLabels(["条目", "大小", "状态"])
        self._manifest_tree.setColumnWidth(0, 220)
        self._manifest_tree.setColumnWidth(1, 100)
        self._manifest_tree.setColumnWidth(2, 90)
        self._manifest_tree.setRootIsDecorated(False)
        self._manifest_tree.setMinimumHeight(210)
        layout.addWidget(self._manifest_tree)

        # --- Save path ---------------------------------------------------------

        path_row = QHBoxLayout()
        self._path_edit = QLineEdit()
        self._path_edit.setReadOnly(True)
        self._path_edit.setPlaceholderText("未选择保存位置")
        browse = QPushButton("浏览…")
        browse.clicked.connect(self._choose_save_path)
        path_row.addWidget(self._path_edit)
        path_row.addWidget(browse)
        layout.addLayout(path_row)

        self._status = QLabel("")
        self._status.setWordWrap(True)
        layout.addWidget(self._status)

        buttons = QDialogButtonBox()
        cancel = buttons.addButton(QDialogButtonBox.StandardButton.Cancel)
        cancel.setText("取消")
        cancel.clicked.connect(self.reject)
        self._export_button = buttons.addButton(
            "导出诊断包", QDialogButtonBox.ButtonRole.AcceptRole
        )
        self._export_button.setDefault(True)
        self._export_button.clicked.connect(self._export)
        layout.addWidget(buttons)

    # --- Helpers -------------------------------------------------------------

    def _current_options(self) -> FeedbackOptions:
        return FeedbackOptions(
            redact_paths=self._chk_redact_paths.isChecked(),
            redact_names=self._chk_redact_names.isChecked(),
            include_log=self._chk_log.isChecked(),
            include_screenshot=self._chk_screenshot.isChecked(),
        )

    def _current_category(self) -> str:
        key = self._category.currentData()
        return key if key in CATEGORIES else "other"

    def _ui_state(self) -> dict[str, Any]:
        state: dict[str, Any] = {}
        parent = self.parentWidget()
        if parent is not None:
            title = parent.windowTitle()
            if title:
                state["window_title"] = title
            # Optional window hook: pending input count/paths, selected
            # formats, output root, selected batch/task, etc. Its values are
            # still passed through the backend redaction. A missing or failing
            # hook keeps the plain window-title state.
            state_hook = getattr(parent, "feedback_ui_state", None)
            if callable(state_hook):
                try:
                    hook_state = state_hook()
                except Exception:
                    hook_state = None
                if isinstance(hook_state, dict):
                    state.update(hook_state)
        return state

    def _grab_screenshot(self) -> bytes | None:
        parent = self.parentWidget()
        if parent is None:
            return None
        try:
            # Prefer the window's redacted grab hook when it exists; it receives
            # the current redaction toggles. Otherwise fall back to a plain
            # widget grab. A missing hook or failed grab degrades to text-only.
            grabber = getattr(parent, "grab_feedback_pixmap", None)
            if callable(grabber):
                pixmap = grabber(
                    redact_paths=self._chk_redact_paths.isChecked(),
                    redact_names=self._chk_redact_names.isChecked(),
                )
            else:
                pixmap = parent.grab()
            if pixmap is None or pixmap.isNull():
                return None
            buffer = QBuffer()
            if not buffer.open(QBuffer.OpenModeFlag.WriteOnly):
                return None
            if not pixmap.save(buffer, "PNG"):
                return None
            return bytes(buffer.data())
        except Exception:
            return None

    def _update_char_count(self) -> None:
        count = len(self._description.toPlainText())
        self._char_count.setText(f"{count} / {MAX_FEEDBACK_CHARS}")
        self._char_count.setProperty(
            "failed", count > MAX_FEEDBACK_CHARS
        )

    def _refresh_preview(self) -> None:
        options = self._current_options()
        screenshot = (
            self._screenshot_bytes if options.include_screenshot else None
        )
        try:
            snapshot = backend.preview_snapshot(
                task_manager=self._task_manager,
                ui_state=self._ui_state(),
                screenshot_bytes=screenshot,
                options=options,
            )
            entries = backend.snapshot_manifest(snapshot)
        except FeedbackError:
            entries = []

        self._manifest_tree.clear()
        for entry in entries:
            note = entry.note or ""
            status = _STATUS_LABELS.get(entry.status, entry.status)
            label = entry.name if not note else f"{entry.name}（{note}）"
            item = QTreeWidgetItem(
                [label, _format_size(entry.size_bytes), status]
            )
            if not entry.included:
                item.setForeground(
                    0,
                    self._manifest_tree.palette().color(
                        QPalette.ColorRole.PlaceholderText
                    ),
                )
            self._manifest_tree.addTopLevelItem(item)

    def _choose_save_path(self) -> Path | None:
        directory = Path.home()
        if self._chosen_path is not None:
            directory = self._chosen_path.parent
        default_name = backend.default_feedback_filename()
        chosen, _ = QFileDialog.getSaveFileName(
            self,
            "保存诊断包",
            str(directory / default_name),
            "ZIP 压缩包 (*.zip)",
        )
        if not chosen:
            return None
        path = Path(chosen)
        if path.suffix.lower() != ".zip":
            path = path.with_suffix(".zip")
        self._chosen_path = path
        self._path_edit.setText(str(path))
        return path

    def _show_success(self, path: Path) -> None:
        self._status.setStyleSheet("color: #167A36;")
        self._status.setText(f"诊断包已导出：{path}")
        QMessageBox.information(self, "导出成功", f"诊断包已导出到：\n{path}")

    def _show_failure(self, message: str) -> None:
        self._status.setStyleSheet("color: #C40012;")
        self._status.setText(message)
        QMessageBox.warning(self, "导出失败", message)

    # --- Export ---------------------------------------------------------------

    def _export(self) -> None:
        options = self._current_options()
        # Re-grab at export time so the screenshot reflects the current window;
        # fall back to the earlier grab if this one fails.
        if options.include_screenshot:
            fresh = self._grab_screenshot()
            self._screenshot_bytes = fresh or self._screenshot_bytes

        try:
            snapshot = backend.collect_snapshot(
                task_manager=self._task_manager,
                category=self._current_category(),
                feedback_text=self._description.toPlainText(),
                repro_text=self._repro.toPlainText(),
                ui_state=self._ui_state(),
                screenshot_bytes=(
                    self._screenshot_bytes if options.include_screenshot else None
                ),
                options=options,
            )
        except FeedbackError as exc:
            self._show_failure(str(exc))
            return

        destination = self._chosen_path
        if destination is None:
            destination = self._choose_save_path()
            if destination is None:
                self._show_failure("未选择保存位置，已取消导出。")
                return

        destination = backend.resolve_unique_path(destination)
        try:
            backend.write_snapshot(snapshot, destination)
        except FeedbackError as exc:
            self._show_failure(str(exc))
            return

        self._chosen_path = destination
        self._path_edit.setText(str(destination))
        self._show_success(destination)
