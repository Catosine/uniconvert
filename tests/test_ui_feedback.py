"""Comprehensive tests for the local feedback / diagnostic ZIP package.

Scope (backend :mod:`uniconvert.ui.feedback`, dialog
:mod:`uniconvert.ui.feedback_dialog`, task contract from
:mod:`uniconvert.ui.tasks`):

* input validation: empty description, 8000-char boundary and overlong input;
* task snapshots: no manager, manager without ``tasks()``, raising manager,
  empty queue, running / succeeded / failed / cancelled tasks;
* log handling: missing method, empty path, missing file, unreadable file,
  optional inclusion and tail truncation;
* screenshot: invalid bytes degrade to a text-only ZIP, valid PNG is included,
  unchecked screenshot is excluded;
* packaging: atomic write, visible :class:`FeedbackError`, unique filenames,
  concurrent exports without shared buffers or temp leftovers;
* manifest: preview entry sizes match the archived members, optional entries
  are absent from the archive;
* security: planted tokens / Bearer / Basic / api_key / password /
  credentials (including spaced values and inline JSON) must not survive in
  any text member; URL userinfo is masked while scheme/host/path are kept;
  URLs and plain Chinese/common words are not over-redacted; no internal
  absolute paths, repo path, source markers, raw samples or converted
  outputs; version + commit recorded;
* sample identity: acquisition folders and intermediate directories are
  aliased consistently; generic system segments are not turned into aliases;
* redaction toggles behave honestly (off retains, on masks; metadata flags
  mirror the actual option state);
* the dialog preview, error paths and the optional
  ``grab_feedback_pixmap(redact_paths, redact_names)`` hook (plus its
  None / null-pixmap / raising / missing-hook degradation) are exercised on
  an offscreen Qt platform.

Every ZIP, screenshot and log lives under ``tmp_path``; the source tree is
never modified. Run from the repo root::

    pytest tests/test_ui_feedback.py
"""
from __future__ import annotations

import base64
import json
import os
import stat
import sys
import threading
import zipfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

# Offscreen Qt: the dialog tests must run without a display.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QPixmap  # noqa: E402
from PySide6.QtWidgets import QWidget  # noqa: E402

from uniconvert.exceptions import UniConvertError  # noqa: E402
from uniconvert.ui import feedback as backend  # noqa: E402
from uniconvert.ui import feedback_dialog as dialog_mod  # noqa: E402
from uniconvert.ui.tasks import TaskManager  # noqa: E402

# --- Fixed archive contract -------------------------------------------------

ALLOWED_MEMBERS = {
    "feedback.txt",
    "metadata.json",
    "tasks.json",
    "ui_state.json",
    "recent.log",
    "screenshot.png",
    "MANIFEST.json",
}

# Minimal valid 1x1 PNG (8-byte PNG magic required by the backend).
_PNG_1X1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR4"
    "2mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)

# Planted secret markers. Each marker value must be absent from every archive
# text member after redaction. The left-hand label records how it was planted.
_SECRET_MARKERS = [
    "AK-SECRET-1",   # api_key=AK-SECRET-1
    "PW-SECRET-2",   # password=PW-SECRET-2
    "TOK-SECRET-3",  # token=TOK-SECRET-3
    "BR-SECRET-4",   # Authorization: Bearer BR-SECRET-4
    "SC-SECRET-5",   # secret=SC-SECRET-5
    "CR-SECRET-6",   # credential=CR-SECRET-6
    "JSON-SECRET-7",  # "api_key": "JSON-SECRET-7" (inline JSON text)
    "BR-SECRET-8",   # dict value: Authorization: Bearer BR-SECRET-8
]


# --- Fakes and helpers ------------------------------------------------------


def make_task(**overrides: Any) -> SimpleNamespace:
    """A plain-object task mirroring the ConversionTask field contract."""
    base: dict[str, Any] = dict(
        id="t1",
        input_path="/data/copper.D/run.ms1",
        output_path="/data/out/copper.mzml",
        output_format="mzml",
        status="queued",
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
        reader_options=None,
        writer_options=None,
        created_at=0.0,
        started_at=None,
        finished_at=None,
        heartbeat_at=None,
        stalled=False,
    )
    base.update(overrides)
    return SimpleNamespace(**base)


class FakeManager:
    """In-memory task manager exposing the ``tasks()`` / ``log_path()`` contract."""

    def __init__(
        self,
        tasks: list[Any] | None = None,
        log_path: Any = None,
        *,
        tasks_error: Exception | None = None,
        has_log_path: bool = True,
    ) -> None:
        self._tasks = list(tasks or [])
        self._log_path = log_path
        self._tasks_error = tasks_error
        self._has_log_path = has_log_path

    def tasks(self) -> list[Any]:
        if self._tasks_error is not None:
            raise self._tasks_error
        return list(self._tasks)

    def log_path(self) -> Any:
        if not self._has_log_path:
            raise AttributeError("no log_path")
        return self._log_path


def read_zip(path: Path) -> dict[str, bytes]:
    """Extract every member of ``path`` into ``{name: bytes}`` (tmp_path only)."""
    with zipfile.ZipFile(path) as zf:
        assert zf.testzip() is None, "archive CRC check failed"
        return {info.filename: zf.read(info.filename) for info in zf.infolist()}


def text_members(archive: dict[str, bytes]) -> dict[str, str]:
    out: dict[str, str] = {}
    for name, data in archive.items():
        if name == "screenshot.png":
            continue
        out[name] = data.decode("utf-8", errors="replace")
    return out


def all_text(archive: dict[str, bytes]) -> str:
    return "\n".join(text_members(archive).values())


@pytest.fixture(scope="session")
def qapp():
    """Offscreen QApplication, created once per session."""
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    yield app


# --- A. Description validation ---------------------------------------------


def test_empty_description_is_rejected() -> None:
    for blank in ("", "   ", "\n\t ", None):
        with pytest.raises(backend.FeedbackError) as exc:
            backend.collect_snapshot(feedback_text=blank)
        assert "描述" in str(exc.value)


def test_eight_thousand_chars_boundary_is_accepted() -> None:
    snap = backend.collect_snapshot(feedback_text="a" * backend.MAX_FEEDBACK_CHARS)
    assert len(snap.feedback_text) == backend.MAX_FEEDBACK_CHARS


def test_eight_thousand_one_chars_is_rejected() -> None:
    with pytest.raises(backend.FeedbackError) as exc:
        backend.collect_snapshot(
            feedback_text="a" * (backend.MAX_FEEDBACK_CHARS + 1)
        )
    message = str(exc.value)
    assert str(backend.MAX_FEEDBACK_CHARS + 1) in message
    assert str(backend.MAX_FEEDBACK_CHARS) in message


def test_unknown_category_falls_back_to_other() -> None:
    snap = backend.collect_snapshot(feedback_text="x", category="nope")
    assert snap.category == "other"


def test_preview_snapshot_does_not_validate_text() -> None:
    # The dialog calls this before a description exists; it must never raise on
    # an empty body and must never write a ZIP.
    snap = backend.preview_snapshot()
    assert snap.feedback_text == "（预览）"
    entries = backend.snapshot_manifest(snap)
    assert {e.name for e in entries} == ALLOWED_MEMBERS


# --- B. Task snapshots ------------------------------------------------------


def test_no_task_manager_warns_and_yields_empty_tasks() -> None:
    snap = backend.collect_snapshot(feedback_text="x", task_manager=None)
    assert snap.tasks == []
    assert any("任务管理器" in w for w in snap.warnings)


def test_manager_without_tasks_method_warns() -> None:
    class NoTasks:
        def log_path(self) -> None:
            return None

    snap = backend.collect_snapshot(feedback_text="x", task_manager=NoTasks())
    assert snap.tasks == []
    assert any("tasks()" in w or "接口" in w for w in snap.warnings)


def test_tasks_method_raising_degrades_to_text_only() -> None:
    manager = FakeManager(tasks_error=RuntimeError("boom"))
    snap = backend.collect_snapshot(feedback_text="x", task_manager=manager)
    assert snap.tasks == []
    assert any("读取失败" in w for w in snap.warnings)


def test_empty_queue_warns() -> None:
    snap = backend.collect_snapshot(
        feedback_text="x", task_manager=FakeManager(tasks=[])
    )
    assert snap.tasks == []
    assert any("队列" in w for w in snap.warnings)


def test_running_succeeded_failed_cancelled_tasks_are_summarized() -> None:
    tasks = [
        make_task(id="r", status="reading", phase_detail="读取元数据"),
        make_task(id="c", status="converting", progress_current=3, progress_total=10),
        make_task(id="ok", status="succeeded", result_path="/data/out/ok.mzml",
                  spectra_written=12),
        make_task(id="bad", status="failed", error="FormatError: nope",
                   error_kind="format"),
        make_task(id="cx", status="cancelled", error="已取消", error_kind="cancelled"),
    ]
    snap = backend.collect_snapshot(
        feedback_text="x", task_manager=FakeManager(tasks=tasks)
    )
    by_id = {t["id"]: t for t in snap.tasks}
    assert set(by_id) == {"r", "c", "ok", "bad", "cx"}
    summary = snap.metadata["task_summary"]
    assert summary["total"] == 5
    assert summary["reading"] == 1
    assert summary["converting"] == 1
    assert summary["succeeded"] == 1
    assert summary["failed"] == 1
    assert summary["cancelled"] == 1
    # Failed diagnosis keeps class name + message only.
    assert by_id["bad"]["error_kind"] == "format"
    assert "FormatError" in by_id["bad"]["error"]


def test_real_task_manager_contract_integration(tmp_path: Path) -> None:
    manager = TaskManager(state_dir=tmp_path)
    try:
        manager.add(["/data/copper.D"], tmp_path / "out", "mzml")
        snap = backend.collect_snapshot(
            feedback_text="x", task_manager=manager
        )
        assert len(snap.tasks) == 1
        assert manager.log_path() == manager._log_path
    finally:
        manager.shutdown()


# --- C. Log handling ---------------------------------------------------------


def _write_log(tmp_path: Path, text: str, name: str = "app.log") -> Path:
    log = tmp_path / name
    log.write_text(text, encoding="utf-8")
    return log


def test_log_without_manager_method_warns(tmp_path: Path) -> None:
    class NoLog:
        def tasks(self) -> list[Any]:
            return []

    snap = backend.collect_snapshot(
        feedback_text="x", task_manager=NoLog(),
        options=backend.FeedbackOptions(include_log=True),
    )
    assert snap.log_text is None
    assert any("日志" in w for w in snap.warnings)


def test_log_path_none_warns() -> None:
    snap = backend.collect_snapshot(
        feedback_text="x",
        task_manager=FakeManager(log_path=None),
    )
    assert snap.log_text is None
    assert any("日志路径为空" in w for w in snap.warnings)


def test_missing_log_file_warns(tmp_path: Path) -> None:
    manager = FakeManager(log_path=tmp_path / "absent.log")
    snap = backend.collect_snapshot(feedback_text="x", task_manager=manager)
    assert snap.log_text is None
    assert any("日志文件缺失" in w for w in snap.warnings)


def test_unreadable_log_file_warns(tmp_path: Path) -> None:
    if os.geteuid() == 0:
        pytest.skip("root bypasses permission bits")
    log = _write_log(tmp_path, "secret line\n")
    os.chmod(log, 0o000)
    try:
        snap = backend.collect_snapshot(
            feedback_text="x", task_manager=FakeManager(log_path=log)
        )
        assert snap.log_text is None
        assert any("日志读取失败" in w for w in snap.warnings)
    finally:
        os.chmod(log, stat.S_IRUSR | stat.S_IWUSR)


def test_log_included_and_redacted(tmp_path: Path) -> None:
    log = _write_log(
        tmp_path,
        "input=/data/copper.D/run.ms1 token=TOK-SECRET-3\n",
    )
    snap = backend.collect_snapshot(
        feedback_text="x", task_manager=FakeManager(log_path=log)
    )
    assert snap.log_text is not None
    archive_path = tmp_path / "pkg.zip"
    backend.write_snapshot(snap, archive_path)
    members = read_zip(archive_path)
    assert "recent.log" in members
    recent = members["recent.log"].decode("utf-8")
    assert "TOK-SECRET-3" not in recent


def test_log_tail_is_truncated_to_max_bytes(tmp_path: Path) -> None:
    payload = ("行" * 100 + "\n") * 10000
    log = _write_log(tmp_path, payload)
    snap = backend.collect_snapshot(
        feedback_text="x", task_manager=FakeManager(log_path=log)
    )
    archive_path = tmp_path / "pkg.zip"
    backend.write_snapshot(snap, archive_path)
    recent = read_zip(archive_path)["recent.log"]
    assert len(recent) <= backend.MAX_LOG_BYTES


def test_log_excluded_when_unchecked(tmp_path: Path) -> None:
    log = _write_log(tmp_path, "should not be packaged\n")
    options = backend.FeedbackOptions(include_log=False)
    snap = backend.collect_snapshot(
        feedback_text="x", task_manager=FakeManager(log_path=log), options=options
    )
    entries = {e.name: e for e in backend.snapshot_manifest(snap)}
    assert entries["recent.log"].status == "excluded"
    assert entries["recent.log"].included is False

    archive_path = tmp_path / "pkg.zip"
    backend.write_snapshot(snap, archive_path)
    assert "recent.log" not in read_zip(archive_path)


# --- D. Screenshot handling -------------------------------------------------


def test_invalid_screenshot_bytes_degrade_to_text_only() -> None:
    snap = backend.collect_snapshot(
        feedback_text="x", screenshot_bytes=b"not a png"
    )
    assert snap.screenshot is None
    assert any("截图不可用" in w for w in snap.warnings)
    entries = {e.name: e for e in backend.snapshot_manifest(snap)}
    assert entries["screenshot.png"].status == "unavailable"


def test_valid_png_screenshot_is_included(tmp_path: Path) -> None:
    snap = backend.collect_snapshot(
        feedback_text="x", screenshot_bytes=_PNG_1X1
    )
    assert snap.screenshot == _PNG_1X1
    archive_path = tmp_path / "pkg.zip"
    backend.write_snapshot(snap, archive_path)
    members = read_zip(archive_path)
    assert members["screenshot.png"] == _PNG_1X1


def test_screenshot_excluded_when_unchecked(tmp_path: Path) -> None:
    options = backend.FeedbackOptions(include_screenshot=False)
    snap = backend.collect_snapshot(
        feedback_text="x", screenshot_bytes=_PNG_1X1, options=options
    )
    entries = {e.name: e for e in backend.snapshot_manifest(snap)}
    assert entries["screenshot.png"].status == "excluded"
    archive_path = tmp_path / "pkg.zip"
    backend.write_snapshot(snap, archive_path)
    assert "screenshot.png" not in read_zip(archive_path)


def test_text_only_package_still_builds_without_screenshot(tmp_path: Path) -> None:
    snap = backend.collect_snapshot(feedback_text="只有文字")
    archive_path = tmp_path / "text-only.zip"
    backend.write_snapshot(snap, archive_path)
    members = read_zip(archive_path)
    assert "screenshot.png" not in members
    assert "feedback.txt" in members
    assert "metadata.json" in members


# --- E. Packaging, atomicity, concurrency, unique names --------------------


def test_write_snapshot_returns_target_and_creates_valid_zip(tmp_path: Path) -> None:
    snap = backend.collect_snapshot(feedback_text="x")
    target = tmp_path / "diag.zip"
    result = backend.write_snapshot(snap, target)
    assert result == target
    assert target.is_file()
    members = read_zip(target)
    assert ALLOWED_MEMBERS >= set(members)


def test_existing_target_is_not_overwritten(tmp_path: Path) -> None:
    snap = backend.collect_snapshot(feedback_text="x")
    target = tmp_path / "diag.zip"
    backend.write_snapshot(snap, target)
    original = target.read_bytes()
    with pytest.raises(backend.FeedbackError) as exc:
        backend.write_snapshot(snap, target)
    assert "已存在" in str(exc.value)
    assert target.read_bytes() == original


def test_missing_parent_directory_raises_visible_error(tmp_path: Path) -> None:
    snap = backend.collect_snapshot(feedback_text="x")
    target = tmp_path / "no_such_dir" / "diag.zip"
    with pytest.raises(backend.FeedbackError) as exc:
        backend.write_snapshot(snap, target)
    assert "目录" in str(exc.value)
    assert not target.exists()


def test_readonly_directory_raises_and_leaves_no_stage(tmp_path: Path) -> None:
    if os.geteuid() == 0:
        pytest.skip("root bypasses permission bits")
    ro = tmp_path / "readonly"
    ro.mkdir()
    os.chmod(ro, 0o555)
    try:
        snap = backend.collect_snapshot(feedback_text="x")
        with pytest.raises(backend.FeedbackError) as exc:
            backend.write_snapshot(snap, ro / "diag.zip")
        assert "写入反馈包失败" in str(exc.value)
        assert list(ro.glob("*.tmp")) == []
        assert not (ro / "diag.zip").exists()
    finally:
        os.chmod(ro, stat.S_IRWXU)


def test_feedback_error_is_public_failure_family() -> None:
    assert issubclass(backend.FeedbackError, UniConvertError)


def test_resolve_unique_path_appends_counter_on_collision(tmp_path: Path) -> None:
    first = tmp_path / "diag.zip"
    first.write_bytes(b"x")
    second = backend.resolve_unique_path(first)
    assert second == tmp_path / "diag-1.zip"
    second.write_bytes(b"x")
    third = backend.resolve_unique_path(first)
    assert third == tmp_path / "diag-2.zip"
    # A non-existing path is returned untouched.
    fresh = backend.resolve_unique_path(tmp_path / "other.zip")
    assert fresh == tmp_path / "other.zip"


def test_concurrent_exports_are_isolated_and_leave_no_tmp_leftover(
    tmp_path: Path,
) -> None:
    manager = FakeManager(tasks=[])
    snapshots = [
        backend.collect_snapshot(feedback_text=f"并发反馈编号 {i}", task_manager=manager)
        for i in range(6)
    ]
    targets = [tmp_path / f"concurrent-{i}.zip" for i in range(6)]

    def _write(snap: backend.FeedbackSnapshot, dest: Path) -> None:
        backend.write_snapshot(snap, dest)

    threads = [
        threading.Thread(target=_write, args=(s, d))
        for s, d in zip(snapshots, targets)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    bodies: dict[int, str] = {}
    for i, dest in enumerate(targets):
        assert dest.is_file(), f"missing {dest}"
        members = read_zip(dest)
        bodies[i] = members["feedback.txt"].decode("utf-8")

    for i, body in bodies.items():
        assert f"并发反馈编号 {i}" in body
        for j, other in bodies.items():
            if i != j:
                assert f"并发反馈编号 {j}" not in body

    assert list(tmp_path.glob("*.tmp")) == []


def test_manifest_preview_sizes_match_archived_members(tmp_path: Path) -> None:
    log = tmp_path / "app.log"
    log.write_text("日志内容\n", encoding="utf-8")
    snap = backend.collect_snapshot(
        feedback_text="x",
        task_manager=FakeManager(log_path=log),
        screenshot_bytes=_PNG_1X1,
    )
    entries = backend.snapshot_manifest(snap)
    archive_path = tmp_path / "pkg.zip"
    backend.write_snapshot(snap, archive_path)
    members = read_zip(archive_path)

    for entry in entries:
        if entry.status == "included":
            assert entry.name in members, f"{entry.name} missing from archive"
            assert entry.size_bytes == len(members[entry.name]), (
                f"{entry.name}: preview {entry.size_bytes} != archived "
                f"{len(members[entry.name])}"
            )
        else:
            assert entry.name not in members, (
                f"{entry.name} should be absent ({entry.status})"
            )


def test_archive_member_names_are_restricted(tmp_path: Path) -> None:
    snap = backend.collect_snapshot(feedback_text="x")
    archive_path = tmp_path / "pkg.zip"
    backend.write_snapshot(snap, archive_path)
    names = set(read_zip(archive_path))
    assert names <= ALLOWED_MEMBERS


def test_metadata_records_version_and_commit_without_repo_path(tmp_path: Path) -> None:
    snap = backend.collect_snapshot(feedback_text="x")
    env = snap.metadata["environment"]
    assert env["app_version"]
    # Commit is either a short hex hash or None in a non-git install.
    assert env["commit"] is None or (
        isinstance(env["commit"], str) and len(env["commit"]) == 12
    )
    archive_path = tmp_path / "pkg.zip"
    backend.write_snapshot(snap, archive_path)
    blob = all_text(read_zip(archive_path))
    assert str(ROOT) not in blob
    assert str(SRC) not in blob


# --- F. Redaction and security ---------------------------------------------


def _package_with_secrets(tmp_path: Path, **kwargs: Any) -> dict[str, bytes]:
    log = tmp_path / "app.log"
    log.write_text("log line\n", encoding="utf-8")
    snap = backend.collect_snapshot(
        feedback_text=kwargs.pop("feedback_text", "x"),
        repro_text=kwargs.pop("repro_text", ""),
        ui_state=kwargs.pop("ui_state", None),
        task_manager=FakeManager(log_path=log, tasks=kwargs.pop("tasks", [])),
        options=kwargs.pop("options", None),
    )
    archive_path = tmp_path / "secrets.zip"
    backend.write_snapshot(snap, archive_path)
    return read_zip(archive_path)


def test_dict_level_secrets_are_masked_in_options_and_state() -> None:
    tasks = [
        make_task(
            reader_options={"api_key": "AK-SECRET-1", "timeout": 5},
            writer_options={"password": "PW-SECRET-2"},
        )
    ]
    state = {"token": "TOK-SECRET-3", "window_title": "主窗口"}
    snap = backend.collect_snapshot(
        feedback_text="x", ui_state=state,
        task_manager=FakeManager(tasks=tasks),
    )
    blob = json.dumps(snap.tasks, ensure_ascii=False) + json.dumps(
        snap.ui_state, ensure_ascii=False
    )
    for marker in ("AK-SECRET-1", "PW-SECRET-2", "TOK-SECRET-3"):
        assert marker not in blob


def test_query_string_credentials_masked_in_free_text(tmp_path: Path) -> None:
    body = (
        "配置: api_key=AK-SECRET-1 password=PW-SECRET-2 token=TOK-SECRET-3 "
        "secret=SC-SECRET-5 credential=CR-SECRET-6"
    )
    archive = _package_with_secrets(tmp_path, feedback_text=body)
    blob = all_text(archive)
    for marker in ("AK-SECRET-1", "PW-SECRET-2", "TOK-SECRET-3",
                   "SC-SECRET-5", "CR-SECRET-6"):
        assert marker not in blob, f"leaked: {marker}"


def test_bare_bearer_token_masked_in_text(tmp_path: Path) -> None:
    archive = _package_with_secrets(
        tmp_path, feedback_text="请求头携带 Bearer BR-SECRET-4"
    )
    assert "BR-SECRET-4" not in all_text(archive)


def test_authorization_bearer_header_tail_is_masked(tmp_path: Path) -> None:
    # Regression guard: the full ``Authorization: Bearer <token>`` header must
    # be masked as a unit, leaving no trailing credential behind.
    archive = _package_with_secrets(
        tmp_path, feedback_text="Authorization: Bearer BR-SECRET-4"
    )
    assert "BR-SECRET-4" not in all_text(archive)


def test_inline_json_credential_in_free_text_is_masked(tmp_path: Path) -> None:
    # Regression guard: a flattened JSON fragment ``"api_key": "..."`` must
    # mask its value even with quotes around the key and value.
    archive = _package_with_secrets(
        tmp_path, feedback_text='看到配置 "api_key": "JSON-SECRET-7"'
    )
    assert "JSON-SECRET-7" not in all_text(archive)


def test_dict_bearer_value_tail_is_masked(tmp_path: Path) -> None:
    # Regression guard: string option / state values carrying an
    # Authorization/Bearer header must not leave a trailing token.
    state = {"auth": "Authorization: Bearer BR-SECRET-8"}
    archive = _package_with_secrets(tmp_path, ui_state=state)
    assert "BR-SECRET-8" not in all_text(archive)


def test_absolute_local_paths_are_redacted(tmp_path: Path) -> None:
    body = "输入 /home/user/copper.D/run.ms1 输出 /tmp/out/copper.mzml"
    archive = _package_with_secrets(tmp_path, feedback_text=body)
    blob = all_text(archive)
    assert "/home/user" not in blob
    assert "/tmp/out" not in blob


def test_path_with_chinese_and_space_is_redacted(tmp_path: Path) -> None:
    # Regression guard: a path whose segment contains a space (e.g. a Chinese
    # sample folder) must be masked as a whole, fragments included.
    body = "样本在 /home/user/我的 样本/copper.D/data.bin"
    archive = _package_with_secrets(tmp_path, feedback_text=body)
    blob = all_text(archive)
    assert "我的 样本" not in blob
    assert "copper.D" not in blob


def test_sample_directory_name_is_anonymized(tmp_path: Path) -> None:
    # Regression guard: the vendor acquisition folder (``copper.D``) appearing
    # in the description / repro / log is mapped to an anonymous alias.
    tasks = [make_task(input_path="/data/copper.D/run.ms1")]
    archive = _package_with_secrets(
        tmp_path, feedback_text="复现 copper.D 时出错", tasks=tasks
    )
    blob = all_text(archive)
    assert "copper.D" not in blob


def test_redaction_toggle_off_retains_paths_and_names(tmp_path: Path) -> None:
    options = backend.FeedbackOptions(redact_paths=False, redact_names=False)
    body = "路径 /home/user/copper.D/run.ms1 样本 copper.D"
    snap = backend.collect_snapshot(
        feedback_text=body, options=options,
    )
    rendered = backend._body_bytes(snap).decode("utf-8")
    # Toggle off is honest: raw path and name remain.
    assert "/home/user/copper.D/run.ms1" in rendered
    assert "copper.D" in rendered
    flags = snap.metadata["redaction"]
    assert flags == {"redact_paths": False, "redact_names": False}


def test_redaction_toggle_on_masks_paths(tmp_path: Path) -> None:
    options = backend.FeedbackOptions(redact_paths=True, redact_names=True)
    snap = backend.collect_snapshot(
        feedback_text="路径 /home/user/copper.D/run.ms1", options=options,
    )
    rendered = backend._body_bytes(snap).decode("utf-8")
    assert "/home/user" not in rendered
    flags = snap.metadata["redaction"]
    assert flags == {"redact_paths": True, "redact_names": True}


def test_archive_contains_no_source_code_or_sample_payload(tmp_path: Path) -> None:
    tasks = [make_task(input_path="/data/copper.D/run.ms1")]
    archive = _package_with_secrets(
        tmp_path, feedback_text="x", tasks=tasks,
        ui_state={"note": "运行时状态"},
    )
    blob = all_text(archive)
    # Source markers that must never be copied into the diagnostic package.
    for marker in ("def collect_snapshot", "class TaskManager",
                   "feedback.py", "tasks.py", "import ") :
        assert marker not in blob, f"source marker leaked: {marker}"
    # No raw acquisition / converted output member sneaks in by name.
    for name in archive:
        assert not name.endswith((".D", ".ms1", ".mzml", ".mgf", ".csv", ".abf"))


def test_url_is_not_mistaken_for_a_local_path(tmp_path: Path) -> None:
    # A URL host/path must survive redaction intact; it must not be rewritten
    # to ``<path>`` like a local absolute path.
    body = "下载地址 https://mirror.example.com/guide/data/index.html 可用"
    archive = _package_with_secrets(tmp_path, feedback_text=body)
    blob = all_text(archive)
    assert "https://mirror.example.com/guide/data/index.html" in blob
    assert "<path>" not in blob


def test_url_userinfo_is_masked_while_host_and_path_are_kept(
    tmp_path: Path,
) -> None:
    body = "连接 mongodb://user:MongoPass-99@host.example/db?x=1"
    archive = _package_with_secrets(tmp_path, feedback_text=body)
    blob = all_text(archive)
    # Credential / userinfo gone; scheme, host and path preserved.
    assert "MongoPass-99" not in blob
    assert "user:" not in blob
    assert "<redacted>@" in blob
    assert "host.example/db" in blob


def test_url_query_credential_is_masked(tmp_path: Path) -> None:
    body = "api: https://svc.example.io/v1/convert?token=TOK-SECRET-3"
    archive = _package_with_secrets(tmp_path, feedback_text=body)
    blob = all_text(archive)
    assert "TOK-SECRET-3" not in blob
    assert "https://svc.example.io/v1/convert" in blob


def test_plain_chinese_and_common_words_are_not_over_redacted(
    tmp_path: Path,
) -> None:
    body = "我的样本文件放在桌面上，转换正常；apple banana 普通描述"
    archive = _package_with_secrets(tmp_path, feedback_text=body)
    blob = all_text(archive)
    assert "我的样本文件放在桌面上" in blob
    assert "apple banana" in blob
    assert "<path>" not in blob
    assert "sample_" not in blob


def test_spaced_credential_value_is_masked(tmp_path: Path) -> None:
    # The secret value may contain spaces; it must not leak word by word.
    body = "password=Plain Pass Word With Space 后面是普通说明"
    archive = _package_with_secrets(tmp_path, feedback_text=body)
    blob = all_text(archive)
    assert "Plain Pass Word With Space" not in blob


def test_basic_auth_header_is_masked(tmp_path: Path) -> None:
    archive = _package_with_secrets(
        tmp_path, feedback_text="Authorization:Basic dXNlcjpwYXNz"
    )
    assert "dXNlcjpwYXNz" not in all_text(archive)


def test_directory_level_components_are_aliased_consistently(
    tmp_path: Path,
) -> None:
    tasks = [
        make_task(
            input_path="/data/项目样本/copper.D/run.ms1",
            output_path="/data/out/copper.mzml",
        )
    ]
    archive = _package_with_secrets(
        tmp_path,
        feedback_text="复现 项目样本 copper.D run.ms1，输出 copper.mzml",
        tasks=tasks,
    )
    blob = all_text(archive)
    for leaked in ("项目样本", "copper.D", "run.ms1", "copper.mzml"):
        assert leaked not in blob, f"sample identity leaked: {leaked}"

    snap = backend.collect_snapshot(
        feedback_text="x", task_manager=FakeManager(tasks=tasks)
    )
    assert snap.name_map, "sample components should be aliased"
    # Generic system segments must not be promoted to sample aliases.
    assert "data" not in snap.name_map
    assert "out" not in snap.name_map


# --- G. Dialog (offscreen) --------------------------------------------------


def _make_dialog(
    qapp, manager: Any = None, parent: Any = None
) -> dialog_mod.FeedbackDialog:
    dlg = dialog_mod.FeedbackDialog(parent=parent, task_manager=manager)
    # Neutralize native modal popups for deterministic offscreen testing.
    from PySide6.QtWidgets import QMessageBox

    QMessageBox.information = staticmethod(lambda *a, **k: None)  # type: ignore[assignment]
    QMessageBox.warning = staticmethod(lambda *a, **k: None)  # type: ignore[assignment]
    return dlg


class _HookParent(QWidget):
    """Parent widget exposing the optional ``grab_feedback_pixmap`` hook.

    ``behavior`` controls what the hook returns: a valid pixmap, ``None``, a
    null pixmap, or it raises — each exercised as a separate degradation path.
    """

    def __init__(self, behavior: str = "ok") -> None:
        super().__init__()
        self.behavior = behavior
        self.calls: list[dict[str, Any]] = []

    def grab_feedback_pixmap(
        self, redact_paths: bool = True, redact_names: bool = True
    ) -> QPixmap:
        self.calls.append(
            {"redact_paths": redact_paths, "redact_names": redact_names}
        )
        if self.behavior == "none":
            return None
        if self.behavior == "null":
            return QPixmap()
        if self.behavior == "raise":
            raise RuntimeError("grab failed")
        return QPixmap(1, 1)


def test_dialog_builds_and_populates_preview_offscreen(
    qapp, tmp_path: Path
) -> None:
    manager = FakeManager(tasks=[make_task()], log_path=tmp_path / "app.log")
    (tmp_path / "app.log").write_text("ok\n", encoding="utf-8")
    dlg = _make_dialog(qapp, manager)
    try:
        count = dlg._manifest_tree.topLevelItemCount()
        assert count == len(ALLOWED_MEMBERS)
        labels = [
            dlg._manifest_tree.topLevelItem(i).text(0)
            for i in range(count)
        ]
        assert any(name.startswith("feedback.txt") for name in labels)
        assert any(name.startswith("MANIFEST.json") for name in labels)
    finally:
        dlg.reject()


def test_dialog_char_count_and_overlong_flag(qapp) -> None:
    dlg = _make_dialog(qapp)
    try:
        dlg._description.setPlainText("短描述")
        assert dlg._char_count.text() == f"3 / {backend.MAX_FEEDBACK_CHARS}"
        dlg._description.setPlainText("x" * (backend.MAX_FEEDBACK_CHARS + 1))
        assert dlg._char_count.property("failed") is True
    finally:
        dlg.reject()


def test_dialog_export_happy_path_writes_zip(qapp, tmp_path: Path) -> None:
    dlg = _make_dialog(qapp, FakeManager(tasks=[]))
    try:
        dlg._description.setPlainText("复现步骤正常的问题描述")
        dlg._repro.setPlainText("1. 打开样本 2. 转换")
        target = tmp_path / "dialog-diag.zip"
        dlg._chosen_path = target  # skip the native file picker
        dlg._export()
        assert target.is_file()
        members = read_zip(target)
        assert "feedback.txt" in members
        body = members["feedback.txt"].decode("utf-8")
        assert "复现步骤正常的问题描述" in body
    finally:
        dlg.reject()


def test_dialog_empty_description_reports_failure(qapp, tmp_path: Path) -> None:
    dlg = _make_dialog(qapp, FakeManager(tasks=[]))
    failures: list[str] = []
    dlg._show_failure = lambda message: failures.append(message)  # type: ignore[method-assign]
    try:
        dlg._description.setPlainText("")
        dlg._chosen_path = tmp_path / "should-not-exist.zip"
        dlg._export()
        assert failures, "expected a failure message"
        assert not (tmp_path / "should-not-exist.zip").exists()
    finally:
        dlg.reject()


def test_dialog_cancel_save_path_reports_failure(qapp) -> None:
    dlg = _make_dialog(qapp, FakeManager(tasks=[]))
    failures: list[str] = []
    dlg._show_failure = lambda message: failures.append(message)  # type: ignore[method-assign]
    dlg._choose_save_path = lambda: None  # type: ignore[method-assign]
    try:
        dlg._description.setPlainText("有描述但未选保存位置")
        dlg._chosen_path = None
        dlg._export()
        assert failures and "保存位置" in failures[0]
    finally:
        dlg.reject()


def test_dialog_toggles_refresh_preview_statuses(qapp, tmp_path: Path) -> None:
    (tmp_path / "app.log").write_text("ok\n", encoding="utf-8")
    dlg = _make_dialog(qapp, FakeManager(tasks=[], log_path=tmp_path / "app.log"))
    try:
        dlg._chk_log.setChecked(False)
        dlg._chk_screenshot.setChecked(False)
        dlg._refresh_preview()
        rows = {}
        for i in range(dlg._manifest_tree.topLevelItemCount()):
            item = dlg._manifest_tree.topLevelItem(i)
            rows[item.text(0)] = item.text(2)

        def _status(name: str) -> str:
            for label, status in rows.items():
                if label.startswith(name):
                    return status
            raise AssertionError(f"missing row {name}: {list(rows)}")

        assert "不包含" in _status("recent.log")
        assert "不包含" in _status("screenshot.png")
    finally:
        dlg.reject()


def test_dialog_export_without_screenshot_still_succeeds(qapp, tmp_path: Path) -> None:
    dlg = _make_dialog(qapp, FakeManager(tasks=[]))
    try:
        dlg._chk_screenshot.setChecked(False)
        dlg._description.setPlainText("无截图也应导出文字包")
        target = tmp_path / "no-shot.zip"
        dlg._chosen_path = target
        dlg._export()
        members = read_zip(target)
        assert "screenshot.png" not in members
        assert "feedback.txt" in members
    finally:
        dlg.reject()


def test_dialog_uses_redacted_grab_hook_with_current_toggles(qapp) -> None:
    parent = _HookParent("ok")
    dlg = _make_dialog(qapp, FakeManager(tasks=[]), parent=parent)
    try:
        # The hook receives the current redaction toggles as keyword args.
        assert parent.calls == [{"redact_paths": True, "redact_names": True}]
        assert dlg._screenshot_bytes is not None
        assert dlg._screenshot_bytes[:8] == backend._PNG_MAGIC
    finally:
        dlg.reject()


def test_dialog_hook_kwargs_follow_redaction_toggles(qapp) -> None:
    parent = _HookParent("ok")
    dlg = _make_dialog(qapp, FakeManager(tasks=[]), parent=parent)
    try:
        dlg._chk_redact_paths.setChecked(False)
        dlg._grab_screenshot()
        last = parent.calls[-1]
        assert last["redact_paths"] is False
        assert last["redact_names"] is True
    finally:
        dlg.reject()


@pytest.mark.parametrize("behavior", ["none", "null", "raise"])
def test_dialog_hook_failure_degrades_to_text_only(
    qapp, tmp_path: Path, behavior: str
) -> None:
    parent = _HookParent(behavior)
    dlg = _make_dialog(qapp, FakeManager(tasks=[]), parent=parent)
    try:
        assert dlg._screenshot_bytes is None
        dlg._description.setPlainText("hook 失败仍导出文字包")
        target = tmp_path / f"hook-{behavior}.zip"
        dlg._chosen_path = target
        dlg._export()
        members = read_zip(target)
        assert "screenshot.png" not in members
        assert "feedback.txt" in members
    finally:
        dlg.reject()


def test_dialog_without_hook_falls_back_to_plain_grab(qapp) -> None:
    parent = QWidget()
    dlg = _make_dialog(qapp, FakeManager(tasks=[]), parent=parent)
    try:
        assert not hasattr(parent, "grab_feedback_pixmap")
        # Plain widget grab must not raise; the result is whatever the offscreen
        # grab produces (a null pixmap degrades to text-only, handled upstream).
        dlg._grab_screenshot()
    finally:
        dlg.reject()
