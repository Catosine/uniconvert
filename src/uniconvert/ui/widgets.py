"""Reusable queue widgets for the UniConvert desktop interface.

This stage owns only presentation primitives; it deliberately does not depend
on the main window, the task manager, or any worker code:

* :class:`DropZone` — local file/directory drag-and-drop plus optional browse
  buttons/keyboard activation. Emits :attr:`DropZone.pathsDropped` with a list
  of path strings.
* :class:`TaskTableModel` — read-only snapshot model over conversion tasks.
  Columns: status, sample, stage, progress, speed, elapsed, ETA, output path,
  error summary. Display / foreground / background / tooltip / accessible
  roles are populated without creating a ``QWidget`` per row, so hundreds of
  rows stay cheap to refresh.
* :class:`StatusBadgeDelegate` / :class:`ProgressDelegate` — painting delegates
  (no per-row widgets).
* :class:`TaskTableView` — thin view wiring the delegates and elision policy.

The Qt binding is required for this module; a core-only install that lacks
PySide6 gets an :class:`ImportError` carrying the same install hint as
:mod:`uniconvert.ui.app`, rather than an opaque traceback mid-import.

Task records are read defensively: plain dataclass instances, ``dict``
mappings, and Enum-backed field values are all tolerated. Backend field names
follow the UI implementation contract; aliases are accepted for forward/
backward compatibility.
"""
from __future__ import annotations

import math
import os
from pathlib import Path
from typing import Any, Iterable, Sequence

try:
    from PySide6.QtCore import (
        QAbstractTableModel,
        QMimeData,
        QModelIndex,
        QPoint,
        Qt,
        Signal,
)
    from PySide6.QtGui import QColor, QPainter, QPen
    from PySide6.QtWidgets import (
        QFrame,
        QHBoxLayout,
        QLabel,
        QPushButton,
        QStyledItemDelegate,
        QTableView,
        QVBoxLayout,
        QWidget,
    )
except ImportError as exc:  # pragma: no cover - exercised without the ui extra
    raise ImportError(
        "UniConvert 界面依赖 PySide6 Essentials，当前环境未安装。\n"
        "安装界面组件：pip install 'uniconvert[ui]'\n"
        "或直接安装：pip install 'PySide6-Essentials>=6.8,<7'"
    ) from exc

from . import theme

__all__ = [
    "DropZone",
    "TaskTableModel",
    "StatusBadgeDelegate",
    "ProgressDelegate",
    "TaskTableView",
]

# --- Column schema -----------------------------------------------------------

_COL_STATUS = 0
_COL_SAMPLE = 1
_COL_STAGE = 2
_COL_PROGRESS = 3
_COL_SPEED = 4
_COL_ELAPSED = 5
_COL_ETA = 6
_COL_OUTPUT = 7
_COL_ERROR = 8

_COLUMNS: list[tuple[str, str]] = [
    ("status", "状态"),
    ("sample", "样本"),
    ("stage", "阶段"),
    ("progress", "进度"),
    ("speed", "速度"),
    ("elapsed", "耗时"),
    ("eta", "ETA"),
    ("output", "输出位置"),
    ("error", "错误摘要"),
]

# Custom roles shared between model and delegates.
RoleFraction = Qt.ItemDataRole.UserRole + 1
RoleIndeterminate = Qt.ItemDataRole.UserRole + 2
RoleStatus = Qt.ItemDataRole.UserRole + 3
RoleFullPath = Qt.ItemDataRole.UserRole + 4

# Human labels for the TaskStatus vocabulary. Color pairs come from
# :mod:`theme`; the label is always rendered alongside the color (never color
# alone), per the accessibility rule in the design spec.
_STATUS_LABELS: dict[str, str] = {
    "queued": "排队",
    "reading": "读取中",
    "converting": "转换中",
    "writing": "写出中",
    "running": "运行中",
    "succeeded": "成功",
    "success": "成功",
    "failed": "失败",
    "cancelled": "已取消",
    "canceled": "已取消",
    "skipped": "跳过",
}

# Terminal lifecycle states: the run has ended, so no rate / ETA estimate is
# shown and the phase column carries a terminal copy instead of the last
# in-flight phase. Unknown/queued/active states keep their pending placeholders.
_TERMINAL_STATUSES: frozenset[str] = frozenset(
    {"succeeded", "success", "failed", "cancelled", "canceled", "skipped"}
)
_TERMINAL_STAGE_COPY: dict[str, str] = {
    "succeeded": "已完成",
    "success": "已完成",
    "failed": "失败",
    "cancelled": "已取消",
    "canceled": "已取消",
    "skipped": "已跳过",
}

# Candidate backend field names, tried in order. The contract names are first;
# aliases absorb small renames on either side of the UI/backend split.
_FIELD_ALIASES: dict[str, tuple[str, ...]] = {
    "id": ("id", "task_id", "uuid"),
    "status": ("status", "state"),
    "input": ("input_path", "source", "input", "path", "source_path"),
    "stage": ("phase_detail", "stage", "phase", "message", "activity"),
    "current": ("progress_current", "current", "processed", "scans_done"),
    "total": ("progress_total", "total", "scan_count", "expected", "count"),
    "speed": ("speed", "rate"),
    "elapsed": ("elapsed_seconds", "elapsed", "elapsed_sec", "duration"),
    "eta": ("eta_seconds", "eta", "eta_sec", "remaining_seconds"),
    "output": ("result_path", "output_path", "output", "result"),
    "error": ("error", "error_summary", "error_message", "exception", "detail"),
    "stalled": ("stalled", "is_stalled"),
    "format": ("output_format", "format", "format_name"),
}

_UNKNOWN_DASH = "—"
_SPEED_PENDING = "计算中…"
_ETA_PENDING = "估算中…"
_PROGRESS_PENDING = "—/计算中"


# --- Defensive record access -------------------------------------------------


def _unpack(value: Any) -> Any:
    """Return an Enum's ``.value`` read-only; pass through plain values.

    Enum detection runs **before** the primitive isinstance check: a
    ``(str, Enum)`` member is also a ``str`` subclass, so matching ``str``
    first would return the raw enum and render its repr instead of its value.
    """
    if value is None:
        return None
    enum_value = getattr(value, "value", None)
    if enum_value is not None and not isinstance(enum_value, type(value)):
        return enum_value
    if isinstance(value, (str, bytes, int, float, bool, os.PathLike)):
        return value
    return value


def _field(task: Any, key: str, default: Any = None) -> Any:
    """Read a field from a dataclass-like object or a ``dict`` snapshot.

    Aliases are tried in order; an explicit ``None`` on an earlier alias
    (e.g. ``result_path`` before the run finishes) does not shadow a later,
    populated alias such as ``output_path``.
    """
    names = _FIELD_ALIASES[key]
    if isinstance(task, dict):
        for name in names:
            if name in task:
                value = _unpack(task[name])
                if value is not None:
                    return value
        return default
    for name in names:
        if hasattr(task, name):
            value = _unpack(getattr(task, name))
            if value is not None:
                return value
    return default


def _as_number(value: Any) -> float | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        number = float(value)
        return number if math.isfinite(number) else None
    try:
        number = float(str(value).strip())
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _as_int(value: Any) -> int | None:
    number = _as_number(value)
    return None if number is None else int(number)


def _as_str(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, os.PathLike):
        return str(value)
    text = str(value).strip()
    return text


def _normalize_status(status: Any) -> str:
    text = _as_str(status).lower()
    return text or "unknown"


def _status_label(status: str, stalled: bool) -> str:
    label = _STATUS_LABELS.get(status, status or "未知")
    if stalled:
        label = f"{label} · 无响应"
    return label


def _format_duration(seconds: Any) -> str:
    number = _as_number(seconds)
    if number is None:
        return _UNKNOWN_DASH
    if number < 60:
        return f"{number:.1f}s"
    total = int(round(number))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def _format_speed(speed: Any) -> str:
    number = _as_number(speed)
    if number is None:
        return _SPEED_PENDING
    return f"{number:.1f} 条/秒"


def _format_path_display(path: Any) -> str:
    text = _as_str(path)
    if not text:
        return _UNKNOWN_DASH
    name = Path(text).name
    return name or text


def _short_error(message: str, limit: int = 80) -> str:
    if not message:
        return _UNKNOWN_DASH
    first_line = message.splitlines()[0].strip()
    if len(first_line) <= limit:
        return first_line
    return first_line[: limit - 1] + "…"


# --- Task table model --------------------------------------------------------


class TaskTableModel(QAbstractTableModel):
    """Read-only snapshot model over conversion tasks.

    The manager/worker side hands in immutable snapshots (or plain mappings);
    the model stores its own shallow copy so external mutation cannot corrupt
    a rendered row. :meth:`set_tasks` resets the model; :meth:`refresh`
    re-emits ``dataChanged`` over the existing rows after the same records are
    updated in place.
    """

    def __init__(self, tasks: Iterable[Any] | None = None, parent: QWidget | None = None):
        super().__init__(parent)
        self._tasks: list[Any] = []
        if tasks:
            self.set_tasks(tasks)

    # -- Snapshot API ---------------------------------------------------------

    def set_tasks(self, tasks: Sequence[Any]) -> None:
        """Replace the whole task list with a fresh snapshot."""
        self.beginResetModel()
        self._tasks = list(tasks)
        self.endResetModel()

    def tasks(self) -> list[Any]:
        """Return the stored snapshot (a shallow copy of the list)."""
        return list(self._tasks)

    def task_at(self, row: int) -> Any | None:
        """Return the record at *row*, or ``None`` when out of range."""
        if 0 <= row < len(self._tasks):
            return self._tasks[row]
        return None

    def refresh(self) -> None:
        """Re-publish the current snapshot (data may have been updated).

        Emits a single ``dataChanged`` span for all populated rows; an empty
        model is a no-op.
        """
        if not self._tasks:
            return
        top_left = self.index(0, 0)
        bottom_right = self.index(len(self._tasks) - 1, self.columnCount() - 1)
        self.dataChanged.emit(top_left, bottom_right)

    # -- Model protocol -------------------------------------------------------

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._tasks)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(_COLUMNS)

    def headerData(
        self,
        section: int,
        orientation: Qt.Orientation,
        role: int = Qt.ItemDataRole.DisplayRole,
    ) -> Any:
        if orientation != Qt.Orientation.Horizontal:
            return None
        if role == Qt.ItemDataRole.DisplayRole and 0 <= section < len(_COLUMNS):
            return _COLUMNS[section][1]
        return None

    def _record(self, index: QModelIndex) -> Any:
        return self._tasks[index.row()]

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid() or not (0 <= index.row() < len(self._tasks)):
            return None
        task = self._record(index)
        column = index.column()

        status = _normalize_status(_field(task, "status"))
        stalled = bool(_field(task, "stalled", False))
        fg, bg = theme.status_colors("skipped" if stalled else status)

        text = self._display_text(task, column, status)
        tooltip = self._tooltip(task, column, status, stalled)

        if role == Qt.ItemDataRole.DisplayRole:
            return text
        if role == Qt.ItemDataRole.ForegroundRole:
            return QColor(self._foreground(column, status, fg))
        if role == Qt.ItemDataRole.BackgroundRole:
            return QColor(self._background(column, status, bg))
        if role == Qt.ItemDataRole.ToolTipRole:
            return tooltip or None
        if role == Qt.ItemDataRole.AccessibleTextRole:
            return self._accessible_text(task, status, stalled)
        if role == RoleStatus:
            return status
        if role == RoleFullPath:
            return self._full_path(column, task)
        if role in (RoleFraction, RoleIndeterminate):
            if column != _COL_PROGRESS:
                return None
            fraction, indeterminate = self._progress(task)
            return fraction if role == RoleFraction else indeterminate
        return None

    # -- Per-column derivation ------------------------------------------------

    def _stage_text(self, task: Any, status: str) -> str:
        """Phase column: terminal copy for finished tasks, otherwise phase."""
        if status in _TERMINAL_STATUSES:
            return _TERMINAL_STAGE_COPY.get(status, _UNKNOWN_DASH)
        text = _as_str(_field(task, "stage"))
        return text or _UNKNOWN_DASH

    def _display_text(self, task: Any, column: int, status: str) -> str:
        if column == _COL_STATUS:
            return _status_label(status, bool(_field(task, "stalled", False)))
        if column == _COL_SAMPLE:
            return _format_path_display(_field(task, "input"))
        if column == _COL_STAGE:
            return self._stage_text(task, status)
        if column == _COL_PROGRESS:
            return self._progress_text(task)
        if column == _COL_SPEED:
            if status in _TERMINAL_STATUSES:
                return _UNKNOWN_DASH
            return _format_speed(_field(task, "speed"))
        if column == _COL_ELAPSED:
            return _format_duration(_field(task, "elapsed"))
        if column == _COL_ETA:
            if status in _TERMINAL_STATUSES:
                return _UNKNOWN_DASH
            number = _as_number(_field(task, "eta"))
            return _ETA_PENDING if number is None else _format_duration(number)
        if column == _COL_OUTPUT:
            return _format_path_display(_field(task, "output"))
        if column == _COL_ERROR:
            return _short_error(_as_str(_field(task, "error")))
        return ""

    def _progress(self, task: Any) -> tuple[float | None, bool]:
        current = _as_int(_field(task, "current"))
        total = _as_int(_field(task, "total"))
        if total is None or total <= 0:
            return None, True
        current = max(0, current or 0)
        fraction = min(1.0, current / total)
        return fraction, False

    def _progress_text(self, task: Any) -> str:
        current = _as_int(_field(task, "current"))
        total = _as_int(_field(task, "total"))
        if total is None or total <= 0:
            return _PROGRESS_PENDING
        return f"{current or 0}/{total}"

    def _full_path(self, column: int, task: Any) -> str:
        if column == _COL_SAMPLE:
            return _as_str(_field(task, "input"))
        if column == _COL_OUTPUT:
            return _as_str(_field(task, "output"))
        return ""

    def _tooltip(self, task: Any, column: int, status: str, stalled: bool) -> str:
        if column == _COL_SAMPLE:
            return self._full_path(column, task) or None
        if column == _COL_OUTPUT:
            path = self._full_path(column, task)
            fmt = _as_str(_field(task, "format"))
            if path:
                return f"{path}（{fmt}）" if fmt else path
            return None
        if column == _COL_ERROR:
            message = _as_str(_field(task, "error"))
            return message or None
        if column == _COL_STATUS:
            label = _status_label(status, stalled)
            if stalled:
                return f"{label}：连续一段时间无心跳，可继续等待、取消该样本或查看日志。"
            return label
        if column == _COL_PROGRESS:
            phase = self._stage_text(task, status)
            return None if phase == _UNKNOWN_DASH else phase
        return None

    def _foreground(self, column: int, status: str, status_fg: str) -> str:
        if column == _COL_STATUS:
            return status_fg
        if column in (_COL_SPEED, _COL_ELAPSED, _COL_ETA, _COL_OUTPUT):
            return theme.TEXT_SECONDARY
        if status == "failed" and column == _COL_ERROR:
            return theme.status_colors("failed")[0]
        return theme.TEXT_PRIMARY

    def _background(self, column: int, status: str, status_bg: str) -> str | None:
        # The badge cell always carries the status tint. Failed / skipped rows
        # get a very light tint across the row as an auxiliary cue; text color
        # stays primary/secondary so no information rides on background alone.
        if column == _COL_STATUS:
            return status_bg
        if status in ("failed", "skipped"):
            return status_bg
        return None

    def _accessible_text(self, task: Any, status: str, stalled: bool) -> str:
        parts = [f"状态：{_status_label(status, stalled)}"]
        sample = self._full_path(_COL_SAMPLE, task)
        if sample:
            parts.append(f"样本：{sample}")
        phase = self._stage_text(task, status)
        if phase and phase != _UNKNOWN_DASH:
            parts.append(f"阶段：{phase}")
        parts.append(f"进度：{self._progress_text(task)}")
        error = _as_str(_field(task, "error"))
        if error:
            parts.append(f"错误：{error}")
        return "；".join(parts)


# --- Delegates (painters only; no per-row QWidget) ---------------------------


class StatusBadgeDelegate(QStyledItemDelegate):
    """Paint a rounded tinted badge: dot + label, color plus text."""

    def paint(
        self,
        painter: QPainter,
        option: Any,
        index: QModelIndex,
    ) -> None:
        self.initStyleOption(option, index)
        status = _as_str(index.data(RoleStatus)) or "unknown"
        stalled = "无响应" in _as_str(index.data(Qt.ItemDataRole.DisplayRole))
        fg, bg = theme.status_colors("skipped" if stalled else status)

        rect = option.rect.adjusted(6, 5, -6, -5)
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)

        badge = painter
        badge.setPen(Qt.PenStyle.NoPen)
        badge.setBrush(QColor(bg))
        badge.drawRoundedRect(rect, theme.RADIUS_CONTROL, theme.RADIUS_CONTROL)

        # Status dot: color reinforces the label but never replaces it.
        dot_radius = 4
        dot_x = rect.left() + 10
        dot_y = rect.center().y()
        badge.setBrush(QColor(fg))
        badge.drawEllipse(QPoint(dot_x, dot_y), dot_radius, dot_radius)

        badge.setPen(QColor(fg))
        font = option.font
        badge.setFont(font)
        text = _as_str(index.data(Qt.ItemDataRole.DisplayRole))
        text_rect = rect.adjusted(22, 0, -8, 0)
        badge.drawText(
            text_rect,
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            text,
        )
        painter.restore()

    def sizeHint(self, option: Any, index: QModelIndex) -> Any:
        hint = super().sizeHint(option, index)
        hint.setHeight(max(hint.height(), 26))
        return hint


class ProgressDelegate(QStyledItemDelegate):
    """Paint a mini progress bar: determinate when total is known, otherwise an
    indeterminate inset track with the pending label. No fake percentage."""

    BAR_INSET_X = 8
    BAR_HEIGHT = 8

    def paint(
        self,
        painter: QPainter,
        option: Any,
        index: QModelIndex,
    ) -> None:
        self.initStyleOption(option, index)
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)

        rect = option.rect
        label = _as_str(index.data(Qt.ItemDataRole.DisplayRole))
        label_w = option.fontMetrics.horizontalAdvance(label) + 4
        label_rect = rect.adjusted(rect.width() - label_w - 8, 0, -8, 0)
        track = rect.adjusted(
            self.BAR_INSET_X,
            (rect.height() - self.BAR_HEIGHT) // 2,
            -(label_w + self.BAR_INSET_X + 8),
            -(rect.height() - self.BAR_HEIGHT) // 2,
        )

        indeterminate = bool(index.data(RoleIndeterminate))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(theme.SURFACE_INSET))
        painter.drawRoundedRect(track, theme.RADIUS_CONTROL, theme.RADIUS_CONTROL)

        if not indeterminate:
            fraction = index.data(RoleFraction)
            if isinstance(fraction, (int, float)):
                fraction = float(fraction)
                fill_width = int(round(track.width() * max(0.0, min(1.0, fraction))))
                if fill_width > 0:
                    fill = track.adjusted(0, 0, -(track.width() - fill_width), 0)
                    painter.setBrush(QColor(theme.ACCENT_FILL))
                    painter.drawRoundedRect(fill, theme.RADIUS_CONTROL, theme.RADIUS_CONTROL)

        painter.setPen(QColor(theme.TEXT_SECONDARY))
        painter.drawText(
            label_rect,
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
            label,
        )
        painter.restore()

    def sizeHint(self, option: Any, index: QModelIndex) -> Any:
        hint = super().sizeHint(option, index)
        hint.setHeight(max(hint.height(), 26))
        return hint


class TaskTableView(QTableView):
    """View wiring delegates, row density and path elision.

    No per-row widgets are created; operations (retry/cancel/open) belong to the
    main window stage and are not required here.
    """

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setAlternatingRowColors(False)
        self.setSelectionBehavior(QTableView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QTableView.SelectionMode.SingleSelection)
        self.setWordWrap(False)
        self.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.verticalHeader().setDefaultSectionSize(32)
        self.verticalHeader().setVisible(False)
        self.horizontalHeader().setStretchLastSection(True)

        self._badge_delegate = StatusBadgeDelegate(self)
        self._progress_delegate = ProgressDelegate(self)
        self.setItemDelegateForColumn(_COL_STATUS, self._badge_delegate)
        self.setItemDelegateForColumn(_COL_PROGRESS, self._progress_delegate)

        header = self.horizontalHeader()
        header.setSectionResizeMode(_COL_SAMPLE, header.ResizeMode.Stretch)
        header.setSectionResizeMode(_COL_OUTPUT, header.ResizeMode.Stretch)
        for column in (_COL_STAGE, _COL_ERROR):
            header.setSectionResizeMode(column, header.ResizeMode.Stretch)

    def setModel(self, model: TaskTableModel) -> None:  # type: ignore[override]
        super().setModel(model)


# --- Drop zone ---------------------------------------------------------------


class DropZone(QFrame):
    """Drag-and-drop receiver for local files and directories.

    Signals:
        pathsDropped: emitted with the accepted local paths as ``list[str]``.
        browseRequested: the primary "add samples" button / Enter/Space.
        folderBrowseRequested: the secondary "choose folder" button.

    Only local URLs are accepted; remote/URL payloads are ignored. Layout and
    text follow the empty-state spec; validation of a dropped acquisition
    belongs to the queue stage, not this widget.
    """

    pathsDropped = Signal(list)
    browseRequested = Signal()
    folderBrowseRequested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setMinimumHeight(180)
        self._drag_active = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(12)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self._title = QLabel("添加要转换的采集样本", self)
        self._title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._title.setStyleSheet(f"color: {theme.TEXT_PRIMARY}; font-weight: 600;")

        self._hint = QLabel(
            "拖拽 .d 目录或原始文件到此处，或从文件夹选择。"
            "支持 ChemStation 与 MassHunter 采集、色谱通道文件。",
            self,
        )
        self._hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._hint.setWordWrap(True)
        self._hint.setStyleSheet(f"color: {theme.TEXT_TERTIARY}; font-size: 12px;")

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        buttons.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._add_button = QPushButton("添加样本", self)
        self._add_button.setProperty("primary", "true")
        self._add_button.clicked.connect(self.browseRequested.emit)
        self._folder_button = QPushButton("选择文件夹", self)
        self._folder_button.clicked.connect(self.folderBrowseRequested.emit)
        buttons.addWidget(self._add_button)
        buttons.addWidget(self._folder_button)

        layout.addWidget(self._title)
        layout.addWidget(self._hint)
        layout.addLayout(buttons)

        self.setAccessibleName("样本拖放区")
        self.setAccessibleDescription("拖入采集文件或目录，或使用按钮浏览选择")

    # -- Public helpers ---------------------------------------------------------

    def set_hint(self, text: str) -> None:
        self._hint.setText(text)

    def add_button(self) -> QPushButton:
        return self._add_button

    def folder_button(self) -> QPushButton:
        return self._folder_button

    # -- Drag-and-drop ---------------------------------------------------------

    def _local_paths(self, mime: QMimeData) -> list[str]:
        if not mime.hasUrls():
            return []
        paths: list[str] = []
        seen: set[str] = set()
        for url in mime.urls():
            if not url.isLocalFile():
                continue
            path = os.path.normpath(url.toLocalFile())
            if path and path not in seen:
                seen.add(path)
                paths.append(path)
        return paths

    def dragEnterEvent(self, event: Any) -> None:
        if self._local_paths(event.mimeData()):
            event.acceptProposedAction()
            self._set_drag_active(True)
        else:
            self._set_drag_active(False)
            event.ignore()

    def dragMoveEvent(self, event: Any) -> None:
        if self._local_paths(event.mimeData()):
            event.acceptProposedAction()
            self._set_drag_active(True)
        else:
            self._set_drag_active(False)
            event.ignore()

    def dragLeaveEvent(self, event: Any) -> None:
        self._set_drag_active(False)
        super().dragLeaveEvent(event)

    def dropEvent(self, event: Any) -> None:
        paths = self._local_paths(event.mimeData())
        self._set_drag_active(False)
        if paths:
            event.acceptProposedAction()
            self.pathsDropped.emit(paths)
        else:
            event.ignore()

    def _set_drag_active(self, active: bool) -> None:
        if active == self._drag_active:
            return
        self._drag_active = active
        self.update()

    # -- Keyboard activation ----------------------------------------------------

    def keyPressEvent(self, event: Any) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            event.accept()
            self.browseRequested.emit()
            return
        super().keyPressEvent(event)

    # -- Painting ---------------------------------------------------------------

    def paintEvent(self, event: Any) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        rect = self.rect().adjusted(1, 1, -1, -1)

        painter.fillRect(rect, QColor(theme.SURFACE_CARD))

        if self._drag_active:
            painter.fillRect(rect, QColor(0, 102, 214, 15))  # ~6% accent wash

        pen = QPen(QColor(theme.BORDER_STRONG))
        pen.setStyle(Qt.PenStyle.DashLine)
        pen.setWidth(1)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(rect, theme.RADIUS_CARD, theme.RADIUS_CARD)

        if self._drag_active:
            active_pen = QPen(QColor(theme.BORDER_FOCUS))
            active_pen.setWidth(2)
            painter.setPen(active_pen)
            painter.drawRoundedRect(rect.adjusted(1, 1, -1, -1),
                                    theme.RADIUS_CARD, theme.RADIUS_CARD)
        painter.end()
