"""Qt-independent conversion adapter between the UI task layer and the core.

This module deliberately stays free of any Qt import: it runs on a worker
thread and only calls the public core API (:func:`uniconvert.convert`,
:func:`uniconvert.open_raw`). The UI layer owns the task state machine, the
cancellation event, batching, heartbeat and persistence; this adapter only:

* preflights the acquisition to read :attr:`RunMetadata.scan_count` for a
  trustworthy progress denominator;
* forwards progress, phase and cooperative cancellation into ``convert``;
* validates the output path, locates the committed result, and opens or
  reveals local results through platform-native APIs (no shell concatenation);
* resolves a local state directory for logs and diagnostics.

Phase model (coarse, honest about what the core actually exposes)

* ``opening`` — the acquisition is opened to read metadata; no spectra are
  decoded for export yet.
* ``converting`` — the streaming pipeline runs; the progress callback reports
  cumulative spectra written. Read and write remain interleaved inside the
  core stream, so no finer read/write split is claimed.
* ``writing`` — the staged output has been promoted and the result is being
  verified/located. The atomic staging commit itself happens inside the core
  call; this phase marks the post-stream finalization boundary.

Denominator rules

``scan_count`` may be ``None``, is a post-filter count for some readers, and
does not match the MS1/MS2 exported subset. The denominator is therefore
``None`` (indeterminate progress) for ``ms1``, ``ms2`` and ``abf``; for other
spectra formats it is ``scan_count`` when the reader reports a non-negative
integer, otherwise ``None``. Never fabricate a percentage from an untrusted
count.
"""
from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Callable, Optional

from ..convert import convert
from ..exceptions import (
    DependencyError,
    FormatError,
    OperationCancelledError,
    UnsupportedFormatError,
)
from ..registry import open_raw

__all__ = [
    "PHASE_OPENING",
    "PHASE_CONVERTING",
    "PHASE_WRITING",
    "execute_conversion",
    "validate_output",
    "locate_result",
    "open_local_path",
    "reveal_in_file_manager",
    "default_state_dir",
    "ensure_state_dir",
    "classify_error",
]

PHASE_OPENING = "opening"
PHASE_CONVERTING = "converting"
PHASE_WRITING = "writing"

# Formats whose written subset cannot be matched against ``scan_count``:
# MS1/MS2 are level-filtered subsets, and ABF exports chromatogram channels.
_UNTRUSTED_DENOMINATOR_FORMATS = frozenset({"ms1", "ms2", "abf"})

ProgressCallback = Callable[[int, Optional[int]], None]
PhaseCallback = Callable[[str, Optional[str]], None]


def _task_field(task: Any, name: str, default: Any = None) -> Any:
    """Read a field from a dataclass-like task object or a plain mapping."""
    if isinstance(task, Mapping):
        return task.get(name, default)
    return getattr(task, name, default)


def _trustworthy_total(output_format: Any, scan_count: Any) -> Optional[int]:
    """Return a progress denominator, or ``None`` when it cannot be trusted."""
    key = str(output_format or "").lower()
    if key in _UNTRUSTED_DENOMINATOR_FORMATS:
        return None
    if isinstance(scan_count, bool) or not isinstance(scan_count, int):
        return None
    return scan_count if scan_count >= 0 else None


def _prefetch_scan_count(
    input_path: Any,
    reader_options: dict[str, Any],
) -> Optional[int]:
    """Open the reader once for metadata only; never decode spectra here.

    The separate open mirrors the core's own later open. If preflight fails
    (missing optional backend, unrecognised container, ...), the denominator
    stays ``None`` and the core call surfaces the authoritative error.
    """
    try:
        with open_raw(input_path, **reader_options) as reader:
            return getattr(reader.metadata, "scan_count", None)
    except Exception:
        return None


def validate_output(
    output_path: Any,
    *,
    base_dir: Any = None,
) -> Path:
    """Normalize an output path and keep it inside ``base_dir`` when given.

    Returns a :class:`Path`; no shell interpolation is involved. A missing
    file name or a path that escapes the base directory raises
    :class:`ValueError`. Existence of the parent directory is still checked
    by the core pipeline.
    """
    if output_path is None:
        raise ValueError("output_path is required")
    path = Path(os.fspath(output_path))
    if not path.name:
        raise ValueError(f"output path has no file name: {path!r}")
    if base_dir is None:
        return path
    root = Path(os.fspath(base_dir)).resolve()
    candidate = path if path.is_absolute() else root / path
    candidate = candidate.resolve()
    if candidate != root and root not in candidate.parents:
        raise ValueError(f"output path escapes the base directory: {path!r}")
    return candidate


def locate_result(result: Any) -> Optional[Path]:
    """Locate the committed result file from a :class:`ConversionResult`.

    Returns the output path when it exists on disk, otherwise ``None``.
    """
    if result is None:
        return None
    raw = getattr(result, "output_path", None)
    if raw is None:
        return None
    path = Path(os.fspath(raw))
    return path if path.exists() else None


def _resolve_existing(path: Any) -> Path:
    candidate = Path(os.fspath(path)).resolve()
    if not candidate.exists():
        raise FileNotFoundError(f"Path does not exist: {candidate}")
    return candidate


def open_local_path(path: Any) -> None:
    """Open a local file with the platform default application.

    Uses platform-native launchers with an argument vector; ``shell=False``
    throughout, so paths are never concatenated into a shell command line.
    """
    target = _resolve_existing(path)
    if sys.platform == "win32":
        os.startfile(str(target))  # type: ignore[attr-defined]
        return
    if sys.platform == "darwin":
        argv = ["open", str(target)]
    else:
        argv = ["xdg-open", str(target)]
    subprocess.Popen(argv, shell=False, close_fds=True)


def reveal_in_file_manager(path: Any) -> None:
    """Reveal a local file in the file manager (select it where supported)."""
    target = _resolve_existing(path)
    if sys.platform == "win32":
        subprocess.Popen(["explorer", "/select,", str(target)], shell=False)
        return
    if sys.platform == "darwin":
        argv = ["open", "-R", str(target)]
    else:
        argv = ["xdg-open", str(target.parent)]
    subprocess.Popen(argv, shell=False, close_fds=True)


def default_state_dir() -> Path:
    """Platform default directory for UI logs and local diagnostics."""
    env_dir = os.environ.get("UNICONVERT_STATE_DIR")
    if env_dir:
        return Path(env_dir)
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA") or (Path.home() / "AppData" / "Roaming"))
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME") or (Path.home() / ".config"))
    return base / "uniconvert"


def ensure_state_dir(path: Any = None) -> Path:
    """Create (if needed) and return the local state directory."""
    state = Path(os.fspath(path)) if path is not None else default_state_dir()
    state.mkdir(parents=True, exist_ok=True)
    return state


def classify_error(exc: BaseException) -> str:
    """Map a core/standard exception to a coarse UI error kind.

    The returned kinds are: ``cancelled``, ``unsupported``, ``format``,
    ``dependency``, ``exists``, ``missing``, ``timeout``, ``unexpected``.
    """
    if isinstance(exc, OperationCancelledError):
        return "cancelled"
    if isinstance(exc, UnsupportedFormatError):
        return "unsupported"
    if isinstance(exc, FormatError):
        return "format"
    if isinstance(exc, DependencyError):
        return "dependency"
    if isinstance(exc, FileExistsError):
        return "exists"
    if isinstance(exc, (FileNotFoundError, NotADirectoryError)):
        return "missing"
    if isinstance(exc, TimeoutError):
        return "timeout"
    return "unexpected"


def execute_conversion(
    task: Any,
    cancel_event: Any = None,
    on_progress: Optional[ProgressCallback] = None,
    on_phase: Optional[PhaseCallback] = None,
) -> Any:
    """Run one conversion task against the core pipeline.

    ``task`` exposes (dataclass attributes or mapping keys) ``input_path``,
    ``output_path``, optional ``output_format``, ``reader_options`` and
    ``writer_options``.

    ``cancel_event`` is a ``threading.Event``-like object with ``is_set()``;
    its predicate is forwarded to the core as ``should_cancel``. ``on_progress``
    receives ``(current, total)`` where ``total`` is ``None`` when untrusted;
    ``on_phase`` receives ``(phase, detail)``.

    Returns the core :class:`ConversionResult`. Cancellation raises
    :class:`~uniconvert.exceptions.OperationCancelledError`; other core
    exceptions propagate unchanged for the caller to classify.
    """
    input_path = _task_field(task, "input_path")
    output_path = _task_field(task, "output_path")
    output_format = _task_field(task, "output_format", None)
    reader_options = dict(_task_field(task, "reader_options", None) or {})
    writer_options = dict(_task_field(task, "writer_options", None) or {})

    if cancel_event is not None and cancel_event.is_set():
        raise OperationCancelledError("Conversion cancelled before it started.")

    if on_phase is not None:
        on_phase(PHASE_OPENING, None)

    scan_count = _prefetch_scan_count(input_path, reader_options)
    total = _trustworthy_total(output_format, scan_count)

    if cancel_event is not None and cancel_event.is_set():
        raise OperationCancelledError("Conversion cancelled before conversion started.")

    def _progress(current: int) -> None:
        if on_progress is not None:
            on_progress(current, total)

    if on_phase is not None:
        on_phase(PHASE_CONVERTING, None)

    result = convert(
        input_path,
        output_path,
        output_format,
        reader_options=reader_options or None,
        writer_options=writer_options or None,
        progress=_progress,
        should_cancel=cancel_event.is_set if cancel_event is not None else None,
    )

    if on_phase is not None:
        on_phase(PHASE_WRITING, None)
    validate_output(result.output_path)
    return result
