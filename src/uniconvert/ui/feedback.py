"""Local diagnostic feedback package backend.

This module builds a fully local feedback ZIP from the current UI session. It
never uploads anything, and the package never contains acquisition samples,
converted outputs, sidecar files, or the source tree.

The backend is Qt-independent: the dialog grabs any screenshot and passes the
PNG bytes in, so the collection and packaging logic can be exercised without a
running Qt event loop.

ZIP entries (only these are ever written):

* ``feedback.txt`` — category, free-text description and reproduction notes.
* ``metadata.json`` — app version, commit hash (hash only, no repo path),
  Python/platform summary, task-status summary and redaction flags.
* ``tasks.json`` — anonymized task snapshots read from ``TaskManager.tasks()``.
* ``ui_state.json`` — small sanitized UI state summary supplied by the dialog.
* ``recent.log`` — optional tail of the persistent log, when available.
* ``screenshot.png`` — optional PNG bytes; capture failure degrades to text
  only and is recorded in the manifest.
* ``MANIFEST.json`` — every entry, its size and inclusion status.

Redaction (on by default): local absolute paths are replaced with a placeholder,
sample/directory basenames are replaced with anonymous aliases, and tokens /
credentials in option values and messages are masked.

Atomic destination write: the archive is staged next to the target and promoted
with ``os.replace``; a failed run leaves no partial destination. Concurrent
exporters do not share mutable buffers — every snapshot holds its own data.
"""
from __future__ import annotations

import dataclasses
import io
import json
import os
import re
import subprocess
import tempfile
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..exceptions import UniConvertError

__all__ = [
    "FeedbackError",
    "FeedbackOptions",
    "FeedbackSnapshot",
    "ManifestEntry",
    "CATEGORIES",
    "MAX_FEEDBACK_CHARS",
    "MAX_LOG_BYTES",
    "collect_snapshot",
    "preview_snapshot",
    "snapshot_manifest",
    "write_snapshot",
    "default_feedback_filename",
    "resolve_unique_path",
]

# --- Limits and vocabulary --------------------------------------------------

MAX_FEEDBACK_CHARS = 8000
MAX_LOG_BYTES = 256 * 1024

# Stable category keys; Chinese labels live in the dialog.
CATEGORIES: tuple[str, ...] = ("crash", "format_issue", "suggestion", "other")

_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"

# Task fields mirrored from the UI TaskManager contract. Read defensively: a
# task may be a dataclass, a plain object, or a mapping.
_TASK_FIELDS = (
    "id",
    "input_path",
    "output_path",
    "output_format",
    "status",
    "progress_current",
    "progress_total",
    "phase_detail",
    "spectra_written",
    "chromatograms_written",
    "elapsed_seconds",
    "speed",
    "eta_seconds",
    "error",
    "error_kind",
    "result_path",
    "reader_options",
    "writer_options",
    "batch_id",
    "sample_key",
    "format_role",
    "conflict",
    "created_at",
    "started_at",
    "finished_at",
    "heartbeat_at",
    "stalled",
)

# BatchSummary fields mirrored from the manager's optional ``batches()``
# contract. Anything outside this whitelist is dropped from the package.
_BATCH_FIELDS = (
    "id",
    "status",
    "formats",
    "counts",
    "result_paths",
    "task_ids",
    "output_dir",
    "layout",
    "sample_key",
)

# --- Redaction patterns ------------------------------------------------------

# Alternation of sensitive option / header keys.
_KEY_ALT = (
    r"api[_-]?key|access[_-]?token|token|secret|password|passwd|"
    r"authorization|bearer|credential|key"
)

# Whole URL, stashed before path redaction so its host/path is not mistaken
# for a local absolute path.
_URL_RE = re.compile(r"[a-zA-Z][a-zA-Z0-9+.-]*://[^\s]+", re.IGNORECASE)

# ``scheme://user:pass@host`` — userinfo is masked, scheme and host kept.
_USERINFO_RE = re.compile(
    r"[a-zA-Z][a-zA-Z0-9+.-]*://[^\s/@:]+(?::[^\s/@]*)?@",
    re.IGNORECASE,
)

# Full ``Authorization: Bearer <token>`` / ``Basic <token>`` header. Masked
# before the generic credential rule so the tail token is not left behind.
_AUTH_HEADER_RE = re.compile(
    r"authorization\s*:\s*(?:bearer|basic)\s+\S+",
    re.IGNORECASE,
)
_BEARER_RE = re.compile(r"Bearer\s+\S+", re.IGNORECASE)

# Inline credential: optional quotes around key and value (JSON shape
# ``"api_key": "..."`` or ``key=value``). The value may contain spaces; it
# stops at a comma/semicolon, end of string, or the next sensitive key.
_CRED_RE = re.compile(
    rf"""(?<![A-Za-z0-9_])["']?(?P<key>{_KEY_ALT})["']?\s*[:=]\s*
        ["']?(?P<val>.*?)["']?
        (?=\s*(?:[,;]|$|\s+(?:{_KEY_ALT})\s*[:=]))""",
    re.IGNORECASE | re.VERBOSE,
)

# Path segments: non-space, non-quote, non-separator. Chinese characters are
# allowed inside a segment.
_SEG = r"[^\s\"'\\/]+"
_EXT = r"\.[A-Za-z0-9]{1,6}\b"
# A space-separated continuation is absorbed only when it still looks like a
# path (contains a separator) or a file with an extension; plain words after
# the path are left alone.
_PATH_CONT = (
    rf"(?:\s+(?={_SEG}(?:[\\/]{_SEG})*(?:{_EXT}|[\\/]))"
    rf"{_SEG}(?:[\\/]{_SEG})*)*"
)
_POSIX_PATH_RE = re.compile(rf"/{_SEG}(?:/{_SEG})*{_PATH_CONT}")
_WIN_PATH_RE = re.compile(rf"[A-Za-z]:[\\/]{_SEG}(?:[\\/]{_SEG})*{_PATH_CONT}")

# Mapping keys whose values must always be masked, even when the value is a
# bare string without an inline ``key=value`` pattern.
_SENSITIVE_KEYS = frozenset(
    {
        "token",
        "access_token",
        "api_key",
        "apikey",
        "secret",
        "password",
        "passwd",
        "authorization",
        "bearer",
        "credential",
        "key",
    }
)

# Generic system directory segments that are not sample identifiers and must
# not be turned into anonymous aliases.
_GENERIC_SEGMENTS = frozenset(
    {
        "data",
        "out",
        "tmp",
        "temp",
        "mnt",
        "media",
        "home",
        "users",
        "user",
        "root",
        "opt",
        "etc",
        "var",
        "app",
        "private",
        "projects",
        "project",
        "desktop",
        "documents",
        "downloads",
        "working",
        "workspace",
        "src",
        "uniconvert",
        "shared",
        "local",
        "library",
    }
)


class FeedbackError(UniConvertError):
    """The feedback package cannot be collected or written.

    Public feedback failures derive from :class:`UniConvertError` so callers
    can catch the whole public failure family in one clause.
    """


@dataclass(slots=True)
class FeedbackOptions:
    """User-selectable packaging and redaction toggles."""

    redact_paths: bool = True
    redact_names: bool = True
    include_log: bool = True
    include_screenshot: bool = True


@dataclass(slots=True)
class ManifestEntry:
    """One archive entry in the preview manifest."""

    name: str
    size_bytes: int
    included: bool
    status: str  # included | unavailable | excluded
    note: str = ""


@dataclass(slots=True)
class FeedbackSnapshot:
    """Collected, redacted in-memory package payload."""

    category: str
    feedback_text: str
    repro_text: str
    created_at: str
    metadata: dict[str, Any]
    tasks: list[dict[str, Any]]
    batches: list[dict[str, Any]]
    ui_state: dict[str, Any]
    log_text: str | None
    screenshot: bytes | None
    options: FeedbackOptions
    name_map: dict[str, str] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    batches_available: bool = False


# --- Environment and task collection -----------------------------------------


def _now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _commit_hash() -> str | None:
    """Return the short runtime commit hash, or ``None`` when unavailable.

    Only the hash is recorded; the repository path is never included. In an
    installed (non-git) layout, ``git`` simply fails and ``None`` is returned.
    """
    try:
        from .. import __file__ as pkg_file

        root = Path(pkg_file).resolve().parents[2]
        proc = subprocess.run(
            ["git", "-C", str(root), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            timeout=2.0,
            check=False,
        )
        if proc.returncode == 0:
            head = proc.stdout.strip()
            if head:
                return head[:12]
    except (OSError, subprocess.SubprocessError, ValueError):
        pass
    return None


def _environment() -> dict[str, Any]:
    import locale
    import platform

    try:
        from .. import __version__
    except ImportError:  # pragma: no cover - defensive for odd packaging layouts
        __version__ = "unknown"

    return {
        "app_version": __version__,
        "python_version": platform.python_version(),
        "python_implementation": platform.python_implementation(),
        "system": platform.system(),
        "release": platform.release(),
        "machine": platform.machine(),
        "locale": locale.getlocale()[0] or None,
        "commit": _commit_hash(),
    }


def _json_safe(value: Any) -> Any:
    if isinstance(value, Path):
        return str(value)
    if hasattr(value, "isoformat"):
        try:
            return value.isoformat()
        except Exception:  # pragma: no cover - defensive
            return str(value)
    # Str-Enum task statuses expose a ``value``; record the plain value.
    if type(value) is not str and hasattr(value, "value"):
        return _json_safe(value.value)
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_json_safe(item) for item in value]
    # Immutable sequences/sets (e.g. BatchSummary tuples) normalize to lists
    # so they are serialized as sequences, never stringified.
    if isinstance(value, (tuple, set, frozenset)):
        return [_json_safe(item) for item in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def _task_to_dict(task: Any) -> dict[str, Any]:
    if dataclasses.is_dataclass(task) and not isinstance(task, type):
        raw = dataclasses.asdict(task)
    elif isinstance(task, dict):
        raw = dict(task)
    else:
        raw = {name: getattr(task, name, None) for name in _TASK_FIELDS}
    return {name: _json_safe(raw.get(name)) for name in _TASK_FIELDS if name in raw}


def _batch_to_dict(batch: Any) -> dict[str, Any]:
    if dataclasses.is_dataclass(batch) and not isinstance(batch, type):
        raw = dataclasses.asdict(batch)
    elif isinstance(batch, dict):
        raw = dict(batch)
    else:
        raw = {name: getattr(batch, name, None) for name in _BATCH_FIELDS}
    return {name: _json_safe(raw.get(name)) for name in _BATCH_FIELDS if name in raw}


def _snapshot_tasks(
    task_manager: Any, warnings: list[str]
) -> list[dict[str, Any]]:
    if task_manager is None:
        warnings.append("未连接任务管理器。")
        return []
    tasks_fn = getattr(task_manager, "tasks", None)
    if not callable(tasks_fn):
        warnings.append("任务管理器未提供 tasks() 接口。")
        return []
    try:
        raw_tasks = list(tasks_fn())
    except Exception as exc:  # defensive: UI must still export text-only
        warnings.append(f"任务状态读取失败：{type(exc).__name__}: {exc}")
        return []
    if not raw_tasks:
        warnings.append("当前队列为空，任务清单为空。")
    return [_task_to_dict(task) for task in raw_tasks]


def _snapshot_batches(
    task_manager: Any, warnings: list[str]
) -> tuple[list[dict[str, Any]], bool]:
    """Return (batch summaries, interface-present).

    When the manager exposes no ``batches()`` method this degrades to the
    pre-batch layout: no ``batches.json`` member is added. A present method
    that raises still records an empty list and a warning.
    """
    if task_manager is None:
        return [], False
    batches_fn = getattr(task_manager, "batches", None)
    if not callable(batches_fn):
        return [], False
    try:
        raw_batches = list(batches_fn())
    except Exception as exc:
        warnings.append(f"批次状态读取失败：{type(exc).__name__}: {exc}")
        return [], True
    return [_batch_to_dict(batch) for batch in raw_batches], True


def _task_summary(tasks: list[dict[str, Any]]) -> dict[str, int]:
    summary: dict[str, int] = {}
    for task in tasks:
        status = str(task.get("status") or "unknown")
        summary[status] = summary.get(status, 0) + 1
    summary["total"] = len(tasks)
    return summary


def _batch_summary(batches: list[dict[str, Any]]) -> dict[str, int]:
    summary: dict[str, int] = {}
    for batch in batches:
        status = str(batch.get("status") or "unknown")
        summary[status] = summary.get(status, 0) + 1
    summary["total"] = len(batches)
    return summary


def _selected_formats(
    tasks: list[dict[str, Any]], batches: list[dict[str, Any]]
) -> list[str]:
    """Reconstruct the multi-select format set across tasks and batches."""
    formats: set[str] = set()
    for task in tasks:
        fmt = task.get("output_format")
        if isinstance(fmt, str) and fmt:
            formats.add(fmt)
    for batch in batches:
        for fmt in batch.get("formats") or []:
            if isinstance(fmt, str) and fmt:
                formats.add(fmt)
    return sorted(formats)


def _read_log(task_manager: Any, limit: int) -> tuple[str | None, str | None]:
    log_fn = getattr(task_manager, "log_path", None)
    if not callable(log_fn):
        return None, "日志位置不可用，未附带日志。"
    try:
        log_path = log_fn()
    except Exception:
        return None, "日志位置不可用，未附带日志。"
    if log_path is None:
        return None, "日志路径为空，未附带日志。"
    path = Path(log_path)
    if not path.is_file():
        return None, "日志文件缺失，未附带日志。"
    try:
        data = path.read_bytes()[-limit:]
    except OSError as exc:
        return None, f"日志读取失败：{exc.strerror or exc}"
    return data.decode("utf-8", errors="replace"), None


# --- Redaction ---------------------------------------------------------------


def _collect_name_aliases(
    tasks: list[dict[str, Any]], batches: list[dict[str, Any]]
) -> dict[str, str]:
    """Alias every non-generic path component, not just the file basename.

    Vendor acquisition folders (``copper.D``) and intermediate sample
    directories are mapped to anonymous ids alongside file names, so the same
    alias is applied consistently in descriptions, reproduction notes and logs.
    Batch ``output_dir`` and ``result_paths`` are covered the same way.
    """
    aliases: dict[str, str] = {}
    counter = 1
    path_values: list[Any] = []
    for task in tasks:
        for key in ("input_path", "output_path", "result_path"):
            path_values.append(task.get(key))
    for batch in batches:
        path_values.append(batch.get("output_dir"))
        path_values.extend(batch.get("result_paths") or [])

    for value in path_values:
        if not isinstance(value, str) or not value:
            continue
        parts = [part for part in re.split(r"[\\/]+", value) if part]
        for part in parts:
            if part.lower() in _GENERIC_SEGMENTS:
                continue
            if part not in aliases:
                aliases[part] = f"sample_{counter:03d}"
                counter += 1
    return aliases


def _mask_userinfo(match: re.Match[str]) -> str:
    scheme = match.group(0).split("://", 1)[0]
    return f"{scheme}://<redacted>@"


def _mask_credential(match: re.Match[str]) -> str:
    return f"{match.group('key')}: <redacted>"


def _redact_text(
    text: str,
    name_map: dict[str, str],
    redact_paths: bool,
    redact_names: bool,
) -> str:
    if redact_names:
        for original, alias in sorted(name_map.items(), key=lambda kv: -len(kv[0])):
            text = re.sub(
                r"(?<![A-Za-z0-9_])" + re.escape(original) + r"(?![A-Za-z0-9_])",
                alias,
                text,
            )

    # Stash URLs so the path rule does not mistake a URL host/path for a local
    # absolute path. Userinfo inside the URL is masked before stashing.
    urls: list[str] = []

    def _stash_url(match: re.Match[str]) -> str:
        url = _USERINFO_RE.sub(_mask_userinfo, match.group(0))
        url = _CRED_RE.sub(_mask_credential, url)
        urls.append(url)
        return f"\x00{len(urls) - 1}\x00"

    text = _URL_RE.sub(_stash_url, text)

    # Credentials are masked regardless of the path/name toggles. Header and
    # bearer tails are masked before the generic key=value rule so no tail
    # token survives.
    text = _AUTH_HEADER_RE.sub("Authorization: <redacted>", text)
    text = _BEARER_RE.sub("Bearer <redacted>", text)
    text = _CRED_RE.sub(_mask_credential, text)
    if redact_paths:
        text = _WIN_PATH_RE.sub("<path>", text)
        text = _POSIX_PATH_RE.sub("<path>", text)

    for index, url in enumerate(urls):
        text = text.replace(f"\x00{index}\x00", url)
    return text


def _redact_structure(
    value: Any,
    name_map: dict[str, str],
    options: FeedbackOptions,
) -> Any:
    if isinstance(value, str):
        return _redact_text(
            value, name_map, options.redact_paths, options.redact_names
        )
    if isinstance(value, dict):
        redacted: dict[str, Any] = {}
        for key, item in value.items():
            if str(key).lower() in _SENSITIVE_KEYS:
                redacted[key] = "<redacted>"
            else:
                redacted[key] = _redact_structure(item, name_map, options)
        return redacted
    if isinstance(value, list):
        return [_redact_structure(item, name_map, options) for item in value]
    return value


def _render_feedback_body(category: str, text: str, repro: str) -> str:
    lines = [
        f"类别: {category}",
        f"生成时间: {_now_iso()}",
        "",
        "反馈描述:",
        text,
    ]
    if repro.strip():
        lines += ["", "复现步骤:", repro.strip()]
    return "\n".join(lines).rstrip() + "\n"


def _body_bytes(snapshot: FeedbackSnapshot) -> bytes:
    body = _render_feedback_body(
        snapshot.category, snapshot.feedback_text, snapshot.repro_text
    )
    body = _redact_text(
        body,
        snapshot.name_map,
        snapshot.options.redact_paths,
        snapshot.options.redact_names,
    )
    return body.encode("utf-8")


def _log_bytes(snapshot: FeedbackSnapshot) -> bytes | None:
    if snapshot.log_text is None:
        return None
    text = _redact_text(
        snapshot.log_text,
        snapshot.name_map,
        snapshot.options.redact_paths,
        snapshot.options.redact_names,
    )
    return text.encode("utf-8")


# --- Snapshot collection -----------------------------------------------------


def collect_snapshot(
    *,
    task_manager: Any = None,
    category: str = "other",
    feedback_text: str = "",
    repro_text: str = "",
    ui_state: dict[str, Any] | None = None,
    screenshot_bytes: bytes | None = None,
    options: FeedbackOptions | None = None,
) -> FeedbackSnapshot:
    """Collect and redact an in-memory feedback snapshot.

    Raises:
        FeedbackError: the description is empty or exceeds the length bound.
    """
    options = options or FeedbackOptions()
    text = (feedback_text or "").strip()
    if not text:
        raise FeedbackError("请填写反馈描述后再导出。")
    if len(text) > MAX_FEEDBACK_CHARS:
        raise FeedbackError(
            f"反馈描述过长（{len(text)} 字，上限 {MAX_FEEDBACK_CHARS} 字），请精简后再导出。"
        )
    return _assemble(
        task_manager=task_manager,
        category=category,
        feedback_text=text,
        repro_text=repro_text,
        ui_state=ui_state,
        screenshot_bytes=screenshot_bytes,
        options=options,
    )


def preview_snapshot(
    *,
    task_manager: Any = None,
    ui_state: dict[str, Any] | None = None,
    screenshot_bytes: bytes | None = None,
    options: FeedbackOptions | None = None,
) -> FeedbackSnapshot:
    """Draft snapshot used only for the manifest preview; text is not validated.

    The dialog calls this before the description is filled so the entry list and
    sizes can be shown up front. It never writes a ZIP.
    """
    options = options or FeedbackOptions()
    return _assemble(
        task_manager=task_manager,
        category="other",
        feedback_text="（预览）",
        repro_text="",
        ui_state=ui_state,
        screenshot_bytes=screenshot_bytes,
        options=options,
    )


def _assemble(
    *,
    task_manager: Any,
    category: str,
    feedback_text: str,
    repro_text: str,
    ui_state: dict[str, Any] | None,
    screenshot_bytes: bytes | None,
    options: FeedbackOptions,
) -> FeedbackSnapshot:
    category = category if category in CATEGORIES else "other"
    warnings: list[str] = []

    raw_tasks = _snapshot_tasks(task_manager, warnings)
    raw_batches, batches_available = _snapshot_batches(task_manager, warnings)
    name_map = _collect_name_aliases(raw_tasks, raw_batches)
    tasks = _redact_structure(raw_tasks, name_map, options)
    batches = _redact_structure(raw_batches, name_map, options)

    log_text: str | None = None
    if options.include_log:
        log_text, log_note = _read_log(task_manager, MAX_LOG_BYTES)
        if log_note:
            warnings.append(log_note)

    screenshot: bytes | None = None
    if options.include_screenshot:
        if isinstance(screenshot_bytes, bytes) and screenshot_bytes[:8] == _PNG_MAGIC:
            screenshot = screenshot_bytes
        else:
            warnings.append("截图不可用，本次仅导出文字与日志。")

    metadata: dict[str, Any] = {
        "generated_at": _now_iso(),
        "category": category,
        "environment": _environment(),
        "redaction": {
            "redact_paths": options.redact_paths,
            "redact_names": options.redact_names,
        },
        "task_summary": _task_summary(raw_tasks),
        "batch_summary": _batch_summary(raw_batches),
        "formats": _selected_formats(raw_tasks, raw_batches),
        "warnings": warnings,
    }
    metadata = _redact_structure(metadata, name_map, options)

    clean_ui_state = _redact_structure(dict(ui_state or {}), name_map, options)

    return FeedbackSnapshot(
        category=category,
        feedback_text=(feedback_text or "").strip(),
        repro_text=(repro_text or "").strip(),
        created_at=metadata["generated_at"],
        metadata=metadata,
        tasks=tasks,
        batches=batches,
        ui_state=clean_ui_state,
        log_text=log_text,
        screenshot=screenshot,
        options=options,
        name_map=name_map,
        warnings=warnings,
        batches_available=batches_available,
    )


# --- Manifest and packaging --------------------------------------------------


def _json_bytes(payload: Any) -> bytes:
    return (
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    ).encode("utf-8")


def snapshot_manifest(snapshot: FeedbackSnapshot) -> list[ManifestEntry]:
    """Return the preview manifest: each entry, its size and status.

    Entry sizes match what :func:`write_snapshot` writes into the archive.
    """
    entries: list[ManifestEntry] = []

    body = _body_bytes(snapshot)
    entries.append(ManifestEntry("feedback.txt", len(body), True, "included"))

    entries.append(
        ManifestEntry(
            "metadata.json", len(_json_bytes(snapshot.metadata)), True, "included"
        )
    )
    entries.append(
        ManifestEntry("tasks.json", len(_json_bytes(snapshot.tasks)), True, "included")
    )
    if snapshot.batches_available:
        entries.append(
            ManifestEntry(
                "batches.json",
                len(_json_bytes(snapshot.batches)),
                True,
                "included",
            )
        )
    entries.append(
        ManifestEntry(
            "ui_state.json", len(_json_bytes(snapshot.ui_state)), True, "included"
        )
    )

    log_bytes = _log_bytes(snapshot)
    if snapshot.options.include_log:
        if log_bytes is not None:
            entries.append(
                ManifestEntry(
                    "recent.log",
                    len(log_bytes),
                    True,
                    "included",
                )
            )
        else:
            entries.append(
                ManifestEntry(
                    "recent.log", 0, False, "unavailable", "日志缺失或读取失败"
                )
            )
    else:
        entries.append(
            ManifestEntry("recent.log", 0, False, "excluded", "用户未勾选日志")
        )

    if snapshot.options.include_screenshot:
        if snapshot.screenshot is not None:
            entries.append(
                ManifestEntry(
                    "screenshot.png", len(snapshot.screenshot), True, "included"
                )
            )
        else:
            entries.append(
                ManifestEntry(
                    "screenshot.png", 0, False, "unavailable", "截图失败或格式无效"
                )
            )
    else:
        entries.append(
            ManifestEntry(
                "screenshot.png", 0, False, "excluded", "用户未勾选截图"
            )
        )

    manifest_payload = {
        "generated_at": snapshot.created_at,
        "entries": [dataclasses.asdict(entry) for entry in entries],
        "warnings": snapshot.warnings,
    }
    entries.append(
        ManifestEntry(
            "MANIFEST.json", len(_json_bytes(manifest_payload)), True, "included"
        )
    )
    return entries


def _archive_bytes(snapshot: FeedbackSnapshot) -> bytes:
    entries = snapshot_manifest(snapshot)
    payload: dict[str, bytes] = {
        "feedback.txt": _body_bytes(snapshot),
        "metadata.json": _json_bytes(snapshot.metadata),
        "tasks.json": _json_bytes(snapshot.tasks),
        "ui_state.json": _json_bytes(snapshot.ui_state),
    }
    if snapshot.batches_available:
        payload["batches.json"] = _json_bytes(snapshot.batches)
    log_bytes = _log_bytes(snapshot)
    if log_bytes is not None:
        payload["recent.log"] = log_bytes
    if snapshot.screenshot is not None:
        payload["screenshot.png"] = snapshot.screenshot

    shown_entries = [entry for entry in entries if entry.name != "MANIFEST.json"]
    manifest_payload = {
        "generated_at": snapshot.created_at,
        "entries": [dataclasses.asdict(entry) for entry in shown_entries],
        "warnings": snapshot.warnings,
    }
    payload["MANIFEST.json"] = _json_bytes(manifest_payload)

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for name, data in payload.items():
            zf.writestr(name, data)
    buffer.seek(0)
    if not zipfile.is_zipfile(buffer):
        raise FeedbackError("内部错误：生成的归档不是有效 ZIP。")
    buffer.seek(0)
    return buffer.read()


def default_feedback_filename(now: datetime | None = None) -> str:
    """Timestamped archive name; never collides by itself (see resolve_unique)."""
    moment = now or datetime.now()
    return f"uniconvert-feedback-{moment.strftime('%Y%m%d-%H%M%S')}.zip"


def resolve_unique_path(path: Path | str) -> Path:
    """Return a sibling path that does not exist; append a counter on collision."""
    candidate = Path(path)
    if not candidate.exists():
        return candidate
    stem, suffix, parent = candidate.stem, candidate.suffix, candidate.parent
    counter = 1
    while True:
        next_path = parent / f"{stem}-{counter}{suffix}"
        if not next_path.exists():
            return next_path
        counter += 1


def write_snapshot(snapshot: FeedbackSnapshot, destination: Path | str) -> Path:
    """Write the snapshot to *destination* atomically.

    The target must not exist: existing files are never overwritten. Stage in
    the same directory, fsync, then ``os.replace``. Any I/O failure is raised as
    a clear :class:`FeedbackError`; the staged temporary is removed on failure.
    """
    target = Path(destination)
    parent = target.parent
    if not parent.is_dir():
        raise FeedbackError(f"保存目录不存在或不可访问：{parent}")
    if target.exists():
        raise FeedbackError(
            f"目标文件已存在，未覆盖：{target.name}。请选择新的文件名。"
        )

    archive = _archive_bytes(snapshot)
    fd: int | None = None
    staged: Path | None = None
    try:
        fd, tmp_name = tempfile.mkstemp(
            prefix=f"{target.name}.", suffix=".tmp", dir=str(parent)
        )
        staged = Path(tmp_name)
        with os.fdopen(fd, "wb") as handle:
            handle.write(archive)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(staged, target)
    except OSError as exc:
        if staged is not None:
            try:
                staged.unlink(missing_ok=True)
            except OSError:
                pass
        detail = exc.strerror or str(exc)
        raise FeedbackError(f"写入反馈包失败：{detail}") from exc
    except FeedbackError:
        if staged is not None:
            try:
                staged.unlink(missing_ok=True)
            except OSError:
                pass
        raise
    return target
