"""Independent red-team: ``fcntl.flock`` process-level semantics for D4.

This suite verifies the kernel invariants the D4 promote lock
(``src/uniconvert/convert.py``) and ABF pair lock
(``src/uniconvert/writers/abf.py``) rely on. It deliberately does **not**
import or drive the converter; each case re-runs the standalone probe in
``scripts/probe_flock_crash_semantics.py`` against a ``tmp_path`` scratch
lock sibling and asserts the measured result.

Covered semantics:

* **P-1 crash reclaim**: a holder killed by ``SIGKILL`` releases the flock
  automatically; the next process acquires on a fresh open with no stale
  file cleanup, and the lock sibling is retained.
* **P-2 active lock**: while a holder is alive, a separate open's
  ``LOCK_NB`` attempt backs off with ``EAGAIN``/``EWOULDBLOCK``; the bounded
  retry loop reaches its deadline and raises ``TimeoutError`` without
  touching the holder's file; the waiter acquires after release.
* **P-3 fork / payload descriptor risk**: the lock is open-file-description
  scoped; a forked child shares the inherited duplicated fd, closing that
  copy does not release the parent's lock, a separate open does not share,
  and ``FD_CLOEXEC`` keeps an exec'd payload from inheriting the fd.
* **P-4 multi-process exclusion**: N contenders serialize on one lock with
  peak active holders == 1; every contender enters; no lock file leaks.
* **P-5 release stability**: ``LOCK_UN`` + ``close`` retains the lock
  sibling; the inode is stable across cycles; the holder marker is left
  byte-for-byte intact; a waiter opened before release lands on the same
  inode.

Platform boundary: live probes execute on Linux. On macOS/Darwin they are
skipped as static-only, pending B36 (no visible macOS runner evidence); no
Darwin result is inferred from the Linux sandbox.

Constraints respected: ``convert.py``, ``abf.py`` and existing red-team
files are not modified; no commit is made.
"""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PROBE_SCRIPT = ROOT / "scripts" / "probe_flock_crash_semantics.py"
REPORT_JSON = ROOT / "artifacts" / "verification" / "flock_process_redteam.json"
REPORT_DOC = ROOT / "docs" / "FLOCK_PROCESS_REDTEAM.md"

spec = importlib.util.spec_from_file_location(
    "probe_flock_crash_semantics", PROBE_SCRIPT
)
probe = importlib.util.module_from_spec(spec)
assert spec.loader is not None
spec.loader.exec_module(probe)

LIVE = sys.platform != "darwin"
_LIVE_REASON = probe.B36_NOTE


# --------------------------------------------------------------------------- #
# P-1: SIGKILL crash reclaim
# --------------------------------------------------------------------------- #


@pytest.mark.skipif(not LIVE, reason=_LIVE_REASON)
def test_sigkill_holder_releases_lock_and_next_process_acquires(
    tmp_path: Path,
) -> None:
    result = probe.probe_sigkill_reclaims_lock(tmp_path)
    assert result["status"] == "pass", result
    detail = result["detail"]
    assert detail["killed_by_sigkill"] is True
    assert detail["active_contention_before_kill"] is True
    assert detail["acquired_after_kill"] is True
    assert detail["lock_file_retained_after_crash"] is True
    assert detail["holder_marker_preserved_on_disk"]
    # No stale-file sweep, owner token, or read-back sits between the kill
    # and the next acquire: the post-kill open/acquire is a single NB try.
    assert detail["no_stale_cleanup_or_token_readback"] is True


# --------------------------------------------------------------------------- #
# P-2: non-blocking backoff and bounded timeout against an active lock
# --------------------------------------------------------------------------- #


@pytest.mark.skipif(not LIVE, reason=_LIVE_REASON)
def test_active_lock_nonblocking_backoff_and_bounded_timeout_preserves_holder(
    tmp_path: Path,
) -> None:
    result = probe.probe_active_lock_nonblocking_timeout(tmp_path)
    assert result["status"] == "pass", result
    detail = result["detail"]
    assert detail["nonblocking_contention_errno"] in probe.WOULD_BLOCK
    assert detail["nonblocking_contention_errno_name"] in ("EAGAIN", "EWOULDBLOCK")
    assert detail["timed_out_without_stealing_active_lock"] is True
    assert detail["holder_payload_untouched_by_waiter"] is True
    assert detail["waiter_acquires_after_holder_release"] is True
    assert detail["retry_iterations_before_timeout"] >= 1


# --------------------------------------------------------------------------- #
# P-3: fork inheritance / payload descriptor risk
# --------------------------------------------------------------------------- #


@pytest.mark.skipif(not LIVE, reason=_LIVE_REASON)
def test_fork_shares_ofd_lock_separate_open_does_not_and_cloexec_guards_exec(
    tmp_path: Path,
) -> None:
    result = probe.probe_fork_descriptor_inheritance(tmp_path)
    assert result["status"] == "pass", result
    detail = result["detail"]
    # Inherited duplicated fd refers to the same open file description.
    assert detail["child_inherited_fd_already_held"] is True
    # An independent open() in the child does not share the OFD lock.
    assert detail["child_separate_open_shares_lock"] is False
    # Closing the child's copy does not release the parent's lock.
    assert detail["parent_lock_retained_after_child_close"] is True
    # The descriptor is non-inheritable across exec: an exec'd payload
    # subprocess cannot keep the lock alive through a leaked fd.
    assert detail["fd_cloexec_set"] is True
    assert detail["lock_fd_not_inherited_by_exec_payload"] is True
    assert detail["child_exitcode"] == 0


# --------------------------------------------------------------------------- #
# P-4: multi-process mutual exclusion
# --------------------------------------------------------------------------- #


@pytest.mark.skipif(not LIVE, reason=_LIVE_REASON)
def test_multiple_processes_enter_critical_section_exclusively(
    tmp_path: Path,
) -> None:
    result = probe.probe_multiprocess_exclusion(tmp_path)
    assert result["status"] == "pass", result
    detail = result["detail"]
    assert detail["contenders"] == len(detail["entered"])
    assert detail["peak_active_holders"] == 1
    assert detail["final_active_count"] == 0
    assert detail["timeouts"] == []
    assert detail["errors"] == []
    assert all(code == 0 for code in detail["worker_exitcodes"].values())
    assert detail["lock_file_retained"] is True


# --------------------------------------------------------------------------- #
# P-5: release retains a stable sibling, no unlink / token race
# --------------------------------------------------------------------------- #


@pytest.mark.skipif(not LIVE, reason=_LIVE_REASON)
def test_release_retains_stable_lock_file_without_unlink_race(
    tmp_path: Path,
) -> None:
    result = probe.probe_release_retains_stable_file(tmp_path)
    assert result["status"] == "pass", result
    detail = result["detail"]
    assert detail["release_unlinked_file"] is False
    assert detail["distinct_inodes_after_release"] == 1
    assert detail["waiter_same_inode_before_after"] is True
    assert detail["holder_marker_preserved_untouched"] is True
    assert detail["final_lock_bytes"] == "owner-marker"


# --------------------------------------------------------------------------- #
# Static anchoring: production lock shape matches the probed semantics
# --------------------------------------------------------------------------- #


def test_source_lock_shape_matches_probed_flock_semantics() -> None:
    """Read-only static check: both locks use the probed acquire/release shape.

    The release path must ``LOCK_UN`` then ``close`` the descriptor without
    unlinking the lock sibling; acquisition must use ``LOCK_EX | LOCK_NB``
    inside a bounded retry loop. This test never edits ``src/``.
    """
    import ast

    targets = (
        ("convert.py", ROOT / "src" / "uniconvert" / "convert.py"),
        ("abf.py", ROOT / "src" / "uniconvert" / "writers" / "abf.py"),
    )
    for name, path in targets:
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(path))
        assert "fcntl.flock" in source, f"{name}: no flock call"
        assert "LOCK_EX" in source and "LOCK_NB" in source, f"{name}: no NB exclusive"

        release_fns = [
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef) and node.name.startswith("_release")
        ]
        assert release_fns, f"{name}: no release helper found"
        for fn in release_fns:
            body = ast.get_source_segment(source, fn) or ""
            assert "LOCK_UN" in body, f"{name}: {fn.name} does not unlock"
            assert "os.close(" in body, f"{name}: {fn.name} does not close the fd"
            assert "unlink" not in body, f"{name}: {fn.name} deletes the lock sibling"


def test_report_artifacts_record_linux_measured_macos_static_boundary() -> None:
    """The report doc and JSON must state the Linux/macOS evidence boundary."""
    if not REPORT_DOC.is_file() or not REPORT_JSON.is_file():
        pytest.skip("point-in-time flock evidence is archived outside the public source tree")
    doc = REPORT_DOC.read_text(encoding="utf-8")
    assert "Linux" in doc and "macOS" in doc
    assert "B36" in doc
    assert "静态" in doc or "static" in doc.lower()

    report = json.loads(REPORT_JSON.read_text(encoding="utf-8"))
    env = report["environment"]
    # This JSON is a pinned Linux-measured snapshot. Its contents must not
    # change meaning when the test itself runs on a macOS CI runner.
    assert env["live_probes_executed"] is True
    assert "B36" in env["boundary"]
    counts = report["counts"]
    assert counts["checks_total"] == len(probe.PROBES)
    assert counts["skipped_static"] == 0
    assert counts["failed"] == 0 and counts["errors"] == 0
