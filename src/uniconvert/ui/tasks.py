"""Qt-independent task queue, scheduler and watchdog for the UniConvert UI.

This module deliberately imports no Qt binding. It owns the task state machine, a
:class:`~concurrent.futures.ThreadPoolExecutor` worker pool, a heartbeat/watchdog
monitor thread, rate / ETA derivation, immutable snapshot events, persistent
rotating logs and graceful shutdown. The actual conversion is delegated to the
UI worker adapter (:mod:`uniconvert.ui.worker`), which is imported lazily inside a
worker thread so a core-only install stays cheap.

Public task contract:

* ``TaskStatus``: queued / reading / converting / writing / succeeded / failed /
  cancelled / skipped.
* ``ConversionTask`` snapshot fields: ``id, input_path, output_path,
  output_format, status, progress_current, progress_total, phase_detail,
  spectra_written, chromatograms_written, elapsed_seconds, speed, eta_seconds,
  error, result_path, created_at, started_at, finished_at, heartbeat_at,
  stalled`` (plus additive options / error-kind fields).
* ``TaskManager(on_event=None, max_workers=2, state_dir=None,
  heartbeat_interval=1.0, stall_after=15.0)``; methods ``add / start / cancel /
  retry / remove / clear_finished / tasks / log_path / shutdown``.
* Events are immutable snapshots delivered from worker / monitor threads; the
  frontend marshals them onto the Qt thread. Progress percent / ETA are only
  exposed when a trustworthy total exists; otherwise they stay ``None``. Slow but
  alive jobs are never auto-killed.

Only metadata, counts, phase labels and error text are logged. Spectrum /
chromatogram array values and raw bytes are never passed to the logger.
"""
from __future__ import annotations

import copy
import logging
import logging.handlers
import os
import re
import sys
import threading
import time
import uuid
from concurrent.futures import Future, ThreadPoolExecutor, wait
from dataclasses import dataclass, replace
from enum import Enum
from pathlib import Path
from typing import Any, Callable

__all__ = [
    "TaskStatus",
    "ConversionTask",
    "TaskManager",
    "ERROR_KINDS",
    "classify_error",
]

# --- Status vocabulary -------------------------------------------------------


class TaskStatus(str, Enum):
    """Lifecycle states for a queued conversion task."""

    QUEUED = "queued"
    READING = "reading"
    CONVERTING = "converting"
    WRITING = "writing"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"
    SKIPPED = "skipped"


RUNNING_STATUSES = frozenset(
    {TaskStatus.READING, TaskStatus.CONVERTING, TaskStatus.WRITING}
)
TERMINAL_STATUSES = frozenset(
    {
        TaskStatus.SUCCEEDED,
        TaskStatus.FAILED,
        TaskStatus.CANCELLED,
        TaskStatus.SKIPPED,
    }
)
# States from which a retry is allowed.
RETRYABLE_STATUSES = frozenset({TaskStatus.FAILED, TaskStatus.CANCELLED})


class BatchStatus(str, Enum):
    """Aggregate lifecycle for a multi-format batch of subtasks.

    ``partial`` means at least one subtask succeeded while at least one other
    failed or cancelled; it must never be reported as ``succeeded``.
    """

    EMPTY = "empty"
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    PARTIAL = "partial"
    FAILED = "failed"
    CANCELLED = "cancelled"
    SKIPPED = "skipped"

# Error DTO vocabulary (audit §12.2): unsupported / format / dependency / exists /
# missing / timeout / cancelled / unexpected.
ERROR_KINDS: tuple[str, ...] = (
    "unsupported",
    "format",
    "dependency",
    "exists",
    "missing",
    "timeout",
    "cancelled",
    "unexpected",
)

# Format id -> default output suffix. This is a naming hint only; the worker
# adapter re-validates and resolves the final path against the writer registry.
_FORMAT_SUFFIX: dict[str, str] = {
    "mzml": ".mzml",
    "ms1": ".ms1",
    "ms2": ".ms2",
    "mgf": ".mgf",
    "msp": ".msp",
    "csv": ".csv",
    "abf": ".abf",
}

# Canonical display-case directory names used under ``by_format`` layout.
# File suffixes stay lowercase; only the format subdirectory uses this case.
_FORMAT_DIR: dict[str, str] = {
    "mzml": "mzML",
    "ms1": "MS1",
    "ms2": "MS2",
    "mgf": "MGF",
    "msp": "MSP",
    "csv": "CSV",
    "abf": "ABF",
}


def _core_format_ids() -> frozenset[str]:
    """Canonical output format ids from the core registry, if importable."""
    try:
        from ..convert import available_formats

        return frozenset(available_formats())
    except Exception:  # pragma: no cover - core unavailable; fall back to table
        return frozenset(_FORMAT_SUFFIX)

_PHASE_TO_STATUS: dict[str, TaskStatus] = {
    "opening": TaskStatus.READING,
    "reading": TaskStatus.READING,
    "read": TaskStatus.READING,
    "metadata": TaskStatus.READING,
    "convert": TaskStatus.CONVERTING,
    "converting": TaskStatus.CONVERTING,
    "streaming": TaskStatus.CONVERTING,
    "writing": TaskStatus.WRITING,
    "write": TaskStatus.WRITING,
}


# --- Error classification ---------------------------------------------------


def _core_exceptions() -> Any:
    """Return the core exception module, or ``None`` if unavailable."""
    try:
        from .. import exceptions as core_exc
    except Exception:  # pragma: no cover - core import failure is non-fatal here
        return None
    return core_exc


def classify_error(exc: BaseException) -> tuple[str, str]:
    """Map an exception to ``(error_kind, readable_message)``.

    The message carries the exception class name and its text only; no array
    data, traceback frames or raw bytes are included. Unknown failures fall back
    to ``unexpected`` rather than being swallowed.
    """
    core = _core_exceptions()

    def _cls(name: str) -> Any:
        return getattr(core, name, None) if core is not None else None

    cancelled_cls = _cls("OperationCancelledError")
    unsupported_cls = _cls("UnsupportedFormatError")
    dependency_cls = _cls("DependencyError")
    format_cls = _cls("FormatError")
    base_cls = _cls("UniConvertError")

    if cancelled_cls is not None and isinstance(exc, cancelled_cls):
        kind = "cancelled"
    elif isinstance(exc, FileExistsError):
        kind = "exists"
    elif isinstance(exc, (FileNotFoundError, NotADirectoryError)):
        kind = "missing"
    elif isinstance(exc, TimeoutError):
        kind = "timeout"
    elif unsupported_cls is not None and isinstance(exc, unsupported_cls):
        kind = "unsupported"
    elif dependency_cls is not None and isinstance(exc, dependency_cls):
        kind = "dependency"
    elif format_cls is not None and isinstance(exc, format_cls):
        kind = "format"
    elif base_cls is not None and isinstance(exc, base_cls):
        kind = "unexpected"
    elif isinstance(exc, OSError):
        kind = "missing"
    else:
        kind = "unexpected"

    message = f"{type(exc).__name__}: {exc}".strip(": ").strip()
    if not message:
        message = f"{type(exc).__name__}"
    return kind, message


# --- Immutable snapshot ------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ConversionTask:
    """Immutable snapshot of a conversion task.

    The manager keeps one current snapshot per task and emits a fresh
    :func:`dataclasses.replace` copy on every change, so event consumers never
    observe mutable internal state.
    """

    id: str
    input_path: Path
    output_path: Path | None
    output_format: str | None
    status: TaskStatus
    progress_current: int = 0
    progress_total: int | None = None
    phase_detail: str = ""
    spectra_written: int = 0
    chromatograms_written: int = 0
    elapsed_seconds: float | None = None
    speed: float | None = None
    eta_seconds: float | None = None
    error: str | None = None
    error_kind: str | None = None
    result_path: Path | None = None
    stalled: bool = False
    created_at: float = 0.0
    started_at: float | None = None
    finished_at: float | None = None
    heartbeat_at: float | None = None
    reader_options: dict[str, Any] | None = None
    writer_options: dict[str, Any] | None = None
    batch_id: str | None = None
    sample_key: str = ""
    conflict: bool = False

    def __post_init__(self) -> None:
        # Nested dicts/lists are deep-copied so an immutable snapshot never
        # shares a mutable reference with the caller's options.
        object.__setattr__(self, "reader_options", copy.deepcopy(self.reader_options))
        object.__setattr__(self, "writer_options", copy.deepcopy(self.writer_options))


@dataclass(slots=True)
class _Record:
    """Mutable internal bookkeeping for one task."""

    snapshot: ConversionTask
    cancel_event: threading.Event
    future: Future | None = None
    last_activity_at: float | None = None
    retry_count: int = 0
    # Monotonic epoch for this task. Every retry bumps it; callbacks and
    # finalizers captured by an older attempt are dropped once they no longer
    # match the current generation, so a stale future cannot interleave with a
    # fresh attempt on the same id.
    generation: int = 0
    batch_id: str | None = None
    sample_key: str = ""
    conflict: bool = False


@dataclass(frozen=True, slots=True)
class BatchSummary:
    """Immutable snapshot of a multi-format batch.

    ``status`` is derived from the member subtasks; a mixed result is
    ``partial`` and is never reported as ``succeeded``.
    """

    id: str
    batch_id: str
    output_dir: Path
    layout: str
    overwrite: bool
    formats: tuple[str, ...]
    task_ids: tuple[str, ...]
    input_count: int
    subtask_count: int
    counts: dict[str, int]
    progress_current: int
    progress_total: int | None
    status: BatchStatus
    succeeded: int
    failed: int
    cancelled: int
    skipped: int
    result_paths: tuple[Path, ...]
    created_at: float
    started_at: float | None = None
    finished_at: float | None = None
    reader_options: dict[str, Any] | None = None
    writer_options: dict[str, Any] | None = None


@dataclass(slots=True)
class _BatchRecord:
    """Mutable internal bookkeeping for one batch."""

    batch_id: str
    output_dir: Path
    layout: str
    overwrite: bool
    formats: tuple[str, ...]
    task_ids: list[str]
    created_at: float
    reader_options: dict[str, Any] | None = None
    writer_options: dict[str, Any] | None = None


# --- State directory / logging ---------------------------------------------


def _default_state_dir() -> Path:
    """User-local state directory.

    Precedence: ``UNICONVERT_UI_STATE_DIR`` (this stage's override), then
    ``UNICONVERT_STATE_DIR`` (shared with the worker adapter), then the
    platform convention: ``%APPDATA%/uniconvert`` on Windows,
    ``~/Library/Application Support/uniconvert`` on macOS, and
    ``$XDG_CONFIG_HOME/uniconvert`` (``~/.config/uniconvert``) elsewhere.
    """
    env = (
        os.environ.get("UNICONVERT_UI_STATE_DIR")
        or os.environ.get("UNICONVERT_STATE_DIR")
    )
    if env:
        return Path(env).expanduser()
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA") or (Path.home() / "AppData" / "Roaming"))
        return base / "uniconvert"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "uniconvert"
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg).expanduser() if xdg else Path.home() / ".config"
    return base / "uniconvert"


def _make_rotating_handler(log_path: Path) -> logging.Handler:
    """Create a rotating file handler owned by a single TaskManager instance."""
    handler = logging.handlers.RotatingFileHandler(
        log_path, maxBytes=1_048_576, backupCount=5, encoding="utf-8"
    )
    handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)s [%(name)s] %(message)s")
    )
    return handler


# --- Manager -----------------------------------------------------------------


class TaskManager:
    """Thread-safe, Qt-independent conversion task queue.

    Parameters mirror the UI backend contract:

    * ``on_event`` — called with an immutable :class:`ConversionTask` snapshot
      from worker / monitor threads. Exceptions in the callback are logged and
      never propagate into a worker thread.
    * ``max_workers`` — worker pool size (default 2).
    * ``state_dir`` — override for the persistent log / state directory; falls
      back to ``UNICONVERT_UI_STATE_DIR`` then the platform user state dir.
    * ``heartbeat_interval`` — monitor tick seconds (default 1.0).
    * ``stall_after`` — seconds without activity before the stalled warning is
      set (default 15.0). The job is not killed.
    """

    def __init__(
        self,
        on_event: Callable[[ConversionTask], None] | None = None,
        max_workers: int = 2,
        state_dir: str | os.PathLike[str] | None = None,
        heartbeat_interval: float = 1.0,
        stall_after: float = 15.0,
    ) -> None:
        self._on_event = on_event
        self._max_workers = max(1, int(max_workers))
        self._heartbeat_interval = max(0.1, float(heartbeat_interval))
        self._stall_after = max(0.0, float(stall_after))

        self._lock = threading.RLock()
        self._records: dict[str, _Record] = {}
        self._batches: dict[str, _BatchRecord] = {}
        self._executor: ThreadPoolExecutor | None = None
        self._monitor: threading.Thread | None = None
        self._stop = threading.Event()
        self._started = False
        self._handlers: list[logging.Handler] = []

        self._state_dir = (
            Path(state_dir).expanduser() if state_dir is not None else _default_state_dir()
        )
        self._state_dir.mkdir(parents=True, exist_ok=True)
        self._log_path = self._state_dir / "uniconvert-ui.log"

        # Per-instance routing: a dedicated child logger owns this instance's
        # rotating handler. Records from this manager go only to its own file;
        # they still propagate up the logger hierarchy (propagate left True) so
        # the host app and pytest caplog keep seeing them. The shared parent
        # ``uniconvert.ui.tasks`` and core ``uniconvert`` loggers carry no
        # per-instance file handler, so a second live manager cannot fan this
        # instance's records into its state directory.
        self._instance_id = uuid.uuid4().hex[:8]
        self._logger = logging.getLogger(
            f"uniconvert.ui.tasks.{self._instance_id}"
        )
        self._logger.setLevel(logging.INFO)
        self._logger.propagate = True
        handler = _make_rotating_handler(self._log_path)
        self._logger.addHandler(handler)
        self._handlers.append(handler)

    # -- public API ---------------------------------------------------------

    def add(
        self,
        inputs: list[str | os.PathLike[str]],
        output_dir: str | os.PathLike[str],
        output_format: str | None = None,
        writer_options: dict[str, Any] | None = None,
        reader_options: dict[str, Any] | None = None,
    ) -> list[ConversionTask]:
        """Create queued tasks for ``inputs`` and return their snapshots."""
        out_dir = Path(output_dir)
        now = time.time()
        base_reader_opts = dict(reader_options) if reader_options else None
        base_writer_opts = dict(writer_options) if writer_options else None
        suffix = _FORMAT_SUFFIX.get(output_format.lower()) if output_format else None

        snapshots: list[ConversionTask] = []
        with self._lock:
            for raw in inputs:
                input_path = Path(raw)
                task_id = uuid.uuid4().hex[:12]
                output_hint = out_dir / input_path.stem
                if suffix:
                    output_hint = output_hint.with_suffix(suffix)
                snapshot = ConversionTask(
                    id=task_id,
                    input_path=input_path,
                    output_path=output_hint,
                    output_format=output_format,
                    status=TaskStatus.QUEUED,
                    created_at=now,
                    reader_options=dict(base_reader_opts) if base_reader_opts else None,
                    writer_options=dict(base_writer_opts) if base_writer_opts else None,
                )
                record = _Record(
                    snapshot=snapshot,
                    cancel_event=threading.Event(),
                    last_activity_at=now,
                )
                self._records[task_id] = record
                if self._started:
                    self._submit_locked(record)
                snapshots.append(record.snapshot)
        for snapshot in snapshots:
            self._emit_snapshot(snapshot)
        return snapshots

    def add_batch(
        self,
        inputs: list[str | os.PathLike[str]],
        output_dir: str | os.PathLike[str],
        output_formats: list[str],
        *,
        layout: str = "by_format",
        overwrite: bool = False,
        writer_options: dict[str, Any] | None = None,
        writer_options_by_format: dict[str, dict[str, Any]] | None = None,
        reader_options: dict[str, Any] | None = None,
    ) -> BatchSummary:
        """Expand ``inputs × output_formats`` into independent subtasks.

        Layout: ``by_format`` writes ``<output_dir>/<format>/<stem><suffix>``;
        ``flat`` writes directly under ``output_dir`` (legacy single-format
        behavior). Identical inputs (casefold resolved path) are deduplicated;
        distinct inputs sharing a stem are disambiguated per format in
        selection order as ``<stem>__2``, ``<stem>__3``.

        A destination (or its ABF sidecar) that already exists with
        ``overwrite=False`` becomes a conflict subtask: ``conflict=True``,
        ``status=skipped``, ``error_kind="exists"``, and is never submitted to
        the worker. With ``overwrite=True`` the flag is passed down to the core
        writer options. Unsupported format ids, an empty format list or an
        empty input list raise :class:`ValueError`.
        """
        input_paths = [Path(item) for item in inputs]
        if not input_paths:
            raise ValueError("inputs 不能为空：至少选择一个输入样本。")
        if not output_formats:
            raise ValueError("output_formats 不能为空：至少选择一个输出格式。")
        if layout not in ("by_format", "flat"):
            raise ValueError(f"layout 必须是 'by_format' 或 'flat'，收到：{layout!r}")

        core_ids = _core_format_ids()
        formats: list[str] = []
        for raw_fmt in output_formats:
            fid = str(raw_fmt).strip().lower()
            if fid not in _FORMAT_SUFFIX or fid not in core_ids:
                raise ValueError(f"不支持的输出格式：{raw_fmt!r}")
            if fid not in formats:
                formats.append(fid)

        deduped: list[Path] = []
        seen: dict[str, Path] = {}
        for path in input_paths:
            key = str(path.expanduser().resolve()).casefold()
            if key not in seen:
                seen[key] = path
                deduped.append(path)

        out_dir = Path(output_dir)
        base_writer = dict(writer_options) if writer_options else {}
        per_format = dict(writer_options_by_format) if writer_options_by_format else {}
        reader = copy.deepcopy(reader_options) if reader_options else None
        now = time.time()
        batch_id = uuid.uuid4().hex[:12]
        task_ids: list[str] = []
        snapshots: list[ConversionTask] = []

        with self._lock:
            for fmt in formats:
                suffix = _FORMAT_SUFFIX[fmt]
                dir_name = _FORMAT_DIR[fmt] if layout == "by_format" else None
                fmt_dir = out_dir / dir_name if dir_name else out_dir
                # Casefolded final destination paths already claimed in this
                # batch/format. Aliasing loops over this set so two same-stem
                # inputs (and an input whose stem already carries an ``__n``
                # suffix) never resolve to the same final path.
                claimed: set[str] = set()
                for input_path in deduped:
                    sample_key = str(input_path.expanduser().resolve()).casefold()
                    desired_stem = input_path.stem
                    base_stem = re.sub(r"__\d+$", "", desired_stem)
                    candidate = desired_stem
                    alias = 2
                    dest = fmt_dir / f"{candidate}{suffix}"
                    while str(dest).casefold() in claimed:
                        candidate = f"{base_stem}__{alias}"
                        alias += 1
                        dest = fmt_dir / f"{candidate}{suffix}"
                    claimed.add(str(dest).casefold())
                    sidecar = Path(str(dest) + ".json") if fmt == "abf" else None
                    target_exists = dest.exists() or (
                        sidecar is not None and sidecar.exists()
                    )
                    conflict = target_exists and not bool(overwrite)

                    wopts = dict(base_writer)
                    fmt_opts = per_format.get(fmt)
                    if isinstance(fmt_opts, dict):
                        wopts.update(fmt_opts)
                    if overwrite:
                        wopts["overwrite"] = True
                    else:
                        wopts.pop("overwrite", None)

                    task_id = uuid.uuid4().hex[:12]
                    if conflict:
                        status = TaskStatus.SKIPPED
                        error_kind = "exists"
                        error = f"输出已存在且未开启覆盖：{dest}"
                        phase = "冲突：跳过（输出已存在）"
                    else:
                        status = TaskStatus.QUEUED
                        error_kind = None
                        error = None
                        phase = ""
                        try:
                            dest.parent.mkdir(parents=True, exist_ok=True)
                        except OSError as exc:
                            status = TaskStatus.FAILED
                            error_kind, error = classify_error(exc)
                            phase = "目录创建失败"

                    snapshot = ConversionTask(
                        id=task_id,
                        input_path=input_path,
                        output_path=dest,
                        output_format=fmt,
                        status=status,
                        phase_detail=phase,
                        error=error,
                        error_kind=error_kind,
                        conflict=conflict,
                        batch_id=batch_id,
                        sample_key=sample_key,
                        created_at=now,
                        reader_options=copy.deepcopy(reader),
                        writer_options=copy.deepcopy(wopts),
                    )
                    record = _Record(
                        snapshot=snapshot,
                        cancel_event=threading.Event(),
                        last_activity_at=now,
                        batch_id=batch_id,
                        sample_key=sample_key,
                        conflict=conflict,
                    )
                    self._records[task_id] = record
                    task_ids.append(task_id)
                    if status == TaskStatus.QUEUED and self._started:
                        self._submit_locked(record)
                    snapshots.append(record.snapshot)

            self._batches[batch_id] = _BatchRecord(
                batch_id=batch_id,
                output_dir=out_dir,
                layout=layout,
                overwrite=bool(overwrite),
                formats=tuple(formats),
                task_ids=task_ids,
                created_at=now,
                reader_options=copy.deepcopy(reader),
                writer_options=copy.deepcopy(base_writer),
            )

        for snapshot in snapshots:
            self._emit_snapshot(snapshot)
        return self._build_batch_summary(batch_id)

    def start(self) -> None:
        """Start the worker pool and monitor, then dispatch all queued tasks."""
        with self._lock:
            if not self._started:
                self._started = True
                self._executor = ThreadPoolExecutor(
                    max_workers=self._max_workers,
                    thread_name_prefix="uniconvert-ui",
                )
                self._stop.clear()
                self._monitor = threading.Thread(
                    target=self._monitor_loop,
                    name="uniconvert-ui-monitor",
                    daemon=True,
                )
                self._monitor.start()
            for record in self._records.values():
                if record.snapshot.status == TaskStatus.QUEUED and record.future is None:
                    self._submit_locked(record)

    def set_max_workers(self, value: int) -> None:
        """Adjust the worker pool size before the queue starts.

        Allowed only when no task is running and the pool has not been started;
        the main window calls this before :meth:`start`. A non-integer or
        non-positive value raises :class:`ValueError`; an attempt to adjust
        while tasks run or after the pool has started raises
        :class:`RuntimeError`.
        """
        with self._lock:
            if isinstance(value, bool) or not isinstance(value, int):
                raise ValueError(f"max_workers 必须是正整数，收到：{value!r}")
            n = int(value)
            if n < 1:
                raise ValueError(f"max_workers 必须 >= 1，收到：{n}")
            running = any(
                record.snapshot.status in RUNNING_STATUSES
                for record in self._records.values()
            )
            if running:
                raise RuntimeError("任务运行中无法调整并发数；请等待任务结束或取消后再修改。")
            if self._executor is not None:
                raise RuntimeError("队列已启动，无法调整并发数；请在开始转换前设置。")
            self._max_workers = n

    def cancel(self, task_id: str) -> bool:
        """Request cancellation of a queued or running task.

        Queued tasks are marked cancelled immediately. Running tasks signal the
        cooperative cancel event; the terminal state is finalized by the worker
        boundary. Already-terminal tasks are untouched.
        """
        with self._lock:
            record = self._records.get(task_id)
            if record is None:
                return False
            status = record.snapshot.status
            record.cancel_event.set()
            if status == TaskStatus.QUEUED:
                record.snapshot = replace(
                    record.snapshot,
                    status=TaskStatus.CANCELLED,
                    finished_at=time.time(),
                    heartbeat_at=time.time(),
                    error_kind="cancelled",
                    error="已取消",
                    speed=None,
                    eta_seconds=None,
                )
                self._logger.info("task %s cancelled before start", task_id)
                self._emit_snapshot(record.snapshot)
                return True
            if status in RUNNING_STATUSES:
                self._logger.info("task %s cancel requested", task_id)
                return True
            return False

    def retry(self, task_id: str) -> bool:
        """Re-queue a failed or cancelled task with its original options."""
        with self._lock:
            record = self._records.get(task_id)
            if record is None:
                return False
            if record.snapshot.status not in RETRYABLE_STATUSES:
                return False
            record.cancel_event = threading.Event()
            record.retry_count += 1
            record.generation += 1
            record.future = None
            now = time.time()
            record.snapshot = replace(
                record.snapshot,
                status=TaskStatus.QUEUED,
                progress_current=0,
                progress_total=None,
                phase_detail="",
                spectra_written=0,
                chromatograms_written=0,
                elapsed_seconds=None,
                speed=None,
                eta_seconds=None,
                error=None,
                error_kind=None,
                result_path=None,
                stalled=False,
                conflict=False,
                started_at=None,
                finished_at=None,
                heartbeat_at=now,
            )
            record.last_activity_at = now
            record.conflict = False
            if self._started:
                self._submit_locked(record)
            self._logger.info("task %s requeued (attempt %d)", task_id, record.retry_count)
            self._emit_snapshot(record.snapshot)
            return True

    def remove(self, task_id: str) -> bool:
        """Remove a queued or terminal task. Running tasks must be cancelled first."""
        with self._lock:
            record = self._records.get(task_id)
            if record is None:
                return False
            if record.snapshot.status in RUNNING_STATUSES:
                return False
            del self._records[task_id]
            return True

    def clear_finished(self) -> int:
        """Remove finished tasks, retaining failed tasks for explicit review.

        Succeeded / cancelled / skipped entries are dropped; failed entries are
        kept so they can be removed individually via :meth:`remove`.
        """
        with self._lock:
            removable = [
                tid
                for tid, record in self._records.items()
                if record.snapshot.status
                in (TaskStatus.SUCCEEDED, TaskStatus.CANCELLED, TaskStatus.SKIPPED)
            ]
            for tid in removable:
                del self._records[tid]
            return len(removable)

    def tasks(self) -> list[ConversionTask]:
        """Return immutable snapshots of all tasks (insertion order preserved)."""
        with self._lock:
            return [record.snapshot for record in self._records.values()]

    def get(self, task_id: str) -> ConversionTask | None:
        with self._lock:
            record = self._records.get(task_id)
            return record.snapshot if record is not None else None

    def overall_progress(self) -> dict[str, int]:
        """Aggregate counts and done/total for the current queue.

        The legacy per-task keys are unchanged; batch-level aggregates are
        appended as ``batches``, ``batches_running`` and ``batches_partial``.
        """
        with self._lock:
            counts = {status.value: 0 for status in TaskStatus}
            for record in self._records.values():
                counts[record.snapshot.status.value] += 1
            total = len(self._records)
            done = sum(counts[s.value] for s in TERMINAL_STATUSES)
            running = sum(counts[s.value] for s in RUNNING_STATUSES)
            batch_ids = list(self._batches.keys())

        batches_running = 0
        batches_partial = 0
        for bid in batch_ids:
            summary = self._build_batch_summary(bid)
            if summary is None:
                continue
            if summary.status in (BatchStatus.RUNNING, BatchStatus.QUEUED):
                batches_running += 1
            if summary.status is BatchStatus.PARTIAL:
                batches_partial += 1
        return {
            "total": total,
            "done": done,
            "running": running,
            "queued": counts[TaskStatus.QUEUED.value],
            "succeeded": counts[TaskStatus.SUCCEEDED.value],
            "failed": counts[TaskStatus.FAILED.value],
            "cancelled": counts[TaskStatus.CANCELLED.value],
            "skipped": counts[TaskStatus.SKIPPED.value],
            "batches": len(batch_ids),
            "batches_running": batches_running,
            "batches_partial": batches_partial,
        }

    # -- batch API -----------------------------------------------------------

    def batches(self) -> list[BatchSummary]:
        """Return immutable summaries of every batch, insertion order preserved."""
        with self._lock:
            batch_ids = list(self._batches.keys())
        return [
            summary
            for bid in batch_ids
            if (summary := self._build_batch_summary(bid)) is not None
        ]

    def get_batch(self, batch_id: str) -> BatchSummary | None:
        """Return the summary for ``batch_id``, or ``None`` if unknown."""
        return self._build_batch_summary(batch_id)

    def cancel_batch(self, batch_id: str) -> bool:
        """Request cancellation of every subtask in the batch.

        Returns ``False`` if the batch is unknown.
        """
        with self._lock:
            record = self._batches.get(batch_id)
            if record is None:
                return False
            task_ids = list(record.task_ids)
        for task_id in task_ids:
            self.cancel(task_id)
        return True

    def retry_failed(self, batch_id: str) -> int:
        """Re-queue every retryable (failed/cancelled) subtask in the batch.

        Returns the number of subtasks re-queued.
        """
        with self._lock:
            record = self._batches.get(batch_id)
            if record is None:
                return 0
            task_ids = list(record.task_ids)
        requeued = 0
        for task_id in task_ids:
            if self.retry(task_id):
                requeued += 1
        return requeued

    def remove_batch(self, batch_id: str) -> bool:
        """Remove all settled subtasks in the batch; refuse while any runs.

        Returns ``False`` if the batch is unknown or a subtask is still
        running (cancel the batch first). On success the batch record and its
        subtask entries are dropped.
        """
        with self._lock:
            record = self._batches.get(batch_id)
            if record is None:
                return False
            task_ids = list(record.task_ids)
            running = [
                tid
                for tid in task_ids
                if tid in self._records
                and self._records[tid].snapshot.status in RUNNING_STATUSES
            ]
            if running:
                return False
            for tid in task_ids:
                self._records.pop(tid, None)
            del self._batches[batch_id]
            return True

    @staticmethod
    def _derive_batch_status(
        subs: list[ConversionTask],
        succeeded: int,
        failed: int,
        cancelled: int,
        skipped: int,
        running: int,
        queued: int,
    ) -> BatchStatus:
        if not subs:
            return BatchStatus.EMPTY
        if running > 0:
            return BatchStatus.RUNNING
        if queued > 0:
            return BatchStatus.QUEUED
        if succeeded == len(subs):
            return BatchStatus.SUCCEEDED
        # Any success mixed with failure, cancellation or a skipped conflict
        # is partial; it must never be reported as a clean skipped batch.
        if succeeded > 0 and (failed > 0 or cancelled > 0 or skipped > 0):
            return BatchStatus.PARTIAL
        if failed > 0:
            return BatchStatus.FAILED
        if cancelled > 0:
            return BatchStatus.CANCELLED
        return BatchStatus.SKIPPED

    def _build_batch_summary(self, batch_id: str) -> BatchSummary | None:
        with self._lock:
            record = self._batches.get(batch_id)
            if record is None:
                return None
            subs = [
                self._records[tid].snapshot
                for tid in record.task_ids
                if tid in self._records
            ]
            counts = {status.value: 0 for status in TaskStatus}
            for task in subs:
                counts[task.status.value] += 1

            succeeded = counts[TaskStatus.SUCCEEDED.value]
            failed = counts[TaskStatus.FAILED.value]
            cancelled = counts[TaskStatus.CANCELLED.value]
            skipped = counts[TaskStatus.SKIPPED.value]
            running = sum(counts[st.value] for st in RUNNING_STATUSES)
            queued = counts[TaskStatus.QUEUED.value]
            status = self._derive_batch_status(
                subs, succeeded, failed, cancelled, skipped, running, queued
            )

            started = [s.started_at for s in subs if s.started_at is not None]
            finished = [s.finished_at for s in subs if s.finished_at is not None]
            result_paths = tuple(
                s.result_path
                for s in subs
                if s.status is TaskStatus.SUCCEEDED and s.result_path is not None
            )
            terminal = succeeded + failed + cancelled + skipped
            sample_keys = {s.sample_key for s in subs if s.sample_key}

            return BatchSummary(
                id=batch_id,
                batch_id=batch_id,
                output_dir=record.output_dir,
                layout=record.layout,
                overwrite=record.overwrite,
                formats=record.formats,
                task_ids=tuple(record.task_ids),
                input_count=len(sample_keys),
                subtask_count=len(subs),
                counts=copy.deepcopy(counts),
                progress_current=terminal,
                progress_total=len(subs) if subs else None,
                status=status,
                succeeded=succeeded,
                failed=failed,
                cancelled=cancelled,
                skipped=skipped,
                result_paths=result_paths,
                created_at=record.created_at,
                started_at=min(started) if started else None,
                finished_at=max(finished) if subs and len(finished) == len(subs) else None,
                reader_options=copy.deepcopy(record.reader_options),
                writer_options=copy.deepcopy(record.writer_options),
            )

    def log_path(self) -> Path:
        """Path to the persistent rotating log file."""
        return self._log_path

    def shutdown(self, timeout: float = 5.0) -> None:
        """Stop the monitor, signal running tasks to cancel and drain the pool.

        ``ThreadPoolExecutor.shutdown`` accepts no timeout, so the bounded wait
        is owned here: futures are waited on, then the actual pool worker
        threads are joined against the remaining budget. Cooperative tasks
        exit on the cancel event; a stuck native block cannot be force-killed,
        so the join is capped rather than blocking forever. Finally this
        instance's log handlers are detached (including any attached to the
        shared ``uniconvert`` core logger) and closed.
        """
        self._stop.set()
        timeout = max(0.0, float(timeout))
        deadline = time.monotonic() + timeout

        monitor = self._monitor
        if monitor is not None:
            monitor.join(timeout=min(timeout, self._heartbeat_interval + 1.0))

        with self._lock:
            # Signal every record, not just the currently running ones: a queued
            # future can be dequeued by a freeing worker right as shutdown runs,
            # and its worker entry short-circuits on the event being already set.
            for record in self._records.values():
                record.cancel_event.set()
            executor = self._executor
            futures = [
                record.future
                for record in self._records.values()
                if record.future is not None
            ]
            self._executor = None

        if executor is not None:
            remaining = deadline - time.monotonic()
            if futures and remaining > 0:
                wait(futures, timeout=remaining)
            # Signal the pool to wind down: cancels pending futures and enqueues
            # the first shutdown sentinel. Idle workers wake in cascade and
            # exit once they observe ``_shutdown``.
            executor.shutdown(wait=False, cancel_futures=True)
            # Bounded join of the actual pool worker threads. Cooperative tasks
            # have already returned; a stuck native block cannot be force-killed,
            # so the join is capped by the remaining budget.
            threads = list(getattr(executor, "_threads", set()) or ())
            for thread in threads:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                thread.join(timeout=remaining)

        self._detach_handlers()

    def _detach_handlers(self) -> None:
        """Remove and close only the handlers this instance attached."""
        for handler in self._handlers:
            try:
                self._logger.removeHandler(handler)
            except Exception:  # noqa: BLE001 - handler teardown is best-effort
                pass
            try:
                handler.close()
            except Exception:  # noqa: BLE001
                pass
        self._handlers.clear()

    # -- internals: submission ----------------------------------------------

    def _submit_locked(self, record: _Record) -> None:
        assert self._executor is not None
        record.future = self._executor.submit(self._run_task, record)

    # -- internals: worker entry -------------------------------------------

    def _run_task(self, record: _Record) -> None:
        gen = record.generation
        task = record.snapshot
        cancel_event = record.cancel_event

        if cancel_event.is_set():
            self._finalize_cancelled(record, gen, None)
            return

        with self._lock:
            if record.generation != gen:
                return  # superseded by a retry before this attempt started
            now = time.time()
            record.last_activity_at = now
            # A fresh attempt clears any residual error / result / counts from
            # the previous generation.
            record.snapshot = replace(
                record.snapshot,
                status=TaskStatus.READING,
                started_at=now,
                finished_at=None,
                heartbeat_at=now,
                phase_detail="读取元数据",
                progress_current=0,
                progress_total=None,
                spectra_written=0,
                chromatograms_written=0,
                error=None,
                error_kind=None,
                result_path=None,
                speed=None,
                eta_seconds=None,
                stalled=False,
            )
            snapshot = record.snapshot
        self._emit_snapshot(snapshot)
        self._logger.info("task %s started: input=%s", task.id, task.input_path)

        try:
            from .worker import execute_conversion
        except Exception as exc:  # adapter missing / import failure
            kind, message = classify_error(exc)
            self._finalize_failed(record, gen, kind, message)
            return

        def on_progress(current: int, total: int | None) -> None:
            self._on_progress(record, gen, current, total)

        def on_phase(phase: str, detail: str) -> None:
            self._on_phase(record, gen, phase, detail)

        try:
            result = execute_conversion(
                record.snapshot, cancel_event, on_progress, on_phase
            )
        except Exception as exc:
            if cancel_event.is_set():
                self._finalize_cancelled(record, gen, exc)
                return
            kind, message = classify_error(exc)
            if kind == "cancelled":
                self._finalize_cancelled(record, gen, exc)
            else:
                self._finalize_failed(record, gen, kind, message)
            return

        self._finalize_succeeded(record, gen, result)

    # -- internals: progress / phase callbacks -----------------------------

    def _on_progress(
        self, record: _Record, gen: int, current: int, total: int | None
    ) -> None:
        try:
            current_int = int(current)
        except (TypeError, ValueError):
            current_int = record.snapshot.progress_current
        total_int: int | None = None
        if total is not None:
            try:
                total_int = int(total)
                if total_int < 0:
                    total_int = None
            except (TypeError, ValueError):
                total_int = None

        with self._lock:
            if record.generation != gen:
                return  # stale attempt: drop late progress from a retired future
            prev = record.snapshot
            if prev.status in TERMINAL_STATUSES:
                return  # attempt already closed: ignore late progress
            now = time.time()
            speed, eta = self._derive_rate(prev, current_int, total_int, now)
            record.last_activity_at = now
            # Once the worker has entered the final writing phase, a late
            # progress callback must not roll the status back to converting.
            if prev.status == TaskStatus.WRITING:
                next_status = TaskStatus.WRITING
            elif prev.status in RUNNING_STATUSES or prev.status == TaskStatus.QUEUED:
                next_status = TaskStatus.CONVERTING
            else:
                next_status = prev.status
            record.snapshot = replace(
                prev,
                progress_current=current_int,
                progress_total=total_int,
                status=next_status,
                heartbeat_at=now,
                speed=speed,
                eta_seconds=eta,
                stalled=False,
            )
            snapshot = record.snapshot
        self._emit_snapshot(snapshot)

    def _on_phase(self, record: _Record, gen: int, phase: str, detail: str) -> None:
        with self._lock:
            if record.generation != gen:
                return  # stale attempt: drop late phase from a retired future
            prev = record.snapshot
            if prev.status in TERMINAL_STATUSES:
                return  # attempt already closed: ignore late phase
            now = time.time()
            mapped = _PHASE_TO_STATUS.get(str(phase).strip().lower())
            status = mapped if mapped is not None else prev.status
            if status not in RUNNING_STATUSES and prev.status not in RUNNING_STATUSES:
                status = prev.status
            record.last_activity_at = now
            record.snapshot = replace(
                prev,
                status=status,
                phase_detail=str(detail or phase),
                heartbeat_at=now,
                stalled=False,
            )
            snapshot = record.snapshot
        self._emit_snapshot(snapshot)

    # -- internals: terminal states ---------------------------------------

    def _derive_rate(
        self,
        prev: ConversionTask,
        current: int,
        total: int | None,
        now: float,
    ) -> tuple[float | None, float | None]:
        started = prev.started_at
        if started is None or current <= 0:
            return None, None
        elapsed = now - started
        if elapsed <= 0:
            return None, None
        speed = current / elapsed
        eta: float | None = None
        # ETA is only exposed when the total is trustworthy and progress is
        # behind it; an unknown total keeps the estimate indeterminate.
        if total is not None and total > current and speed > 0:
            eta = (total - current) / speed
        return speed, eta

    def _finalize_succeeded(
        self, record: _Record, gen: int, result: Any
    ) -> None:
        with self._lock:
            if record.generation != gen:
                return  # superseded by a retry; do not overwrite the new attempt
            now = time.time()
            prev = record.snapshot
            output_path = (
                Path(result.output_path)
                if getattr(result, "output_path", None) is not None
                else prev.output_path
            )
            record.snapshot = replace(
                prev,
                status=TaskStatus.SUCCEEDED,
                spectra_written=int(getattr(result, "spectra_written", 0) or 0),
                chromatograms_written=int(
                    getattr(result, "chromatograms_written", 0) or 0
                ),
                output_format=getattr(result, "output_format", None) or prev.output_format,
                result_path=output_path,
                output_path=output_path,
                elapsed_seconds=getattr(result, "elapsed_seconds", None),
                finished_at=now,
                heartbeat_at=now,
                speed=None,
                eta_seconds=None,
                stalled=False,
            )
            snapshot = record.snapshot
        self._logger.info(
            "task %s succeeded: spectra=%d channels=%d elapsed=%s",
            snapshot.id,
            snapshot.spectra_written,
            snapshot.chromatograms_written,
            snapshot.elapsed_seconds,
        )
        self._emit_snapshot(snapshot)

    def _finalize_failed(
        self, record: _Record, gen: int, kind: str, message: str
    ) -> None:
        with self._lock:
            if record.generation != gen:
                return  # superseded by a retry; do not overwrite the new attempt
            now = time.time()
            record.snapshot = replace(
                record.snapshot,
                status=TaskStatus.FAILED,
                error_kind=kind,
                error=message,
                finished_at=now,
                heartbeat_at=now,
                speed=None,
                eta_seconds=None,
                stalled=False,
            )
            snapshot = record.snapshot
        self._logger.error("task %s failed [%s]: %s", snapshot.id, kind, message)
        self._emit_snapshot(snapshot)

    def _finalize_cancelled(
        self, record: _Record, gen: int, exc: BaseException | None
    ) -> None:
        with self._lock:
            if record.generation != gen:
                return  # superseded by a retry; do not overwrite the new attempt
            now = time.time()
            if exc is not None:
                _, message = classify_error(exc)
                message = f"已取消: {message}"
            else:
                message = "已取消"
            record.snapshot = replace(
                record.snapshot,
                status=TaskStatus.CANCELLED,
                error_kind="cancelled",
                error=message,
                finished_at=now,
                heartbeat_at=now,
                speed=None,
                eta_seconds=None,
                stalled=False,
            )
            snapshot = record.snapshot
        self._logger.info("task %s cancelled: %s", snapshot.id, message)
        self._emit_snapshot(snapshot)

    # -- internals: monitor ------------------------------------------------

    def _monitor_loop(self) -> None:
        while not self._stop.wait(self._heartbeat_interval):
            self._tick()

    def _tick(self) -> None:
        now = time.time()
        changed: list[ConversionTask] = []
        with self._lock:
            for record in self._records.values():
                snap = record.snapshot
                if snap.status not in RUNNING_STATUSES:
                    continue
                started = snap.started_at or now
                elapsed = now - started
                last_activity = record.last_activity_at or started
                stalled = self._stall_after > 0 and (now - last_activity) > self._stall_after
                if stalled != snap.stalled or (
                    snap.elapsed_seconds is None
                    or abs((snap.elapsed_seconds or 0.0) - elapsed) > 0.05
                ):
                    record.snapshot = replace(
                        snap,
                        elapsed_seconds=elapsed,
                        stalled=stalled,
                        heartbeat_at=now,
                    )
                    changed.append(record.snapshot)
        for snapshot in changed:
            self._emit_snapshot(snapshot)

    # -- internals: event dispatch -----------------------------------------

    def _emit_snapshot(self, snapshot: ConversionTask) -> None:
        if self._on_event is None:
            return
        with self._lock:
            if snapshot.id not in self._records:
                return  # removed while a worker callback was in flight
        try:
            self._on_event(snapshot)
        except Exception:  # noqa: BLE001 -- UI callback must not kill a worker
            self._logger.exception("event callback failed for task %s", snapshot.id)
