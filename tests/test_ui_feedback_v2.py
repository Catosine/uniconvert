"""Multi-format / batch feedback diagnostic package QA (v2).

Extension to ``test_ui_feedback.py`` for the batch-aware feedback contract:

* subtask fields ``batch_id`` / ``sample_key`` / ``format_role`` / ``conflict``
  survive in ``tasks.json``;
* batch summaries are restored in ``batches.json`` (id, status, formats, counts,
  result_paths, task_ids, output_dir, layout, sample_key); sequence fields stay
  sequences and are never stringified;
* ``selected_formats`` supplied through ``ui_state`` is preserved, and the
  reconstructed format set in ``metadata.formats`` matches tasks + batches;
* batch ``output_dir`` / ``result_paths`` and Chinese sample directories are
  redacted; credentials in surviving options are masked, non-whitelisted batch
  fields are dropped;
* a manager without ``batches()`` keeps the pre-batch layout (no
  ``batches.json``); a raising ``batches()`` degrades to an empty batch list
  with a warning;
* a multi-task session still produces a screenshot member while every text
  side (tasks / batches / ui_state / log) stays redacted.

This file is independent of the v1 suite: it carries its own helpers and does
not relax any v1 assertion. Every ZIP / log lives under ``tmp_path``; the
source tree is never modified. Run from the repo root::

    pytest tests/test_ui_feedback_v2.py
"""
from __future__ import annotations

import base64
import json
import os
import sys
import zipfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from uniconvert.ui import feedback as backend  # noqa: E402
from uniconvert.ui.tasks import BatchStatus  # noqa: E402

# Members the batch-aware package may write. ``batches.json`` is added on top
# of the v1 fixed set only when the manager exposes ``batches()``.
ALLOWED_MEMBERS = {
    "feedback.txt",
    "metadata.json",
    "tasks.json",
    "batches.json",
    "ui_state.json",
    "recent.log",
    "screenshot.png",
    "MANIFEST.json",
}

_PNG_1X1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR4"
    "2mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)


# --- Fakes and helpers ------------------------------------------------------


def make_task(**overrides: Any) -> SimpleNamespace:
    """A subtask mirroring the ConversionTask batch-aware field contract."""
    base: dict[str, Any] = dict(
        id="t1",
        input_path="/data/项目样本/copper.D/run.ms1",
        output_path="/data/out/copper.mzml",
        output_format="mzml",
        status="succeeded",
        batch_id="b1",
        sample_key="copper.D",
        format_role="primary",
        conflict=False,
        error=None,
        error_kind=None,
        result_path=None,
        reader_options=None,
        writer_options=None,
    )
    base.update(overrides)
    return SimpleNamespace(**base)


def make_batch(**overrides: Any) -> SimpleNamespace:
    """A batch summary mirroring the BatchSummary contract.

    Sequence fields default to tuples, matching the real immutable
    ``BatchSummary`` (``formats`` / ``task_ids`` / ``result_paths`` are
    tuples). The backend must normalize tuples to lists before serialization.
    """
    base: dict[str, Any] = dict(
        id="b1",
        status="partial",
        formats=("mzml", "mgf", "ms1"),
        counts={"succeeded": 2, "failed": 1},
        result_paths=(
            "/data/out/copper.mzml",
            "/data/out/copper.mgf",
        ),
        task_ids=("t1", "t2", "t3"),
        output_dir="/data/项目样本/copper.D/out",
        layout="per_format",
        sample_key="copper.D",
    )
    base.update(overrides)
    return SimpleNamespace(**base)


class BatchManager:
    """In-memory manager exposing ``tasks()`` / ``batches()`` / ``log_path()``."""

    def __init__(
        self,
        tasks: list[Any] | None = None,
        batches: list[Any] | None = None,
        *,
        batches_error: Exception | None = None,
        log_path: Any = None,
    ) -> None:
        self._tasks = list(tasks or [])
        self._batches = list(batches or [])
        self._batches_error = batches_error
        self._log_path = log_path

    def tasks(self) -> list[Any]:
        return list(self._tasks)

    def batches(self) -> list[Any]:
        if self._batches_error is not None:
            raise self._batches_error
        return list(self._batches)

    def log_path(self) -> Any:
        return self._log_path


class LegacyManager:
    """Pre-batch manager: exposes ``tasks()`` / ``log_path()`` only, no
    ``batches`` attribute at all (the interface the backend must keep working).
    """

    def __init__(self, tasks: list[Any] | None = None) -> None:
        self._tasks = list(tasks or [])

    def tasks(self) -> list[Any]:
        return list(self._tasks)

    def log_path(self) -> Any:
        return None


def read_zip(path: Path) -> dict[str, bytes]:
    with zipfile.ZipFile(path) as zf:
        assert zf.testzip() is None, "archive CRC check failed"
        return {info.filename: zf.read(info.filename) for info in zf.infolist()}


def text_members(archive: dict[str, bytes]) -> dict[str, str]:
    return {
        name: data.decode("utf-8", errors="replace")
        for name, data in archive.items()
        if name != "screenshot.png"
    }


def all_text(archive: dict[str, bytes]) -> str:
    return "\n".join(text_members(archive).values())


def _package(
    tmp_path: Path,
    *,
    tasks: list[Any] | None = None,
    batches: list[Any] | None = None,
    ui_state: dict[str, Any] | None = None,
    feedback_text: str = "多格式转换反馈",
    screenshot: bytes | None = None,
    manager: BatchManager | None = None,
    options: backend.FeedbackOptions | None = None,
) -> dict[str, bytes]:
    manager = manager or BatchManager(
        tasks=tasks, batches=batches, log_path=tmp_path / "app.log"
    )
    (tmp_path / "app.log").write_text("log line\n", encoding="utf-8")
    snap = backend.collect_snapshot(
        feedback_text=feedback_text,
        ui_state=ui_state,
        task_manager=manager,
        screenshot_bytes=screenshot,
        options=options,
    )
    archive_path = tmp_path / "batch-feedback.zip"
    backend.write_snapshot(snap, archive_path)
    return read_zip(archive_path)


# --- A. Subtask and batch state restoration --------------------------------


def test_subtasks_carry_batch_link_and_roles(tmp_path: Path) -> None:
    tasks = [
        make_task(id="t1", output_format="mzml", format_role="primary"),
        make_task(
            id="t2", output_format="mgf", format_role="sidecar", conflict=True,
            status="succeeded",
        ),
        make_task(
            id="t3", output_format="ms1", status="failed",
            error="FormatError: nope", error_kind="format", conflict=False,
        ),
    ]
    archive = _package(tmp_path, tasks=tasks)
    subtasks = json.loads(archive["tasks.json"].decode("utf-8"))
    by_id = {t["id"]: t for t in subtasks}

    assert set(by_id) == {"t1", "t2", "t3"}
    for t in subtasks:
        assert t["batch_id"] == "b1"
        assert "sample_key" in t
        assert "format_role" in t
        assert "conflict" in t

    assert by_id["t1"]["format_role"] == "primary"
    assert by_id["t2"]["format_role"] == "sidecar"
    assert by_id["t2"]["conflict"] is True
    assert by_id["t3"]["status"] == "failed"
    assert by_id["t3"]["error_kind"] == "format"
    assert by_id["t3"]["output_format"] == "ms1"


def test_batch_summary_fields_restored(tmp_path: Path) -> None:
    batch = make_batch(status=BatchStatus.PARTIAL)
    archive = _package(tmp_path, batches=[batch])
    batches = json.loads(archive["batches.json"].decode("utf-8"))
    assert len(batches) == 1
    b = batches[0]

    assert b["id"] == "b1"
    # Str-Enum batch status normalizes to its plain string value.
    assert b["status"] == "partial"
    assert b["layout"] == "per_format"
    assert b["counts"] == {"succeeded": 2, "failed": 1}

    # Sequence fields stay sequences; they must never be stringified tuples.
    assert isinstance(b["formats"], list)
    assert b["formats"] == ["mzml", "mgf", "ms1"]
    assert isinstance(b["task_ids"], list)
    assert b["task_ids"] == ["t1", "t2", "t3"]
    assert isinstance(b["result_paths"], list)
    assert len(b["result_paths"]) == 2


def test_batch_sequence_fields_preserved_when_supplied_as_list(
    tmp_path: Path,
) -> None:
    batch = make_batch(
        formats=["mzml", "mgf"],
        task_ids=["t1", "t2"],
        result_paths=["/data/out/a.mzml", "/data/out/b.mgf"],
    )
    archive = _package(tmp_path, batches=[batch])
    b = json.loads(archive["batches.json"].decode("utf-8"))[0]
    assert b["formats"] == ["mzml", "mgf"]
    assert b["task_ids"] == ["t1", "t2"]
    assert len(b["result_paths"]) == 2


def test_metadata_batch_summary_counts_by_status(tmp_path: Path) -> None:
    batches = [
        make_batch(id="b1", status="succeeded"),
        make_batch(id="b2", status="partial"),
        make_batch(id="b3", status="failed"),
    ]
    archive = _package(tmp_path, batches=batches)
    metadata = json.loads(archive["metadata.json"].decode("utf-8"))
    summary = metadata["batch_summary"]
    assert summary["total"] == 3
    assert summary["succeeded"] == 1
    assert summary["partial"] == 1
    assert summary["failed"] == 1


# --- B. Format selection preservation --------------------------------------


def test_ui_state_selected_formats_are_preserved(tmp_path: Path) -> None:
    ui_state = {
        "selected_formats": ["mzml", "mgf", "ms1"],
        "pending_inputs": ["/data/项目样本/copper.D/run.ms1"],
        "output_root": "/data/项目样本/out",
        "current_batch": "b1",
        "task": "t2",
    }
    archive = _package(tmp_path, ui_state=ui_state)
    state = json.loads(archive["ui_state.json"].decode("utf-8"))

    # The user's multi-select survives verbatim; it is neither dropped nor
    # coerced into an alias.
    assert state["selected_formats"] == ["mzml", "mgf", "ms1"]
    assert state["current_batch"] == "b1"
    assert state["task"] == "t2"
    # Path-bearing state fields are redacted.
    assert "copper.D" not in json.dumps(state, ensure_ascii=False)
    assert "/data/项目样本" not in json.dumps(state, ensure_ascii=False)


def test_metadata_reconstructs_format_set_across_tasks_and_batches(
    tmp_path: Path,
) -> None:
    tasks = [
        make_task(id="t1", output_format="mzml"),
        make_task(id="t2", output_format="mgf"),
    ]
    batches = [make_batch(formats=("ms1", "mzml"))]
    archive = _package(tmp_path, tasks=tasks, batches=batches)
    metadata = json.loads(archive["metadata.json"].decode("utf-8"))
    assert metadata["formats"] == ["mgf", "ms1", "mzml"]


# --- C. Path / sample / credential redaction -------------------------------


def test_batch_output_dir_and_result_paths_redacted(tmp_path: Path) -> None:
    batch = make_batch(
        output_dir="/data/项目样本/copper.D/out",
        result_paths=(
            "/data/项目样本/copper.D/copper.mzml",
            "/data/项目样本/copper.D/copper.mgf",
        ),
    )
    archive = _package(tmp_path, batches=[batch])
    blob = all_text(archive)
    # Absolute batch paths and the Chinese sample directory must not survive.
    assert "/data/项目样本" not in blob
    assert "copper.D" not in blob
    assert "项目样本" not in blob


def test_batch_and_task_credentials_masked(tmp_path: Path) -> None:
    tasks = [
        make_task(
            reader_options={"api_key": "AK-SECRET-1", "timeout": 5},
            writer_options={"password": "PW-SECRET-2"},
        )
    ]
    # Non-whitelisted batch option carries a secret; the field must be dropped
    # wholesale rather than leaked.
    batch = make_batch(
        reader_options={"token": "TOK-SECRET-3"},
        writer_options={"secret": "SC-SECRET-5"},
    )
    ui_state = {"note": "Authorization: Bearer BR-SECRET-4"}
    archive = _package(tmp_path, tasks=tasks, batches=[batch], ui_state=ui_state)
    blob = all_text(archive)

    for marker in (
        "AK-SECRET-1",
        "PW-SECRET-2",
        "TOK-SECRET-3",
        "SC-SECRET-5",
        "BR-SECRET-4",
    ):
        assert marker not in blob, f"credential leaked: {marker}"

    # The dropped batch option keys must not reappear in batches.json.
    batches = json.loads(archive["batches.json"].decode("utf-8"))[0]
    assert "reader_options" not in batches
    assert "writer_options" not in batches


def test_batch_whitelist_drops_unknown_fields(tmp_path: Path) -> None:
    batch = make_batch(
        overwrite=True,
        input_count=3,
        subtask_count=3,
        succeeded=2,
        failed=1,
    )
    archive = _package(tmp_path, batches=[batch])
    b = json.loads(archive["batches.json"].decode("utf-8"))[0]
    allowed = {
        "id", "status", "formats", "counts", "result_paths",
        "task_ids", "output_dir", "layout", "sample_key",
    }
    assert set(b) == allowed


# --- D. Backward compatibility and degradation ------------------------------


def test_old_interface_without_batches_member_is_compatible(tmp_path: Path) -> None:
    manager = LegacyManager(tasks=[make_task()])
    snap = backend.collect_snapshot(
        feedback_text="x", task_manager=manager,
    )
    assert snap.batches_available is False
    assert snap.batches == []
    assert snap.metadata["batch_summary"] == {"total": 0}

    archive_path = tmp_path / "legacy.zip"
    backend.write_snapshot(snap, archive_path)
    archive = read_zip(archive_path)
    assert "batches.json" not in archive
    assert set(archive) <= ALLOWED_MEMBERS


def test_batches_method_raise_degrades_to_empty_list_with_warning(
    tmp_path: Path,
) -> None:
    manager = BatchManager(
        tasks=[make_task()], batches_error=RuntimeError("batch boom"),
    )
    snap = backend.collect_snapshot(feedback_text="x", task_manager=manager)
    assert snap.batches_available is True
    assert snap.batches == []
    assert any("批次状态读取失败" in w for w in snap.warnings)

    archive_path = tmp_path / "raise.zip"
    backend.write_snapshot(snap, archive_path)
    archive = read_zip(archive_path)
    batches = json.loads(archive["batches.json"].decode("utf-8"))
    assert batches == []


# --- E. Multi-task screenshot package ---------------------------------------


def test_multitask_screenshot_package_text_side_redacted(tmp_path: Path) -> None:
    tasks = [
        make_task(id="t1", output_format="mzml",
                  reader_options={"api_key": "AK-SECRET-1"}),
        make_task(id="t2", output_format="mgf", conflict=True),
        make_task(id="t3", output_format="ms1", status="failed"),
    ]
    batches = [make_batch()]
    archive = _package(
        tmp_path, tasks=tasks, batches=batches, screenshot=_PNG_1X1,
    )

    # Screenshot member carries the supplied opaque PNG bytes.
    assert archive["screenshot.png"] == _PNG_1X1
    assert archive["screenshot.png"][:8] == backend._PNG_MAGIC

    # Text side stays redacted even with several subtasks and a batch.
    blob = all_text(archive)
    assert "AK-SECRET-1" not in blob
    assert "copper.D" not in blob
    subtasks = json.loads(archive["tasks.json"].decode("utf-8"))
    assert len(subtasks) == 3
