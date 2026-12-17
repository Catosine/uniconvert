#!/usr/bin/env python3
"""Independent red-team probe: ``fcntl.flock`` process-level semantics for D4.

This probe verifies the kernel-level invariants the D4 promote lock
(``src/agilent_raw/convert.py``) and ABF pair lock
(``src/agilent_raw/writers/abf.py``) rely on. It does **not** import or call
the converter: every check drives ``fcntl.flock`` against a scratch lock
sibling in a temporary directory, mirroring the production acquire/release
shape (``O_CREAT | O_RDWR`` open, ``LOCK_EX | LOCK_NB`` retry loop,
``LOCK_UN`` then ``close``).

Covered semantics
-----------------

P-1 **Crash reclaim**: a holder killed by ``SIGKILL`` releases the lock
    automatically; the next process acquires on a fresh open with no stale
    file cleanup, owner token, or read-back. The lock sibling itself is
    retained on disk after the crash.
P-2 **Active lock, non-blocking / bounded timeout**: while a holder is
    alive, a separate open's ``LOCK_NB`` attempt raises ``EAGAIN``/
    ``EWOULDBLOCK``; the retry loop reaches its deadline and raises
    ``TimeoutError`` without altering the holder's lock file. Once the
    holder releases, a waiter acquires.
P-3 **Fork / payload descriptor risk**: ``flock`` locks are scoped to the
    *open file description*, not the process. A forked child shares the
    inherited duplicated descriptor; closing the child's copy does not
    release the parent's lock; a separate open in the same process does
    not share the lock. The opened descriptor carries ``FD_CLOEXEC`` so an
    exec'd payload cannot keep the lock alive through an inherited fd.
P-4 **Multi-process exclusion**: N contenders on the same lock enter the
    critical section with peak active holders == 1; every contender
    enters; no lock file is leaked.
P-5 **Release stability, no unlink race**: ``LOCK_UN`` + ``close`` retains
    the lock sibling; the inode is stable across repeated cycles; the
    release path neither unlinks the file nor rewrites an owner token. A
    waiter that opened its descriptor before release still lands on the
    same inode after acquisition.

Platform boundary
-----------------

Live probes run on Linux. On macOS/Darwin the probes are skipped and
recorded as **static only**, pending B36 (no visible macOS runner
execution evidence); no macOS result is inferred from the Linux sandbox.

Usage
-----

::

    python3 scripts/probe_flock_crash_semantics.py [--json PATH]

By default the report is written to
``artifacts/verification/flock_process_redteam.json``.
"""
from __future__ import annotations

import errno
import fcntl
import json
import multiprocessing as mp
import os
import platform
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_JSON = ROOT / "artifacts" / "verification" / "flock_process_redteam.json"

#: Contention errnos accepted across Unix: Linux aliases EAGAIN and
#: EWOULDBLOCK to the same value; macOS returns EWOULDBLOCK for LOCK_NB.
WOULD_BLOCK = {errno.EAGAIN, errno.EWOULDBLOCK}

LIVE_PLATFORM = sys.platform != "darwin"
B36_NOTE = (
    "macOS execution pending B36: no visible macOS runner logs/test counts; "
    "Darwin entries here are POSIX-static only, not measured on this host."
)


# --------------------------------------------------------------------------- #
# Low-level lock helpers (mirror the production acquire/release shape)
# --------------------------------------------------------------------------- #


def _open_lock(lock_path: Path) -> int:
    return os.open(str(lock_path), os.O_CREAT | os.O_RDWR, 0o644)


def _try_exclusive(fd: int) -> bool:
    """Non-blocking exclusive acquire; return False on contention."""
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError as exc:
        if exc.errno in WOULD_BLOCK:
            return False
        raise


def _release(fd: int) -> None:
    try:
        fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


def _acquire_bounded(
    fd: int, deadline: float, retry_seconds: float
) -> None:
    """Retry LOCK_NB until the monotonic deadline; mirror the prod loop."""
    while True:
        if _try_exclusive(fd):
            return
        if time.monotonic() >= deadline:
            raise TimeoutError("timed out waiting for the flock")
        time.sleep(retry_seconds)


def _read_int(path: Path, default: int) -> int:
    try:
        return int(path.read_text().strip())
    except (FileNotFoundError, ValueError):
        return default


def _bump_counter(path: Path, delta: int) -> int:
    """Adjust the shared active-count file; callers hold the flock."""
    value = _read_int(path, 0) + delta
    path.write_text(str(value))
    return value


def _record_max(path: Path, value: int) -> None:
    """Persist the peak active count; callers hold the flock."""
    if value > _read_int(path, 0):
        path.write_text(str(value))


# --------------------------------------------------------------------------- #
# Worker processes
# --------------------------------------------------------------------------- #


def _sigkill_holder_worker(lock_path: str, queue: "mp.Queue[dict[str, Any]]") -> None:
    """Holder: acquire, advertise readiness, then wait to be SIGKILLed."""
    fd = _open_lock(Path(lock_path))
    try:
        if not _try_exclusive(fd):
            queue.put({"status": "error", "exc": "holder could not acquire"})
            return
        os.write(fd, f"holder-{os.getpid()}".encode())
        queue.put({"status": "ready", "pid": os.getpid()})
        # Sleep until SIGKILL; no cleanup handler, finally, or unlock.
        while True:
            time.sleep(30)
    except BaseException:
        os.close(fd)
        raise


def _release_on_signal_worker(
    lock_path: str, queue: "mp.Queue[dict[str, Any]]", hold_marker: bytes
) -> None:
    """Holder: acquire, advertise, wait on the queue, then release cleanly."""
    fd = _open_lock(Path(lock_path))
    try:
        if not _try_exclusive(fd):
            queue.put({"status": "error", "exc": "holder could not acquire"})
            return
        os.write(fd, hold_marker)
        queue.put({"status": "ready", "pid": os.getpid()})
        queue.get()  # blocks until the parent tells it to release
    finally:
        _release(fd)
        queue.put({"status": "released"})


def _contender_worker(
    lock_path: str,
    queue: "mp.Queue[dict[str, Any]]",
    tag: str,
    hold_seconds: float,
    timeout_seconds: float,
    count_path: str,
    max_path: str,
) -> None:
    """Contender: bounded acquire, shared counter inside the CS, clean release.

    The active counter and peak file are touched only while the flock is
    held, so their read-modify-write is serialized by the kernel lock. The
    queue only carries enter/exit/done observability; mutual exclusion is
    never inferred from cross-process queue message order.
    """
    fd = _open_lock(Path(lock_path))
    count_f = Path(count_path)
    max_f = Path(max_path)
    try:
        deadline = time.monotonic() + timeout_seconds
        try:
            _acquire_bounded(fd, deadline, 0.005)
        except TimeoutError:
            queue.put({"event": "timeout", "tag": tag})
            return
        active = _bump_counter(count_f, +1)
        _record_max(max_f, active)
        queue.put({"event": "enter", "tag": tag})
        time.sleep(hold_seconds)
        _bump_counter(count_f, -1)
        queue.put({"event": "exit", "tag": tag})
    except Exception as exc:  # red team: report, do not mask
        queue.put({"event": "error", "tag": tag, "exc": repr(exc)})
    finally:
        _release(fd)
        queue.put({"event": "done", "tag": tag})


# --------------------------------------------------------------------------- #
# Probes
# --------------------------------------------------------------------------- #


def probe_sigkill_reclaims_lock(work_dir: Path) -> dict[str, Any]:
    """P-1: SIGKILL holder -> kernel releases; next open acquires; file kept."""
    lock_path = work_dir / "p1.promote.lock"
    queue: "mp.Queue[dict[str, Any]]" = mp.Queue()
    holder = mp.Process(target=_sigkill_holder_worker, args=(str(lock_path), queue))
    holder.start()
    ready = queue.get(timeout=10)
    assert ready["status"] == "ready", ready

    # Active contention before the kill: a fresh open must block/back off.
    pre_fd = _open_lock(lock_path)
    pre_errno = None
    try:
        fcntl.flock(pre_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        pre_contended = False
    except OSError as exc:
        pre_contended = True
        pre_errno = exc.errno
    if not pre_contended:
        fcntl.flock(pre_fd, fcntl.LOCK_UN)
    os.close(pre_fd)

    os.kill(holder.pid, signal.SIGKILL)
    holder.join(timeout=10)
    killed = holder.exitcode == -signal.SIGKILL

    # Next process (parent) acquires on a fresh open, no cleanup step.
    start = time.monotonic()
    post_fd = _open_lock(lock_path)
    acquired = _try_exclusive(post_fd)
    latency = time.monotonic() - start
    file_retained = lock_path.exists()
    marker_preserved = lock_path.read_bytes() if lock_path.exists() else b""
    if acquired:
        _release(post_fd)

    return {
        "id": "P-1",
        "title": "SIGKILL holder releases flock automatically; next process "
        "acquires on a fresh open",
        "status": "pass" if acquired and killed and file_retained else "fail",
        "detail": {
            "holder_exitcode": holder.exitcode,
            "killed_by_sigkill": killed,
            "active_contention_before_kill": pre_contended,
            "pre_kill_contention_errno": pre_errno,
            "acquired_after_kill": acquired,
            "acquire_latency_seconds": round(latency, 6),
            "lock_file_retained_after_crash": file_retained,
            "holder_marker_preserved_on_disk": marker_preserved.decode(),
            "no_stale_cleanup_or_token_readback": True,
        },
        "evidence": "fcntl.flock LOCK_EX|LOCK_NB on a fresh os.open after "
        "SIGKILL; lock sibling never unlinked by the kernel.",
    }


def probe_active_lock_nonblocking_timeout(work_dir: Path) -> dict[str, Any]:
    """P-2: NB contention errno; bounded deadline preserves holder."""
    lock_path = work_dir / "p2.pair.lock"
    marker = b"holder-payload"
    queue: "mp.Queue[dict[str, Any]]" = mp.Queue()
    holder = mp.Process(
        target=_release_on_signal_worker, args=(str(lock_path), queue, marker)
    )
    holder.start()
    ready = queue.get(timeout=10)
    assert ready["status"] == "ready", ready

    fd = _open_lock(lock_path)
    nb_errno = None
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        nb_acquired = True
    except OSError as exc:
        nb_acquired = False
        nb_errno = exc.errno

    # Bounded retry loop: short deadline mirrors the prod timeout shape.
    timed_out = False
    deadline = time.monotonic() + 0.15
    iterations = 0
    try:
        while True:
            iterations += 1
            if _try_exclusive(fd):
                break
            if time.monotonic() >= deadline:
                raise TimeoutError("timeout")
            time.sleep(0.005)
    except TimeoutError:
        timed_out = True
    holder_payload_untouched = lock_path.read_bytes() == marker

    # Release holder, then the waiter acquires.
    queue.put({"release": True})
    released = queue.get(timeout=10)
    waiter_acquired = _try_exclusive(fd)
    if waiter_acquired:
        _release(fd)
    else:
        os.close(fd)
    holder.join(timeout=10)

    errno_name = errno.errorcode.get(nb_errno) if nb_errno else None
    ok = (
        not nb_acquired
        and nb_errno in WOULD_BLOCK
        and timed_out
        and holder_payload_untouched
        and waiter_acquired
        and released["status"] == "released"
    )
    return {
        "id": "P-2",
        "title": "Active lock: LOCK_NB backs off with EAGAIN/EWOULDBLOCK; "
        "bounded deadline raises TimeoutError and leaves holder intact",
        "status": "pass" if ok else "fail",
        "detail": {
            "nonblocking_contention_errno": nb_errno,
            "nonblocking_contention_errno_name": errno_name,
            "retry_iterations_before_timeout": iterations,
            "timed_out_without_stealing_active_lock": timed_out,
            "holder_payload_untouched_by_waiter": holder_payload_untouched,
            "waiter_acquires_after_holder_release": waiter_acquired,
        },
        "evidence": "fresh os.open + flock(LOCK_EX|LOCK_NB) against live "
        "holder; monotonic deadline retry loop; holder file bytes compared.",
    }


def probe_fork_descriptor_inheritance(work_dir: Path) -> dict[str, Any]:
    """P-3: OFD-scoped lock sharing across fork; CLOEXEC guards exec."""
    lock_path = work_dir / "p3.promote.lock"
    parent_fd = _open_lock(lock_path)
    if not _try_exclusive(parent_fd):
        os.close(parent_fd)
        raise AssertionError("parent could not acquire probe lock")
    os.write(parent_fd, b"parent-marker")

    flags = fcntl.fcntl(parent_fd, fcntl.F_GETFD)
    cloexec = bool(flags & fcntl.FD_CLOEXEC)

    # The child performs only fd/flock/file-write ops before _exit; the
    # multiprocessing queue feeder thread present in the parent does not
    # touch those, so suppress the generic multi-threaded fork warning.
    import warnings

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        pid = os.fork()
    if pid == 0:  # child
        try:
            # Inherited duplicated fd refers to the same OFD: lock already held.
            inherited_held = _try_exclusive(parent_fd)
            # A separate open does not share the OFD lock.
            child_fd2 = _open_lock(lock_path)
            separate_shared = _try_exclusive(child_fd2)
            os.close(child_fd2)
            # Closing the inherited copy must not release the parent's lock.
            os.close(parent_fd)
            result = {
                "inherited_fd_already_held": inherited_held,
                "separate_open_shares_lock": separate_shared,
            }
            # Child reports through a scratch file read back by the parent.
            (work_dir / "p3_child.json").write_text(json.dumps(result))
            os._exit(0)
        except Exception as exc:  # noqa: BLE001 - probe child
            (work_dir / "p3_child.json").write_text(json.dumps({"error": repr(exc)}))
            os._exit(1)
    _, status = os.waitpid(pid, 0)
    child_report = json.loads((work_dir / "p3_child.json").read_text())

    # Parent still holds after the child closed its inherited copy.
    parent_still_held = _try_exclusive(parent_fd)

    # Exec boundary: an exec'd payload must not inherit the lock fd.
    exec_code = (
        "import os,sys\n"
        "paths=set()\n"
        "for n in os.listdir('/proc/self/fd'):\n"
        "    try:\n"
        "        paths.add(os.readlink('/proc/self/fd/'+n))\n"
        "    except OSError:\n"
        "        pass\n"
        "sys.exit(0 if " + repr(str(lock_path)) + " not in paths else 1)"
    )
    exec_probe = subprocess.run(
        [sys.executable, "-c", exec_code],
        pass_fds=(),
        capture_output=True,
        timeout=10,
    )
    fd_not_inherited_by_exec = exec_probe.returncode == 0

    if parent_still_held:
        _release(parent_fd)
    else:
        os.close(parent_fd)

    ok = (
        child_report.get("inherited_fd_already_held") is True
        and child_report.get("separate_open_shares_lock") is False
        and parent_still_held
        and cloexec
        and fd_not_inherited_by_exec
        and os.waitstatus_to_exitcode(status) == 0
    )
    return {
        "id": "P-3",
        "title": "flock is open-file-description scoped: fork shares the "
        "duplicated fd; separate open does not; CLOEXEC prevents exec leak",
        "status": "pass" if ok else "fail",
        "detail": {
            "child_inherited_fd_already_held": child_report.get(
                "inherited_fd_already_held"
            ),
            "child_separate_open_shares_lock": child_report.get(
                "separate_open_shares_lock"
            ),
            "parent_lock_retained_after_child_close": parent_still_held,
            "fd_cloexec_set": cloexec,
            "lock_fd_not_inherited_by_exec_payload": fd_not_inherited_by_exec,
            "child_exitcode": os.waitstatus_to_exitcode(status),
            "static_note": "POSIX flock (BSD flock) is associated with the "
            "open file description: duplicated fds (fork/dirdup) share one "
            "lock; independent open() calls do not. This differs from POSIX "
            "record locks (fcntl F_SETLK), which are process-scoped. All "
            "fds are closed on process death, which releases the OFD lock.",
        },
        "evidence": "os.fork child closes inherited fd; parent re-tests "
        "LOCK_NB; F_GETFD FD_CLOEXEC; subprocess scans /proc/self/fd.",
    }


def probe_multiprocess_exclusion(work_dir: Path) -> dict[str, Any]:
    """P-4: N contenders, peak active == 1, all enter, no leak.

    The active counter and peak file are updated inside the flock-held
    critical section, so mutual exclusion is measured by kernel-serialized
    file state rather than cross-process queue message order (queue writes
    from different workers are not guaranteed FIFO relative to each other).
    """
    lock_path = work_dir / "p4.promote.lock"
    count_path = work_dir / "p4.count"
    max_path = work_dir / "p4.max"
    queue: "mp.Queue[dict[str, Any]]" = mp.Queue()
    count = 6
    hold_seconds = 0.02
    procs = [
        mp.Process(
            target=_contender_worker,
            args=(
                str(lock_path), queue, f"W{i}", hold_seconds, 10.0,
                str(count_path), str(max_path),
            ),
        )
        for i in range(count)
    ]
    for p in procs:
        p.start()

    entered: list[str] = []
    exited: list[str] = []
    timeouts: list[str] = []
    errors: list[dict[str, Any]] = []
    done = 0
    while done < count:
        msg = queue.get(timeout=30)
        event = msg["event"]
        if event == "enter":
            entered.append(msg["tag"])
        elif event == "exit":
            exited.append(msg["tag"])
        elif event == "done":
            done += 1
        elif event == "timeout":
            timeouts.append(msg["tag"])
        elif event == "error":
            errors.append(msg)

    exitcodes: dict[str, int] = {}
    for index, p in enumerate(procs):
        p.join(timeout=10)
        exitcodes[f"W{index}"] = p.exitcode if p.exitcode is not None else -1

    final_active = _read_int(count_path, -1)
    peak_active = _read_int(max_path, 0)
    lock_retained = lock_path.exists()
    ok = (
        peak_active == 1
        and final_active == 0
        and len(entered) == count
        and sorted(entered) == sorted(exited)
        and not timeouts
        and not errors
        and all(code == 0 for code in exitcodes.values())
        and lock_retained
    )
    return {
        "id": "P-4",
        "title": "Multiple processes serialize on one flock: peak active "
        "holders = 1; every contender enters; no lock file leaked",
        "status": "pass" if ok else "fail",
        "detail": {
            "contenders": count,
            "entered": sorted(entered),
            "peak_active_holders": peak_active,
            "final_active_count": final_active,
            "timeouts": timeouts,
            "errors": errors,
            "worker_exitcodes": exitcodes,
            "lock_file_retained": lock_retained,
        },
        "evidence": "active counter and peak file updated inside the "
        "flock-held CS; queue carries enter/exit/done observability only; "
        "worker exitcodes collected after join.",
    }


def probe_release_retains_stable_file(work_dir: Path) -> dict[str, Any]:
    """P-5: release keeps the sibling; inode stable; no token/unlink race."""
    lock_path = work_dir / "p5.promote.lock"
    inodes: list[int] = []
    cycles = 20
    release_unlinked = False

    for cycle in range(cycles):
        fd = _open_lock(lock_path)
        if not _try_exclusive(fd):
            raise AssertionError(f"cycle {cycle}: reacquire failed")
        if cycle == 0:
            os.write(fd, b"owner-marker")
        _release(fd)
        if not lock_path.exists():
            release_unlinked = True
            break
        inodes.append(lock_path.stat().st_ino)

    stable_inode = len(set(inodes)) == 1 and not release_unlinked

    # Waiter opened before release: after acquire it must hold the same inode.
    holder_fd = _open_lock(lock_path)
    if not _try_exclusive(holder_fd):
        os.close(holder_fd)
        raise AssertionError("pre-waiter holder acquire failed")
    waiter_fd = _open_lock(lock_path)
    waiter_inode_before = os.stat(waiter_fd).st_ino
    fcntl.flock(holder_fd, fcntl.LOCK_UN)
    os.close(holder_fd)
    waiter_acquired = _try_exclusive(waiter_fd)
    waiter_inode_after = os.stat(waiter_fd).st_ino
    same_inode = waiter_acquired and waiter_inode_before == waiter_inode_after
    if waiter_acquired:
        _release(waiter_fd)
    else:
        os.close(waiter_fd)

    final_bytes = lock_path.read_bytes()
    # Release must leave the holder-written marker byte-for-byte intact; it
    # neither unlinks the sibling nor rewrites an owner token on release.
    marker_preserved = final_bytes == b"owner-marker"
    ok = stable_inode and same_inode and marker_preserved
    return {
        "id": "P-5",
        "title": "Release retains a stable lock sibling: no unlink, no "
        "owner-token rewrite, waiter lands on the same inode",
        "status": "pass" if ok else "fail",
        "detail": {
            "release_cycles": cycles,
            "distinct_inodes_after_release": len(set(inodes)),
            "release_unlinked_file": release_unlinked,
            "waiter_same_inode_before_after": same_inode,
            "final_lock_bytes": final_bytes.decode(),
            "holder_marker_preserved_untouched": marker_preserved,
        },
        "evidence": "st_ino sampled after every LOCK_UN+close; waiter fd "
        "opened before holder release; inode compared across acquisition.",
    }


PROBES = [
    probe_sigkill_reclaims_lock,
    probe_active_lock_nonblocking_timeout,
    probe_fork_descriptor_inheritance,
    probe_multiprocess_exclusion,
    probe_release_retains_stable_file,
]


def _static_skipped(probe: Any) -> dict[str, Any]:
    return {
        "id": probe.__doc__.split(":")[0].strip() if probe.__doc__ else "?",
        "title": "skipped: Darwin live probe not executed",
        "status": "skipped_static",
        "detail": {"reason": B36_NOTE},
        "evidence": "No macOS runner available; semantics documented from "
        "POSIX/flock man pages only.",
    }


def run_all(work_dir: Path | None = None) -> dict[str, Any]:
    """Execute every probe and assemble the report payload."""
    scratch = Path(work_dir) if work_dir else Path(tempfile.mkdtemp(prefix="flock_redteam_"))
    scratch.mkdir(parents=True, exist_ok=True)

    checks: list[dict[str, Any]] = []
    if LIVE_PLATFORM:
        for probe in PROBES:
            try:
                checks.append(probe(scratch))
            except Exception as exc:  # noqa: BLE001 - record probe failure
                checks.append(
                    {
                        "id": probe.__name__,
                        "title": probe.__doc__.splitlines()[0] if probe.__doc__ else "",
                        "status": "error",
                        "detail": {"exception": repr(exc)},
                        "evidence": "probe raised before assertion",
                    }
                )
    else:
        checks.extend(_static_skipped(p) for p in PROBES)

    passed = sum(c["status"] == "pass" for c in checks)
    failed = sum(c["status"] == "fail" for c in checks)
    errors = sum(c["status"] == "error" for c in checks)
    skipped = sum(c["status"] == "skipped_static" for c in checks)

    report = {
        "schema_version": "1.0",
        "audit": "fcntl.flock process-level semantics red-team (D4 lock "
        "adoption: promote lock + ABF pair lock)",
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime()),
        "environment": {
            "platform": platform.platform(),
            "system": os.uname().sysname if hasattr(os, "uname") else sys.platform,
            "kernel": os.uname().release if hasattr(os, "uname") else None,
            "machine": os.uname().machine if hasattr(os, "uname") else None,
            "python": platform.python_version(),
            "python_executable": sys.executable,
            "live_probes_executed": LIVE_PLATFORM,
            "boundary": B36_NOTE,
        },
        "scope": {
            "repository_under_test": "uniconvert-public",
            "subject": "Kernel-level fcntl.flock semantics relied on by "
            "src/agilent_raw/convert.py promote lock and "
            "src/agilent_raw/writers/abf.py pair lock; converter itself not "
            "imported or driven.",
            "constraints_respected": [
                "src/agilent_raw/convert.py not modified",
                "src/agilent_raw/writers/abf.py not modified",
                "existing red-team test/doc files not modified",
                "no commit, no remote interaction",
            ],
        },
        "counts": {
            "checks_total": len(checks),
            "passed": passed,
            "failed": failed,
            "errors": errors,
            "skipped_static": skipped,
        },
        "checks": checks,
        "findings": [],
        "observations": [
            {
                "id": "O-1",
                "note": "flock locks bind to the open file description, not "
                "the PID. A duplicated fd (fork, dirdup) shares the lock; "
                "close of one copy does not release it while another copy is "
                "open; an independent open() does not share. All fds close on "
                "process death, which is why SIGKILL releases the lock without "
                "a stale-file sweep.",
            },
            {
                "id": "O-2",
                "note": "The production open uses os.open, which marks the "
                "fd FD_CLOEXEC (PEP 446); an exec'd payload subprocess does "
                "not inherit the lock descriptor. A fork-only child still "
                "inherits the duplicated fd, so a worker forked while the "
                "lock is held shares it until its copy closes.",
            },
            {
                "id": "O-3",
                "note": "Replacing the lock sibling while a holder or waiter "
                "holds an open fd would detach the directory entry from the "
                "locked OFD; retaining the stable sibling (no unlink on "
                "release) avoids that race. This probe verifies the retained-"
                "file shape; it does not exercise a malicious unlinker.",
            },
        ],
    }
    return report


def main(argv: list[str]) -> int:
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", default=str(DEFAULT_JSON), help="report JSON path")
    args = parser.parse_args(argv)

    report = run_all()
    out = Path(args.json)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")

    counts = report["counts"]
    print(
        f"flock red-team: {counts['passed']} pass, {counts['failed']} fail, "
        f"{counts['errors']} error, {counts['skipped_static']} static-skip "
        f"on {report['environment']['platform']}"
    )
    for check in report["checks"]:
        print(f"  [{check['status']}] {check['id']}: {check['title']}")
    print(f"report: {out}")
    return 1 if counts["failed"] or counts["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
